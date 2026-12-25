"""The trend filter's calculation (#112): a score from four look-backs on daily closes, scaled
down when price swings a lot, published as a size limit for the long side. Risk control only.

Pure. Sums use `math.fsum` over each window, never a rolling sum, so nothing drifts over a long
history. Look-backs count candles (stored rows), not calendar days.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from swellchart.settings import TrendFilterSettings
from swellchart.trend.model import VOTES, DailyClose, TrendDay

LOOK_BACK_STEPS = (1, 2, 4, 8)  # the base look-back doubled three times
YEAR_DAYS = 365
_DAY = timedelta(days=1)


def look_backs(s: TrendFilterSettings) -> tuple[int, ...]:
    return tuple(s.base_lookback_days * step for step in LOOK_BACK_STEPS)


def warm_up(s: TrendFilterSettings) -> int:
    """How many candles come before the first one with a result."""
    return max(look_backs(s)[-1], s.volatility_days + 1)


def trend_score(closes: Sequence[float], i: int, backs: Sequence[int]) -> tuple[int, float]:
    """The votes up and the score of row `i`. An equal close is no vote either way."""
    up = sum(closes[i] > closes[i - back] for back in backs)
    down = sum(closes[i] < closes[i - back] for back in backs)
    return up, max(0, up - down) / VOTES


def yearly_volatility(returns: Sequence[float]) -> float:
    """The sample standard deviation of daily log returns, over a year."""
    mean = math.fsum(returns) / len(returns)
    variance = math.fsum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    return math.sqrt(variance) * math.sqrt(YEAR_DAYS)


def volatility_scale(volatility: float, target: float) -> float:
    """At most 1. Without any price movement there is nothing to size by: 0."""
    if volatility == 0:
        return 0.0
    return min(1.0, target / volatility)


def publish(previous: float, wanted: float, band: float) -> float:
    """The no-flicker rule: the published limit follows `wanted` to and from 0, and otherwise only
    once the two differ by more than `band`."""
    if wanted == 0 or previous == 0 or abs(wanted - previous) > band:
        return wanted
    return previous


def trend_days(
    bars: Sequence[DailyClose], s: TrendFilterSettings, *, as_of: datetime
) -> list[TrendDay]:
    """One result per candle that was complete at `as_of`, from the first with enough before it."""
    done = sorted((b for b in bars if b.ts_open + _DAY <= as_of), key=lambda b: b.ts_open)
    closes = [b.close for b in done]
    returns = [math.log(after / before) for before, after in itertools.pairwise(closes)]
    backs = look_backs(s)
    days: list[TrendDay] = []
    published = 0.0
    for i in range(warm_up(s), len(done)):
        votes_up, score = trend_score(closes, i, backs)
        # returns[k - 1] is row k's, so this window ends at row i.
        volatility = yearly_volatility(returns[i - s.volatility_days : i])
        wanted = score * volatility_scale(volatility, s.target_volatility)
        published = publish(published, wanted, s.change_band)
        days.append(
            TrendDay(
                done[i].ts_open.astimezone(UTC).date(),
                closes[i],
                votes_up,
                score,
                volatility,
                wanted,
                published,
            )
        )
    return days
