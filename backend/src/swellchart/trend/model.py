"""The trend filter's records (#112; spec: Trend filter)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

# The daily closes the filter reads.
SERIES_KEY = "BTCUSD@bitstamp-spot"
VOTES = 4  # one per look-back


def closed_at(day: date) -> datetime:
    """When the candle of a UTC day had closed: 00:00 UTC of the next day."""
    return datetime.combine(day, time(), UTC) + timedelta(days=1)


@dataclass(frozen=True, slots=True)
class DailyClose:
    ts_open: datetime  # aware UTC
    close: float


@dataclass(frozen=True, slots=True)
class TrendDay:
    day: date  # the UTC day the candle opened
    close: float
    votes_up: int  # 0..4: earlier closes below this one
    score: float  # 0..1
    volatility: float  # a year, as a fraction
    wanted: float  # score x scale, before the no-flicker rule
    size_limit: float  # published

    @property
    def known_at(self) -> datetime:
        return closed_at(self.day)


@dataclass(frozen=True, slots=True)
class TrendRun:
    """Days in a row with the same score and limit."""

    known_from: datetime
    score: float
    size_limit: float


@dataclass(frozen=True, slots=True)
class TrendHistory:
    through: datetime | None  # `known_at` of the newest day
    runs: tuple[TrendRun, ...]  # oldest first
