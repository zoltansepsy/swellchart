"""What the market cap is made of (#142). A sample is what a source said the total was at one
moment. Samples are not traded prices."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from swellchart.domain import MarketCapError, MarketCapSource

# The series shown: it has history and its samples carry their own time.
MAIN = MarketCapSource.COINMARKETCAP
# Collected from now on, in case the main one stops. Its samples carry the time of reading.
SPARE = MarketCapSource.COINLORE
# The credit line of each source.
SOURCE_NAMES = {
    MarketCapSource.COINMARKETCAP: ("CoinMarketCap", "https://coinmarketcap.com"),
    MarketCapSource.COINLORE: ("CoinLore", "https://www.coinlore.com"),
}
STEP = timedelta(minutes=5)  # between two samples


@dataclass(frozen=True, slots=True, order=True)
class Sample:
    ts: datetime  # UTC
    total_usd: float
    btc_percent: float | None  # Bitcoin's share of the total, 0 to 100
    eth_percent: float | None  # a share is None when the source does not know it


@dataclass(frozen=True, slots=True)
class Memory:
    """What the checks need from the readings before, kept in the database so that a restart of
    the worker changes nothing."""

    held: tuple[Sample, ...] = ()  # samples waiting to be judged, oldest first
    seen_total: float | None = None  # the total of the last reading, stored or not
    changed_at: datetime | None = None  # when that total was first read


@dataclass(frozen=True, slots=True)
class SourceState:
    tried_at: datetime
    read_at: datetime | None
    error: MarketCapError | None  # why the last try failed; None: it worked
    memory: Memory = field(default_factory=Memory)


@dataclass(frozen=True, slots=True)
class Period:
    """The samples of one period: the last one, and the range of all of them."""

    ts: datetime  # the period's start
    total_usd: float
    low_usd: float
    high_usd: float
    samples: int
    btc_percent: float | None  # of the last sample
    eth_percent: float | None
    last_ts: datetime  # when the last sample is from


class SourceError(Exception):
    def __init__(self, kind: MarketCapError, detail: str) -> None:
        super().__init__(f"{kind.value}: {detail}")
        self.kind = kind
        self.detail = detail
