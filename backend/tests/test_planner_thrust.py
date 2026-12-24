"""The triangle thrust setup: from a complete triangle, and from a count with a triangle wave."""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta

import polars as pl
import pytest

from swellchart.domain import (
    Direction,
    EntryKind,
    Pattern,
    PivotKind,
    Sensitivity,
    SetupType,
    Side,
    Timeframe,
)
from swellchart.planner.setups import FINER, Setup, eligible
from swellchart.settings import PriceScale, WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.lifecycle import reconcile
from swellchart.waves.position import Zone
from swellchart.waves.search import run_search, select_anchors
from swellchart.waves.synthetic import SyntheticSpec, TriangleShape, generate
from tests.data_fakes import BINANCE
from tests.plan_fakes import (
    HOUR,
    IMPULSE_W4,
    T0,
    THRUST_AS_OF,
    TRIANGLE,
    W4_LEGS,
    bars,
    flat_rows,
    snapshot,
    thrust_setups,
    triangle,
    triangle_wave,
)
from tests.scenario_fakes import synthetic_levels
from tests.wave_fakes import moved_on

UP, DOWN = Direction.UP, Direction.DOWN


def bar_at(hours: int, high: float, low: float, *, spike: bool = False) -> pl.DataFrame:
    middle = (high + low) / 2
    return bars([(middle, high, low, middle)], t0=T0 + hours * HOUR, spikes=[0] if spike else [])


def one(found: list[Setup]) -> Setup:
    (setup,) = found
    return setup


@pytest.mark.parametrize("scale", ["linear", "log"])
@pytest.mark.parametrize("direction", [DOWN, UP])
def test_a_complete_triangle_gives_a_stop_order_on_the_b_d_line(
    direction: Direction, scale: PriceScale
) -> None:
    long = direction is DOWN
    found = one(thrust_setups(triangle(direction, scale=scale), last_close=103 if long else 107.5))
    assert found.setup_type is SetupType.TRIANGLE_THRUST
    assert found.side is (Side.LONG if long else Side.SHORT)
    assert (found.entry_kind, found.entry_zone, found.entry_wave) == (EntryKind.STOP, None, None)
    assert found.traded_wave is None
    b, d, e = (107, 105, 102) if long else (103, 105, 108)
    line = d * d / b if scale == "log" else 2 * d - b
    entry = line + (0.01 if long else -0.01)
    assert found.entry == pytest.approx(entry)
    assert (found.stop_level, found.stop_rule) == (e, "end of wave E")
    sign = 1 if long else -1
    if scale == "log":
        widest = math.log(110 / 100) if long else max(math.log(110 / 100), math.log(110 / 103))
        target = entry * math.exp(sign * widest)
    else:
        target = entry + sign * 10
    assert found.targets[0].low == found.targets[0].high == pytest.approx(target)
    assert found.targets[0].basis == ("1 × widest part of the triangle",)
    verb = "Buy" if long else "Sell"
    assert found.entry_rule == (
        f"{verb} stop one tick beyond the triangle's B–D line, which moves every bar"
    )
    assert found.line is not None
    assert found.line.level(THRUST_AS_OF) == found.entry


def test_a_running_triangles_widest_part_is_wave_b() -> None:
    s = triangle(DOWN, [110, 100, 112, 102, 110, 104])
    found = one(thrust_setups(s, last_close=108))
    assert found.entry == pytest.approx(108.01)
    assert found.targets[0].low == pytest.approx(120.01)
    assert found.stop_level == 104


# (pattern, prices, legs, close, level, target, wave names, the wave now traded)
WAVES = {
    "wave 4": (Pattern.IMPULSE, IMPULSE_W4, W4_LEGS, 60, 150.76, 170.76, ("5", "4"), 5),
    "wave B": (
        Pattern.ZIGZAG,
        (100, 130, 118, 120),
        (110, 124, 114, 123.5, 118),
        40,
        120.76,
        140.76,
        ("C", "B"),
        3,
    ),
    "wave X": (
        Pattern.COMBINATION,
        (100, 130, 118, 120),
        (110, 124, 114, 123.5, 118),
        40,
        120.76,
        140.76,
        ("Y", "X"),
        3,
    ),
}


@pytest.mark.parametrize("mirrored", [False, True])
@pytest.mark.parametrize("name", list(WAVES))
def test_a_count_with_a_triangle_wave_gives_the_thrust_out_of_it(name: str, mirrored: bool) -> None:
    pattern, prices, legs, hours, level, target, (wave, inner), traded = WAVES[name]
    mirror = 300.0 if mirrored else None
    s, fine = triangle_wave(pattern, prices, legs, mirror=mirror)

    def flip(p: float) -> float:
        return 300 - p if mirrored else p

    as_of = T0 + hours * HOUR
    found = one(thrust_setups(s, fine=fine, as_of=as_of, last_close=flip(prices[-1])))
    assert found.side is (Side.SHORT if mirrored else Side.LONG)
    assert found.entry == pytest.approx(flip(level))
    assert found.targets == (
        Zone(found.targets[0].low, found.targets[0].low, (f"{wave} = 1 × widest of {inner}",), 1.0),
    )
    assert found.targets[0].low == pytest.approx(flip(target))
    assert (found.stop_level, found.stop_rule) == (flip(legs[-1]), f"end of wave {inner}")
    assert (found.traded_wave, found.entry_wave) == (traded, None)
    verb = "Sell" if mirrored else "Buy"
    assert found.entry_rule == (
        f"{verb} stop one tick beyond the B–D line of the triangle in wave {inner}, "
        "which moves every bar"
    )


def test_there_is_no_setup_while_wave_e_is_in_progress() -> None:
    s = snapshot(Pattern.CONTRACTING_TRIANGLE, DOWN, TRIANGLE, step=10 * HOUR)
    assert thrust_setups(s) == []


@pytest.mark.parametrize("point", [2, 4, 5])
def test_b_d_and_e_have_to_be_confirmed_by_the_close(point: int) -> None:
    s = triangle(DOWN)
    points = list(s.points)
    p = points[point]
    points[point] = replace(p, confirmed_at=THRUST_AS_OF + HOUR)
    assert thrust_setups(replace(s, points=tuple(points))) == []


def test_no_as_of_or_another_complete_pattern_gives_no_thrust() -> None:
    assert thrust_setups(triangle(DOWN), as_of=None) == []
    zigzag = snapshot(Pattern.ZIGZAG, DOWN, [110, 100, 107, 101], in_progress=False)
    assert thrust_setups(zigzag) == []


def test_a_triangle_wave_needs_the_triangle_setting() -> None:
    s, fine = triangle_wave(Pattern.IMPULSE, IMPULSE_W4, W4_LEGS)
    off = WaveSettings(triangles=False)
    assert thrust_setups(s, fine=fine, last_close=150, settings=off) == []


def test_a_linear_target_at_or_below_zero_gives_no_setup() -> None:
    s = triangle(UP, [10, 30, 12, 26, 16, 22])
    assert thrust_setups(s, last_close=21) == []


# The level at 55 h: the line is at 103.5 there, the entry one tick above.
@pytest.mark.parametrize(
    ("rows", "found"),
    [
        (bar_at(55, 103.51, 102.5), False),  # touched its own level
        (bar_at(55, 103.50, 102.5), True),
        (bar_at(55, 103.4, 102.5), True),  # above today's level, below its own
        (bar_at(55, 110, 102.5, spike=True), True),
        (bar_at(50, 200, 102.5), True),  # E's own bar
        (bar_at(55, 103, 101.99), False),  # beyond the end of wave E
        (bar_at(55, 103, 102), True),
    ],
)
def test_no_plan_once_the_break_is_past(rows: pl.DataFrame, found: bool) -> None:
    assert bool(thrust_setups(triangle(DOWN), rows=rows)) is found


def test_no_plan_when_the_last_close_is_at_the_next_level() -> None:
    assert thrust_setups(triangle(DOWN), last_close=103.01) == []
    assert thrust_setups(triangle(DOWN), last_close=103.0) != []


def test_bars_and_pivots_after_the_close_change_nothing() -> None:
    s, fine = triangle_wave(Pattern.IMPULSE, IMPULSE_W4, W4_LEGS)
    before = one(thrust_setups(s, fine=fine, last_close=150))
    late = Pivot(THRUST_AS_OF + HOUR, 90.0, PivotKind.LOW, THRUST_AS_OF + 2 * HOUR)
    later: Sequence[tuple[float, float, float, float]] = flat_rows(149, 3)
    after = one(
        thrust_setups(
            s,
            fine=(*fine, late),
            rows=bars(later, t0=THRUST_AS_OF),
            last_close=150,
        )
    )
    assert after == before
    # The same holds for a triangle's own count, even with a bar that would be a break.
    broke = bars([(200, 200, 200, 200)], t0=THRUST_AS_OF)
    assert thrust_setups(triangle(DOWN), rows=broke) == thrust_setups(triangle(DOWN))


def test_a_finer_pivot_not_yet_confirmed_is_not_read() -> None:
    s, fine = triangle_wave(Pattern.IMPULSE, IMPULSE_W4, W4_LEGS)
    early: datetime = fine[3].ts + HOUR  # D's confirmation is at D + 2 h
    assert thrust_setups(s, fine=fine, as_of=early, last_close=150) == []


def test_a_synthetic_triangle_is_counted_and_gives_a_thrust_when_e_is_confirmed() -> None:
    """Swings and search over #23's "triangle after E" path, with the shipped settings: at the
    first close where the finished triangle is a shown count, its thrust is offered."""
    wave = generate(
        SyntheticSpec(
            shape=TriangleShape(),
            direction=UP,
            depth=3,
            bars=1200,
            timeframe=Timeframe.H4,
            ratio_noise=0.05,
            path_noise=0.1,
            seed=1400,
        )
    )
    end, step = wave.points[5], timedelta(hours=4)
    turned = replace(wave, bars=moved_on(wave.bars, end, wave.points[4], 0.02, step))
    settings, ids = WaveSettings(), itertools.count()
    thresholds = {Sensitivity.COARSE: "3%", Sensitivity.MEDIUM: "1%", Sensitivity.FINE: "0.4%"}
    for n in range(1, 7):
        inp = synthetic_levels(turned, thresholds, end.ts + n * step)
        anchors = select_anchors(
            dict(inp.levels), settings.max_anchors_per_timeframe, settings.recent_anchors_per_level
        )
        out = run_search(inp, settings, None, anchors, clock=lambda: 0.0, deadline=1e9)
        stored = reconcile(
            [],
            {},
            out,
            inp.bars.tail(1),
            instrument=BINANCE,
            timeframe=Timeframe.H4,
            as_of=inp.as_of,
            settings=settings,
            engine_version="test",
            settings_hash="test",
            next_id=lambda: str(next(ids)),
        ).current
        finished = [
            s
            for s in stored
            if eligible(s, settings.shown_per_timeframe)
            and s.pattern is Pattern.CONTRACTING_TRIANGLE
            and not s.in_progress
            and s.points[-1].ts == end.ts
        ]
        if finished:
            break
    s = finished[0]
    fine = inp.levels[FINER[s.sensitivity]]
    found = one(
        thrust_setups(
            s,
            fine=fine.pivots,
            rows=inp.bars,
            as_of=inp.as_of,
            last_close=float(inp.bars["c"][-1]),
            tick=float(BINANCE.tick_size),
        )
    )
    assert found.side is Side.SHORT  # the triangle's A went up
    assert found.stop_level == end.price
