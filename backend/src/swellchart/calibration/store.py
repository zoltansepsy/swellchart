# ruff: noqa: S608
# The f-strings below splice in only module constants (column lists); every value goes through
# query parameters.
"""The queue of fits and the shared history of what was applied.

A fit belongs to the admin who asked for it, as its run does: every personal method takes their
user id and filters on it. `waiting` and `claim_fit`, the service's queue, are the only reads
across users. Lock order as in the backtest store: the member's row first, then the rest, and the
runner's transaction is ended by the server when it sits idle.

The history is append-only. A change holds the row of `analysis_settings` locked, so applies and
reverts run one at a time.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from psycopg import Connection, errors
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import TypeAdapter

from swellchart.backtest.store import _lock_member, _runner_transaction
from swellchart.calibration.apply import (
    CalibrationConflict,
    prepare_apply,
    prepare_revert,
)
from swellchart.calibration.model import CalibrationRow, Change, Curve, FitRow, FittedOn
from swellchart.db import exact_connection, get_pool
from swellchart.domain import CalibrationKind, CalibrationMethod, FitStatus, Guideline
from swellchart.users import Member

# A fit takes seconds to minutes. One `running` longer than this lost the whole service with it
# (a drain fails its fit itself when only the fit's process dies).
STALE_AFTER = timedelta(minutes=10)
MAX_ATTEMPTS = 3
ERROR_MAX = 2000
_CURVES: TypeAdapter[list[Curve]] = TypeAdapter(list[Curve])
_WEIGHTS: TypeAdapter[dict[Guideline, float]] = TypeAdapter(dict[Guideline, float])


class ActiveFitExists(Exception):  # noqa: N818
    """The admin already has a fit queued or running: the API answers 409."""


class FitNotFound(Exception):  # noqa: N818
    """No such fit of this admin: the API answers 404."""


class CalibrationStore(Protocol):
    # The signed-in admin ----------------------------------------------------------------------
    def create_fit(
        self,
        user_id: UUID,
        run_id: int,
        tune: bool,
        engine_version: str,
        settings_hash: str,
        now: datetime,
    ) -> FitRow: ...

    def list_fits(self, user_id: UUID, limit: int) -> list[FitRow]:
        """Newest first, without reports."""
        ...

    def get_fit(self, user_id: UUID, fit_id: int) -> FitRow | None: ...

    # The service ------------------------------------------------------------------------------
    def waiting(self, now: datetime) -> bool: ...

    def claim_fit(self, now: datetime) -> FitRow | None:
        """The oldest queued fit, or one whose process is lost, now running."""
        ...

    # The writes of the claim that owns the fit (`attempts`); any other changes nothing.
    def finish_fit(self, fit: FitRow, report: dict[str, Any], now: datetime) -> None: ...

    def requeue_fit(self, fit: FitRow, error: str, now: datetime) -> None: ...

    def fail_fit(self, fit: FitRow, error: str, now: datetime) -> None: ...

    def succeeded_before(self, fit_id: int) -> int:
        """How many other fits, anyone's, have succeeded: a number only."""
        ...

    # The shared history -----------------------------------------------------------------------
    def current(self) -> CalibrationRow | None:
        """The newest change."""
        ...

    def history(self, limit: int) -> list[CalibrationRow]:
        """Newest first."""
        ...

    def apply(
        self,
        member: Member,
        fit_id: int,
        *,
        weights: bool,
        expected_current: int | None,
        engine_version: str,
        now: datetime,
    ) -> CalibrationRow: ...

    def revert(
        self,
        member: Member,
        *,
        before: int | None,
        expected_current: int | None,
        keep_weights: bool,
        now: datetime,
    ) -> CalibrationRow: ...


def check_expected(newest: int | None, expected: int | None) -> None:
    if newest != expected:
        raise CalibrationConflict(
            "The calibration has changed since you looked at it: read it again."
        )


_FIT_COLUMNS = (
    "id, user_id, run_id, tune, status, engine_version, settings_hash, attempts, {report}, error, "
    "created_at, started_at, finished_at, report->'excluded' as excluded"
)
_FIT_SELECT = f"select {_FIT_COLUMNS.format(report='report')} from calibration_fit"
_FIT_LIST = f"select {_FIT_COLUMNS.format(report='null::jsonb as report')} from calibration_fit"
_ROW_SELECT = (
    "select id, kind, applied_at, applied_by, applied_by_name, fit_id, undoes_id, curves, method, "
    "engine_version, settings_hash, fitted_on, weights_before, weights_after from calibration"
)
_WAITING = "(status = 'queued' or (status = 'running' and started_at < %s))"


@contextmanager
def _fit_still_there() -> Iterator[None]:
    """A change names the fit it comes from, which goes with its admin: removed just then, the
    insert fails. Nothing is written, and a second try records the change without the fit."""
    try:
        yield
    except errors.ForeignKeyViolation as exc:
        if exc.diag.constraint_name != "calibration_fit_id_fkey":
            raise
        raise CalibrationConflict(
            "The fit this comes from has just been removed: try again."
        ) from None


def _fit(r: dict[str, Any]) -> FitRow:
    return FitRow(**{**r, "status": FitStatus(r["status"])})


def _row(r: dict[str, Any]) -> CalibrationRow:
    return CalibrationRow(
        id=r["id"],
        kind=CalibrationKind(r["kind"]),
        applied_at=r["applied_at"],
        applied_by=r["applied_by"],
        applied_by_name=r["applied_by_name"],
        fit_id=r["fit_id"],
        undoes_id=r["undoes_id"],
        curves=None if r["curves"] is None else _CURVES.validate_python(r["curves"]),
        method=None if r["method"] is None else CalibrationMethod(r["method"]),
        engine_version=r["engine_version"],
        settings_hash=r["settings_hash"],
        fitted_on=None if r["fitted_on"] is None else FittedOn.model_validate(r["fitted_on"]),
        weights_before=_WEIGHTS.validate_python(r["weights_before"]),
        weights_after=_WEIGHTS.validate_python(r["weights_after"]),
    )


def _query(conn: Connection[Any], sql: str, params: list[Any]) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def _event(conn: Connection[Any], fit: FitRow, status: FitStatus) -> None:
    """A fit's progress goes to its admin's `backtest` events."""
    payload = {"kind": "fit", "fit_id": fit.id, "run_id": fit.run_id, "status": status.value}
    conn.execute(
        "insert into event (type, ref_id, user_id, payload) values ('backtest', %s, %s, %s)",
        [str(fit.run_id), fit.user_id, Jsonb(payload)],
    )


def _weights_json(weights: dict[Guideline, float]) -> Jsonb:
    return Jsonb({g.value: w for g, w in weights.items()})


class PostgresCalibrationStore:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    # Fits -------------------------------------------------------------------------------------

    def create_fit(
        self,
        user_id: UUID,
        run_id: int,
        tune: bool,
        engine_version: str,
        settings_hash: str,
        now: datetime,
    ) -> FitRow:
        try:
            with exact_connection(self._pool()) as conn, conn.transaction():
                _lock_member(conn, user_id)
                rows = _query(
                    conn,
                    "insert into calibration_fit (user_id, run_id, tune, engine_version, "
                    "settings_hash, created_at) values (%s, %s, %s, %s, %s, %s) "
                    f"returning {_FIT_COLUMNS.format(report='report')}",
                    [user_id, run_id, tune, engine_version, settings_hash, now],
                )
                fit = _fit(rows[0])
                _event(conn, fit, FitStatus.QUEUED)
        except errors.UniqueViolation as exc:
            if exc.diag.constraint_name == "calibration_fit_active_idx":
                raise ActiveFitExists from None
            raise
        return fit

    def list_fits(self, user_id: UUID, limit: int) -> list[FitRow]:
        with exact_connection(self._pool()) as conn:
            rows = _query(
                conn,
                f"{_FIT_LIST} where user_id = %s order by created_at desc, id desc limit %s",
                [user_id, limit],
            )
        return [_fit(r) for r in rows]

    def get_fit(self, user_id: UUID, fit_id: int) -> FitRow | None:
        with exact_connection(self._pool()) as conn:
            rows = _query(conn, f"{_FIT_SELECT} where id = %s and user_id = %s", [fit_id, user_id])
        return _fit(rows[0]) if rows else None

    def waiting(self, now: datetime) -> bool:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                f"select exists (select 1 from calibration_fit where {_WAITING})",
                [now - STALE_AFTER],
            ).fetchone()
        return row is not None and row[0]

    def claim_fit(self, now: datetime) -> FitRow | None:
        stale = now - STALE_AFTER
        with exact_connection(self._pool()) as conn, conn.transaction():
            _runner_transaction(conn)
            found = conn.execute(
                f"select id, user_id from calibration_fit where {_WAITING} order by created_at, id",
                [stale],
            ).fetchall()
            for fit_id, user_id in found:
                if not _lock_member(conn, user_id, skip_locked=True):
                    continue
                rows = _query(
                    conn,
                    f"{_FIT_SELECT} where id = %s and {_WAITING} for update skip locked",
                    [fit_id, stale],
                )
                if not rows:
                    continue
                fit = _fit(rows[0])
                if fit.attempts >= MAX_ATTEMPTS:  # its process is lost every time
                    self._fail(conn, fit, f"The fit's process was lost {fit.attempts} times", now)
                    continue
                rows = _query(
                    conn,
                    "update calibration_fit set status = 'running', started_at = %s, "
                    "attempts = attempts + 1 where id = %s "
                    f"returning {_FIT_COLUMNS.format(report='report')}",
                    [now, fit_id],
                )
                _event(conn, fit, FitStatus.RUNNING)
                return _fit(rows[0])
        return None

    def _fail(self, conn: Connection[Any], fit: FitRow, error: str, now: datetime) -> None:
        conn.execute(
            "update calibration_fit set status = 'failed', error = %s, finished_at = %s "
            "where id = %s",
            [error[:ERROR_MAX], now, fit.id],
        )
        _event(conn, fit, FitStatus.FAILED)

    def _own(self, conn: Connection[Any], fit: FitRow) -> bool:
        _runner_transaction(conn)
        if not _lock_member(conn, fit.user_id):
            return False
        row = conn.execute(
            "select 1 from calibration_fit where id = %s and user_id = %s and attempts = %s "
            "and status = 'running' for update",
            [fit.id, fit.user_id, fit.attempts],
        ).fetchone()
        return row is not None

    def finish_fit(self, fit: FitRow, report: dict[str, Any], now: datetime) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            if not self._own(conn, fit):
                return
            conn.execute(
                "update calibration_fit set status = 'succeeded', report = %s, error = null, "
                "finished_at = %s where id = %s",
                [Jsonb(report), now, fit.id],
            )
            _event(conn, fit, FitStatus.SUCCEEDED)

    def requeue_fit(self, fit: FitRow, error: str, now: datetime) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            if not self._own(conn, fit):
                return
            conn.execute(
                "update calibration_fit set status = 'queued', error = %s where id = %s",
                [error[:ERROR_MAX], fit.id],
            )
            _event(conn, fit, FitStatus.QUEUED)

    def fail_fit(self, fit: FitRow, error: str, now: datetime) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            if self._own(conn, fit):
                self._fail(conn, fit, error, now)

    def succeeded_before(self, fit_id: int) -> int:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select count(*) from calibration_fit where status = 'succeeded' and id <> %s",
                [fit_id],
            ).fetchone()
        return 0 if row is None else int(row[0])

    # The history ------------------------------------------------------------------------------

    def current(self) -> CalibrationRow | None:
        found = self.history(1)
        return found[0] if found else None

    def history(self, limit: int) -> list[CalibrationRow]:
        with exact_connection(self._pool()) as conn:
            rows = _query(conn, f"{_ROW_SELECT} order by id desc limit %s", [limit])
        return [_row(r) for r in rows]

    def _lock_settings(
        self, conn: Connection[Any], member: Member, expected_current: int | None
    ) -> dict[str, Any]:
        """The analysis settings' row, locked until the transaction ends: it serialises every
        change."""
        _lock_member(conn, member.user_id)
        conn.execute(
            "insert into analysis_settings (id, data) values (1, '{}') on conflict (id) do nothing"
        )
        row = conn.execute("select data from analysis_settings where id = 1 for update").fetchone()
        assert row is not None  # noqa: S101
        newest = conn.execute("select max(id) from calibration").fetchone()
        check_expected(None if newest is None else newest[0], expected_current)
        return dict(row[0])

    def _insert(
        self, conn: Connection[Any], member: Member, change: Change, now: datetime
    ) -> CalibrationRow:
        if change.overrides is not None:
            conn.execute(
                "update analysis_settings set data = %s, updated_at = now() where id = 1",
                [Jsonb(change.overrides)],
            )
        curves = change.curves
        rows = _query(
            conn,
            "insert into calibration (kind, applied_at, applied_by, applied_by_name, fit_id, "
            "undoes_id, curves, method, engine_version, settings_hash, fitted_on, "
            "weights_before, weights_after) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
            [
                change.kind.value,
                now,
                member.user_id,
                member.display_name,
                change.fit_id,
                change.undoes_id,
                # A SQL null, not JSON's: `calibration_whole` counts them.
                None if curves is None else Jsonb(_CURVES.dump_python(curves, mode="json")),
                None if change.method is None else change.method.value,
                change.engine_version,
                change.settings_hash,
                None
                if change.fitted_on is None
                else Jsonb(change.fitted_on.model_dump(mode="json")),
                _weights_json(change.weights_before),
                _weights_json(change.weights_after),
            ],
        )
        return _row(_query(conn, f"{_ROW_SELECT} where id = %s", [rows[0]["id"]])[0])

    def apply(
        self,
        member: Member,
        fit_id: int,
        *,
        weights: bool,
        expected_current: int | None,
        engine_version: str,
        now: datetime,
    ) -> CalibrationRow:
        with _fit_still_there(), exact_connection(self._pool()) as conn, conn.transaction():
            overrides = self._lock_settings(conn, member, expected_current)
            rows = _query(
                conn, f"{_FIT_SELECT} where id = %s and user_id = %s", [fit_id, member.user_id]
            )
            if not rows:
                raise FitNotFound
            change = prepare_apply(
                _fit(rows[0]), overrides, weights=weights, engine_version=engine_version
            )
            return self._insert(conn, member, change, now)

    def revert(
        self,
        member: Member,
        *,
        before: int | None,
        expected_current: int | None,
        keep_weights: bool,
        now: datetime,
    ) -> CalibrationRow:
        with _fit_still_there(), exact_connection(self._pool()) as conn, conn.transaction():
            overrides = self._lock_settings(conn, member, expected_current)
            rows = [_row(r) for r in _query(conn, f"{_ROW_SELECT} order by id", [])]
            change = prepare_revert(rows, before, overrides, keep_weights=keep_weights)
            return self._insert(conn, member, change, now)


def get_calibration_store() -> CalibrationStore:
    return PostgresCalibrationStore()
