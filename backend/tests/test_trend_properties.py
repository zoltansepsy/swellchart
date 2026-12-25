"""What always holds for the trend filter's results (#112)."""

from __future__ import annotations

import itertools
from datetime import timedelta

from hypothesis import given
from hypothesis import strategies as st

from swellchart.settings import TrendFilterSettings
from swellchart.trend.model import DailyClose, TrendDay
from swellchart.trend.rules import look_backs, trend_days
from tests.trend_fakes import DAY, START, closes, daily_bars

SETTINGS = TrendFilterSettings(base_lookback_days=2, volatility_days=3, change_band=0.05)
LATER = START + timedelta(days=1000)

# Whole-number closes, so that equal ones happen.
series = st.lists(st.integers(80, 120).map(float), min_size=0, max_size=80)
moves = st.lists(st.floats(-0.2, 0.2), min_size=0, max_size=80).map(closes)
values = st.one_of(series, moves)


def _days(bars: list[DailyClose]) -> list[TrendDay]:
    return trend_days(bars, SETTINGS, as_of=LATER)


@given(values)
def test_scores_and_limits_stay_in_range(prices: list[float]) -> None:
    by_day = {b.ts_open.date(): i for i, b in enumerate(daily_bars(prices))}
    for d in _days(daily_bars(prices)):
        i = by_day[d.day]
        compared = [prices[i - back] for back in look_backs(SETTINGS)]
        if prices[i] not in compared:
            assert d.score in (0, 0.5, 1)
        assert 0 <= d.score <= 1
        assert 0 <= d.wanted <= 1
        assert 0 <= d.size_limit <= 1
        assert (d.size_limit == 0) == (d.wanted == 0)


@given(values)
def test_the_published_limit_moves_only_past_the_rule(prices: list[float]) -> None:
    days = _days(daily_bars(prices))
    previous = [0.0, *(d.size_limit for d in days)]
    for (before, _), d in zip(itertools.pairwise(previous), days, strict=True):
        assert d.size_limit in (before, d.wanted)
        if d.size_limit != before:
            assert d.wanted == 0 or before == 0 or abs(d.wanted - before) > SETTINGS.change_band


@given(values, values)
def test_later_candles_leave_earlier_results_alone(first: list[float], then: list[float]) -> None:
    bars = daily_bars(first + then)
    old = _days(bars[: len(first)])
    assert _days(bars)[: len(old)] == old


@given(values, values)
def test_candles_that_have_not_closed_change_nothing(
    closed: list[float], open_: list[float]
) -> None:
    bars = daily_bars(closed + open_)
    as_of = START + len(closed) * DAY
    expected = trend_days(bars[: len(closed)], SETTINGS, as_of=as_of)
    assert trend_days(bars, SETTINGS, as_of=as_of) == expected
    assert trend_days(bars, SETTINGS, as_of=as_of + DAY - timedelta(seconds=1)) == expected
