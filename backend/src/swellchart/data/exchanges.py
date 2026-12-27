"""The exchange interface, the crypto sources and pagination (spec: Data layer › Sources).

`ExchangeClient` is what feeds and backfills need from a venue. `ccxt_client` implements it on
public endpoints (no keys); tests use fakes. Nothing here imports ccxt.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

import polars as pl

from swellchart.data.frame import conform, empty_candles
from swellchart.data.timeframes import DURATION, bucket_start
from swellchart.domain import Timeframe
from swellchart.planner.exchange import RiskTier

log = logging.getLogger(__name__)


class FeedError(Exception):
    """The exchange answered with an error."""


class FeedUnavailable(FeedError):  # noqa: N818
    """Transient: network, timeout, rate limit, maintenance, region block. Try again later."""


@dataclass(frozen=True, slots=True)
class FundingRate:
    ts: datetime  # settlement time, aware UTC
    rate: float  # per funding interval; positive: longs pay shorts


@dataclass(frozen=True, slots=True)
class PerpQuote:
    mark_price: float
    index_price: float | None
    funding_rate: float  # current rate, applied at the next settlement
    next_funding_at: datetime | None
    funding_interval_hours: float | None
    ts: datetime | None  # the exchange's snapshot time


class ExchangeClient(Protocol):
    venue: str

    def fetch_ohlcv(self, symbol: str, tf: Timeframe, since: datetime, limit: int) -> pl.DataFrame:
        """Bars with ts_open >= since, oldest first; columns ts_open (Datetime us UTC), o, h, l, c,
        v. The bar still forming may be included."""
        ...

    def fetch_funding_history(self, symbol: str, until: datetime, limit: int) -> list[FundingRate]:
        """The newest `limit` settlements at or before `until`, oldest first."""
        ...

    def fetch_perp_quote(self, symbol: str) -> PerpQuote: ...

    def fetch_risk_tiers(self, symbol: str) -> list[RiskTier]:
        """Lowest limit first."""
        ...


# "after":  the venue returns the first `limit` bars at or after `since`, skipping gaps (Binance,
#           Bybit).
# "window": the venue returns the bars in [since, since + limit x bar) (Bitstamp; ccxt sets end so).
Paging = Literal["after", "window"]


@dataclass(frozen=True, slots=True)
class CryptoSource:
    key: str  # instrument key
    venue: str  # ccxt exchange id
    symbol: str  # ccxt unified symbol
    tf: Timeframe  # the stored base series
    history_start: datetime  # the venue's first bar
    page_limit: int = 1000  # bars per request; never above the venue's maximum
    paging: Paging = "after"
    live: bool = True  # polled every minute by the worker
    perp: bool = False  # funding, mark price and risk tiers are fetched (needs a PerpSpec)

    @property
    def chunk(self) -> timedelta:
        """One backfill step: a week of 1m bars, 52 weeks of daily bars (multiples of 7 days, so
        steps after the first start on Monday 00:00 UTC)."""
        return timedelta(days=7) if self.tf is Timeframe.M1 else timedelta(days=364)


# Backfill order: Bitcoin first (Bitstamp, Binance, Bybit), then ether (Binance, Bybit).
CRYPTO_SOURCES: tuple[CryptoSource, ...] = (
    CryptoSource(
        "BTCUSD@bitstamp-spot",
        "bitstamp",
        "BTC/USD",
        Timeframe.D1,
        datetime(2011, 8, 18, tzinfo=UTC),
        paging="window",
        live=False,
    ),
    CryptoSource(
        "BTCUSDT@binance-spot",
        "binance",
        "BTC/USDT",
        Timeframe.M1,
        datetime(2017, 8, 17, 4, 0, tzinfo=UTC),
    ),
    CryptoSource(
        "BTCUSDT@bybit-perp",
        "bybit",
        "BTC/USDT:USDT",
        Timeframe.M1,
        datetime(2020, 3, 25, 10, 36, tzinfo=UTC),
        perp=True,
    ),
    CryptoSource(
        "ETHUSDT@binance-spot",
        "binance",
        "ETH/USDT",
        Timeframe.M1,
        datetime(2017, 8, 17, 4, 0, tzinfo=UTC),
    ),
    # Candles only: no trade is planned on it, so no funding, mark price or risk tiers.
    CryptoSource(
        "ETHUSDT@bybit-perp",
        "bybit",
        "ETH/USDT:USDT",
        Timeframe.M1,
        datetime(2021, 3, 15, tzinfo=UTC),
    ),
)


def source_for(key: str) -> CryptoSource:
    for source in CRYPTO_SOURCES:
        if source.key == key:
            return source
    raise KeyError(f"No crypto source for {key!r}")


def fetch_bars(
    client: ExchangeClient,
    source: CryptoSource,
    start: datetime,
    end: datetime,
    *,
    now: datetime,
) -> Iterator[pl.DataFrame]:
    """The closed bars with start <= ts_open < end, one page at a time, oldest first."""
    step = DURATION[source.tf]
    end = min(end, bucket_start(now, source.tf))  # closed bars only
    since = start
    while since < end:
        limit = max(1, min(source.page_limit, math.ceil((end - since) / step)))
        raw = client.fetch_ohlcv(source.symbol, source.tf, since, limit)
        page = raw.filter((pl.col("ts_open") >= since) & (pl.col("ts_open") < end))
        if not page.is_empty():
            yield page
        if source.paging == "window":
            since += limit * step  # empty windows (before the listing) continue
            continue
        if raw.is_empty():
            return
        last = raw["ts_open"].max()
        if not isinstance(last, datetime):
            raise FeedError(f"{source.key}: unreadable bar times")
        if last < since:
            raise FeedError(f"{source.key}: no progress past {since.isoformat()}")
        since = last + step


def bars_between(
    client: ExchangeClient,
    source: CryptoSource,
    start: datetime,
    end: datetime,
    *,
    now: datetime,
) -> pl.DataFrame:
    """The closed bars of [start, end) as one conformed candle frame (empty when there are none)."""
    pages = list(fetch_bars(client, source, start, end, now=now))
    if not pages:
        return empty_candles()
    return conform(pl.concat(pages))


class RetryingClient:
    """Retries transient errors with backoff. Backfills and the CLI use it; live jobs do not:
    the poll retries within its minute itself (`CryptoFeed.poll`), and the next run retries the
    others."""

    def __init__(
        self,
        client: ExchangeClient,
        *,
        attempts: int = 5,
        first_delay: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self._attempts = attempts
        self._first_delay = first_delay
        self._sleep = sleep
        self.venue = client.venue

    def _retry[T](self, name: str, call: Callable[[], T]) -> T:
        delay = self._first_delay
        for attempt in range(1, self._attempts + 1):
            try:
                return call()
            except FeedUnavailable as exc:
                if attempt == self._attempts:
                    raise
                log.warning(
                    "%s %s: %s; retrying in %.0f s (%d/%d)",
                    self.venue,
                    name,
                    exc,
                    delay,
                    attempt,
                    self._attempts,
                )
                self._sleep(delay)
                delay *= 2
        raise AssertionError("unreachable")  # pragma: no cover

    def fetch_ohlcv(self, symbol: str, tf: Timeframe, since: datetime, limit: int) -> pl.DataFrame:
        return self._retry(
            "fetch_ohlcv", lambda: self._client.fetch_ohlcv(symbol, tf, since, limit)
        )

    def fetch_funding_history(self, symbol: str, until: datetime, limit: int) -> list[FundingRate]:
        return self._retry(
            "fetch_funding_history",
            lambda: self._client.fetch_funding_history(symbol, until, limit),
        )

    def fetch_perp_quote(self, symbol: str) -> PerpQuote:
        return self._retry("fetch_perp_quote", lambda: self._client.fetch_perp_quote(symbol))

    def fetch_risk_tiers(self, symbol: str) -> list[RiskTier]:
        return self._retry("fetch_risk_tiers", lambda: self._client.fetch_risk_tiers(symbol))
