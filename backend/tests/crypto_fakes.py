"""Fakes for the crypto market-data tests: an exchange over in-memory bars, a ccxt stub, and
in-memory perp and progress stores."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl

from swellchart.data.backfill import Progress
from swellchart.data.exchanges import (
    FeedUnavailable,
    FundingRate,
    Paging,
    PerpQuote,
)
from swellchart.data.perps import PerpFacts, StoredQuote
from swellchart.data.timeframes import DURATION
from swellchart.domain import Timeframe
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP, RiskTier

NOW = datetime(2026, 12, 21, 10, 15, 5, tzinfo=UTC)


class FakeExchange:
    """`ExchangeClient` over one in-memory candle frame (it may include the forming bar)."""

    def __init__(
        self,
        bars: pl.DataFrame,
        *,
        tf: Timeframe = Timeframe.M1,
        paging: Paging = "after",
        venue: str = "fake",
        funding: Sequence[FundingRate] = (),
        quote: PerpQuote | None = None,
        tiers: Sequence[RiskTier] = (),
    ) -> None:
        self.venue = venue
        self.bars = bars.sort("ts_open")
        self.tf = tf
        self.paging = paging
        self.funding = sorted(funding, key=lambda r: r.ts)
        self.quote = quote
        self.tiers = list(tiers)
        self.requests: list[tuple[str, datetime, int]] = []
        self.funding_requests: list[tuple[datetime, int]] = []
        self.hidden_once: set[datetime] = set()
        self.failures = 0
        self.fail_after: int | None = None
        self.calls = 0

    def _check(self) -> None:
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise FeedUnavailable(f"{self.venue}: down")
        if self.failures > 0:
            self.failures -= 1
            raise FeedUnavailable(f"{self.venue}: down")

    def add(self, bars: pl.DataFrame) -> None:
        self.bars = pl.concat([self.bars, bars]).unique("ts_open", keep="last").sort("ts_open")

    def fetch_ohlcv(self, symbol: str, tf: Timeframe, since: datetime, limit: int) -> pl.DataFrame:
        self._check()
        self.requests.append((symbol, since, limit))
        step = DURATION[self.tf]
        if self.paging == "after":
            out = self.bars.filter(pl.col("ts_open") >= since).head(limit)
        else:
            out = self.bars.filter(
                (pl.col("ts_open") >= since) & (pl.col("ts_open") < since + limit * step)
            )
        shown = [t for t in out["ts_open"].to_list() if t in self.hidden_once]
        if shown:
            self.hidden_once -= set(shown)
            out = out.filter(~pl.col("ts_open").is_in(shown))
        return out.select("ts_open", "o", "h", "l", "c", "v")

    def fetch_funding_history(self, symbol: str, until: datetime, limit: int) -> list[FundingRate]:
        self._check()
        self.funding_requests.append((until, limit))
        return [r for r in self.funding if r.ts <= until][-limit:]

    def fetch_perp_quote(self, symbol: str) -> PerpQuote:
        self._check()
        if self.quote is None:
            raise FeedUnavailable("no quote")
        return self.quote

    def fetch_risk_tiers(self, symbol: str) -> list[RiskTier]:
        self._check()
        return list(self.tiers)


def funding_series(start: datetime, n: int, *, hours: int = 8, rate: float = 0.0001) -> list[Any]:
    return [FundingRate(start + timedelta(hours=hours * i), rate) for i in range(n)]


def bybit_tiers() -> list[RiskTier]:
    return list(BYBIT_BTCUSDT_PERP.risk_tiers)


def quote(mark: float = 100_000.0, funding: float = 0.0001, **kwargs: Any) -> PerpQuote:
    base = PerpQuote(mark, mark - 10, funding, None, 8.0, None)
    return replace(base, **kwargs)


class StubCcxt:
    """A duck-typed ccxt exchange with canned return values and a call log."""

    def __init__(self, exchange_id: str = "bybit") -> None:
        self.id = exchange_id
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.ohlcv: list[list[Any]] = []
        self.funding_history: list[dict[str, Any]] = []
        self.funding_rate: dict[str, Any] = {}
        self.leverage_tiers: list[dict[str, Any]] = []
        self.error: Exception | None = None

    def _call(self, name: str, *args: Any) -> None:
        self.calls.append((name, args))
        if self.error is not None:
            raise self.error

    def fetch_ohlcv(self, symbol: str, timeframe: str, since: int, limit: int) -> list[list[Any]]:
        self._call("fetch_ohlcv", symbol, timeframe, since, limit)
        return self.ohlcv

    def fetch_funding_rate_history(
        self, symbol: str, since: Any, limit: int, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        self._call("fetch_funding_rate_history", symbol, since, limit, params)
        return self.funding_history

    def fetch_funding_rate(self, symbol: str) -> dict[str, Any]:
        self._call("fetch_funding_rate", symbol)
        return self.funding_rate

    def fetch_market_leverage_tiers(self, symbol: str) -> list[dict[str, Any]]:
        self._call("fetch_market_leverage_tiers", symbol)
        return self.leverage_tiers


@dataclass
class MemoryPerpStore:
    quotes: dict[int, StoredQuote] = field(default_factory=dict)
    funding: dict[int, dict[datetime, float]] = field(default_factory=dict)
    tiers: dict[int, tuple[RiskTier, ...]] = field(default_factory=dict)
    tiers_fetched: dict[int, datetime] = field(default_factory=dict)
    keys: dict[str, int] = field(default_factory=dict)

    def perp_facts(self, key: str) -> PerpFacts:
        i = self.keys[key]
        return PerpFacts(self.tiers.get(i, ()), self.quotes.get(i))

    def upsert_quote(self, instrument_id: int, quote: PerpQuote, fetched_at: datetime) -> None:
        self.quotes[instrument_id] = StoredQuote(quote, fetched_at)

    def upsert_funding(self, instrument_id: int, rates: Sequence[FundingRate]) -> int:
        book = self.funding.setdefault(instrument_id, {})
        for r in rates:
            book[r.ts] = r.rate
        return len(rates)

    def funding_history(
        self, instrument_id: int, start: datetime, end: datetime
    ) -> list[FundingRate]:
        book = self.funding.get(instrument_id, {})
        return [FundingRate(t, book[t]) for t in sorted(book) if start <= t < end]

    def risk_tiers(self, instrument_id: int) -> tuple[RiskTier, ...]:
        return self.tiers.get(instrument_id, ())

    def replace_risk_tiers(
        self, instrument_id: int, tiers: Sequence[RiskTier], fetched_at: datetime
    ) -> bool:
        self.tiers_fetched[instrument_id] = fetched_at
        if self.tiers.get(instrument_id) == tuple(tiers):
            return False
        self.tiers[instrument_id] = tuple(tiers)
        return True


class MemoryProgressStore:
    def __init__(self) -> None:
        self.rows: dict[tuple[int, Timeframe], Progress] = {}

    def progress(self, instrument_id: int, tf: Timeframe) -> Progress | None:
        return self.rows.get((instrument_id, tf))

    def save_progress(
        self,
        instrument_id: int,
        tf: Timeframe,
        start_at: datetime,
        done_until: datetime,
        now: datetime,
    ) -> None:
        self.rows[(instrument_id, tf)] = Progress(instrument_id, tf, start_at, done_until, now)

    def all_progress(self) -> list[Progress]:
        return list(self.rows.values())
