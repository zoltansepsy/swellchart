"""The stored levels inside a price zone (#105)."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from swellchart.domain import Degree, Direction, Pattern, PivotKind, Timeframe
from swellchart.roadmap.measure import (
    MAX_INSIDE,
    Found,
    Swings,
    leg_levels,
    measure,
    retracement,
    target_levels,
)
from swellchart.swings.model import Pivot
from swellchart.waves.position import Zone, zones_reached
from tests.plan_fakes import snapshot

LOW = datetime(2022, 11, 21, tzinfo=UTC)
HIGH = datetime(2025, 10, 6, tzinfo=UTC)


def pivot(at: datetime, price: float, kind: PivotKind) -> Pivot:
    return Pivot(at, price, kind, at)


RISE = (pivot(LOW, 15_000.0, PivotKind.LOW), pivot(HIGH, 126_000.0, PivotKind.HIGH))


def test_a_linear_retracement_and_a_log_one() -> None:
    assert retracement(15_000, 126_000, 0.618, "linear") == pytest.approx(57_402)
    assert retracement(15_000, 126_000, 0.618, "log") == pytest.approx(
        math.exp(math.log(126_000) - 0.618 * math.log(126_000 / 15_000))
    )
    assert retracement(126_000, 15_000, 0.5, "linear") == pytest.approx(70_500)


def test_a_leg_names_its_dates_scale_and_timeframes() -> None:
    swings = [
        Swings(Timeframe.W1, "log", RISE),
        Swings(Timeframe.D1, "log", RISE),
    ]

    levels = leg_levels(swings)

    assert len(levels) == 5  # the same leg on both levels is one level each
    assert levels[3].text == (
        "0.618 of the rise from the low of Nov 2022 to the high of Oct 2025 on a log scale "
        "(1w and 1d swings)"
    )
    assert levels[3].source == "retracement"


def test_only_the_last_four_legs_are_read() -> None:
    pivots = tuple(
        pivot(
            datetime(2020 + i, 1, 1, tzinfo=UTC),
            100.0 if i % 2 == 0 else 200.0 + i,
            PivotKind.LOW if i % 2 == 0 else PivotKind.HIGH,
        )
        for i in range(8)
    )

    texts = {f.text for f in leg_levels([Swings(Timeframe.W1, "linear", pivots)])}

    assert len(texts) == 20  # 4 legs, 5 ratios
    assert not any("of Jan 2020" in t for t in texts)


def test_target_zones_say_which_count_and_keep_a_reached_one_price_stands_in() -> None:
    made = (Zone(180.0, 181.0, ("5 = 0.618 × 1",)), Zone(190.0, 195.0, ("5 = 1 × 1",)))
    s = snapshot(
        Pattern.IMPULSE,
        Direction.UP,
        [100, 130, 115, 170, 150, 182],
        tf=Timeframe.D1,
        degree=Degree.INTERMEDIATE,
        scale="log",
        targets=made,
        rank=2,
    )
    s = replace(s, targets_hit=zones_reached(made, 182, up=True))
    assert s.targets_hit == 1

    [found] = target_levels([s], 186.0)
    held = target_levels([s], 180.5)

    assert (found.low, found.high, found.source) == (190.0, 195.0, "target")
    assert found.text == "(5) = 1 × (1) on a log scale (1d count 2, impulse up)"
    assert [f.low for f in held] == [180.0, 190.0]


def test_a_week_that_started_the_month_before_takes_the_days_month() -> None:
    low = pivot(LOW, 15_000.0, PivotKind.LOW)
    daily = pivot(datetime(2025, 10, 3, tzinfo=UTC), 126_000.0, PivotKind.HIGH)
    weekly = pivot(datetime(2025, 9, 29, tzinfo=UTC), 126_000.0, PivotKind.HIGH)

    levels = leg_levels(
        [Swings(Timeframe.W1, "log", (low, weekly)), Swings(Timeframe.D1, "log", (low, daily))]
    )

    assert len(levels) == 5
    assert all("Oct 2025 on a log scale (1w and 1d swings)" in f.text for f in levels)


def test_wide_zones_are_ordered_by_distance_in_log_price() -> None:
    got = measure(2_700, 20_000, [level(11_350), level(7_348), level(3_000)])

    assert [f.low for f in got.inside] == [7_348, 11_350, 3_000]


def level(low: float, high: float | None = None, text: str = "") -> Found:
    return Found(low, low if high is None else high, "gap", text or f"level {low}")


def test_inside_is_nearest_to_the_middle_first_and_the_neighbours_are_named() -> None:
    got = measure(
        31_000,
        33_000,
        [
            level(31_100),
            level(32_100),
            level(30_500, 31_200),  # a band that reaches in
            level(29_000),
            level(28_000),
            level(35_000),
            level(40_000),
        ],
    )

    assert [f.low for f in got.inside] == [32_100, 31_100, 30_500]
    assert got.below is not None
    assert got.below.low == 29_000
    assert got.above is not None
    assert got.above.low == 35_000


def test_nothing_in_the_zone_is_said_plainly() -> None:
    got = measure(31_000, 33_000, [level(20_000)])

    assert got.inside == ()
    assert got.below is not None
    assert got.above is None


def test_an_open_end_has_no_neighbour_there() -> None:
    up = measure(100.0, None, [level(50), level(200), level(1_000)])
    down = measure(None, 100.0, [level(50), level(200)])

    assert [f.low for f in up.inside] == [200, 1_000]
    assert up.above is None
    assert up.below is not None
    assert [f.low for f in down.inside] == [50]
    assert down.below is None
    assert down.above is not None


def test_the_same_level_once_and_at_most_twenty() -> None:
    many = [level(100 + i) for i in range(30)]

    got = measure(1, 1_000, [*many, level(100), level(100)])

    assert len(got.inside) == MAX_INSIDE
    assert got.left_out == 10
