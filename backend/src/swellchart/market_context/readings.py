"""What the stored hourly values say, in a word (#113). Pure. A description of the present against
the last 30 days, and nothing about what follows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from statistics import fmean, pstdev

from swellchart.market_context.model import Point
from swellchart.settings import ContextSettings

WINDOW = timedelta(days=30)
# Of the 720 hours of the window: fewer give no word.
MIN_HOURS = 480
# A newest value older than this gives no word.
OLD_AFTER = timedelta(hours=3)
_BLOCK_SECONDS = 4 * 3600


class CrowdWord(StrEnum):
    CROWDED_LONG = "crowded_long"
    NORMAL = "normal"
    CROWDED_SHORT = "crowded_short"


class VolatilityWord(StrEnum):
    CALM = "calm"
    NORMAL = "normal"
    TENSE = "tense"


class Missing(StrEnum):
    """Why there is no word."""

    NEVER_READ = "never_read"  # and no value
    OLD = "old"  # the value is shown with its time
    SHORT_HISTORY = "short_history"


@dataclass(frozen=True, slots=True)
class Reading[Word]:
    value: float | None = None
    at: datetime | None = None
    word: Word | None = None
    missing: Missing | None = None
    mean: float | None = None
    spread: float | None = None  # the population standard deviation


def window(points: Sequence[Point], now: datetime) -> list[Point]:
    """The 30 days up to the newest value that is not after `now`, oldest first."""
    ordered = sorted(p for p in points if p.ts <= now)
    if not ordered:
        return []
    since = ordered[-1].ts - WINDOW
    return [p for p in ordered if p.ts > since]


def history(points: Sequence[Point], now: datetime) -> list[Point]:
    """The last value of each 4-hour block of the window."""
    last = {int(p.ts.timestamp()) // _BLOCK_SECONDS: p for p in window(points, now)}
    return [last[block] for block in sorted(last)]


def _measure(points: Sequence[Point], now: datetime) -> Reading[None]:
    """Everything but the word."""
    held = window(points, now)
    if not held:
        return Reading(missing=Missing.NEVER_READ)
    newest = held[-1]
    values = [p.value for p in held]
    missing = None
    if now - newest.ts > OLD_AFTER:
        missing = Missing.OLD
    elif len({int(p.ts.timestamp()) // 3600 for p in held}) < MIN_HOURS:
        missing = Missing.SHORT_HISTORY
    return Reading(
        value=newest.value,
        at=newest.ts,
        missing=missing,
        mean=fmean(values),
        spread=pstdev(values),
    )


def _worded[Word](m: Reading[None], word: Word | None) -> Reading[Word]:
    return Reading(m.value, m.at, word, m.missing, m.mean, m.spread)


def crowd_reading(
    points: Sequence[Point], now: datetime, settings: ContextSettings
) -> Reading[CrowdWord]:
    """How far the newest ratio is from its mean, in standard deviations."""
    m = _measure(points, now)
    if m.missing is not None or m.value is None or m.mean is None or m.spread is None:
        return _worded(m, None)
    z = (m.value - m.mean) / m.spread if m.spread > 0 else 0.0
    if z >= settings.crowded_spread:
        return _worded(m, CrowdWord.CROWDED_LONG)
    if z <= -settings.crowded_spread:
        return _worded(m, CrowdWord.CROWDED_SHORT)
    return _worded(m, CrowdWord.NORMAL)


def volatility_reading(
    points: Sequence[Point], now: datetime, settings: ContextSettings
) -> Reading[VolatilityWord]:
    """The newest index against its mean."""
    m = _measure(points, now)
    if m.missing is not None or m.value is None or m.mean is None:
        return _worded(m, None)
    q = m.value / m.mean
    if q <= settings.calm_below:
        return _worded(m, VolatilityWord.CALM)
    if q >= settings.tense_above:
        return _worded(m, VolatilityWord.TENSE)
    return _worded(m, VolatilityWord.NORMAL)
