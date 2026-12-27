"""Where the market cap samples are stored (#142; spec: Core tables > market_cap_sample,
market_cap_source). Shared: no method takes a member. Every series is one source, so two sources
are never mixed. Nothing is deleted: a source may stop giving what it once gave.
`MemoryMarketCapStore` mirrors `PostgresMarketCapStore` for tests.
"""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Collection, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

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
        """Since when there are samples."""
        ...

    def before(self, source: MarketCapSource, ts: datetime) -> Sample | None:
        """The newest sample older than `ts`."""
        ...

    def samples(self, source: MarketCapSource, start: datetime, end: datetime) -> list[Sample]:
        """start <= ts <= end, oldest first."""
        ...

    def count(self, source: MarketCapSource, start: datetime, end: datetime) -> int:
        """How many samples have start <= ts < end."""
        ...

    def per_year(self, source: MarketCapSource) -> list[tuple[int, int]]:
        """(year in UTC, number of samples), oldest first."""
        ...

    def add(self, source: MarketCapSource, samples: Sequence[Sample]) -> int:
        """Keeps those not stored yet and returns their number. The state of the source stays."""
        ...

    def save(
        self, source: MarketCapSource, at: datetime, samples: Sequence[Sample], memory: Memory
    ) -> None:
        """A successful read: the samples to keep and the memory. A sample already stored for
        the same time is replaced."""
        ...

    def save_failure(self, source: MarketCapSource, at: datetime, error: MarketCapError) -> None:
        """What the checks remember stays as it was."""
        ...

    def around_moves(
        self,
        source: MarketCapSource,
        low: datetime | None,
        *,
        spread: float,
        near: timedelta,
    ) -> list[Sample]:
        """The samples `checks.faulty` needs to judge those from `low` on (all with None), oldest
        first. Without `low`, only those within `near` of an hour whose neighbourhood ranges more
        than `spread`: where the highest and lowest total around a sample are closer than that, it
        cannot be that far off them."""
        ...

    def periods(
        self,
        source: MarketCapSource,
        tf: Timeframe,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
        without: Collection[datetime] = (),
    ) -> list[Period]:
        """The newest `limit` periods with start <= their start < end that have a sample,
        oldest first. The samples at the times in `without` are as if they were not stored."""
        ...


def _first_start_from(ts: datetime, tf: Timeframe) -> datetime:
    """The first period start at or after `ts`: a sample belongs to a period starting at or after
    `ts` exactly if it is not before this."""
    opened = bucket_start(ts, tf)
    return opened if opened == ts else opened + DURATION[tf]


_INSERT = (
    "insert into market_cap_sample (source, ts, total_usd, btc_percent, eth_percent) "
    "select %s, t, v, b, e from "
    "unnest(%s::timestamptz[], %s::float8[], %s::float4[], %s::float4[]) as u(t, v, b, e) "
    "on conflict (source, ts) do "
)
_ADD = _INSERT + "nothing"
_REPLACE = _INSERT + (
    "update set total_usd = excluded.total_usd, btc_percent = excluded.btc_percent, "
    "eth_percent = excluded.eth_percent"
)


def _arrays(source: MarketCapSource, samples: Sequence[Sample]) -> list[object]:
    return [
        source.value,
        [s.ts for s in samples],
        # One type a list, as psycopg wants: a whole number may have come as an int.
        [float(s.total_usd) for s in samples],
        [None if s.btc_percent is None else float(s.btc_percent) for s in samples],
        [None if s.eth_percent is None else float(s.eth_percent) for s in samples],
    ]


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

    def _one(self, query: str, params: list[object]) -> tuple[Any, ...] | None:
        with exact_connection(self._pool()) as conn:
            return conn.execute(query.encode(), params).fetchone()

    def last(self, source: MarketCapSource) -> Sample | None:
        row = self._one(
            "select ts, total_usd, btc_percent, eth_percent from market_cap_sample "
            "where source = %s order by ts desc limit 1",
            [source.value],
        )
        return None if row is None else Sample(*row)

    def before(self, source: MarketCapSource, ts: datetime) -> Sample | None:
        row = self._one(
            "select ts, total_usd, btc_percent, eth_percent from market_cap_sample "
            "where source = %s and ts < %s order by ts desc limit 1",
            [source.value, ts],
        )
        return None if row is None else Sample(*row)

    def first_ts(self, source: MarketCapSource) -> datetime | None:
        row = self._one(
            "select ts from market_cap_sample where source = %s order by ts limit 1",
            [source.value],
        )
        return None if row is None else row[0]

    def samples(self, source: MarketCapSource, start: datetime, end: datetime) -> list[Sample]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select ts, total_usd, btc_percent, eth_percent from market_cap_sample "
                "where source = %s and ts >= %s and ts <= %s order by ts",
                [source.value, start, end],
            ).fetchall()
        return [Sample(*row) for row in rows]

    def count(self, source: MarketCapSource, start: datetime, end: datetime) -> int:
        row = self._one(
            "select count(*) from market_cap_sample where source = %s and ts >= %s and ts < %s",
            [source.value, start, end],
        )
        return 0 if row is None else int(row[0])

    def per_year(self, source: MarketCapSource) -> list[tuple[int, int]]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select extract(year from ts at time zone 'UTC')::int as year, count(*) "
                "from market_cap_sample where source = %s group by year order by year",
                [source.value],
            ).fetchall()
        return [(year, count) for year, count in rows]

    def add(self, source: MarketCapSource, samples: Sequence[Sample]) -> int:
        with exact_connection(self._pool()) as conn:
            return conn.execute(_ADD.encode(), _arrays(source, samples)).rowcount

    def save(
        self, source: MarketCapSource, at: datetime, samples: Sequence[Sample], memory: Memory
    ) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute(_REPLACE.encode(), _arrays(source, samples))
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
        without: Collection[datetime] = (),
    ) -> list[Period]:
        low = None if start is None else _first_start_from(start, tf)
        high = None if end is None else _first_start_from(end, tf)
        first, last = self.first_ts(source), self.last(source)
        if first is None or last is None:
            return []
        # Only the samples the newest `limit` periods need are read: a window of that many periods
        # back from the newest, widened while holes in the line leave it short.
        top = bucket_start(last.ts, tf) + DURATION[tf]
        top = top if high is None else min(top, high)
        span = DURATION[tf] * limit
        while True:
            window = top - span if top - first > span else None
            if low is not None and (window is None or window < low):
                window = low
            found = self._periods(source, tf, window, high, limit, list(without))
            if len(found) >= limit or window is None or window == low:
                return found
            span *= 4

    def around_moves(
        self,
        source: MarketCapSource,
        low: datetime | None,
        *,
        spread: float,
        near: timedelta,
    ) -> list[Sample]:
        # Whole hours reaching `near` to each side; one more, as a sample may sit late in its hour.
        reach = near + timedelta(hours=1)
        with exact_connection(self._pool()) as conn:
            if low is not None:
                # The newest hours are few: reading them all is quicker than looking for moves.
                rows = conn.execute(
                    "select ts, total_usd, btc_percent, eth_percent from market_cap_sample "
                    "where source = %s and ts >= %s order by ts",
                    (source.value, low - reach),
                ).fetchall()
                return [Sample(*row) for row in rows]
            rows = conn.execute(
                "with h as (select date_bin('1 hour', ts, %(origin)s) as hr, "
                "min(total_usd) as low, max(total_usd) as high from market_cap_sample "
                "where source = %(source)s group by hr), "
                "w as (select hr, min(low) over around as low, max(high) over around as high "
                "from h window around as (order by hr "
                "range between %(near)s preceding and %(near)s following)), "
                # The wild hours, widened by `near` and merged, so that no sample comes twice.
                "r as (select range_agg(tstzrange(hr - %(near)s, "
                "hr + interval '1 hour' + %(near)s)) as ranges "
                "from w where high > low * %(factor)s) "
                "select s.ts, s.total_usd, s.btc_percent, s.eth_percent "
                "from r cross join lateral unnest(r.ranges) as u(span) "
                "join market_cap_sample s on s.source = %(source)s "
                "and s.ts >= lower(u.span) and s.ts < upper(u.span) order by s.ts",
                {
                    "source": source.value,
                    "origin": _ORIGIN,
                    "near": near,
                    "factor": 1 + spread,
                },
            ).fetchall()
        return [Sample(*row) for row in rows]

    def _periods(
        self,
        source: MarketCapSource,
        tf: Timeframe,
        low: datetime | None,
        high: datetime | None,
        limit: int,
        without: list[datetime],
    ) -> list[Period]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                # The range first and then the last sample of each, by its key: far cheaper than
                # sorting every sample inside its period.
                "with p as (select date_bin(%(width)s, ts, %(origin)s) as opened, "
                "min(total_usd) as low, max(total_usd) as high, count(*) as samples, "
                "max(ts) as last_ts from market_cap_sample where source = %(source)s "
                "and ts >= coalesce(%(low)s::timestamptz, '-infinity') "
                "and ts < coalesce(%(high)s::timestamptz, 'infinity') "
                "and ts not in (select unnest(%(without)s::timestamptz[])) "
                "group by opened order by opened desc limit %(limit)s) "
                "select p.opened, s.total_usd, p.low, p.high, p.samples, s.btc_percent, "
                "s.eth_percent, p.last_ts from p join market_cap_sample s "
                "on s.source = %(source)s and s.ts = p.last_ts order by p.opened",
                {
                    "width": DURATION[tf],
                    "origin": _ORIGIN,
                    "source": source.value,
                    "low": low,
                    "high": high,
                    "limit": limit,
                    # Only the times that can matter: the list is compared with every sample read.
                    "without": [
                        t
                        for t in without
                        if (low is None or t >= low) and (high is None or t < high)
                    ],
                },
                # Never prepared: after some uses Postgres would plan it once for any values,
                # which is several times slower.
                prepare=False,
            ).fetchall()
        return [Period(*row) for row in rows]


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

    def _all(self, source: MarketCapSource) -> list[Sample]:
        with self._lock:
            return sorted(self._samples.get(source, {}).values())

    def before(self, source: MarketCapSource, ts: datetime) -> Sample | None:
        older = [s for s in self._all(source) if s.ts < ts]
        return older[-1] if older else None

    def samples(self, source: MarketCapSource, start: datetime, end: datetime) -> list[Sample]:
        return [s for s in self._all(source) if start <= s.ts <= end]

    def count(self, source: MarketCapSource, start: datetime, end: datetime) -> int:
        return sum(start <= s.ts < end for s in self._all(source))

    def per_year(self, source: MarketCapSource) -> list[tuple[int, int]]:
        return sorted(Counter(s.ts.astimezone(UTC).year for s in self._all(source)).items())

    def add(self, source: MarketCapSource, samples: Sequence[Sample]) -> int:
        with self._lock:
            held = self._samples.setdefault(source, {})
            before = len(held)
            for s in samples:
                held.setdefault(s.ts, s)
            return len(held) - before

    def save(
        self, source: MarketCapSource, at: datetime, samples: Sequence[Sample], memory: Memory
    ) -> None:
        with self._lock:
            held = self._samples.setdefault(source, {})
            for s in samples:
                held[s.ts] = s
            self._states[source] = SourceState(at, at, None, memory)

    def save_failure(self, source: MarketCapSource, at: datetime, error: MarketCapError) -> None:
        with self._lock:
            before = self._states.get(source) or SourceState(at, None, error)
            self._states[source] = SourceState(at, before.read_at, error, before.memory)

    def around_moves(
        self,
        source: MarketCapSource,
        low: datetime | None,
        *,
        spread: float,
        near: timedelta,
    ) -> list[Sample]:
        # All of them will do: more samples never make the rule wrong.
        reach = near + timedelta(hours=1)
        return [s for s in self._all(source) if low is None or s.ts >= low - reach]

    def periods(
        self,
        source: MarketCapSource,
        tf: Timeframe,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
        without: Collection[datetime] = (),
    ) -> list[Period]:
        samples = [s for s in self._all(source) if s.ts not in without]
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
                group[-1].ts,
            )
            for opened, group in by_start.items()
        ]
        return out[-limit:]


def get_market_cap_store() -> MarketCapStore:
    return PostgresMarketCapStore()
