"""Timeframe buckets (spec: Data layer › Resampling). Everything is UTC: bars start at 00:00 UTC
multiples of their length, and weeks start on Monday at 00:00 UTC."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from swellchart.domain import Timeframe

ORDER: tuple[Timeframe, ...] = (
    Timeframe.M1,
    Timeframe.M15,
    Timeframe.H1,
    Timeframe.H4,
    Timeframe.D1,
    Timeframe.W1,
)

DURATION: dict[Timeframe, timedelta] = {
    Timeframe.M1: timedelta(minutes=1),
    Timeframe.M15: timedelta(minutes=15),
    Timeframe.H1: timedelta(hours=1),
    Timeframe.H4: timedelta(hours=4),
    Timeframe.D1: timedelta(days=1),
    Timeframe.W1: timedelta(days=7),
}

# Polars' "1w" truncates to Monday 00:00.
POLARS_EVERY: dict[Timeframe, str] = {
    Timeframe.M1: "1m",
    Timeframe.M15: "15m",
    Timeframe.H1: "1h",
    Timeframe.H4: "4h",
    Timeframe.D1: "1d",
    Timeframe.W1: "1w",
}

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def higher_timeframes(base: Timeframe) -> list[Timeframe]:
    return list(ORDER[ORDER.index(base) + 1 :])


def bucket_start(ts: datetime, tf: Timeframe) -> datetime:
    if ts.tzinfo is None:
        raise ValueError("ts must be timezone-aware")
    ts = ts.astimezone(UTC)
    if tf is Timeframe.W1:
        day = ts.date()
        monday = day - timedelta(days=day.weekday())
        return datetime(monday.year, monday.month, monday.day, tzinfo=UTC)
    duration = DURATION[tf]
    return _EPOCH + ((ts - _EPOCH) // duration) * duration


def bucket_end(ts: datetime, tf: Timeframe) -> datetime:
    return bucket_start(ts, tf) + DURATION[tf]


@dataclass(frozen=True, slots=True, order=True)
class Bucket:
    start: datetime
    end: datetime
