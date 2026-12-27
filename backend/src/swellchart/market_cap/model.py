"""What the market cap is made of (#142). A sample is one reading of the source, stamped with the
time it was read: the answer has no time of its own. Samples are not traded prices."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from swellchart.domain import MarketCapError, MarketCapSource

SOURCE = MarketCapSource.COINLORE
# The credit the source asks for.
SOURCE_NAMES = {MarketCapSource.COINLORE: ("CoinLore", "https://www.coinlore.com")}


@dataclass(frozen=True, slots=True, order=True)
class Sample:
    ts: datetime  # UTC, when it was read
    total_usd: float
    btc_percent: float  # Bitcoin's share of the total, 0 to 100
    eth_percent: float


@dataclass(frozen=True, slots=True)
class Memory:
    """What the checks need from the readings before, kept in the database so that a restart of
    the worker changes nothing."""

    held: tuple[Sample, ...] = ()  # a jump waiting to be confirmed, oldest first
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
    btc_percent: float  # of the last sample
    eth_percent: float


class SourceError(Exception):
    def __init__(self, kind: MarketCapError, detail: str) -> None:
        super().__init__(f"{kind.value}: {detail}")
        self.kind = kind
        self.detail = detail
