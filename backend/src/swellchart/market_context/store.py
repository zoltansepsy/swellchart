"""Where the hourly market readings are stored (#113; spec: Core tables > market_metric,
market_metric_source). Shared: no method takes a member. A series is a metric and its source, so
two exchanges never share one. `MemoryMarketStore` mirrors `PostgresMarketStore` for tests.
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
        """A successful read: its points, a later value replacing an earlier one."""
        ...

    def save_failure(self, key: SeriesKey, error: ContextSourceError, at: datetime) -> None: ...

    def state(self, key: SeriesKey) -> SeriesState | None: ...

    def prune(self, before: datetime) -> None:
        """Delete every series' points older than `before`."""
        ...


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
                "set value = excluded.value, fetched_at = excluded.fetched_at",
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

    def prune(self, before: datetime) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute("delete from market_metric where ts < %s", [before])


class MemoryMarketStore:
    def __init__(self) -> None:
        self._points: dict[SeriesKey, dict[datetime, float]] = {}
        self._states: dict[SeriesKey, SeriesState] = {}
        self._lock = threading.Lock()

    def points(self, key: SeriesKey, start: datetime) -> list[Point]:
        with self._lock:
            held = self._points.get(key, {})
            return [Point(ts, held[ts]) for ts in sorted(held) if ts >= start]

    def latest(self, key: SeriesKey, until: datetime) -> Point | None:
        with self._lock:
            held = self._points.get(key, {})
            ts = max((t for t in held if t <= until), default=None)
            if ts is None:
                return None
            return Point(ts, held[ts])

    def save(self, key: SeriesKey, points: Sequence[Point], at: datetime) -> None:
        with self._lock:
            self._points.setdefault(key, {}).update({p.ts: p.value for p in points})
            self._states[key] = SeriesState(at, at, None)

    def save_failure(self, key: SeriesKey, error: ContextSourceError, at: datetime) -> None:
        with self._lock:
            before = self._states.get(key)
            read_at = None if before is None else before.read_at
            self._states[key] = SeriesState(at, read_at, error)

    def state(self, key: SeriesKey) -> SeriesState | None:
        with self._lock:
            return self._states.get(key)

    def prune(self, before: datetime) -> None:
        with self._lock:
            for held in self._points.values():
                for ts in [ts for ts in held if ts < before]:
                    del held[ts]


def get_market_store() -> MarketStore:
    return PostgresMarketStore()
