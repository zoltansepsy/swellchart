"""The words for the market readings: each at, just below and just above its threshold."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from statistics import fmean, pstdev

import pytest

from swellchart.market_context.model import Point
from swellchart.market_context.readings import (
    CrowdWord,
    Missing,
    VolatilityWord,
    crowd_reading,
    history,
    volatility_reading,
)
from swellchart.settings import ContextSettings

NOW = datetime(2026, 12, 25, 18, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
SETTINGS = ContextSettings()


def series(values: list[float], end: datetime = NOW) -> list[Point]:
    """One a hour, the last at `end`."""
    n = len(values)
    return [Point(end - (n - 1 - i) * HOUR, v) for i, v in enumerate(values)]


def spread_out(newest: float, hours: int = 600) -> list[Point]:
    """Values of 1 and 3 in turn, then `newest`."""
    return series([1.0, 3.0] * ((hours - 1) // 2) + [newest])


def z_of(points: list[Point]) -> float:
    values = [p.value for p in points]
    return (values[-1] - fmean(values)) / pstdev(values)


@pytest.mark.parametrize(
    ("newest", "word"), [(4.0, CrowdWord.CROWDED_LONG), (0.01, CrowdWord.CROWDED_SHORT)]
)
def test_crowded_from_the_threshold_on(newest: float, word: CrowdWord) -> None:
    points = spread_out(newest)
    z = abs(z_of(points))

    def read(threshold: float) -> CrowdWord | None:
        return crowd_reading(points, NOW, ContextSettings(crowded_spread=threshold)).word

    assert read(z - 0.001) is word
    assert read(z) is word
    assert read(z + 0.001) is CrowdWord.NORMAL


def test_values_without_a_spread_are_normal() -> None:
    reading = crowd_reading(series([1.4] * 500), NOW, SETTINGS)
    assert (reading.word, reading.spread, reading.mean) == (CrowdWord.NORMAL, 0.0, 1.4)


@pytest.mark.parametrize(
    ("newest", "word"), [(50.0, VolatilityWord.CALM), (200.0, VolatilityWord.TENSE)]
)
def test_volatility_against_its_mean(newest: float, word: VolatilityWord) -> None:
    points = series([100.0] * 499 + [newest])
    ratio = newest / fmean([p.value for p in points])
    calm = word is VolatilityWord.CALM
    step = 0.001 if calm else -0.001

    def read(limit: float) -> VolatilityWord | None:
        settings = ContextSettings(calm_below=limit) if calm else ContextSettings(tense_above=limit)
        return volatility_reading(points, NOW, settings).word

    assert read(ratio + step) is word
    assert read(ratio) is word
    assert read(ratio - step) is VolatilityWord.NORMAL


def test_the_default_volatility_limits() -> None:
    def read(newest: float) -> VolatilityWord | None:
        return volatility_reading(series([100.0] * 719 + [newest]), NOW, SETTINGS).word

    assert read(100.0) is VolatilityWord.NORMAL
    assert read(80.0) is VolatilityWord.CALM
    assert read(120.0) is VolatilityWord.TENSE


def test_nothing_stored() -> None:
    reading = crowd_reading([], NOW, SETTINGS)
    assert (reading.value, reading.at, reading.word) == (None, None, None)
    assert reading.missing is Missing.NEVER_READ


@pytest.mark.parametrize("hours", [479, 480])
def test_a_word_needs_480_hours(hours: int) -> None:
    reading = volatility_reading(series([50.0] * hours), NOW, SETTINGS)
    assert reading.value == 50.0
    assert reading.missing is (Missing.SHORT_HISTORY if hours < 480 else None)
    assert reading.word is (None if hours < 480 else VolatilityWord.NORMAL)


@pytest.mark.parametrize(("age", "old"), [(3 * HOUR, False), (3 * HOUR + HOUR / 60, True)])
def test_a_value_over_three_hours_old_gets_no_word(age: timedelta, old: bool) -> None:
    reading = crowd_reading(series([1.4] * 500, NOW - age), NOW, SETTINGS)
    assert (reading.value, reading.at) == (1.4, NOW - age)
    assert reading.missing is (Missing.OLD if old else None)
    assert (reading.word is None) is old


def test_values_outside_the_30_days_are_ignored() -> None:
    inside = series([2.0] * 720)
    before = [Point(NOW - timedelta(days=30), 100.0), Point(NOW - timedelta(days=60), 100.0)]
    reading = crowd_reading(before + inside, NOW, SETTINGS)
    assert (reading.mean, reading.spread) == (2.0, 0.0)


def test_the_history_keeps_the_last_value_of_each_four_hours() -> None:
    points = history(series([float(i) for i in range(720)]), NOW)
    assert len(points) <= 181
    assert points[-1] == Point(NOW, 719.0)
    assert [p.ts.hour % 4 for p in points[:-1]] == [3] * (len(points) - 1)
    assert history([], NOW) == []


def test_a_value_from_after_now_is_ignored() -> None:
    ahead = Point(NOW + timedelta(days=3), 9.0)
    points = [*series([1.4] * 500), ahead]
    reading = crowd_reading(points, NOW, SETTINGS)
    assert (reading.value, reading.at, reading.word) == (1.4, NOW, CrowdWord.NORMAL)
    assert ahead not in history(points, NOW)
    assert crowd_reading([ahead], NOW, SETTINGS).missing is Missing.NEVER_READ
