# ruff: noqa: S608
# The f-strings below splice in only module constants (column lists); every value goes through
# query parameters.
"""Where the trend filter's days are stored (#112; spec: Core tables > trend_filter_day).

`save` replaces an instrument's whole history in one transaction and writes only the rows that
differ, so computing it again is idempotent. In the same transaction it adds a `trend_filter`
event when a later day changes the limit users last saw (`trend.text.change`). The first fill
announces nothing. `MemoryTrendStore` mirrors it for tests.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from psycopg import Connection
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.db import exact_connection, get_pool
from swellchart.trend.model import TrendDay, TrendHistory, TrendRun, closed_at
from swellchart.trend.text import change

# pg_advisory_xact_lock(TREND_LOCK_NAMESPACE, instrument): two workers during a deploy must not
# announce the same change twice.
TREND_LOCK_NAMESPACE = 112


@dataclass(frozen=True, slots=True)
class Saved:
    written: int
    removed: int
    announced: bool


class TrendStore(Protocol):
    def latest(self, instrument_id: int) -> TrendDay | None: ...

    def history(self, instrument_id: int) -> TrendHistory: ...

    def save(self, instrument_id: int, days: Sequence[TrendDay], band: float) -> Saved:
        """Makes `days` (oldest first) the instrument's whole history. Does nothing when they end
        before the newest stored day: that save was computed from older candles."""
        ...


# Postgres ---------------------------------------------------------------------------------------

_COLUMNS = "day, close, votes_up, score, volatility, wanted, size_limit"
_VALUES = ("close", "votes_up", "score", "volatility", "wanted", "size_limit")
_UPSERT = (
    f"insert into trend_filter_day as t (instrument_id, {_COLUMNS}) "
    "select %s, * from unnest(%s::date[], %s::float8[], %s::smallint[], %s::float8[], "
    "%s::float8[], %s::float8[], %s::float8[]) "
    "on conflict (instrument_id, day) do update set "
    + ", ".join(f"{c} = excluded.{c}" for c in _VALUES)
    + " where ("
    + ", ".join(f"t.{c}" for c in _VALUES)
    + ") is distinct from ("
    + ", ".join(f"excluded.{c}" for c in _VALUES)
    + ")"
)
# The first day of each run of equal score and limit, and the newest day.
_RUNS = (
    "select day, score, size_limit, newest from ("
    "select day, score, size_limit, lag(score) over w as previous_score, "
    "lag(size_limit) over w as previous_limit, max(day) over () as newest "
    "from trend_filter_day where instrument_id = %s window w as (order by day)) d "
    "where score is distinct from previous_score or size_limit is distinct from previous_limit "
    "order by day"
)


def _latest(conn: Connection[Any], instrument_id: int) -> TrendDay | None:
    row = conn.execute(
        f"select {_COLUMNS} from trend_filter_day where instrument_id = %s "
        "order by day desc limit 1",
        [instrument_id],
    ).fetchone()
    return None if row is None else TrendDay(*row)


class PostgresTrendStore:
    """`TrendStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def latest(self, instrument_id: int) -> TrendDay | None:
        with exact_connection(self._pool()) as conn:
            return _latest(conn, instrument_id)

    def history(self, instrument_id: int) -> TrendHistory:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(_RUNS, [instrument_id]).fetchall()
        if not rows:
            return TrendHistory(None, ())
        runs = tuple(TrendRun(closed_at(day), score, limit) for day, score, limit, _ in rows)
        return TrendHistory(closed_at(rows[0][3]), runs)

    def save(self, instrument_id: int, days: Sequence[TrendDay], band: float) -> Saved:
        dates = [d.day for d in days]
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute(
                "select pg_advisory_xact_lock(%s::int, %s::int)",
                [TREND_LOCK_NAMESPACE, instrument_id],
            )
            before = _latest(conn, instrument_id)
            if before and days and days[-1].day < before.day:
                return Saved(0, 0, False)
            written = conn.execute(
                _UPSERT,
                [
                    instrument_id,
                    dates,
                    [d.close for d in days],
                    [d.votes_up for d in days],
                    [d.score for d in days],
                    [d.volatility for d in days],
                    [d.wanted for d in days],
                    [d.size_limit for d in days],
                ],
            ).rowcount
            removed = conn.execute(
                "delete from trend_filter_day where instrument_id = %s and day <> all(%s::date[])",
                [instrument_id, dates],
            ).rowcount
            payload = change(before, days[-1], band) if before and days else None
            if payload is not None:
                conn.execute(
                    "insert into event (type, ref_id, user_id, payload) "
                    "values ('trend_filter', %s, null, %s)",
                    [payload["instrument"], Jsonb(payload)],
                )
        return Saved(written, removed, payload is not None)


def get_trend_store() -> TrendStore:
    return PostgresTrendStore()


# Memory -----------------------------------------------------------------------------------------


class MemoryTrendStore:
    def __init__(self) -> None:
        self.days: dict[int, list[TrendDay]] = {}
        self.events: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def latest(self, instrument_id: int) -> TrendDay | None:
        days = self.days.get(instrument_id)
        return days[-1] if days else None

    def history(self, instrument_id: int) -> TrendHistory:
        days = self.days.get(instrument_id, [])
        runs: list[TrendRun] = []
        for d in days:
            if not runs or (runs[-1].score, runs[-1].size_limit) != (d.score, d.size_limit):
                runs.append(TrendRun(d.known_at, d.score, d.size_limit))
        return TrendHistory(days[-1].known_at if days else None, tuple(runs))

    def save(self, instrument_id: int, days: Sequence[TrendDay], band: float) -> Saved:
        with self._lock:
            before = self.latest(instrument_id)
            if before and days and days[-1].day < before.day:
                return Saved(0, 0, False)
            old = {d.day: d for d in self.days.get(instrument_id, [])}
            written = sum(old.get(d.day) != d for d in days)
            removed = len(old.keys() - {d.day for d in days})
            self.days[instrument_id] = list(days)
            payload = change(before, days[-1], band) if before and days else None
            if payload is not None:
                self.events.append(payload)
        return Saved(written, removed, payload is not None)
