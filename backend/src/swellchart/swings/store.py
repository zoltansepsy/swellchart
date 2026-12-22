"""Pivots and ZigZag state on Postgres (spec: Swing detection › Storage), psycopg 3.

Pivots are shared (like candles), so no method takes a user id. `PivotStore.session` is the
transactional write path the pipeline's swings step uses; it holds the instrument's advisory lock.
`MemoryPivotStore` mirrors the SQL for the backtester and for tests.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple, Protocol

from psycopg import Connection
from psycopg_pool import ConnectionPool

from swellchart.data.store import MarketReader, PgMarketReader
from swellchart.data.timeframes import ORDER, bucket_end
from swellchart.db import exact_connection, get_pool
from swellchart.domain import Direction, PivotKind, Sensitivity, Timeframe
from swellchart.indicators import WilderState
from swellchart.settings import PriceScale
from swellchart.swings.levels import LevelKey
from swellchart.swings.model import Pivot
from swellchart.swings.zigzag import BarOrder, Extreme, ZigZagState

# Advisory-lock namespace for swing writes, one lock per (instrument, timeframe): data.store uses
# 6 for ingest.
SWING_LOCK_NAMESPACE = 7


def lock_key(instrument_id: int, tf: Timeframe) -> int:
    return instrument_id * len(ORDER) + ORDER.index(tf)


class BarFingerprint(NamedTuple):
    """A bar's values, to notice that the last processed bar was revised."""

    o: float
    h: float
    l: float  # noqa: E741
    c: float
    is_spike: bool


class StoredOrder(NamedTuple):
    ts_open: datetime
    h: float
    l: float  # noqa: E741
    first: BarOrder


@dataclass(frozen=True, slots=True)
class StoredLevel:
    key: LevelKey
    first_bar: datetime
    state: ZigZagState  # processed_through is never None here
    data_version: int  # of the series the level was built from, when it was last updated
    tail: BarFingerprint  # the bar at state.processed_through, as the level saw it
    history_version: int = 0  # the same for the series its history before the first bar is from


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """A level's whole ZigZag state after the last bar of a UTC day (state.processed_through)."""

    first_bar: datetime
    state: ZigZagState


@dataclass(frozen=True, slots=True)
class LevelWrite:
    sensitivity: Sensitivity
    stored: StoredLevel
    replace_all: bool  # rebuild: delete every pivot of the level first
    pivots: tuple[Pivot, ...]  # confirmed pivots to write: all on rebuild, the new ones otherwise
    provisional: Pivot | None
    # Rebuild from a checkpoint (this ts_open is its processed_through): keep the pivots confirmed
    # by then, delete the ones confirmed later and the checkpoints after it, then write `pivots`.
    resume_from: datetime | None = None
    # Checkpoints to save: the states after the last bar of each UTC day this run fed.
    checkpoints: tuple[Checkpoint, ...] = ()


@dataclass(frozen=True, slots=True)
class LevelRead:
    sensitivity: Sensitivity
    threshold: str | None  # from swing_state; None if the level was never computed
    scale: PriceScale | None
    processed_through: datetime | None
    pivots: list[Pivot]  # oldest first
    has_more: bool  # older pivots exist in the range


class PivotSession(Protocol):
    """One connection, one transaction, the (instrument, timeframe) lock held."""

    @property
    def reader(self) -> MarketReader | None:
        """Candle reads on the session's own connection (a second pool connection under the lock
        could starve the pool). None: the caller supplies one (in-memory stores)."""
        ...

    def load(self, instrument_id: int, tf: Timeframe) -> dict[Sensitivity, StoredLevel]: ...

    def save(self, instrument_id: int, tf: Timeframe, write: LevelWrite) -> None: ...

    def checkpoint(
        self,
        instrument_id: int,
        tf: Timeframe,
        sensitivity: Sensitivity,
        *,
        before: datetime,
        at_most: datetime,
    ) -> Checkpoint | None:
        """The latest checkpoint with processed_through < before and <= at_most."""
        ...

    def drop_checkpoints(
        self, instrument_id: int, tf: Timeframe, sensitivity: Sensitivity, *, from_ts: datetime
    ) -> None:
        """Delete the checkpoints with processed_through >= from_ts (a change reached them)."""
        ...

    def load_orders(self, instrument_id: int, tf: Timeframe) -> dict[datetime, StoredOrder]: ...

    def save_orders(
        self, instrument_id: int, tf: Timeframe, orders: Sequence[StoredOrder]
    ) -> None: ...


class PivotStore(Protocol):
    def session(
        self, instrument_id: int, tf: Timeframe
    ) -> AbstractContextManager[PivotSession]: ...

    def read(
        self,
        instrument_id: int,
        tf: Timeframe,
        *,
        sensitivities: Sequence[Sensitivity],
        start: datetime | None,
        end: datetime | None,
        confirmed_by: datetime | None,
        limit: int,
    ) -> dict[Sensitivity, LevelRead]:
        """Per level, the latest `limit` pivots with start <= ts < end, oldest first. With
        confirmed_by, only pivots with confirmed_at <= confirmed_by, so never the provisional.
        Every requested sensitivity has an entry, even with no state and no pivots."""
        ...


_PIVOT_COLUMNS = "instrument_id, tf, sensitivity, threshold, ts, price, kind, confirmed_at"
# A rebuilt level has tens of thousands of pivots: binary COPY, the fastest way in.
_COPY_PIVOTS = f"copy pivot ({_PIVOT_COLUMNS}) from stdin (format binary)"
_COPY_TYPES = ["int8", "text", "text", "text", "timestamptz", "float8", "text", "timestamptz"]
_UPSERT_PIVOT = (
    f"insert into pivot ({_PIVOT_COLUMNS}) values (%s, %s, %s, %s, %s, %s, %s, %s) "  # noqa: S608
    "on conflict (instrument_id, tf, sensitivity, ts) do update set "
    "threshold = excluded.threshold, price = excluded.price, kind = excluded.kind, "
    "confirmed_at = excluded.confirmed_at"
)
_ZZ_COLUMNS = (
    "first_bar",
    "processed_through",
    "trend",
    "high_ts",
    "high_price",
    "high_threshold",
    "low_ts",
    "low_price",
    "low_threshold",
    "atr_value",
    "atr_seen",
    "atr_total",
    "prev_close",
)
_STATE_COLUMNS = (
    "threshold",
    "scale",
    "atr_period",
    "algorithm_version",
    "data_version",
    "history_version",
    "tail_o",
    "tail_h",
    "tail_l",
    "tail_c",
    "tail_spike",
    *_ZZ_COLUMNS,
)
_KEYS = ("instrument_id", "tf", "sensitivity")
_UPSERT_STATE = (
    f"insert into swing_state ({', '.join((*_KEYS, *_STATE_COLUMNS))}) "  # noqa: S608
    f"values ({', '.join(['%s'] * (len(_KEYS) + len(_STATE_COLUMNS)))}) "
    f"on conflict ({', '.join(_KEYS)}) do update set "
    + ", ".join(f"{c} = excluded.{c}" for c in _STATE_COLUMNS)
    + ", updated_at = now()"
)


def _utc(value: datetime | None) -> datetime | None:
    return None if value is None else value.astimezone(UTC)


def _extreme(ts: datetime | None, price: float | None, threshold: float | None) -> Extreme | None:
    if ts is None or price is None or threshold is None:
        return None
    return Extreme(ts.astimezone(UTC), price, threshold)


def _zz_params(first_bar: datetime, s: ZigZagState) -> list[Any]:
    return [
        first_bar,
        s.processed_through,
        None if s.trend is None else s.trend.value,
        None if s.high is None else s.high.ts,
        None if s.high is None else s.high.price,
        None if s.high is None else s.high.threshold,
        None if s.low is None else s.low.ts,
        None if s.low is None else s.low.price,
        None if s.low is None else s.low.threshold,
        s.atr.value,
        s.atr.seen,
        s.atr.total,
        s.prev_close,
    ]


def _zz_state(row: Sequence[Any]) -> tuple[datetime, ZigZagState]:
    """The `_ZZ_COLUMNS` of a row."""
    first, through, trend, h_ts, h_price, h_theta, l_ts, l_price, l_theta = row[:9]
    atr_value, atr_seen, atr_total, prev_close = row[9:13]
    return first.astimezone(UTC), ZigZagState(
        processed_through=_utc(through),
        trend=None if trend is None else Direction(trend),
        high=_extreme(h_ts, h_price, h_theta),
        low=_extreme(l_ts, l_price, l_theta),
        atr=WilderState(atr_value, atr_seen, atr_total),
        prev_close=prev_close,
    )


def _state_params(
    instrument_id: int, tf: Timeframe, sensitivity: Sensitivity, stored: StoredLevel
) -> list[Any]:
    k = stored.key
    return [
        instrument_id,
        tf.value,
        sensitivity.value,
        k.threshold,
        k.scale,
        k.atr_period,
        k.version,
        stored.data_version,
        stored.history_version,
        *stored.tail,
        *_zz_params(stored.first_bar, stored.state),
    ]


_CHECKPOINT_COLUMNS = (*_KEYS, *_ZZ_COLUMNS)
_UPSERT_CHECKPOINT = (
    f"insert into swing_checkpoint ({', '.join(_CHECKPOINT_COLUMNS)}) "  # noqa: S608
    f"values ({', '.join(['%s'] * len(_CHECKPOINT_COLUMNS))}) "
    "on conflict (instrument_id, tf, sensitivity, processed_through) do update set "
    + ", ".join(f"{c} = excluded.{c}" for c in _ZZ_COLUMNS if c != "processed_through")
)
# Checkpoints are kept 30 days behind the level's last bar.
CHECKPOINT_KEEP = timedelta(days=30)


def _pivot_row(
    instrument_id: int, tf: Timeframe, sensitivity: Sensitivity, threshold: str, p: Pivot
) -> tuple[Any, ...]:
    return (
        instrument_id,
        tf.value,
        sensitivity.value,
        threshold,
        p.ts,
        p.price,
        p.kind.value,
        p.confirmed_at,
    )


class _PgPivotSession:
    def __init__(self, conn: Connection[Any]) -> None:
        self._conn = conn
        self._reader = PgMarketReader(conn)

    @property
    def reader(self) -> MarketReader:
        return self._reader

    def load_orders(self, instrument_id: int, tf: Timeframe) -> dict[datetime, StoredOrder]:
        rows = self._conn.execute(
            "select ts_open, h, l, first from bar_order where instrument_id = %s and tf = %s",
            [instrument_id, tf.value],
        ).fetchall()
        return {
            ts.astimezone(UTC): StoredOrder(ts.astimezone(UTC), h, lo, first)
            for ts, h, lo, first in rows
        }

    def save_orders(self, instrument_id: int, tf: Timeframe, orders: Sequence[StoredOrder]) -> None:
        if not orders:
            return
        # One statement for any number of orders (a rebuild decides thousands).
        self._conn.execute(
            "insert into bar_order (instrument_id, tf, ts_open, h, l, first) "
            "select %s, %s, ts_open, h, l, first from unnest("
            "%s::timestamptz[], %s::float8[], %s::float8[], %s::text[]) as t(ts_open, h, l, first) "
            "on conflict (instrument_id, tf, ts_open) "
            "do update set h = excluded.h, l = excluded.l, first = excluded.first",
            [
                instrument_id,
                tf.value,
                [o.ts_open for o in orders],
                [o.h for o in orders],
                [o.l for o in orders],
                [o.first for o in orders],
            ],
        )

    def load(self, instrument_id: int, tf: Timeframe) -> dict[Sensitivity, StoredLevel]:
        rows = self._conn.execute(
            f"select sensitivity, {', '.join(_STATE_COLUMNS)} from swing_state "  # noqa: S608
            "where instrument_id = %s and tf = %s",
            [instrument_id, tf.value],
        ).fetchall()
        out: dict[Sensitivity, StoredLevel] = {}
        for row in rows:
            sens, threshold, scale, period, version, data_version, history_version = row[:7]
            tail = BarFingerprint(*row[7:12])
            first, state = _zz_state(row[12:])
            key = LevelKey(threshold, scale, period, version)
            out[Sensitivity(sens)] = StoredLevel(
                key, first, state, data_version, tail, history_version
            )
        return out

    def save(self, instrument_id: int, tf: Timeframe, write: LevelWrite) -> None:
        sensitivity = write.sensitivity
        threshold = write.stored.key.threshold
        rows = [
            _pivot_row(instrument_id, tf, sensitivity, threshold, p)
            for p in (*write.pivots, *([write.provisional] if write.provisional else []))
        ]
        where = "where instrument_id = %s and tf = %s and sensitivity = %s"
        params = [instrument_id, tf.value, sensitivity.value]
        with self._conn.cursor() as cur:
            if write.replace_all:
                cur.execute(f"delete from swing_checkpoint {where}", params)  # noqa: S608
                cur.execute(f"delete from pivot {where}", params)  # noqa: S608
                # Every row of the level is gone, so there are no conflicts to handle.
                with cur.copy(_COPY_PIVOTS) as copy:
                    copy.set_types(_COPY_TYPES)
                    for row in rows:
                        copy.write_row(row)
            elif write.resume_from is not None:
                cur.execute(
                    f"delete from swing_checkpoint {where} and processed_through > %s",  # noqa: S608
                    [*params, write.resume_from],
                )
                cur.execute(
                    f"delete from pivot {where} and (confirmed_at is null or confirmed_at > %s)",  # noqa: S608
                    [*params, bucket_end(write.resume_from, tf)],
                )
                cur.executemany(_UPSERT_PIVOT, rows)
            else:
                cur.execute(f"delete from pivot {where} and confirmed_at is null", params)  # noqa: S608
                cur.executemany(_UPSERT_PIVOT, rows)
            cur.executemany(
                _UPSERT_CHECKPOINT,
                [[*params, *_zz_params(c.first_bar, c.state)] for c in write.checkpoints],
            )
            through = write.stored.state.processed_through
            if through is not None:
                cur.execute(
                    f"delete from swing_checkpoint {where} and processed_through < %s",  # noqa: S608
                    [*params, through - CHECKPOINT_KEEP],
                )
            cur.execute(_UPSERT_STATE, _state_params(instrument_id, tf, sensitivity, write.stored))

    def checkpoint(
        self,
        instrument_id: int,
        tf: Timeframe,
        sensitivity: Sensitivity,
        *,
        before: datetime,
        at_most: datetime,
    ) -> Checkpoint | None:
        row = self._conn.execute(
            f"select {', '.join(_ZZ_COLUMNS)} from swing_checkpoint "  # noqa: S608
            "where instrument_id = %s and tf = %s and sensitivity = %s "
            "and processed_through < %s and processed_through <= %s "
            "order by processed_through desc limit 1",
            [instrument_id, tf.value, sensitivity.value, before, at_most],
        ).fetchone()
        if row is None:
            return None
        first, state = _zz_state(row)
        return Checkpoint(first, state)

    def drop_checkpoints(
        self, instrument_id: int, tf: Timeframe, sensitivity: Sensitivity, *, from_ts: datetime
    ) -> None:
        self._conn.execute(
            "delete from swing_checkpoint where instrument_id = %s and tf = %s "
            "and sensitivity = %s and processed_through >= %s",
            [instrument_id, tf.value, sensitivity.value, from_ts],
        )


class PostgresPivotStore:
    """`PivotStore` on Postgres. The pool is looked up lazily, so integration tests can pass
    their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    @contextmanager
    def session(self, instrument_id: int, tf: Timeframe) -> Iterator[_PgPivotSession]:
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute(
                "select pg_advisory_xact_lock(%s::int, %s::int)",
                [SWING_LOCK_NAMESPACE, lock_key(instrument_id, tf)],
            )
            yield _PgPivotSession(conn)

    def read(
        self,
        instrument_id: int,
        tf: Timeframe,
        *,
        sensitivities: Sequence[Sensitivity],
        start: datetime | None,
        end: datetime | None,
        confirmed_by: datetime | None,
        limit: int,
    ) -> dict[Sensitivity, LevelRead]:
        out: dict[Sensitivity, LevelRead] = {}
        with exact_connection(self._pool()) as conn, conn.transaction():
            states = {
                Sensitivity(r[0]): r[1:]
                for r in conn.execute(
                    "select sensitivity, threshold, scale, processed_through from swing_state "
                    "where instrument_id = %s and tf = %s",
                    [instrument_id, tf.value],
                ).fetchall()
            }
            for sensitivity in sensitivities:
                where = ["instrument_id = %s", "tf = %s", "sensitivity = %s"]
                params: list[Any] = [instrument_id, tf.value, sensitivity.value]
                if start is not None:
                    where.append("ts >= %s")
                    params.append(start)
                if end is not None:
                    where.append("ts < %s")
                    params.append(end)
                if confirmed_by is not None:
                    where.append("confirmed_at <= %s")
                    params.append(confirmed_by)
                params.append(limit + 1)
                rows = conn.execute(
                    "select ts, price, kind, confirmed_at from pivot "  # noqa: S608
                    f"where {' and '.join(where)} order by ts desc limit %s",
                    params,
                ).fetchall()
                pivots = [
                    Pivot(ts.astimezone(UTC), price, PivotKind(kind), _utc(confirmed))
                    for ts, price, kind, confirmed in rows[:limit]
                ][::-1]
                state = states.get(sensitivity)
                out[sensitivity] = LevelRead(
                    sensitivity,
                    None if state is None else state[0],
                    None if state is None else state[1],
                    None if state is None else _utc(state[2]),
                    pivots,
                    len(rows) > limit,
                )
        return out


class _MemorySession:
    def __init__(self, store: MemoryPivotStore) -> None:
        self._store = store

    @property
    def reader(self) -> MarketReader | None:
        return None

    def load_orders(self, instrument_id: int, tf: Timeframe) -> dict[datetime, StoredOrder]:
        return dict(self._store.orders.get((instrument_id, tf), {}))

    def save_orders(self, instrument_id: int, tf: Timeframe, orders: Sequence[StoredOrder]) -> None:
        self._store.orders.setdefault((instrument_id, tf), {}).update(
            {o.ts_open: o for o in orders}
        )

    def load(self, instrument_id: int, tf: Timeframe) -> dict[Sensitivity, StoredLevel]:
        return {
            sens: level
            for (i, t, sens), level in self._store.states.items()
            if (i, t) == (instrument_id, tf)
        }

    def save(self, instrument_id: int, tf: Timeframe, write: LevelWrite) -> None:
        key = (instrument_id, tf, write.sensitivity)
        rows = self._store.pivots.setdefault(key, {})
        checkpoints = self._store.checkpoints.setdefault(key, {})
        if write.replace_all:
            rows.clear()
            checkpoints.clear()
        elif write.resume_from is not None:
            limit = bucket_end(write.resume_from, tf)
            for ts in [
                ts for ts, p in rows.items() if p.confirmed_at is None or p.confirmed_at > limit
            ]:
                del rows[ts]
            for ts in [ts for ts in checkpoints if ts > write.resume_from]:
                del checkpoints[ts]
        else:
            for ts in [ts for ts, p in rows.items() if p.confirmed_at is None]:
                del rows[ts]
        for p in (*write.pivots, *([write.provisional] if write.provisional else [])):
            rows[p.ts] = p
        for c in write.checkpoints:
            if c.state.processed_through is not None:
                checkpoints[c.state.processed_through] = c
        through = write.stored.state.processed_through
        if through is not None:
            for ts in [ts for ts in checkpoints if ts < through - CHECKPOINT_KEEP]:
                del checkpoints[ts]
        self._store.states[key] = write.stored

    def checkpoint(
        self,
        instrument_id: int,
        tf: Timeframe,
        sensitivity: Sensitivity,
        *,
        before: datetime,
        at_most: datetime,
    ) -> Checkpoint | None:
        found = [
            ts
            for ts in self._store.checkpoints.get((instrument_id, tf, sensitivity), {})
            if ts < before and ts <= at_most
        ]
        if not found:
            return None
        return self._store.checkpoints[(instrument_id, tf, sensitivity)][max(found)]

    def drop_checkpoints(
        self, instrument_id: int, tf: Timeframe, sensitivity: Sensitivity, *, from_ts: datetime
    ) -> None:
        mine = self._store.checkpoints.get((instrument_id, tf, sensitivity), {})
        for ts in [ts for ts in mine if ts >= from_ts]:
            del mine[ts]


class MemoryPivotStore:
    """`PivotStore` in memory, mirroring the SQL of `PostgresPivotStore`."""

    def __init__(self) -> None:
        self.pivots: dict[tuple[int, Timeframe, Sensitivity], dict[datetime, Pivot]] = {}
        self.states: dict[tuple[int, Timeframe, Sensitivity], StoredLevel] = {}
        self.orders: dict[tuple[int, Timeframe], dict[datetime, StoredOrder]] = {}
        self.checkpoints: dict[tuple[int, Timeframe, Sensitivity], dict[datetime, Checkpoint]] = {}
        self.locks: list[tuple[int, Timeframe]] = []

    @contextmanager
    def session(self, instrument_id: int, tf: Timeframe) -> Iterator[_MemorySession]:
        self.locks.append((instrument_id, tf))
        yield _MemorySession(self)

    def read(
        self,
        instrument_id: int,
        tf: Timeframe,
        *,
        sensitivities: Sequence[Sensitivity],
        start: datetime | None,
        end: datetime | None,
        confirmed_by: datetime | None,
        limit: int,
    ) -> dict[Sensitivity, LevelRead]:
        out: dict[Sensitivity, LevelRead] = {}
        for sensitivity in sensitivities:
            key = (instrument_id, tf, sensitivity)
            chosen = sorted(
                (
                    p
                    for p in self.pivots.get(key, {}).values()
                    if (start is None or p.ts >= start)
                    and (end is None or p.ts < end)
                    and (
                        confirmed_by is None
                        or (p.confirmed_at is not None and p.confirmed_at <= confirmed_by)
                    )
                ),
                key=lambda p: p.ts,
            )
            stored = self.states.get(key)
            out[sensitivity] = LevelRead(
                sensitivity,
                None if stored is None else stored.key.threshold,
                None if stored is None else stored.key.scale,
                None if stored is None else stored.state.processed_through,
                chosen[-limit:],
                len(chosen) > limit,
            )
        return out


def get_pivot_store() -> PivotStore:
    return PostgresPivotStore()
