"""The candle repository on Postgres (spec: Data layer › Storage), psycopg 3.

Candles, holes and feed status are shared tables, so no method takes a user id. `MarketReader` is
what the API and the pipeline's data step need; `CandleStore` adds the transactional session the
ingest service writes through. Tests use an in-memory store with the same shape.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import polars as pl
from psycopg import Connection, Cursor
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.data.frame import CANDLE_COLUMNS, Candle, Instrument, empty_candles
from swellchart.data.health import FeedRow
from swellchart.data.resample import RESAMPLE_SQL
from swellchart.data.timeframes import DURATION
from swellchart.db import exact_connection, get_pool
from swellchart.domain import FeedState, InstrumentKind, Timeframe

# Advisory-lock namespace for per-instrument ingest locks.
LOCK_NAMESPACE = 6


class MarketReader(Protocol):
    def instruments(self) -> list[Instrument]:
        """All instruments, ordered by id."""
        ...

    def feed_states(self) -> dict[int, FeedRow]: ...

    def read_candles(
        self,
        instrument_id: int,
        tf: Timeframe,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> pl.DataFrame:
        """start <= ts_open < end, NEWEST FIRST, at most `limit` rows."""
        ...

    def latest_bar(self, instrument_id: int, tf: Timeframe) -> Candle | None: ...

    def data_version(self, instrument_id: int, tf: Timeframe) -> int:
        """Counts the writes that changed bars behind the newest one (inserts, revisions and
        deletes). Appends, and rewrites of the newest bar (a forming bucket), do not count. A
        reader that kept the version of the data it analysed knows by comparing it whether
        anything it used was revised or filled in since. 0 for a series never written."""
        ...

    def changes_since(
        self, instrument_id: int, tf: Timeframe, version: int
    ) -> list[datetime] | None:
        """Where each bump after `version` starts: the ts_open of the oldest bar it changed, one
        entry per bump. None when the log does not cover them (pruned, or `version` is not one
        this series had): the reader must then assume everything changed."""
        ...

    def first_ts(self, instrument_id: int, tf: Timeframe) -> datetime | None:
        """ts_open of the oldest stored bar of the series, None for an empty one."""
        ...


class CandleSession(Protocol):
    """One connection, one transaction."""

    def lock_instruments(self, ids: Iterable[int]) -> None: ...

    def first_ts(self, instrument_id: int, tf: Timeframe) -> datetime | None: ...

    def latest_ts(self, instrument_id: int, tf: Timeframe) -> datetime | None: ...

    def read_range(
        self, instrument_id: int, tf: Timeframe, start: datetime, end: datetime
    ) -> pl.DataFrame:
        """start <= ts_open < end, oldest first."""
        ...

    def read_tail(
        self, instrument_id: int, tf: Timeframe, before: datetime, n: int
    ) -> pl.DataFrame:
        """The n bars before `before` (exclusive), oldest first."""
        ...

    def read_head(self, instrument_id: int, tf: Timeframe, start: datetime, n: int) -> pl.DataFrame:
        """The first n bars at or after `start`, oldest first."""
        ...

    def resampled(
        self,
        instrument_id: int,
        base: Timeframe,
        tf: Timeframe,
        start: datetime,
        end: datetime,
    ) -> pl.DataFrame:
        """The `tf` bars that the stored `base` bars of [start, end) make, oldest first, by the
        rules of `resample`. The database builds them, so only the result is sent. `start` and
        `end` are borders of `tf`."""
        ...

    def bar_bounds(
        self, instrument_id: int, tf: Timeframe, start: datetime, end: datetime
    ) -> tuple[datetime, datetime] | None:
        """ts_open of the first and the last bar of [start, end), None without one."""
        ...

    def missing_minutes(self, instrument_id: int, start: datetime, end: datetime) -> list[datetime]:
        """The minutes of [start, end) without a 1m bar, oldest first, whatever the trading hours.
        `start` and `end` are whole minutes. Only they are sent, not the bars there are."""
        ...

    def upsert(self, instrument_id: int, tf: Timeframe, bars: pl.DataFrame) -> int: ...

    def replace_range(
        self, instrument_id: int, tf: Timeframe, start: datetime, end: datetime, bars: pl.DataFrame
    ) -> None: ...

    def clear_holes(self, instrument_id: int, minutes: Sequence[datetime]) -> None: ...

    def recorded_holes(
        self, instrument_id: int, start: datetime, end: datetime
    ) -> list[datetime]: ...

    def record_holes(self, instrument_id: int, minutes: Sequence[datetime]) -> None: ...


class CandleStore(MarketReader, Protocol):
    def session(self) -> AbstractContextManager[CandleSession]: ...


_READ_SCHEMA: dict[str, Any] = {
    "ts_open": pl.Datetime("us"),
    "o": pl.Float64,
    "h": pl.Float64,
    "l": pl.Float64,
    "c": pl.Float64,
    "v": pl.Float64,
    "contract_symbol": pl.String,
    "is_spike": pl.Boolean,
}
_SELECT = (
    "select ts_open at time zone 'UTC' as ts_open, o, h, l, c, v, contract_symbol, is_spike "
    "from candle"
)
_LOAD_TABLE = (
    "create temp table if not exists candle_load (ts_open timestamptz not null, o float8, "
    "h float8, l float8, c float8, v float8, contract_symbol text, is_spike boolean) "
    "on commit drop"
)
_COPY = "copy candle_load (ts_open, o, h, l, c, v, contract_symbol, is_spike) from stdin"
_INSERT = (
    "insert into candle (instrument_id, tf, ts_open, o, h, l, c, v, contract_symbol, is_spike) "
    "select %s::bigint, %s::text, ts_open, o, h, l, c, v, contract_symbol, is_spike "
    "from candle_load"
)
_UPSERT = (
    _INSERT + " on conflict (instrument_id, tf, ts_open) do update set o = excluded.o, "
    "h = excluded.h, l = excluded.l, c = excluded.c, v = excluded.v, "
    "contract_symbol = excluded.contract_symbol, is_spike = excluded.is_spike"
)
# Volume is not part of "same": a volume-only write changes nothing the swings or the waves use.
_ROW = "(%s.o, %s.h, %s.l, %s.c, %s.contract_symbol, %s.is_spike)"


def _same(a: str, b: str) -> str:
    return f"{_ROW % ((a,) * 6)} is not distinct from {_ROW % ((b,) * 6)}"


# The first bar of the loaded batch that is new or different, behind the newest stored bar
# (%s = its ts); null when there is none.
_BEHIND_CHANGED = (
    "select min(l.ts_open) from candle_load l where l.ts_open < %s and not exists ("  # noqa: S608
    "select 1 from candle c where c.instrument_id = %s and c.tf = %s and c.ts_open = l.ts_open "
    f"and {_same('c', 'l')})"
)
# The first stored bar of [start, end) behind the newest stored bar that the loaded batch does not
# repeat; null when there is none.
_BEHIND_DROPPED = (
    "select min(c.ts_open) from candle c "  # noqa: S608
    "where c.instrument_id = %s and c.tf = %s and c.ts_open >= %s "
    "and c.ts_open < %s and c.ts_open < %s and not exists ("
    f"select 1 from candle_load l where l.ts_open = c.ts_open and {_same('c', 'l')})"
)
_BUMP_VERSION = (
    "insert into candle_version (instrument_id, tf, version) values (%s, %s, 1) "
    "on conflict (instrument_id, tf) do update set version = candle_version.version + 1 "
    "returning version"
)
# Where each bump starts: the oldest bar it changed. A reader that kept a version reads the
# changes since to find how far back its analysis is invalid. Kept 30 days.
_LOG_CHANGE = (
    "insert into candle_change (instrument_id, tf, version, first_ts) values (%s, %s, %s, %s)"
)
_PRUNE_CHANGES = (
    "delete from candle_change where instrument_id = %s and tf = %s "
    "and created_at < now() - interval '30 days'"
)
_FEED_COLUMNS = (
    "instrument_id, cadence, last_bar_close, last_received_at, status, status_since, source_delay"
)
_RECORD_BAR = (
    "insert into feed_status (instrument_id, cadence, last_bar_close, last_received_at, "  # noqa: S608
    "status_since, source_delay) values (%s, %s, %s, %s, %s, %s) "
    "on conflict (instrument_id) do update set cadence = excluded.cadence, "
    "last_bar_close = greatest(feed_status.last_bar_close, excluded.last_bar_close), "
    "last_received_at = excluded.last_received_at, source_delay = excluded.source_delay "
    f"returning {_FEED_COLUMNS}"
)


def _first(cur: Cursor[Any]) -> datetime | None:
    row = cur.fetchone()
    return None if row is None else row[0]


def _frame(rows: list[tuple[Any, ...]]) -> pl.DataFrame:
    if not rows:
        return empty_candles()
    frame = pl.DataFrame(rows, schema=_READ_SCHEMA, orient="row")
    return frame.with_columns(pl.col("ts_open").dt.replace_time_zone("UTC"))


def _feed_row(row: tuple[Any, ...]) -> FeedRow:
    instrument_id, cadence, last_bar_close, received, status, since, delay = row
    return FeedRow(
        instrument_id, cadence, last_bar_close, received, FeedState(status), since, delay
    )


def _instrument(row: tuple[Any, ...]) -> Instrument:
    id_, key, symbol, venue, kind, tick, mult, profile, watched = row
    return Instrument(id_, key, symbol, venue, InstrumentKind(kind), tick, mult, profile, watched)


def _load(cur: Cursor[Any], bars: pl.DataFrame) -> int:
    cur.execute(_LOAD_TABLE)
    cur.execute("truncate candle_load")
    n = 0
    with cur.copy(_COPY) as copy:
        for row in bars.select(CANDLE_COLUMNS).iter_rows():
            copy.write_row(row)
            n += 1
    return n


class _PgSession:
    def __init__(self, conn: Connection[Any]) -> None:
        self._conn = conn

    def lock_instruments(self, ids: Iterable[int]) -> None:
        for instrument_id in sorted(set(ids)):
            self._conn.execute(
                "select pg_advisory_xact_lock(%s::int, %s::int)", [LOCK_NAMESPACE, instrument_id]
            )

    def _ts(self, instrument_id: int, tf: Timeframe, fn: str) -> datetime | None:
        row = self._conn.execute(
            f"select {fn}(ts_open) from candle where instrument_id = %s and tf = %s",  # noqa: S608
            [instrument_id, tf.value],
        ).fetchone()
        return None if row is None else row[0]

    def first_ts(self, instrument_id: int, tf: Timeframe) -> datetime | None:
        return self._ts(instrument_id, tf, "min")

    def latest_ts(self, instrument_id: int, tf: Timeframe) -> datetime | None:
        return self._ts(instrument_id, tf, "max")

    def read_range(
        self, instrument_id: int, tf: Timeframe, start: datetime, end: datetime
    ) -> pl.DataFrame:
        rows = self._conn.execute(
            f"{_SELECT} where instrument_id = %s and tf = %s and ts_open >= %s and ts_open < %s "
            "order by candle.ts_open",
            [instrument_id, tf.value, start, end],
        ).fetchall()
        return _frame(rows)

    def read_tail(
        self, instrument_id: int, tf: Timeframe, before: datetime, n: int
    ) -> pl.DataFrame:
        rows = self._conn.execute(
            f"{_SELECT} where instrument_id = %s and tf = %s and ts_open < %s "
            "order by candle.ts_open desc limit %s",
            [instrument_id, tf.value, before, n],
        ).fetchall()
        return _frame(rows[::-1])

    def read_head(self, instrument_id: int, tf: Timeframe, start: datetime, n: int) -> pl.DataFrame:
        rows = self._conn.execute(
            f"{_SELECT} where instrument_id = %s and tf = %s and ts_open >= %s "
            "order by candle.ts_open limit %s",
            [instrument_id, tf.value, start, n],
        ).fetchall()
        return _frame(rows)

    def resampled(
        self,
        instrument_id: int,
        base: Timeframe,
        tf: Timeframe,
        start: datetime,
        end: datetime,
    ) -> pl.DataFrame:
        params = {
            "step": DURATION[tf],
            "id": instrument_id,
            "base": base.value,
            "start": start,
            "end": end,
        }
        return _frame(self._conn.execute(RESAMPLE_SQL, params).fetchall())

    def bar_bounds(
        self, instrument_id: int, tf: Timeframe, start: datetime, end: datetime
    ) -> tuple[datetime, datetime] | None:
        row = self._conn.execute(
            "select min(ts_open), max(ts_open) from candle "
            "where instrument_id = %s and tf = %s and ts_open >= %s and ts_open < %s",
            [instrument_id, tf.value, start, end],
        ).fetchone()
        if row is None or row[0] is None:
            return None
        # In the session's zone, adding a duration to them would be wall-clock arithmetic.
        return row[0].astimezone(UTC), row[1].astimezone(UTC)

    def missing_minutes(self, instrument_id: int, start: datetime, end: datetime) -> list[datetime]:
        # The range is repeated inside: only it lets the planner skip the other months' partitions.
        rows = self._conn.execute(
            "select g from generate_series(%(start)s::timestamptz, "
            "%(end)s::timestamptz - interval '1 minute', interval '1 minute') g "
            "where not exists (select 1 from candle c where c.instrument_id = %(id)s "
            "and c.tf = '1m' and c.ts_open >= %(start)s and c.ts_open < %(end)s "
            "and c.ts_open = g) order by g",
            {"id": instrument_id, "start": start, "end": end},
        ).fetchall()
        return [r[0].astimezone(UTC) for r in rows]

    def _bump(
        self, cur: Cursor[Any], instrument_id: int, tf: Timeframe, first_ts: datetime
    ) -> None:
        row = cur.execute(_BUMP_VERSION, [instrument_id, tf.value]).fetchone()
        if row is None:
            raise RuntimeError("the candle version was not bumped")
        cur.execute(_LOG_CHANGE, [instrument_id, tf.value, row[0], first_ts])
        cur.execute(_PRUNE_CHANGES, [instrument_id, tf.value])

    def upsert(self, instrument_id: int, tf: Timeframe, bars: pl.DataFrame) -> int:
        if bars.is_empty():
            return 0
        newest = self.latest_ts(instrument_id, tf)
        with self._conn.cursor() as cur:
            n = _load(cur, bars)
            if newest is not None:
                first = _first(cur.execute(_BEHIND_CHANGED, [newest, instrument_id, tf.value]))
                if first is not None:
                    self._bump(cur, instrument_id, tf, first)
            cur.execute(_UPSERT, [instrument_id, tf.value])
        return n

    def replace_range(
        self, instrument_id: int, tf: Timeframe, start: datetime, end: datetime, bars: pl.DataFrame
    ) -> None:
        newest = self.latest_ts(instrument_id, tf)
        with self._conn.cursor() as cur:
            if bars.is_empty():
                cur.execute(_LOAD_TABLE)
                cur.execute("truncate candle_load")
            else:
                _load(cur, bars)
            if newest is not None:
                changed = _first(cur.execute(_BEHIND_CHANGED, [newest, instrument_id, tf.value]))
                dropped = _first(
                    cur.execute(_BEHIND_DROPPED, [instrument_id, tf.value, start, end, newest])
                )
                found = [t for t in (changed, dropped) if t is not None]
                if found:
                    self._bump(cur, instrument_id, tf, min(found))
            cur.execute(
                "delete from candle where instrument_id = %s and tf = %s "
                "and ts_open >= %s and ts_open < %s",
                [instrument_id, tf.value, start, end],
            )
            if not bars.is_empty():
                cur.execute(_INSERT, [instrument_id, tf.value])

    def clear_holes(self, instrument_id: int, minutes: Sequence[datetime]) -> None:
        if minutes:
            self._conn.execute(
                "delete from candle_hole where instrument_id = %s and ts_open = any(%s)",
                [instrument_id, list(minutes)],
            )

    def recorded_holes(self, instrument_id: int, start: datetime, end: datetime) -> list[datetime]:
        rows = self._conn.execute(
            "select ts_open from candle_hole where instrument_id = %s "
            "and ts_open >= %s and ts_open < %s order by ts_open",
            [instrument_id, start, end],
        ).fetchall()
        return [r[0] for r in rows]

    def record_holes(self, instrument_id: int, minutes: Sequence[datetime]) -> None:
        if minutes:
            self._conn.execute(
                "insert into candle_hole (instrument_id, ts_open) "
                "select %s, unnest(%s::timestamptz[]) on conflict do nothing",
                [instrument_id, list(minutes)],
            )


class PgMarketReader:
    """The `MarketReader` queries on one connection, so a caller that holds a transaction (the
    swings step) reads on it and never takes a second connection from the pool."""

    def __init__(self, conn: Connection[Any]) -> None:
        self._conn = conn

    def instruments(self) -> list[Instrument]:
        rows = self._conn.execute(
            "select id, key, symbol, venue, kind, tick_size, multiplier, session_profile_id, "
            "watched from instrument order by id"
        ).fetchall()
        return [_instrument(r) for r in rows]

    def feed_states(self) -> dict[int, FeedRow]:
        rows = self._conn.execute(f"select {_FEED_COLUMNS} from feed_status").fetchall()  # noqa: S608
        return {r[0]: _feed_row(r) for r in rows}

    def read_candles(
        self,
        instrument_id: int,
        tf: Timeframe,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> pl.DataFrame:
        where = ["instrument_id = %s", "tf = %s"]
        params: list[Any] = [instrument_id, tf.value]
        if start is not None:
            where.append("ts_open >= %s")
            params.append(start)
        if end is not None:
            where.append("ts_open < %s")
            params.append(end)
        params.append(limit)
        rows = self._conn.execute(
            f"{_SELECT} where {' and '.join(where)} order by candle.ts_open desc limit %s",
            params,
        ).fetchall()
        return _frame(rows)

    def latest_bar(self, instrument_id: int, tf: Timeframe) -> Candle | None:
        frame = self.read_candles(instrument_id, tf, start=None, end=None, limit=1)
        if frame.is_empty():
            return None
        return Candle(**frame.row(0, named=True))

    def data_version(self, instrument_id: int, tf: Timeframe) -> int:
        row = self._conn.execute(
            "select version from candle_version where instrument_id = %s and tf = %s",
            [instrument_id, tf.value],
        ).fetchone()
        return 0 if row is None else int(row[0])

    def first_ts(self, instrument_id: int, tf: Timeframe) -> datetime | None:
        row = self._conn.execute(
            "select min(ts_open) from candle where instrument_id = %s and tf = %s",
            [instrument_id, tf.value],
        ).fetchone()
        return None if row is None else row[0]

    def changes_since(
        self, instrument_id: int, tf: Timeframe, version: int
    ) -> list[datetime] | None:
        rows = self._conn.execute(
            "select version, first_ts from candle_change where instrument_id = %s and tf = %s "
            "and version > %s order by version",
            [instrument_id, tf.value, version],
        ).fetchall()
        if [r[0] for r in rows] != list(range(version + 1, version + 1 + len(rows))):
            return None
        if version + len(rows) != self.data_version(instrument_id, tf):
            return None
        return [r[1] for r in rows]


class PostgresCandleStore:
    """`MarketReader`, `CandleStore` and `FeedStore` on Postgres. The pool is looked up lazily, so
    integration tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    @contextmanager
    def session(self) -> Iterator[_PgSession]:
        with exact_connection(self._pool()) as conn, conn.transaction():
            yield _PgSession(conn)

    # Reads ---------------------------------------------------------------------------------

    def instruments(self) -> list[Instrument]:
        with exact_connection(self._pool()) as conn:
            return PgMarketReader(conn).instruments()

    def feed_states(self) -> dict[int, FeedRow]:
        with exact_connection(self._pool()) as conn:
            return PgMarketReader(conn).feed_states()

    def read_candles(
        self,
        instrument_id: int,
        tf: Timeframe,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> pl.DataFrame:
        with exact_connection(self._pool()) as conn:
            return PgMarketReader(conn).read_candles(
                instrument_id, tf, start=start, end=end, limit=limit
            )

    def latest_bar(self, instrument_id: int, tf: Timeframe) -> Candle | None:
        with exact_connection(self._pool()) as conn:
            return PgMarketReader(conn).latest_bar(instrument_id, tf)

    def data_version(self, instrument_id: int, tf: Timeframe) -> int:
        with exact_connection(self._pool()) as conn:
            return PgMarketReader(conn).data_version(instrument_id, tf)

    def first_ts(self, instrument_id: int, tf: Timeframe) -> datetime | None:
        with exact_connection(self._pool()) as conn:
            return PgMarketReader(conn).first_ts(instrument_id, tf)

    def changes_since(
        self, instrument_id: int, tf: Timeframe, version: int
    ) -> list[datetime] | None:
        with exact_connection(self._pool()) as conn:
            return PgMarketReader(conn).changes_since(instrument_id, tf, version)

    # Feed status ---------------------------------------------------------------------------

    def record_bar(
        self,
        instrument_id: int,
        last_bar_close: datetime,
        cadence: timedelta,
        received_at: datetime,
        source_delay: timedelta | None = None,
    ) -> FeedRow:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                _RECORD_BAR,
                [instrument_id, cadence, last_bar_close, received_at, received_at, source_delay],
            ).fetchone()
        if row is None:
            raise RuntimeError("feed_status upsert returned no row")
        return _feed_row(row)

    def forget_feeds(self, instrument_ids: Collection[int]) -> int:
        if not instrument_ids:
            return 0
        with exact_connection(self._pool()) as conn:
            return conn.execute(
                "delete from feed_status where instrument_id = any(%s)", [list(instrument_ids)]
            ).rowcount

    def set_feed_state(
        self,
        instrument_id: int,
        state: FeedState,
        at: datetime,
        ref_id: str,
        payload: dict[str, Any],
    ) -> bool:
        with exact_connection(self._pool()) as conn, conn.transaction():
            changed = conn.execute(
                "update feed_status set status = %s, status_since = %s "
                "where instrument_id = %s and status <> %s returning 1",
                [state.value, at, instrument_id, state.value],
            ).fetchone()
            if changed is None:
                return False
            conn.execute(
                "insert into event (type, ref_id, payload) values ('health', %s, %s)",
                [ref_id, Jsonb(payload)],
            )
        return True


def get_market_reader() -> MarketReader:
    return PostgresCandleStore()
