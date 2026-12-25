"""Worked examples of the trend filter's calculation (#112)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from swellchart.settings import TrendFilterSettings
from swellchart.trend.model import TrendDay
from swellchart.trend.rules import look_backs, publish, trend_days, warm_up
from tests.trend_fakes import DAY, START, closes, daily_bars

SETTINGS = TrendFilterSettings()
LATER = START + timedelta(days=1000)

UP = [0.03, -0.01]
CALM = [0.015, -0.005]
DOWN = [-0.05, 0.01]


def _only(values: list[float]) -> TrendDay:
    [result] = trend_days(daily_bars(values), SETTINGS, as_of=LATER)
    return result


@pytest.mark.parametrize(
    ("values", "votes_up", "score", "volatility", "limit"),
    [
        (closes(UP * 80), 4, 1, 0.388631551419, 0.771939382956),
        (closes(CALM * 80), 4, 1, 0.194315775710, 1),
        (closes(DOWN * 40 + UP * 40), 3, 0.5, 0.388631551419, 0.385969691478),
        (closes(DOWN * 60 + UP * 20), 2, 0, 0.388631551419, 0),
        (closes(DOWN * 70 + UP * 10), 1, 0, None, 0),
        (closes([-0.03, 0.01] * 80), 0, 0, 0.388631551419, 0),
        ([closes(UP * 80)[-1], *closes(UP * 80)[1:]], 3, 0.75, 0.388631551419, 0.578954537217),
        ([100.0] * 161, 0, 0, 0, 0),
    ],
)
def test_worked_examples(
    values: list[float], votes_up: int, score: float, volatility: float | None, limit: float
) -> None:
    result = _only(values)
    assert (result.votes_up, result.score) == (votes_up, score)
    if volatility is not None:
        assert result.volatility == pytest.approx(volatility, rel=1e-9)
    assert result.size_limit == pytest.approx(limit, rel=1e-9)
    assert result.wanted == result.size_limit  # nothing was published before it


def test_the_no_flicker_rule() -> None:
    wanted = [0.60, 0.64, 0.66, 0.62, 0, 0.03, 0.07, 0.09, 0]
    published, previous = [], 0.0
    for value in wanted:
        previous = publish(previous, value, 0.05)
        published.append(previous)
    assert published == [0.60, 0.60, 0.66, 0.66, 0, 0.03, 0.03, 0.09, 0]


def test_a_difference_of_exactly_the_band_does_not_move_the_limit() -> None:
    assert publish(0.5, 0.75, 0.25) == 0.5


def test_the_default_look_backs_and_warm_up() -> None:
    assert look_backs(SETTINGS) == (20, 40, 80, 160)
    assert warm_up(SETTINGS) == 160


def test_the_first_result_is_for_the_161st_candle() -> None:
    values = closes(UP * 80)
    assert trend_days(daily_bars(values[:160]), SETTINGS, as_of=LATER) == []
    [result] = trend_days(daily_bars(values), SETTINGS, as_of=LATER)
    assert result.day == (START + 160 * DAY).date()
    assert result.known_at == START + 161 * DAY
    assert result.close == values[-1]


def test_a_candle_counts_only_once_it_has_closed() -> None:
    bars = daily_bars(closes(UP * 81))  # 163 candles
    closed = bars[-1].ts_open + DAY
    early = trend_days(bars, SETTINGS, as_of=closed - timedelta(seconds=1))
    on_time = trend_days(bars, SETTINGS, as_of=closed)
    assert [d.day for d in early] == [b.ts_open.date() for b in bars[160:-1]]
    assert [d.day for d in on_time] == [b.ts_open.date() for b in bars[160:]]


def test_the_order_of_the_input_does_not_matter() -> None:
    bars = daily_bars(closes(UP * 90))
    shuffled = bars[1::2] + bars[0::2]
    assert trend_days(shuffled, SETTINGS, as_of=LATER) == trend_days(bars, SETTINGS, as_of=LATER)


def test_other_settings_change_the_look_backs_and_the_warm_up() -> None:
    small = TrendFilterSettings(base_lookback_days=2, volatility_days=30)
    assert look_backs(small) == (2, 4, 8, 16)
    assert warm_up(small) == 31
    bars = daily_bars(closes(UP * 20))
    assert len(trend_days(bars, small, as_of=LATER)) == len(bars) - 31
