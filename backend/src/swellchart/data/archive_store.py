"""Postgres side of the 1m archive: the manifest, exact 1m reads, the locked delete (spec: Data
layer › Storage).

The retention delete is the one place 1m bars leave Postgres, so it re-checks everything inside one
transaction that holds the instrument's ingest lock: the manifest row is still the version this run
verified, and every row to delete equals its archived row. No storage I/O happens inside, and no
other pool connection is taken while a transaction or lock is held.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol

import polars as pl
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg_pool import ConnectionPool

from swellchart.data.archive import ArchivedMonth, ArchiveError, covers, month_of
from swellchart.data.frame import empty_candles
from swellchart.data.store import LOCK_NAMESPACE
from swellchart.db import exact_connection, get_pool
from swellchart.env import get_env

BACKFILL_LOCK_NAMESPACE = 11  # held by a running backfill step
ARCHIVE_LOCK_NAMESPACE = 12  # (12, 0): one archive run at a time

_MINUTE_SCHEMA: dict[str, Any] = {
    "ts_open": pl.Datetime("us"),
    "o": pl.Float64,
    "h": pl.Float64,
    "l": pl.Float64,
    "c": pl.Float64,
    "v": pl.Float64,
    "contract_symbol": pl.String,
    "is_spike": pl.Boolean,
}
_SELECT_MINUTES = (
    "select ts_open at time zone 'UTC' as ts_open, o, h, l, c, v, contract_symbol, is_spike "
    "from candle where instrument_id = %s and tf = '1m' and ts_open >= %s and ts_open < %s "
    "order by ts_open"
)
_ARCHIVE_COLUMNS = (
    "instrument_id, month, object_path, row_count, first_ts, last_ts, byte_size, file_sha256, "
    "content_sha256, verified_at, deleted_before"
)


@dataclass(frozen=True, slots=True)
class DeleteOutcome:
    deleted: int
    # "backfill running" | "backfill active" | "archive changed" | "rows differ from the archive"
    skipped: str | None = None


class ArchiveStore(Protocol):
    def run_lock(self) -> AbstractContextManager[bool]:
        """True when this run holds the (single) archive lock."""
        ...

    def continuous_ids(self) -> dict[int, int]:
        """Instrument id of each per-contract series -> id of its continuous series."""
        ...

    def first_minute(self, instrument_id: int) -> datetime | None: ...

    def count_minutes(self, instrument_id: int, start: datetime | None, end: datetime) -> int: ...

    def read_minutes(self, instrument_id: int, start: datetime, end: datetime) -> pl.DataFrame:
        """1m rows in Postgres, start <= ts_open < end, oldest first, exact floats."""
        ...

    def archived(self, instrument_id: int) -> list[ArchivedMonth]:
        """The manifest of one instrument, by month."""
        ...

    def archived_month(self, instrument_id: int, month: date) -> ArchivedMonth | None: ...

    def save_archive(self, row: ArchivedMonth, *, replaces: str | None) -> bool:
        """Insert (replaces None) or move to a new version, only if the stored version still has
        content checksum `replaces`. False when another run won. `deleted_before` is kept."""
        ...

    def delete_archived(
        self,
        instrument_id: int,
        month: date,
        *,
        content_sha256: str,
        content: pl.DataFrame,
        before: datetime,
        guard_ids: Sequence[int],
        quiet_minutes: int,
    ) -> DeleteOutcome: ...

    def months_to_compact(self, before: datetime) -> list[date]: ...

    def database_bytes(self) -> int:
        """The size of the whole database."""
        ...

    def compact_month(self, month: date, *, lock_timeout_s: float) -> bool:
        """False when the partition is busy (lock timeout)."""
        ...


def _minute_frame(rows: list[tuple[Any, ...]]) -> pl.DataFrame:
    if not rows:
        return empty_candles()
    frame = pl.DataFrame(rows, schema=_MINUTE_SCHEMA, orient="row")
    return frame.with_columns(pl.col("ts_open").dt.replace_time_zone("UTC"))


def _archived(row: tuple[Any, ...]) -> ArchivedMonth:
    return ArchivedMonth(*row)


def _database_url() -> str:
    url = get_env().database_url
    if url is None:
        raise ArchiveError("DATABASE_URL is not configured")
    return url.get_secret_value()


def _conninfo(pool: ConnectionPool | None) -> str:
    if pool is None:
        return _database_url()
    info = pool.conninfo
    return str(info() if callable(info) else info)


SESSION_MODE_HINT = (
    "the archive keeps session state (advisory locks, lock_timeout) and needs a direct or "
    "session-mode database connection (Supabase session pooler, port 5432), not the transaction "
    "pooler (port 6543)"
)


def refuse_transaction_pooler(conninfo: str) -> None:
    """Supabase's transaction pooler listens on port 6543: refuse it by name (deterministic)."""
    if str(conninfo_to_dict(conninfo).get("port", "")) == "6543":
        raise ArchiveError(f"DATABASE_URL uses port 6543: {SESSION_MODE_HINT}")


def check_session(conn: Any) -> None:
    """Best effort: refuse a connection whose backend changes between two statements. A pooler
    that hands an idle client the same server connection again passes this, which is why port
    6543 is refused by `refuse_transaction_pooler` as well.

    Behind a transaction pooler two statements can run on different backends, which would leak
    locks and settings."""
    first = conn.execute("select pg_backend_pid()").fetchone()
    second = conn.execute("select pg_backend_pid()").fetchone()
    if first is None or second is None or first[0] != second[0]:
        raise ArchiveError(f"DATABASE_URL: {SESSION_MODE_HINT}")


@contextmanager
def hold_backfill_locks(
    instrument_ids: Collection[int], *, conninfo: str | None = None
) -> Iterator[None]:
    """Hold advisory locks (11, id) on one dedicated connection while a backfill step runs, so the
    retention delete skips those instruments meanwhile. Ids are taken in order (no deadlocks)."""
    target = conninfo or _database_url()
    refuse_transaction_pooler(target)
    with psycopg.connect(target, autocommit=True) as conn:
        check_session(conn)
        taken: list[int] = []
        try:
            for instrument_id in sorted(set(instrument_ids)):
                conn.execute(
                    "select pg_advisory_lock(%s::int, %s::int)",
                    [BACKFILL_LOCK_NAMESPACE, instrument_id],
                )
                taken.append(instrument_id)
            yield
        finally:
            for instrument_id in taken:
                conn.execute(
                    "select pg_advisory_unlock(%s::int, %s::int)",
                    [BACKFILL_LOCK_NAMESPACE, instrument_id],
                )


def hold_backfill_lock(
    instrument_id: int, *, conninfo: str | None = None
) -> AbstractContextManager[None]:
    """`hold_backfill_locks` for one instrument."""
    return hold_backfill_locks([instrument_id], conninfo=conninfo)


class PostgresArchiveStore:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    @contextmanager
    def run_lock(self) -> Iterator[bool]:
        target = _conninfo(self._given)
        refuse_transaction_pooler(target)
        with psycopg.connect(target, autocommit=True) as conn:
            check_session(conn)
            row = conn.execute(
                "select pg_try_advisory_lock(%s::int, 0)", [ARCHIVE_LOCK_NAMESPACE]
            ).fetchone()
            held = row is not None and row[0] is True
            try:
                yield held
            finally:
                if held:
                    conn.execute("select pg_advisory_unlock(%s::int, 0)", [ARCHIVE_LOCK_NAMESPACE])

    # Reads ---------------------------------------------------------------------------------

    def continuous_ids(self) -> dict[int, int]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select instrument_id, continuous_id from futures_contract"
            ).fetchall()
        return {int(r[0]): int(r[1]) for r in rows}

    def first_minute(self, instrument_id: int) -> datetime | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select min(ts_open) from candle where instrument_id = %s and tf = '1m'",
                [instrument_id],
            ).fetchone()
        return None if row is None else row[0]

    def count_minutes(self, instrument_id: int, start: datetime | None, end: datetime) -> int:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select count(*) from candle where instrument_id = %s and tf = '1m' "
                "and (%s::timestamptz is null or ts_open >= %s) and ts_open < %s",
                [instrument_id, start, start, end],
            ).fetchone()
        return 0 if row is None else int(row[0])

    def read_minutes(self, instrument_id: int, start: datetime, end: datetime) -> pl.DataFrame:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(_SELECT_MINUTES, [instrument_id, start, end]).fetchall()
        return _minute_frame(rows)

    def archived(self, instrument_id: int) -> list[ArchivedMonth]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                f"select {_ARCHIVE_COLUMNS} from candle_archive "  # noqa: S608
                "where instrument_id = %s order by month",
                [instrument_id],
            ).fetchall()
        return [_archived(r) for r in rows]

    def archived_month(self, instrument_id: int, month: date) -> ArchivedMonth | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                f"select {_ARCHIVE_COLUMNS} from candle_archive "  # noqa: S608
                "where instrument_id = %s and month = %s",
                [instrument_id, month],
            ).fetchone()
        return None if row is None else _archived(row)

    # Writes --------------------------------------------------------------------------------

    def save_archive(self, row: ArchivedMonth, *, replaces: str | None) -> bool:
        fields = [
            row.object_path,
            row.row_count,
            row.first_ts,
            row.last_ts,
            row.byte_size,
            row.file_sha256,
            row.content_sha256,
            row.verified_at,
        ]
        with exact_connection(self._pool()) as conn:
            if replaces is None:
                done = conn.execute(
                    "insert into candle_archive (instrument_id, month, object_path, row_count, "
                    "first_ts, last_ts, byte_size, file_sha256, content_sha256, verified_at, "
                    "deleted_before) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "on conflict (instrument_id, month) do nothing returning 1",
                    [row.instrument_id, row.month, *fields, row.deleted_before],
                ).fetchone()
            else:
                done = conn.execute(
                    "update candle_archive set object_path = %s, row_count = %s, first_ts = %s, "
                    "last_ts = %s, byte_size = %s, file_sha256 = %s, content_sha256 = %s, "
                    "verified_at = %s, updated_at = now() "
                    "where instrument_id = %s and month = %s and content_sha256 = %s returning 1",
                    [*fields, row.instrument_id, row.month, replaces],
                ).fetchone()
        return done is not None

    def delete_archived(
        self,
        instrument_id: int,
        month: date,
        *,
        content_sha256: str,
        content: pl.DataFrame,
        before: datetime,
        guard_ids: Sequence[int],
        quiet_minutes: int,
    ) -> DeleteOutcome:
        start = month_of(month)
        with exact_connection(self._pool()) as conn:
            # Serialise with every ingest and rebuild of this instrument.
            conn.execute(
                "select pg_advisory_xact_lock(%s::int, %s::int)", [LOCK_NAMESPACE, instrument_id]
            )
            conn.execute("select set_config('swellchart.retention', 'on', true)")
            guards = sorted(set(guard_ids))
            for guard in guards:
                row = conn.execute(
                    "select pg_try_advisory_xact_lock(%s::int, %s::int)",
                    [BACKFILL_LOCK_NAMESPACE, guard],
                ).fetchone()
                if row is None or row[0] is not True:
                    return DeleteOutcome(0, "backfill running")
            if quiet_minutes > 0 and guards:
                row = conn.execute(
                    "select to_regclass('public.backfill_progress') is not null"
                ).fetchone()
                if row is not None and row[0] is True:
                    recent = conn.execute(
                        "select exists (select 1 from backfill_progress "
                        "where instrument_id = any(%s) "
                        "and updated_at > now() - make_interval(mins => %s))",
                        [guards, quiet_minutes],
                    ).fetchone()
                    if recent is not None and recent[0] is True:
                        return DeleteOutcome(0, "backfill active")
            current = conn.execute(
                "select content_sha256 from candle_archive "
                "where instrument_id = %s and month = %s for update",
                [instrument_id, month],
            ).fetchone()
            if current is None or current[0] != content_sha256:
                return DeleteOutcome(0, "archive changed")
            rows = _minute_frame(
                conn.execute(_SELECT_MINUTES, [instrument_id, start, before]).fetchall()
            )
            if rows.is_empty():
                return DeleteOutcome(0)
            if not covers(content, rows):
                return DeleteOutcome(0, "rows differ from the archive")
            cur = conn.execute(
                "delete from candle where instrument_id = %s and tf = '1m' "
                "and ts_open >= %s and ts_open < %s",
                [instrument_id, start, before],
            )
            if cur.rowcount != rows.height:
                raise ArchiveError(
                    f"deleted {cur.rowcount} rows, compared {rows.height}: rolled back"
                )
            conn.execute(
                "update candle_archive set deleted_before = greatest(coalesce(deleted_before, %s), "
                "%s), updated_at = now() where instrument_id = %s and month = %s",
                [before, before, instrument_id, month],
            )
            conn.execute(
                "insert into candle_compaction (month, deleted_at) values (%s, clock_timestamp()) "
                "on conflict (month) do update set deleted_at = excluded.deleted_at",
                [month],
            )
            return DeleteOutcome(rows.height)

    # Compaction ----------------------------------------------------------------------------

    def database_bytes(self) -> int:
        with self._pool().connection() as conn:
            row = conn.execute("select pg_database_size(current_database())").fetchone()
        return 0 if row is None else int(row[0])

    def months_to_compact(self, before: datetime) -> list[date]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select month from candle_compaction "
                "where (month + interval '1 month') at time zone 'UTC' <= %s "
                "and (compacted_at is null or compacted_at < deleted_at) order by month",
                [before],
            ).fetchall()
        return [r[0] for r in rows]

    def compact_month(self, month: date, *, lock_timeout_s: float) -> bool:
        refuse_transaction_pooler(_conninfo(self._pool()))
        with exact_connection(self._pool()) as conn:
            found = conn.execute(
                "select partition_schema, partition_table, table_exists "
                "from partman.show_partition_name('public.candle', %s)",
                [month_of(month).isoformat()],
            ).fetchone()
            conn.commit()
            if found is not None and found[2] is True:
                schema, table = found[0], found[1]
                conn.autocommit = True
                try:
                    check_session(conn)
                    conn.execute(
                        "select set_config('lock_timeout', %s, false)",
                        [f"{max(1, int(lock_timeout_s * 1000))}ms"],
                    )
                    conn.execute(
                        sql.SQL("vacuum (full, analyze) {}.{}").format(
                            sql.Identifier(schema), sql.Identifier(table)
                        )
                    )
                except psycopg.errors.LockNotAvailable:
                    return False
                finally:
                    conn.execute("reset lock_timeout")
                    conn.autocommit = False
            conn.execute(
                "update candle_compaction set compacted_at = clock_timestamp() where month = %s",
                [month],
            )
        return True
