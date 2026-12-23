# ruff: noqa: S608
# The f-strings below splice in only module constants (column lists); every value goes through
# query parameters.
"""Where backtest runs and their results are stored (spec: API › /backtests; Users and access ›
Isolation).

Every method for one run takes the user's id and filters on it. The service's queue (`claim`,
`recover_stale`) is the only read across users. `PostgresBacktestStore` opens one
`exact_connection` per method and never a second one inside it; writes of more than one row are one
transaction. `backtest` events carry the run's user id and no prices.

A runner owns a run through the `attempt` its claim returned (`attempts`). Every write of a runner
names it and takes the run's row lock with it in the same statement, so a runner whose run was
recovered and claimed again, cancelled or finished changes nothing.

A lock on a run is never waited for by the queue (`claim`, `recover_stale` skip a locked run), and
a runner's transaction that sits idle is ended by the server (`IDLE_TIMEOUT`), so a runner that
freezes cannot keep its run locked. A transaction that emits an event also references the run's
member, so it locks the member's row before the run's: removing a member locks in that order.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from psycopg import Connection, errors
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.backtest.model import (
    ChunkOutput,
    ChunkRow,
    ChunkSpec,
    ClosedTrade,
    NewRun,
    PlannedTrade,
    ReportInputs,
    RunRow,
    ScenarioOutcome,
    TradeResult,
)
from swellchart.calibration.model import FeatureRow
from swellchart.db import exact_connection, get_pool
from swellchart.domain import (
    BacktestStatus,
    ChunkStatus,
    CountResolution,
    Degree,
    Direction,
    EntryKind,
    Pattern,
    ScenarioEnd,
    SetupType,
    Side,
    Timeframe,
    TradeOutcome,
)

ERROR_MAX = 2000
# A runner's transaction waits on nothing between two statements but its own code, for
# milliseconds; even `save_chunk` with a whole year's rows is done within seconds. A minute of
# silence means the process or its connection is frozen.
IDLE_TIMEOUT = "60s"
STALE_ERROR = "The backtest service stopped {stalls} times in a row without finishing a year"


class ActiveRunExists(Exception):  # noqa: N818
    """The user already has a run queued or running: the API answers 409."""


class BacktestStore(Protocol):
    # The signed-in user (API) -----------------------------------------------------------------
    def create(self, user_id: UUID, new: NewRun, now: datetime) -> RunRow: ...

    def get(self, user_id: UUID, run_id: int) -> tuple[RunRow, list[ChunkRow]] | None: ...

    def list_runs(self, user_id: UUID, limit: int) -> list[RunRow]:
        """Newest first."""
        ...

    def closed_trades(self, user_id: UUID, run_id: int) -> list[ClosedTrade] | None:
        """Of a succeeded run of the user, by exit time; ties in (year, plan id) order, as the
        report's drawdown takes them. None: the user has no such run."""
        ...

    # The service: the queue is its only read across users -----------------------------------
    def claim(self, now: datetime, engine_version: str) -> RunRow | None:
        """The oldest queued run, now running."""
        ...

    def recover_stale(self, now: datetime, stale_after: timedelta, max_attempts: int) -> int:
        """Requeue running runs without a heartbeat, or fail those out of attempts."""
        ...

    def record_service(self, workers: int, now: datetime) -> None:
        """The backtest service says how many years it replays at once, for the API's estimate."""
        ...

    def service_workers(self) -> int | None:
        """None: the service has not run yet."""
        ...

    def busy(self) -> bool:
        """A run, anyone's, is being replayed: a yes or no, for why a queued fit waits."""
        ...

    def cancel(
        self, user_id: UUID, run_id: int, now: datetime, *, any_user: bool = False
    ) -> tuple[bool, BacktestStatus] | None:
        """Cancel a queued or running run of `user_id` (`any_user`: an admin, anyone's). Returns
        (cancelled now, the run's status), or None when the caller has no such run."""
        ...

    # One run, by the runner that claimed it --------------------------------------------------
    # `attempt` is `RunRow.attempts` as `claim` returned it. A runner that no longer owns the run
    # changes nothing.
    def heartbeat(self, user_id: UUID, run_id: int, attempt: int, now: datetime) -> None: ...

    def status(self, user_id: UUID, run_id: int, attempt: int) -> BacktestStatus | None:
        """What the runner and its workers poll: None once another claim has the run."""
        ...

    def ensure_chunks(
        self,
        user_id: UUID,
        run_id: int,
        attempt: int,
        chunks: Sequence[ChunkSpec],
        engine_version: str,
    ) -> list[ChunkRow] | None:
        """Create the missing chunks and reset the others. A succeeded one is kept only when
        `engine_version` replayed it: one report never combines two engines. None: the run is no
        longer this runner's."""
        ...

    def chunk_progress(
        self, user_id: UUID, run_id: int, attempt: int, year: int, fraction: float, now: datetime
    ) -> None: ...

    def save_chunk(
        self,
        user_id: UUID,
        run_id: int,
        attempt: int,
        year: int,
        out: ChunkOutput,
        engine_version: str,
        now: datetime,
    ) -> str | None:
        """Replaces the chunk's rows as a whole, so a redone chunk is not duplicated. The
        year's scoring data is dropped with them: returns its object, for the caller to
        delete."""
        ...

    # Scoring data (`calibration.features.FeatureRows`) ----------------------------------------
    def save_features(
        self, user_id: UUID, run_id: int, attempt: int, row: FeatureRow
    ) -> list[str]: ...

    def feature_rows(self, user_id: UUID, run_id: int) -> list[FeatureRow]: ...

    def features_beyond(self, user_id: UUID, keep: int) -> list[FeatureRow]: ...

    def delete_features(self, user_id: UUID, run_id: int) -> None: ...

    def chunk_failed(
        self, user_id: UUID, run_id: int, attempt: int, year: int, error: str, now: datetime
    ) -> None: ...

    def report_inputs(self, user_id: UUID, run_id: int, attempt: int) -> ReportInputs | None:
        """The run, its years and their rows as of one moment. Trades by year, then plan id;
        scenarios by year, then creation."""
        ...

    def finish(
        self, user_id: UUID, run_id: int, attempt: int, report: dict[str, Any], now: datetime
    ) -> None: ...

    def results(self, user_id: UUID, run_id: int) -> ReportInputs | None:
        """A succeeded run of the user with its rows, as `report_inputs` orders them: what a
        calibration is fitted on."""
        ...

    def interrupted(self, user_id: UUID, run_id: int, attempt: int, error: str) -> None:
        """Keep why an attempt was left for stale recovery, for the message if the run fails."""
        ...

    def fail(self, user_id: UUID, run_id: int, attempt: int, error: str, now: datetime) -> None: ...


# Row mapping -------------------------------------------------------------------------------------

TRADE_COLUMNS = (
    "run_id",
    "user_id",
    "year",
    "plan_id",
    "scenario_id",
    "tf",
    "setup_type",
    "side",
    "entry_kind",
    "counter_trend",
    "confidence",
    "scenario_rank",
    "proxy",
    "made_at",
    "window_end",
    "entry",
    "stop",
    "target",
    "rr_planned",
    "qty",
    "risk_usd",
    "outcome",
    "filled_at",
    "exit_at",
    "exit_price",
    "r",
    "funding_usd",
    "pnl_usd",
    "detail",
)
SCENARIO_COLUMNS = (
    "run_id",
    "user_id",
    "year",
    "scenario_id",
    "tf",
    "degree",
    "pattern",
    "direction",
    "created_at",
    "shown_at",
    "confidence",
    "best_rank",
    "target_hit_at",
    "invalidated_at",
    "completed_at",
    "ended",
    "ended_at",
    "open",
    "open_target",
    "resolution",
    "resolved_at",
    "resolved_away",
)


def trade_row(x: TradeResult, run_id: int, user_id: UUID, year: int) -> tuple[Any, ...]:
    t = x.trade
    return (
        run_id,
        user_id,
        year,
        t.plan_id,
        t.scenario_id,
        t.timeframe.value,
        t.setup_type.value,
        t.side.value,
        t.entry_kind.value,
        t.counter_trend,
        t.confidence,
        t.scenario_rank,
        t.proxy,
        t.made_at,
        t.window_end,
        t.entry,
        t.stop,
        t.target,
        t.rr_planned,
        t.qty,
        t.risk_usd,
        x.outcome.value,
        x.filled_at,
        x.exit_at,
        x.exit_price,
        x.r,
        x.funding_usd,
        x.pnl_usd,
        Jsonb({"mark_r": x.mark_r, "fill_price": x.fill_price, "funding_filled": x.funding_filled}),
    )


def trade_from_row(r: dict[str, Any]) -> TradeResult:
    trade = PlannedTrade(
        plan_id=r["plan_id"],
        scenario_id=r["scenario_id"],
        timeframe=Timeframe(r["tf"]),
        setup_type=SetupType(r["setup_type"]),
        side=Side(r["side"]),
        entry_kind=EntryKind(r["entry_kind"]),
        counter_trend=r["counter_trend"],
        confidence=r["confidence"],
        scenario_rank=r["scenario_rank"],
        made_at=r["made_at"],
        window_end=r["window_end"],
        entry=r["entry"],
        stop=r["stop"],
        target=r["target"],
        rr_planned=r["rr_planned"],
        qty=r["qty"],
        risk_usd=r["risk_usd"],
        proxy=r["proxy"],
    )
    return TradeResult(
        trade,
        TradeOutcome(r["outcome"]),
        r["filled_at"],
        r["exit_at"],
        r["exit_price"],
        r["r"],
        r["funding_usd"],
        r["pnl_usd"],
        r["detail"].get("mark_r"),
        r["detail"].get("fill_price"),
        r["detail"].get("funding_filled", 0),
    )


def scenario_row(s: ScenarioOutcome, run_id: int, user_id: UUID, year: int) -> tuple[Any, ...]:
    return (
        run_id,
        user_id,
        year,
        s.scenario_id,
        s.timeframe.value,
        s.degree.value,
        s.pattern.value,
        s.direction.value,
        s.created_at,
        s.shown_at,
        s.confidence,
        s.best_rank,
        s.target_hit_at,
        s.invalidated_at,
        s.completed_at,
        None if s.ended is None else s.ended.value,
        s.ended_at,
        s.open,
        s.open_target,
        None if s.resolution is None else s.resolution.value,
        s.resolved_at,
        s.resolved_away,
    )


def scenario_from_row(r: dict[str, Any]) -> ScenarioOutcome:
    return ScenarioOutcome(
        r["scenario_id"],
        Timeframe(r["tf"]),
        Degree(r["degree"]),
        Pattern(r["pattern"]),
        Direction(r["direction"]),
        r["created_at"],
        r["shown_at"],
        r["confidence"],
        r["best_rank"],
        r["target_hit_at"],
        r["invalidated_at"],
        r["completed_at"],
        None if r["ended"] is None else ScenarioEnd(r["ended"]),
        r["ended_at"],
        r["open"],
        r["open_target"],
        None if r["resolution"] is None else CountResolution(r["resolution"]),
        r["resolved_at"],
        r["resolved_away"],
    )


_RUN_COLUMNS = (
    "select r.id, r.user_id, r.status, i.key as instrument, p.key as plan_instrument, "
    "r.range_start, r.range_end, r.equity_usd, {heavy}, r.engine_version, r.chunks_total, "
    "r.chunks_done, r.attempts, r.request, r.error, r.created_at, r.started_at, "
    "r.heartbeat_at, r.finished_at from backtest_run r "
    "join instrument i on i.id = r.instrument_id join instrument p on p.id = r.plan_instrument_id"
)
_RUN_SELECT = _RUN_COLUMNS.format(heavy="r.analysis_settings, r.user_settings, r.report")
# The list shows neither the settings snapshots nor the report, which are large.
_LIST_SELECT = _RUN_COLUMNS.format(
    heavy="'{}'::jsonb as analysis_settings, '{}'::jsonb as user_settings, null::jsonb as report"
)
_FEATURE_SELECT = (
    "select run_id, year, object_path, sha256, byte_size, set_count, row_count "
    "from backtest_features"
)
_CHUNK_SELECT = (
    "select year, record_start, record_end, status, progress, summary, error, started_at, "
    "finished_at, engine_version from backtest_chunk"
)


def _run(r: dict[str, Any]) -> RunRow:
    return RunRow(
        id=r["id"],
        user_id=r["user_id"],
        status=BacktestStatus(r["status"]),
        instrument=r["instrument"],
        plan_instrument=r["plan_instrument"],
        start=r["range_start"],
        end=r["range_end"],
        equity_usd=r["equity_usd"],
        analysis_settings=r["analysis_settings"],
        user_settings=r["user_settings"],
        engine_version=r["engine_version"],
        chunks_total=r["chunks_total"],
        chunks_done=r["chunks_done"],
        attempts=r["attempts"],
        report=r["report"],
        error=r["error"],
        created_at=r["created_at"],
        started_at=r["started_at"],
        heartbeat_at=r["heartbeat_at"],
        finished_at=r["finished_at"],
        request=r["request"],
    )


def _chunk(r: dict[str, Any]) -> ChunkRow:
    return ChunkRow(
        r["year"],
        r["record_start"],
        r["record_end"],
        ChunkStatus(r["status"]),
        r["progress"],
        r["summary"],
        r["error"],
        r["started_at"],
        r["finished_at"],
        r["engine_version"],
    )


def _rows(conn: Connection[Any], sql: str, params: list[Any]) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def _runner_transaction(conn: Connection[Any]) -> None:
    """For the rest of the transaction, the server ends it if the runner goes silent."""
    conn.execute(
        "select set_config('idle_in_transaction_session_timeout', %s, true)", [IDLE_TIMEOUT]
    )


def _lock_member(conn: Connection[Any], user_id: UUID, *, skip_locked: bool = False) -> bool:
    """Hold off the member's removal, which locks their row and then their runs. False: there is
    no such member, or (`skip_locked`) they are being removed."""
    row = conn.execute(
        "select 1 from private.app_user where user_id = %s for key share"
        + (" skip locked" if skip_locked else ""),
        [user_id],
    ).fetchone()
    return row is not None


# The runner that claimed the run, while it still runs: the values are run, user, attempt.
_OWNED = "id = %s and user_id = %s and attempts = %s and status = 'running'"


def _own(conn: Connection[Any], user_id: UUID, run_id: int, attempt: int) -> bool:
    """Lock the run's row for the rest of the transaction if this runner still owns it. A claim,
    a recovery or a cancellation waits for the lock, and this waits for theirs."""
    _runner_transaction(conn)
    if not _lock_member(conn, user_id):
        return False
    row = conn.execute(
        f"select 1 from backtest_run where {_OWNED} for update", [run_id, user_id, attempt]
    ).fetchone()
    return row is not None


def _close_chunks(conn: Connection[Any], run_ids: list[int], error: str, now: datetime) -> None:
    """No year of a run that ended unsuccessfully stays pending or running."""
    conn.execute(
        "update backtest_chunk set status = 'failed', error = %s, finished_at = %s, "
        "updated_at = %s where run_id = any(%s::bigint[]) and status in ('pending', 'running')",
        [error, now, now, run_ids],
    )


def _event(conn: Connection[Any], user_id: UUID, run_id: int, kind: str, **payload: Any) -> None:
    conn.execute(
        "insert into event (type, ref_id, user_id, payload) values ('backtest', %s, %s, %s)",
        [str(run_id), user_id, Jsonb({"kind": kind, "run_id": run_id, **payload})],
    )


class PostgresBacktestStore:
    """`BacktestStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def _read_run(self, conn: Connection[Any], user_id: UUID, run_id: int) -> RunRow | None:
        rows = _rows(conn, f"{_RUN_SELECT} where r.id = %s and r.user_id = %s", [run_id, user_id])
        return _run(rows[0]) if rows else None

    def create(self, user_id: UUID, new: NewRun, now: datetime) -> RunRow:
        try:
            with exact_connection(self._pool()) as conn, conn.transaction():
                row = conn.execute(
                    "insert into backtest_run (user_id, instrument_id, plan_instrument_id, "
                    "range_start, range_end, equity_usd, analysis_settings, user_settings, "
                    "engine_version, created_at, request) "
                    "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
                    [
                        user_id,
                        new.instrument_id,
                        new.plan_instrument_id,
                        new.start,
                        new.end,
                        new.equity_usd,
                        Jsonb(new.analysis_settings),
                        Jsonb(new.user_settings),
                        new.engine_version,
                        now,
                        Jsonb(new.request),
                    ],
                ).fetchone()
                assert row is not None  # noqa: S101
                _event(conn, user_id, row[0], "queued", status=BacktestStatus.QUEUED.value)
                run = self._read_run(conn, user_id, row[0])
        except errors.UniqueViolation as exc:
            if exc.diag.constraint_name == "backtest_run_active_idx":
                raise ActiveRunExists from None
            raise
        assert run is not None  # noqa: S101
        return run

    def get(self, user_id: UUID, run_id: int) -> tuple[RunRow, list[ChunkRow]] | None:
        with exact_connection(self._pool()) as conn:
            run = self._read_run(conn, user_id, run_id)
            if run is None:
                return None
            chunks = _rows(
                conn,
                f"{_CHUNK_SELECT} where run_id = %s and user_id = %s order by year",
                [run_id, user_id],
            )
        return run, [_chunk(c) for c in chunks]

    def list_runs(self, user_id: UUID, limit: int) -> list[RunRow]:
        with exact_connection(self._pool()) as conn:
            rows = _rows(
                conn,
                f"{_LIST_SELECT} where r.user_id = %s order by r.created_at desc, r.id desc "
                "limit %s",
                [user_id, limit],
            )
        return [_run(r) for r in rows]

    def closed_trades(self, user_id: UUID, run_id: int) -> list[ClosedTrade] | None:
        # Nothing writes to a succeeded run's rows.
        with exact_connection(self._pool()) as conn:
            found = conn.execute(
                "select 1 from backtest_run where id = %s and user_id = %s "
                "and status = 'succeeded'",
                [run_id, user_id],
            ).fetchone()
            if found is None:
                return None
            rows = _rows(
                conn,
                "select exit_at, r, setup_type, tf, proxy from backtest_trade "
                "where run_id = %s and user_id = %s and exit_at is not null and r is not null "
                "order by exit_at, year, plan_id",
                [run_id, user_id],
            )
        return [
            ClosedTrade(
                r["exit_at"],
                float(r["r"]),
                SetupType(r["setup_type"]),
                Timeframe(r["tf"]),
                r["proxy"],
            )
            for r in rows
        ]

    def claim(self, now: datetime, engine_version: str) -> RunRow | None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            _runner_transaction(conn)
            queued = conn.execute(
                "select id, user_id from backtest_run where status = 'queued' "
                "order by created_at, id"
            ).fetchall()
            for run_id, user_id in queued:
                if not _lock_member(conn, user_id, skip_locked=True):
                    continue
                free = conn.execute(
                    "select 1 from backtest_run where id = %s and status = 'queued' "
                    "for update skip locked",
                    [run_id],
                ).fetchone()
                if free is None:  # another service took it, or it is being cancelled
                    continue
                row = conn.execute(
                    "update backtest_run set status = 'running', "
                    "started_at = coalesce(started_at, %(now)s), heartbeat_at = %(now)s, "
                    "attempts = attempts + 1, stalls = stalls + 1, engine_version = %(engine)s "
                    "where id = %(id)s returning chunks_total",
                    {"now": now, "engine": engine_version, "id": run_id},
                ).fetchone()
                assert row is not None  # noqa: S101
                _event(conn, user_id, run_id, "started", chunks_total=row[0])
                return self._read_run(conn, user_id, run_id)
        return None

    def recover_stale(self, now: datetime, stale_after: timedelta, max_attempts: int) -> int:
        cutoff = now - stale_after
        stale = "status = 'running' and heartbeat_at < %s"
        with exact_connection(self._pool()) as conn, conn.transaction():
            _runner_transaction(conn)
            found = conn.execute(
                f"select id, user_id from backtest_run where {stale}", [cutoff]
            ).fetchall()
            members = {u for u in {r[1] for r in found} if _lock_member(conn, u, skip_locked=True)}
            # A run someone holds locked is left for the next look: it must not hold up the queue.
            mine = [
                r[0]
                for r in conn.execute(
                    f"select id from backtest_run where id = any(%s::bigint[]) and {stale} "
                    "for update skip locked",
                    [[r[0] for r in found if r[1] in members], cutoff],
                ).fetchall()
            ]
            requeued = conn.execute(
                "update backtest_run set status = 'queued' "
                "where id = any(%s::bigint[]) and stalls < %s returning id",
                [mine, max_attempts],
            ).fetchall()
            conn.execute(
                "update backtest_chunk set status = 'pending', updated_at = %s "
                "where status = 'running' and run_id = any(%s::bigint[])",
                [now, [r[0] for r in requeued]],
            )
            error = STALE_ERROR.format(stalls=max_attempts)
            # The attempt that recorded an error is named: a later one may have ended otherwise.
            failed = conn.execute(
                "update backtest_run set status = 'failed', finished_at = %s, "
                "error = left(%s || case when last_interruption is null then '' else "
                "format('. Last recorded error, from attempt %%s of %%s: %%s', "
                "last_interruption_attempt, attempts, last_interruption) end, %s) "
                "where id = any(%s::bigint[]) and status = 'running' and stalls >= %s "
                "returning id, user_id, error",
                [now, error, ERROR_MAX, mine, max_attempts],
            ).fetchall()
            for run_id, user_id, message in failed:
                _close_chunks(conn, [run_id], message, now)
                _event(conn, user_id, run_id, "failed", error=message)
        return len(requeued) + len(failed)

    def record_service(self, workers: int, now: datetime) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into backtest_service (workers, seen_at) values (%s, %s) "
                "on conflict (singleton) do update set workers = excluded.workers, "
                "seen_at = excluded.seen_at",
                [workers, now],
            )

    def service_workers(self) -> int | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute("select workers from backtest_service").fetchone()
        return None if row is None else row[0]

    def busy(self) -> bool:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select exists (select 1 from backtest_run where status = 'running')"
            ).fetchone()
        return row is not None and row[0]

    def heartbeat(self, user_id: UUID, run_id: int, attempt: int, now: datetime) -> None:
        with exact_connection(self._pool()) as conn:
            _runner_transaction(conn)
            conn.execute(
                f"update backtest_run set heartbeat_at = %s where {_OWNED}",
                [now, run_id, user_id, attempt],
            )

    def status(self, user_id: UUID, run_id: int, attempt: int) -> BacktestStatus | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select status from backtest_run where id = %s and user_id = %s and attempts = %s",
                [run_id, user_id, attempt],
            ).fetchone()
        return None if row is None else BacktestStatus(row[0])

    def cancel(
        self, user_id: UUID, run_id: int, now: datetime, *, any_user: bool = False
    ) -> tuple[bool, BacktestStatus] | None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            mine = "select user_id, status from backtest_run where id = %s and (%s or user_id = %s)"
            found = conn.execute(mine, [run_id, any_user, user_id]).fetchone()
            if found is None or not _lock_member(conn, found[0]):
                return None
            row = conn.execute(f"{mine} for update", [run_id, any_user, user_id]).fetchone()
            if row is None:
                return None
            owner, status = row[0], BacktestStatus(row[1])
            if status not in (BacktestStatus.QUEUED, BacktestStatus.RUNNING):
                return False, status
            conn.execute(
                "update backtest_run set status = 'cancelled', finished_at = %s where id = %s",
                [now, run_id],
            )
            _close_chunks(conn, [run_id], "The run was cancelled", now)
            _event(conn, owner, run_id, "cancelled")
        return True, BacktestStatus.CANCELLED

    def ensure_chunks(
        self,
        user_id: UUID,
        run_id: int,
        attempt: int,
        chunks: Sequence[ChunkSpec],
        engine_version: str,
    ) -> list[ChunkRow] | None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            if not _own(conn, user_id, run_id, attempt):
                return None
            for c in chunks:
                conn.execute(
                    "insert into backtest_chunk (run_id, user_id, year, record_start, record_end) "
                    "values (%s, %s, %s, %s, %s) on conflict (run_id, year) do nothing",
                    [run_id, user_id, c.year, c.record_start, c.record_end],
                )
            conn.execute(
                "update backtest_chunk set status = 'pending', progress = 0, error = null, "
                "summary = null, engine_version = null, started_at = null, finished_at = null, "
                "updated_at = now() where run_id = %s and user_id = %s "
                "and (status <> 'succeeded' or engine_version <> %s)",
                [run_id, user_id, engine_version],
            )
            conn.execute(
                "update backtest_run set chunks_total = %s, chunks_done = (select count(*) "
                "from backtest_chunk where run_id = %s and status = 'succeeded') "
                "where id = %s and user_id = %s",
                [len(chunks), run_id, run_id, user_id],
            )
            rows = _rows(
                conn,
                f"{_CHUNK_SELECT} where run_id = %s and user_id = %s order by year",
                [run_id, user_id],
            )
        return [_chunk(r) for r in rows]

    def chunk_progress(
        self, user_id: UUID, run_id: int, attempt: int, year: int, fraction: float, now: datetime
    ) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            if not _own(conn, user_id, run_id, attempt):
                return
            done = conn.execute(
                "update backtest_chunk set status = 'running', progress = %s, "
                "started_at = coalesce(started_at, %s), updated_at = %s "
                "where run_id = %s and user_id = %s and year = %s and status <> 'succeeded'",
                [fraction, now, now, run_id, user_id, year],
            )
            if done.rowcount:
                _event(conn, user_id, run_id, "progress", year=year, chunk_progress=fraction)

    def save_chunk(
        self,
        user_id: UUID,
        run_id: int,
        attempt: int,
        year: int,
        out: ChunkOutput,
        engine_version: str,
        now: datetime,
    ) -> str | None:
        key = [run_id, user_id, year]
        tables = (
            ("backtest_trade", TRADE_COLUMNS, [trade_row(x, run_id, user_id, year)
                                               for x in out.trades]),
            ("backtest_scenario", SCENARIO_COLUMNS, [scenario_row(x, run_id, user_id, year)
                                                     for x in out.scenarios]),
        )  # fmt: skip
        with exact_connection(self._pool()) as conn, conn.transaction():
            _runner_transaction(conn)
            # The rows go to the server before anything is locked: a runner that freezes in the
            # middle of a COPY is not idle to the server, so `IDLE_TIMEOUT` would not end it.
            for table, columns, rows in tables:
                conn.execute(f"create temp table new_{table} (like {table}) on commit drop")
                with (
                    conn.cursor() as cur,
                    cur.copy(f"copy new_{table} ({', '.join(columns)}) from stdin") as copy,
                ):
                    for row_values in rows:
                        copy.write_row(row_values)
            if not _own(conn, user_id, run_id, attempt):
                return None
            stale = conn.execute(
                "delete from backtest_features "
                "where run_id = %s and user_id = %s and year = %s returning object_path",
                key,
            ).fetchone()
            for table, columns, _ in tables:
                names = ", ".join(columns)
                conn.execute(
                    f"delete from {table} where run_id = %s and user_id = %s and year = %s", key
                )
                conn.execute(f"insert into {table} ({names}) select {names} from new_{table}")
            conn.execute(
                "update backtest_chunk set status = 'succeeded', progress = 1, summary = %s, "
                "engine_version = %s, error = null, started_at = coalesce(started_at, %s), "
                "finished_at = %s, updated_at = %s "
                "where run_id = %s and user_id = %s and year = %s",
                [Jsonb(out.summary), engine_version, now, now, now, *key],
            )
            row = conn.execute(
                # A finished year is progress: the count of attempts without any starts again.
                "update backtest_run set stalls = 0, "
                "chunks_done = (select count(*) from backtest_chunk "
                "where run_id = %s and status = 'succeeded') where id = %s and user_id = %s "
                "returning chunks_done, chunks_total",
                [run_id, run_id, user_id],
            ).fetchone()
            if row is not None:
                _event(
                    conn,
                    user_id,
                    run_id,
                    "chunk",
                    year=year,
                    status=ChunkStatus.SUCCEEDED.value,
                    chunks_done=row[0],
                    chunks_total=row[1],
                )
        return None if stale is None else stale[0]

    def save_features(self, user_id: UUID, run_id: int, attempt: int, row: FeatureRow) -> list[str]:
        key = [run_id, user_id, row.year]
        with exact_connection(self._pool()) as conn, conn.transaction():
            if not _own(conn, user_id, run_id, attempt):
                return [row.object_path]
            old = conn.execute(
                "delete from backtest_features "
                "where run_id = %s and user_id = %s and year = %s returning object_path",
                key,
            ).fetchone()
            conn.execute(
                "insert into backtest_features (run_id, user_id, year, object_path, sha256, "
                "byte_size, set_count, row_count) values (%s, %s, %s, %s, %s, %s, %s, %s)",
                [*key, row.object_path, row.sha256, row.byte_size, row.set_count, row.row_count],
            )
        return [] if old is None or old[0] == row.object_path else [old[0]]

    def feature_rows(self, user_id: UUID, run_id: int) -> list[FeatureRow]:
        with exact_connection(self._pool()) as conn:
            rows = _rows(
                conn,
                f"{_FEATURE_SELECT} where run_id = %s and user_id = %s order by year",
                [run_id, user_id],
            )
        return [FeatureRow(**r) for r in rows]

    def features_beyond(self, user_id: UUID, keep: int) -> list[FeatureRow]:
        # A failed or cancelled run stays so: nothing writes to its scoring data any more. A
        # queued or running one is left alone and counts for nothing.
        with exact_connection(self._pool()) as conn:
            rows = _rows(
                conn,
                f"{_FEATURE_SELECT} where user_id = %s and (run_id in "
                "(select id from backtest_run where user_id = %s "
                "and status in ('failed', 'cancelled')) or run_id in "
                "(select distinct f.run_id from backtest_features f "
                "join backtest_run r on r.id = f.run_id and r.user_id = f.user_id "
                "where f.user_id = %s and r.status = 'succeeded' "
                "order by f.run_id desc offset %s)) order by run_id, year",
                [user_id, user_id, user_id, keep],
            )
        return [FeatureRow(**r) for r in rows]

    def delete_features(self, user_id: UUID, run_id: int) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "delete from backtest_features where run_id = %s and user_id = %s",
                [run_id, user_id],
            )

    def chunk_failed(
        self, user_id: UUID, run_id: int, attempt: int, year: int, error: str, now: datetime
    ) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            if not _own(conn, user_id, run_id, attempt):
                return
            conn.execute(
                "update backtest_chunk set status = 'failed', error = %s, finished_at = %s, "
                "updated_at = %s where run_id = %s and user_id = %s and year = %s "
                "and status <> 'succeeded'",
                [error[:ERROR_MAX], now, now, run_id, user_id, year],
            )

    def report_inputs(self, user_id: UUID, run_id: int, attempt: int) -> ReportInputs | None:
        # The run's lock holds off every writer, so the four reads see one state.
        with exact_connection(self._pool()) as conn, conn.transaction():
            if not _own(conn, user_id, run_id, attempt):
                return None
            return self._inputs(conn, user_id, run_id)

    def results(self, user_id: UUID, run_id: int) -> ReportInputs | None:
        # Nothing writes to a succeeded run's rows.
        with exact_connection(self._pool()) as conn, conn.transaction():
            run = self._read_run(conn, user_id, run_id)
            if run is None or run.status is not BacktestStatus.SUCCEEDED:
                return None
            return self._inputs(conn, user_id, run_id)

    def _inputs(self, conn: Connection[Any], user_id: UUID, run_id: int) -> ReportInputs:
        key = [run_id, user_id]
        run = self._read_run(conn, user_id, run_id)
        assert run is not None  # noqa: S101
        chunks = _rows(
            conn, f"{_CHUNK_SELECT} where run_id = %s and user_id = %s order by year", key
        )
        trades = _rows(
            conn,
            f"select {', '.join(TRADE_COLUMNS)} from backtest_trade "
            "where run_id = %s and user_id = %s order by year, plan_id",
            key,
        )
        scenarios = _rows(
            conn,
            f"select {', '.join(SCENARIO_COLUMNS)} from backtest_scenario "
            "where run_id = %s and user_id = %s order by year, created_at, scenario_id",
            key,
        )
        return ReportInputs(
            run,
            [_chunk(c) for c in chunks],
            [trade_from_row(r) for r in trades],
            [scenario_from_row(r) for r in scenarios],
        )

    def finish(
        self, user_id: UUID, run_id: int, attempt: int, report: dict[str, Any], now: datetime
    ) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            if not _own(conn, user_id, run_id, attempt):
                return
            done = conn.execute(
                "update backtest_run set status = 'succeeded', report = %s, finished_at = %s "
                f"where {_OWNED}",
                [Jsonb(report), now, run_id, user_id, attempt],
            )
            if done.rowcount:
                _event(conn, user_id, run_id, "succeeded")

    def interrupted(self, user_id: UUID, run_id: int, attempt: int, error: str) -> None:
        with exact_connection(self._pool()) as conn:
            _runner_transaction(conn)
            conn.execute(
                "update backtest_run set last_interruption = %s, last_interruption_attempt = %s "
                f"where {_OWNED}",
                [error[:ERROR_MAX], attempt, run_id, user_id, attempt],
            )

    def fail(self, user_id: UUID, run_id: int, attempt: int, error: str, now: datetime) -> None:
        error = error[:ERROR_MAX]
        with exact_connection(self._pool()) as conn, conn.transaction():
            if not _own(conn, user_id, run_id, attempt):
                return
            done = conn.execute(
                "update backtest_run set status = 'failed', error = %s, finished_at = %s "
                f"where {_OWNED}",
                [error, now, run_id, user_id, attempt],
            )
            if done.rowcount:
                _close_chunks(conn, [run_id], "The run failed before this year finished", now)
                _event(conn, user_id, run_id, "failed", error=error)


def get_backtest_store() -> BacktestStore:
    return PostgresBacktestStore()
