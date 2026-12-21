"""Pivots and ZigZag state on Postgres (spec: Swing detection › Storage), psycopg 3.

Pivots are shared (like candles), so no method takes a user id. `PivotStore.session` is the
transactional write path the pipeline's swings step uses; it holds the instrument's advisory lock.
`MemoryPivotStore` mirrors the SQL for the backtester and for tests.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from psycopg import Connection
from psycopg_pool import ConnectionPool

from swellchart.db import get_pool
from swellchart.domain import Direction, PivotKind, Sensitivity, Timeframe
from swellchart.indicators import WilderState
from swellchart.settings import PriceScale
from swellchart.swings.levels import LevelKey
from swellchart.swings.model import Pivot
from swellchart.swings.zigzag import Extreme, ZigZagState

# The server may be set to send floats with 15 digits. This asks for the shortest text that reads
# back as the same double, so thresholds, ATR state and prices round-trip exactly.
_EXACT_FLOATS = "set local extra_float_digits = 3"

# Advisory-lock namespace for per-instrument swing writes (data.store uses 6).
SWING_LOCK_NAMESPACE = 7


@dataclass(frozen=True, slots=True)
class StoredLevel:
    key: LevelKey
    first_bar: datetime
    state: ZigZagState  # processed_through is never None here


@dataclass(frozen=True, slots=True)
class LevelWrite:
    sensitivity: Sensitivity
    stored: StoredLevel
    replace_all: bool  # rebuild: delete every pivot of the level first
    pivots: tuple[Pivot, ...]  # confirmed pivots to write: all on rebuild, the new ones otherwise
    provisional: Pivot | None


@dataclass(frozen=True, slots=True)
class LevelRead:
    sensitivity: Sensitivity
    threshold: str | None  # from swing_state; None if the level was never computed
    scale: PriceScale | None
    processed_through: datetime | None
    pivots: list[Pivot]  # oldest first
    has_more: bool  # older pivots exist in the range


class PivotSession(Protocol):
    """One connection, one transaction, the instrument's lock held."""

    def load(self, instrument_id: int, tf: Timeframe) -> dict[Sensitivity, StoredLevel]: ...

    def save(self, instrument_id: int, tf: Timeframe, write: LevelWrite) -> None: ...


class PivotStore(Protocol):
    def session(self, instrument_id: int) -> AbstractContextManager[PivotSession]: ...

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
_COPY_PIVOTS = f"copy pivot ({_PIVOT_COLUMNS}) from stdin"
_UPSERT_PIVOT = (
    f"insert into pivot ({_PIVOT_COLUMNS}) values (%s, %s, %s, %s, %s, %s, %s, %s) "  # noqa: S608
    "on conflict (instrument_id, tf, sensitivity, ts) do update set "
    "threshold = excluded.threshold, price = excluded.price, kind = excluded.kind, "
    "confirmed_at = excluded.confirmed_at"
)
_STATE_COLUMNS = (
    "threshold",
    "scale",
    "atr_period",
    "algorithm_version",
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


def _state_params(
    instrument_id: int, tf: Timeframe, sensitivity: Sensitivity, stored: StoredLevel
) -> list[Any]:
    s, k = stored.state, stored.key
    return [
        instrument_id,
        tf.value,
        sensitivity.value,
        k.threshold,
        k.scale,
        k.atr_period,
        k.version,
        stored.first_bar,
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

    def load(self, instrument_id: int, tf: Timeframe) -> dict[Sensitivity, StoredLevel]:
        rows = self._conn.execute(
            f"select sensitivity, {', '.join(_STATE_COLUMNS)} from swing_state "  # noqa: S608
            "where instrument_id = %s and tf = %s",
            [instrument_id, tf.value],
        ).fetchall()
        out: dict[Sensitivity, StoredLevel] = {}
        for row in rows:
            (sens, threshold, scale, period, version, first, through, trend) = row[:8]
            h_ts, h_price, h_theta, l_ts, l_price, l_theta = row[8:14]
            atr_value, atr_seen, atr_total, prev_close = row[14:18]
            state = ZigZagState(
                processed_through=_utc(through),
                trend=None if trend is None else Direction(trend),
                high=_extreme(h_ts, h_price, h_theta),
                low=_extreme(l_ts, l_price, l_theta),
                atr=WilderState(atr_value, atr_seen, atr_total),
                prev_close=prev_close,
            )
            key = LevelKey(threshold, scale, period, version)
            out[Sensitivity(sens)] = StoredLevel(key, first.astimezone(UTC), state)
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
                cur.execute(f"delete from pivot {where}", params)  # noqa: S608
                # Every row of the level is gone, so there are no conflicts to handle.
                with cur.copy(_COPY_PIVOTS) as copy:
                    for row in rows:
                        copy.write_row(row)
            else:
                cur.execute(f"delete from pivot {where} and confirmed_at is null", params)  # noqa: S608
                cur.executemany(_UPSERT_PIVOT, rows)
            cur.execute(_UPSERT_STATE, _state_params(instrument_id, tf, sensitivity, write.stored))


class PostgresPivotStore:
    """`PivotStore` on Postgres. The pool is looked up lazily, so integration tests can pass
    their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    @contextmanager
    def session(self, instrument_id: int) -> Iterator[_PgPivotSession]:
        with self._pool().connection() as conn, conn.transaction():
            conn.execute(_EXACT_FLOATS)
            conn.execute(
                "select pg_advisory_xact_lock(%s::int, %s::int)",
                [SWING_LOCK_NAMESPACE, instrument_id],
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
        with self._pool().connection() as conn, conn.transaction():
            conn.execute(_EXACT_FLOATS)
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

    def load(self, instrument_id: int, tf: Timeframe) -> dict[Sensitivity, StoredLevel]:
        return {
            sens: level
            for (i, t, sens), level in self._store.states.items()
            if (i, t) == (instrument_id, tf)
        }

    def save(self, instrument_id: int, tf: Timeframe, write: LevelWrite) -> None:
        key = (instrument_id, tf, write.sensitivity)
        rows = self._store.pivots.setdefault(key, {})
        if write.replace_all:
            rows.clear()
        else:
            for ts in [ts for ts, p in rows.items() if p.confirmed_at is None]:
                del rows[ts]
        for p in (*write.pivots, *([write.provisional] if write.provisional else [])):
            rows[p.ts] = p
        self._store.states[key] = write.stored


class MemoryPivotStore:
    """`PivotStore` in memory, mirroring the SQL of `PostgresPivotStore`."""

    def __init__(self) -> None:
        self.pivots: dict[tuple[int, Timeframe, Sensitivity], dict[datetime, Pivot]] = {}
        self.states: dict[tuple[int, Timeframe, Sensitivity], StoredLevel] = {}
        self.locks: list[int] = []

    @contextmanager
    def session(self, instrument_id: int) -> Iterator[_MemorySession]:
        self.locks.append(instrument_id)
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
