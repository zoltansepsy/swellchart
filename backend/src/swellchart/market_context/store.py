"""Where the hourly market readings are stored (#113; spec: Core tables > market_metric,
market_metric_source). Shared: no method takes a member. A series is a metric and its source, so
two exchanges never share one. Nothing is deleted: the record of what a source said at the time
cannot all be read back from it later. So every read of the points is bounded in time or to one row.
`MemoryMarketStore` mirrors `PostgresMarketStore` for tests.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from psycopg_pool import ConnectionPool

from swellchart.db import exact_connection, get_pool
from swellchart.domain import ContextSourceError
from swellchart.market_context.model import Point, SeriesKey, SeriesState


class MarketStore(Protocol):
    def points(self, key: SeriesKey, start: datetime) -> list[Point]:
        """ts >= start, oldest first."""
        ...

    def latest(self, key: SeriesKey, until: datetime) -> Point | None:
        """The newest point with ts <= until."""
        ...

    def save(self, key: SeriesKey, points: Sequence[Point], at: datetime) -> None:
        """A successful read: its points, a later value replacing an earlier one. A value read
        again keeps the time it was first stored; a changed one takes `at`."""
        ...

    def save_failure(self, key: SeriesKey, error: ContextSourceError, at: datetime) -> None: ...

    def fetched_at(self, key: SeriesKey, ts: datetime) -> datetime | None:
        """When the value now stored for `ts` was first stored."""
        ...

    def state(self, key: SeriesKey) -> SeriesState | None: ...


class PostgresMarketStore:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def points(self, key: SeriesKey, start: datetime) -> list[Point]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select ts, value from market_metric "
                "where metric = %s and source = %s and ts >= %s order by ts",
                [key.metric.value, key.source.value, start],
            ).fetchall()
        return [Point(ts, value) for ts, value in rows]

    def latest(self, key: SeriesKey, until: datetime) -> Point | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select ts, value from market_metric "
                "where metric = %s and source = %s and ts <= %s order by ts desc limit 1",
                [key.metric.value, key.source.value, until],
            ).fetchone()
        return None if row is None else Point(row[0], row[1])

    def save(self, key: SeriesKey, points: Sequence[Point], at: datetime) -> None:
        by_time = {p.ts: p.value for p in points}
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute(
                "insert into market_metric (metric, source, ts, value, fetched_at) "
                "select %s, %s, t, v, %s from unnest(%s::timestamptz[], %s::float8[]) as u(t, v) "
                "on conflict (metric, source, ts) do update "
                "set value = excluded.value, fetched_at = excluded.fetched_at "
                "where market_metric.value is distinct from excluded.value",
                [key.metric.value, key.source.value, at, list(by_time), list(by_time.values())],
            )
            conn.execute(
                "insert into market_metric_source (metric, source, tried_at, read_at) "
                "values (%s, %s, %s, %s) on conflict (metric, source) do update "
                "set tried_at = excluded.tried_at, read_at = excluded.read_at, error = null",
                [key.metric.value, key.source.value, at, at],
            )

    def save_failure(self, key: SeriesKey, error: ContextSourceError, at: datetime) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into market_metric_source (metric, source, tried_at, error) "
                "values (%s, %s, %s, %s) on conflict (metric, source) do update "
                "set tried_at = excluded.tried_at, error = excluded.error",
                [key.metric.value, key.source.value, at, error.value],
            )

    def fetched_at(self, key: SeriesKey, ts: datetime) -> datetime | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select fetched_at from market_metric "
                "where metric = %s and source = %s and ts = %s",
                [key.metric.value, key.source.value, ts],
            ).fetchone()
        return None if row is None else row[0]

    def state(self, key: SeriesKey) -> SeriesState | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select tried_at, read_at, error from market_metric_source "
                "where metric = %s and source = %s",
                [key.metric.value, key.source.value],
            ).fetchone()
        if row is None:
            return None
        tried_at, read_at, error = row
        return SeriesState(tried_at, read_at, None if error is None else ContextSourceError(error))


class MemoryMarketStore:
    def __init__(self) -> None:
        # ts -> (value, when it was first stored)
        self._points: dict[SeriesKey, dict[datetime, tuple[float, datetime]]] = {}
        self._states: dict[SeriesKey, SeriesState] = {}
        self._lock = threading.Lock()

    def points(self, key: SeriesKey, start: datetime) -> list[Point]:
        with self._lock:
            held = self._points.get(key, {})
            return [Point(ts, held[ts][0]) for ts in sorted(held) if ts >= start]

    def latest(self, key: SeriesKey, until: datetime) -> Point | None:
        with self._lock:
            held = self._points.get(key, {})
            ts = max((t for t in held if t <= until), default=None)
            if ts is None:
                return None
            return Point(ts, held[ts][0])

    def save(self, key: SeriesKey, points: Sequence[Point], at: datetime) -> None:
        with self._lock:
            held = self._points.setdefault(key, {})
            for p in {p.ts: p for p in points}.values():
                if p.ts not in held or held[p.ts][0] != p.value:
                    held[p.ts] = (p.value, at)
            self._states[key] = SeriesState(at, at, None)

    def save_failure(self, key: SeriesKey, error: ContextSourceError, at: datetime) -> None:
        with self._lock:
            before = self._states.get(key)
            read_at = None if before is None else before.read_at
            self._states[key] = SeriesState(at, read_at, error)

    def fetched_at(self, key: SeriesKey, ts: datetime) -> datetime | None:
        with self._lock:
            held = self._points.get(key, {}).get(ts)
            return None if held is None else held[1]

    def state(self, key: SeriesKey) -> SeriesState | None:
        with self._lock:
            return self._states.get(key)


def get_market_store() -> MarketStore:
    return PostgresMarketStore()
