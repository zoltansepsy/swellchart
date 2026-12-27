"""Where the market cap samples are stored (#142; spec: Core tables > market_cap_sample,
market_cap_source). Shared: no method takes a member. Every series is one source, so two sources
are never mixed. Nothing is deleted: a sample not taken or lost cannot be had again.
`MemoryMarketCapStore` mirrors `PostgresMarketCapStore` for tests.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Protocol

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.data.timeframes import DURATION, bucket_start
from swellchart.db import exact_connection, get_pool
from swellchart.domain import MarketCapError, MarketCapSource, Timeframe
from swellchart.market_cap.model import Memory, Period, Sample, SourceState

# A Monday, so that a week starts on Monday as the candles do.
_ORIGIN = datetime(2001, 1, 1, tzinfo=UTC)


class MarketCapStore(Protocol):
    def state(self, source: MarketCapSource) -> SourceState | None: ...

    def last(self, source: MarketCapSource) -> Sample | None: ...

    def first_ts(self, source: MarketCapSource) -> datetime | None:
        """Since when it is collected."""
        ...

    def save(
        self, source: MarketCapSource, at: datetime, samples: Sequence[Sample], memory: Memory
    ) -> None:
        """A successful read: the samples to keep (none, while one is held) and the memory."""
        ...

    def save_failure(self, source: MarketCapSource, at: datetime, error: MarketCapError) -> None:
        """What the checks remember stays as it was."""
        ...

    def periods(
        self,
        source: MarketCapSource,
        tf: Timeframe,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> list[Period]:
        """The newest `limit` periods with start <= their start < end that have a sample,
        oldest first."""
        ...


def _first_start_from(ts: datetime, tf: Timeframe) -> datetime:
    """The first period start at or after `ts`: a sample belongs to a period starting at or after
    `ts` exactly if it is not before this."""
    opened = bucket_start(ts, tf)
    return opened if opened == ts else opened + DURATION[tf]


class PostgresMarketCapStore:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def state(self, source: MarketCapSource) -> SourceState | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select tried_at, read_at, error, seen_total, changed_at, held "
                "from market_cap_source where source = %s",
                [source.value],
            ).fetchone()
        if row is None:
            return None
        tried_at, read_at, error, seen_total, changed_at, held = row
        waiting = tuple(
            Sample(datetime.fromisoformat(h["ts"]), h["total"], h["btc"], h["eth"]) for h in held
        )
        return SourceState(
            tried_at,
            read_at,
            None if error is None else MarketCapError(error),
            Memory(waiting, seen_total, changed_at),
        )

    def last(self, source: MarketCapSource) -> Sample | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select ts, total_usd, btc_percent, eth_percent from market_cap_sample "
                "where source = %s order by ts desc limit 1",
                [source.value],
            ).fetchone()
        return None if row is None else Sample(*row)

    def first_ts(self, source: MarketCapSource) -> datetime | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select ts from market_cap_sample where source = %s order by ts limit 1",
                [source.value],
            ).fetchone()
        return None if row is None else row[0]

    def save(
        self, source: MarketCapSource, at: datetime, samples: Sequence[Sample], memory: Memory
    ) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            for s in samples:
                conn.execute(
                    "insert into market_cap_sample "
                    "(source, ts, total_usd, btc_percent, eth_percent) "
                    "values (%s, %s, %s, %s, %s) on conflict (source, ts) do nothing",
                    [source.value, s.ts, s.total_usd, s.btc_percent, s.eth_percent],
                )
            conn.execute(
                "insert into market_cap_source "
                "(source, tried_at, read_at, seen_total, changed_at, held) "
                "values (%s, %s, %s, %s, %s, %s) on conflict (source) do update "
                "set tried_at = excluded.tried_at, read_at = excluded.read_at, error = null, "
                "seen_total = excluded.seen_total, changed_at = excluded.changed_at, "
                "held = excluded.held",
                [source.value, at, at, memory.seen_total, memory.changed_at, _json(memory)],
            )

    def save_failure(self, source: MarketCapSource, at: datetime, error: MarketCapError) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into market_cap_source (source, tried_at, error) "
                "values (%s, %s, %s) on conflict (source) do update "
                "set tried_at = excluded.tried_at, error = excluded.error",
                [source.value, at, error.value],
            )

    def periods(
        self,
        source: MarketCapSource,
        tf: Timeframe,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> list[Period]:
        low = None if start is None else _first_start_from(start, tf)
        high = None if end is None else _first_start_from(end, tf)
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select date_bin(%(width)s, ts, %(origin)s) as opened, "
                "(array_agg(total_usd order by ts desc))[1], min(total_usd), max(total_usd), "
                "count(*), (array_agg(btc_percent order by ts desc))[1], "
                "(array_agg(eth_percent order by ts desc))[1] "
                "from market_cap_sample where source = %(source)s "
                "and ts >= coalesce(%(low)s::timestamptz, '-infinity') "
                "and ts < coalesce(%(high)s::timestamptz, 'infinity') "
                "group by opened order by opened desc limit %(limit)s",
                {
                    "width": DURATION[tf],
                    "origin": _ORIGIN,
                    "source": source.value,
                    "low": low,
                    "high": high,
                    "limit": limit,
                },
            ).fetchall()
        return [Period(*row) for row in reversed(rows)]


def _json(memory: Memory) -> Jsonb:
    return Jsonb(
        [
            {
                "ts": s.ts.isoformat(),
                "total": s.total_usd,
                "btc": s.btc_percent,
                "eth": s.eth_percent,
            }
            for s in memory.held
        ]
    )


class MemoryMarketCapStore:
    def __init__(self) -> None:
        self._samples: dict[MarketCapSource, dict[datetime, Sample]] = {}
        self._states: dict[MarketCapSource, SourceState] = {}
        self._lock = threading.Lock()

    def state(self, source: MarketCapSource) -> SourceState | None:
        with self._lock:
            return self._states.get(source)

    def last(self, source: MarketCapSource) -> Sample | None:
        with self._lock:
            held = self._samples.get(source, {})
            return held[max(held)] if held else None

    def first_ts(self, source: MarketCapSource) -> datetime | None:
        with self._lock:
            return min(self._samples.get(source, {}), default=None)

    def save(
        self, source: MarketCapSource, at: datetime, samples: Sequence[Sample], memory: Memory
    ) -> None:
        with self._lock:
            held = self._samples.setdefault(source, {})
            for s in samples:
                held.setdefault(s.ts, s)
            self._states[source] = SourceState(at, at, None, memory)

    def save_failure(self, source: MarketCapSource, at: datetime, error: MarketCapError) -> None:
        with self._lock:
            before = self._states.get(source) or SourceState(at, None, error)
            self._states[source] = SourceState(at, before.read_at, error, before.memory)

    def periods(
        self,
        source: MarketCapSource,
        tf: Timeframe,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> list[Period]:
        with self._lock:
            samples = sorted(self._samples.get(source, {}).values())
        by_start: dict[datetime, list[Sample]] = {}
        for s in samples:
            opened = bucket_start(s.ts, tf)
            if (start is None or opened >= start) and (end is None or opened < end):
                by_start.setdefault(opened, []).append(s)
        out = [
            Period(
                opened,
                group[-1].total_usd,
                min(s.total_usd for s in group),
                max(s.total_usd for s in group),
                len(group),
                group[-1].btc_percent,
                group[-1].eth_percent,
            )
            for opened, group in by_start.items()
        ]
        return out[-limit:]


def get_market_cap_store() -> MarketCapStore:
    return PostgresMarketCapStore()
