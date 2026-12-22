"""Invalidation levels, projections and target zones of diagonals, triangles and combinations."""

from __future__ import annotations

import math
import random
from datetime import timedelta

import polars as pl
import pytest

from swellchart.domain import Direction, InvalidationTrigger, Pattern
from swellchart.settings import PriceScale, WaveSettings
from swellchart.waves.model import WaveCount
from swellchart.waves.position import (
    Projection,
    crossed,
    hard_level,
    position_text,
    projections,
    soft_level,
    target_zones,
)
from swellchart.waves.rules import validate
from swellchart.waves.thrust import triangle_thrust
from tests.wave_fakes import DOWN, UP, mirror_linear, points, wave_count

S = WaveSettings()
LD, ED = Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL
TRI, CMB = Pattern.CONTRACTING_TRIANGLE, Pattern.COMBINATION

DIAG = [100.0, 110.0, 103.0, 111.5, 105.5, 112.5]
TRIANGLE = [100.0, 110.0, 103.0, 109.0, 105.0, 108.0]
COMBO = [100.0, 110.0, 105.0, 115.0, 109.0, 117.0]


def band_is(p: Projection, basis: str, price: float, end: float | None) -> None:
    assert p.basis == basis
    assert p.price == pytest.approx(price)
    if end is None:
        assert p.end is None
    else:
        assert p.end == pytest.approx(end)


def in_wave(
    pattern: Pattern,
    prices: list[float],
    direction: Direction = UP,
    scale: PriceScale = "linear",
) -> WaveCount:
    return wave_count(pattern, prices, direction, scale, in_progress=True)


def run(pattern: Pattern, prices: list[float], k: int, direction: Direction) -> WaveCount:
    c = in_wave(pattern, prices[: k + 1])
    return c if direction is UP else mirror_linear(c, 300.0)


@pytest.mark.parametrize("direction", [UP, DOWN])
@pytest.mark.parametrize("pattern", [LD, ED])
def test_diagonal_hard_levels(pattern: Pattern, direction: Direction) -> None:
    side = "below" if direction is UP else "above"

    def p(x: float) -> float:
        return x if direction is UP else 300.0 - x

    def at(k: int) -> object:
        return hard_level(run(pattern, DIAG, k, direction))

    k1 = hard_level(run(pattern, DIAG, 1, direction))
    assert (k1.price, k1.side, k1.inclusive, k1.rule, k1.outcome) == (
        p(100),
        side,
        False,
        "wave 1 beyond its start",
        "invalidated",
    )
    k2 = hard_level(run(pattern, DIAG, 2, direction))
    assert (k2.price, k2.inclusive, k2.rule) == (p(100), True, f"wave 2 {side} the start of wave 1")
    k3 = hard_level(run(pattern, DIAG, 3, direction))
    assert (k3.price, k3.inclusive, k3.outcome) == (p(103), False, "superseded")
    assert k3.rule == f"wave 3 {side} the end of wave 2"
    assert k3.fallback is not None
    assert (k3.fallback.price, k3.fallback.inclusive, k3.fallback.since) == (
        p(100),
        True,
        points(DIAG)[1].ts,
    )
    k4 = hard_level(run(pattern, DIAG, 4, direction))
    assert (k4.price, k4.inclusive, k4.rule, k4.outcome) == (
        p(104.5),  # y3 - l2 = 111.5 - 7
        True,
        "wave 4 as long as wave 2",
        "invalidated",
    )
    k5 = hard_level(run(pattern, DIAG, 5, direction))
    assert (k5.price, k5.inclusive, k5.outcome) == (p(105.5), False, "superseded")
    assert k5.fallback is not None
    assert (k5.fallback.price, k5.fallback.since) == (p(104.5), points(DIAG)[3].ts)
    assert at(2) is not None


def test_a_diagonal_wave_four_level_is_the_rule_boundary() -> None:
    from swellchart.waves.rules import WaveRule, validate

    c = in_wave(LD, DIAG[:5])
    v = validate(c, S)
    boundary = next(
        r.boundary for r in v.results if r.rule is WaveRule.DIAGONAL_W4_SHORTER and r.boundary
    )
    assert hard_level(c).price == pytest.approx(boundary)


@pytest.mark.parametrize("direction", [UP, DOWN])
def test_triangle_hard_levels(direction: Direction) -> None:
    side = "below" if direction is UP else "above"
    opp = "above" if direction is UP else "below"

    def p(x: float) -> float:
        return x if direction is UP else 300.0 - x

    lv = {k: hard_level(run(TRI, TRIANGLE, k, direction)) for k in range(1, 6)}
    assert (lv[1].price, lv[1].side, lv[1].rule) == (p(100), side, "wave A beyond its start")
    assert lv[2].price == pytest.approx(p(110 - 13.82))
    assert (lv[2].side, lv[2].inclusive) == (side, False)
    assert lv[2].rule == "wave B beyond 138.2% of wave A"
    assert (lv[3].price, lv[3].side, lv[3].inclusive) == (p(110), opp, False)
    assert lv[3].rule == "wave C beyond the end of wave A"
    assert (lv[4].price, lv[4].side, lv[4].inclusive) == (p(103), side, False)
    assert lv[4].rule == "wave D beyond the end of wave B"
    assert (lv[5].price, lv[5].side, lv[5].inclusive) == (p(109), opp, False)
    assert lv[5].rule == "wave E beyond the end of wave C"
    assert all(v.outcome == "invalidated" and v.fallback is None for v in lv.values())


def test_a_triangles_wave_d_level_is_inclusive_only_when_c_ended_level_with_a() -> None:
    level_c = hard_level(in_wave(TRI, [100, 110, 103, 110, 105]))
    assert level_c.inclusive
    assert not hard_level(in_wave(TRI, [100, 110, 103, 109.5, 105])).inclusive


@pytest.mark.parametrize("direction", [UP, DOWN])
def test_combination_hard_levels(direction: Direction) -> None:
    side = "below" if direction is UP else "above"

    def p(x: float) -> float:
        return x if direction is UP else 300.0 - x

    lv = {k: hard_level(run(CMB, COMBO, k, direction)) for k in range(1, 6)}
    assert (lv[1].price, lv[1].inclusive, lv[1].rule) == (p(100), False, "wave W beyond its start")
    assert (lv[2].price, lv[2].inclusive, lv[2].rule) == (
        p(100),
        True,
        "wave X beyond the start of wave W",
    )
    assert (lv[3].price, lv[3].inclusive, lv[3].outcome) == (p(105), False, "superseded")
    assert lv[3].rule == "wave Y beyond the end of wave X"
    assert lv[3].fallback is not None
    assert (lv[3].fallback.price, lv[3].fallback.inclusive) == (p(100), True)
    assert (lv[4].price, lv[4].inclusive, lv[4].outcome) == (p(105), True, "invalidated")
    assert lv[4].rule == "wave X beyond the end of the first X"
    assert (lv[5].price, lv[5].inclusive, lv[5].outcome) == (p(109), False, "superseded")
    assert lv[5].rule == "wave Z beyond the end of the second X"
    assert lv[5].fallback is not None
    assert (lv[5].fallback.price, lv[5].fallback.since) == (p(105), points(COMBO)[3].ts)
    assert all(v.side == side for v in lv.values())


def test_complete_v2_counts_are_superseded_beyond_their_end() -> None:
    lv = hard_level(wave_count(TRI, TRIANGLE))
    assert (lv.price, lv.side, lv.outcome) == (108.0, "above", "superseded")
    assert hard_level(wave_count(CMB, COMBO[:4])).price == 115.0


def test_diagonal_soft_levels() -> None:
    w2 = soft_level(in_wave(LD, DIAG[:3]), S)
    assert w2 is not None
    assert w2.price == pytest.approx(110 - 0.81 * 10)
    assert w2.rule == "wave 2 deeper than 81% of wave 1"
    w4 = soft_level(in_wave(ED, DIAG[:5]), S)
    assert w4 is not None
    assert w4.price == pytest.approx(111.5 - 0.81 * 8.5)
    assert soft_level(in_wave(LD, DIAG[:4]), S) is None  # waves 3 and 5 have none
    # A wave 4 that cannot be 81% of wave 3 without being as long as wave 2: no soft level.
    assert soft_level(in_wave(LD, [100, 110, 103, 112, 106]), S) is None
    down = soft_level(mirror_linear(in_wave(LD, DIAG[:3]), 300.0), S)
    assert down is not None
    assert down.side == "above"
    assert down.price == pytest.approx(300 - 101.9)


def test_triangles_and_combinations_have_no_soft_level() -> None:
    for k in range(1, 6):
        assert soft_level(in_wave(TRI, TRIANGLE[: k + 1]), S) is None
        assert soft_level(in_wave(CMB, COMBO[: k + 1]), S) is None


# ---- projections ---------------------------------------------------------------------------


def test_diagonal_projections() -> None:
    (w2,) = projections(in_wave(LD, DIAG[:3]), S)
    band_is(w2, "2 = 0.66–0.81 × 1", 103.4, 101.9)
    # Wave 3 from 103: 0.618 x 10 = 109.18 stays short of wave 1's end (110): dropped.
    w3 = projections(in_wave(ED, DIAG[:4]), S)
    assert [p.basis for p in w3] == ["3 = 0.786 × 1"]
    assert w3[0].price == pytest.approx(110.86)
    (w4,) = projections(in_wave(LD, DIAG[:5]), S)
    band_is(w4, "4 = 0.66–0.81 × 3", 111.5 - 0.66 * 8.5, 111.5 - 0.81 * 8.5)
    w5 = projections(in_wave(LD, DIAG), S)
    assert [p.basis for p in w5] == ["5 = 0.786 × 3"]  # 0.618 x 8.5 stops short of wave 3's end
    assert w5[0].price == pytest.approx(105.5 + 0.786 * 8.5)


def test_a_diagonal_band_is_cut_at_the_rule_boundary() -> None:
    # Wave 4 may not be as long as wave 2 (7): from 112 the 0.81 end (104.71) is cut at 105.
    (band,) = projections(in_wave(LD, [100, 110, 103, 112, 106]), S)
    assert band.price == pytest.approx(112 - 0.66 * 9)
    assert band.end == pytest.approx(105.0)


def test_a_diagonal_projection_with_nothing_left_is_dropped() -> None:
    # From 102 both 0.618 and 0.786 of wave 1 stay short of wave 1's end (110): no wave 3 target.
    assert projections(in_wave(LD, [100, 110, 102, 105]), S) == ()


def test_triangle_projections() -> None:
    (b,) = projections(in_wave(TRI, TRIANGLE[:3]), S)
    band_is(b, "B = 0.618–0.8 × A", 110 - 6.18, 110 - 8.0)
    (c,) = projections(in_wave(TRI, TRIANGLE[:4]), S)
    band_is(c, "C = 0.618–0.8 × B", 103 + 0.618 * 7, 103 + 0.8 * 7)
    (d,) = projections(in_wave(TRI, TRIANGLE[:5]), S)
    band_is(d, "D = 0.618–0.8 × C", 109 - 0.618 * 6, 109 - 0.8 * 6)
    (e,) = projections(in_wave(TRI, TRIANGLE), S)
    assert e.basis == "E = 0.618–0.8 × D"
    assert e.price == pytest.approx(105 + 0.618 * 4)
    assert e.end == pytest.approx(105 + 0.8 * 4)
    assert e.end is not None
    assert e.end <= 109  # not past the end of wave C


def test_a_triangles_own_thrust_adds_nothing_to_its_own_waves() -> None:
    count = in_wave(TRI, TRIANGLE)
    t = triangle_thrust(count)
    assert projections(count, S, thrust=t) == projections(count, S)


def test_combination_projections() -> None:
    (x,) = projections(in_wave(CMB, COMBO[:3]), S)
    band_is(x, "X = 0.382–0.786 × W", 110 - 3.82, 110 - 7.86)
    y = projections(in_wave(CMB, COMBO[:4]), S)
    assert [p.basis for p in y] == ["Y = 0.618 × W", "Y = 1 × W", "Y = 1.618 × W"]
    assert [p.price for p in y] == pytest.approx([105 + 6.18, 115, 105 + 16.18])
    # The second X must overlap wave W (end at or below 110): the band is cut there.
    (x2,) = projections(in_wave(CMB, COMBO[:5]), S)
    assert x2.basis == "X = 0.382–0.786 × Y"
    assert x2.price == pytest.approx(110.0)
    assert x2.end == pytest.approx(115 - 7.86)
    z = projections(in_wave(CMB, COMBO), S)
    assert [p.basis for p in z] == ["Z = 0.618 × Y", "Z = 1 × Y", "Z = 1.618 × Y"]
    assert z[1].price == pytest.approx(109 + 10)


def test_projections_follow_the_scale_and_mirror() -> None:
    import math

    log = projections(in_wave(TRI, TRIANGLE[:3], scale="log"), S)
    assert math.log(log[0].price) == pytest.approx(math.log(110) - 0.618 * math.log(1.1))
    down = projections(mirror_linear(in_wave(CMB, COMBO[:4]), 300.0), S)
    assert [p.price for p in down] == pytest.approx([300 - (105 + 6.18), 300 - 115, 300 - 121.18])


# ---- the triangle thrust as a projection -------------------------------------------------------


def test_the_wave_after_a_triangle_gets_the_thrust_projection() -> None:
    thrust = triangle_thrust(wave_count(TRI, [150.0, 140.0, 147.0, 142.0, 145.5, 143.0], DOWN))
    assert thrust is not None
    assert thrust.direction is UP
    count = in_wave(Pattern.IMPULSE, [100.0, 110.0, 104.0, 130.0, 120.0, 140.0])
    plain = projections(count, S)
    got = projections(count, S, thrust=thrust)
    assert got[: len(plain)] == plain
    (extra,) = got[len(plain) :]
    assert extra.basis == "5 = 1 × widest of 4"
    assert extra.price == thrust.projection()


def test_a_thrust_projection_that_is_not_a_price_is_dropped() -> None:
    tiny = triangle_thrust(wave_count(TRI, [5.0, 15.0, 6.0, 14.0, 8.0, 12.0]))
    assert tiny is not None
    assert tiny.projection() is None
    count = in_wave(Pattern.IMPULSE, [100.0, 110.0, 104.0, 130.0, 120.0])
    assert projections(count, S, thrust=tiny) == projections(count, S)


def test_target_zones_take_the_thrust() -> None:
    # Wave C after a triangle wave B: three zones of its own plus the thrust, nearest three kept.
    thrust = triangle_thrust(wave_count(TRI, [135.0, 125.0, 132.0, 127.0, 130.0, 128.0], DOWN))
    assert thrust is not None
    count = in_wave(Pattern.ZIGZAG, [100.0, 120.0, 108.0, 125.0])
    zones = target_zones(count, S, thrust=thrust)
    assert [z.basis for z in zones] == [
        ("C = 0.618 × A",),
        ("C = 1 × A",),
        ("C = 1 × widest of B",),
    ]
    assert zones[2].low == pytest.approx(thrust.projection())
    only = target_zones(in_wave(CMB, COMBO[:4]), S)
    assert [z.basis for z in only] == [("Y = 0.618 × W",), ("Y = 1 × W",), ("Y = 1.618 × W",)]


def test_position_text_names_a_pattern_readably() -> None:
    assert position_text(wave_count(TRI, TRIANGLE), None) == "contracting triangle complete"
    assert position_text(wave_count(LD, DIAG), None) == "leading diagonal complete"
    assert position_text(in_wave(CMB, COMBO[:4]), None) == "wave Y in progress"


@pytest.mark.parametrize("scale", ["linear", "log"])
@pytest.mark.parametrize("direction", [UP, DOWN])
@pytest.mark.parametrize("pattern", [Pattern.FLAT, TRI])
def test_a_wave_b_at_exactly_138_2_percent_has_not_crossed_its_level(
    pattern: Pattern, direction: Direction, scale: PriceScale
) -> None:
    rng = random.Random(1)  # noqa: S311
    sign = 1 if direction is UP else -1
    for _ in range(500):
        start = rng.randint(1_000_000, 9_000_000)  # cents
        end = start + sign * rng.randint(1_000, 400_000)
        if scale == "linear":
            b = (end * 1000 - 1382 * (end - start)) / 100_000
        else:
            b = math.exp(math.log(end / 100) - 1.382 * math.log(end / start))
        count = wave_count(pattern, [start / 100, end / 100, b], direction, scale, in_progress=True)
        assert validate(count, S).accepted
        level = hard_level(count)
        ts = count.points[-1].ts + timedelta(hours=4)
        bar = pl.DataFrame({"ts_open": [ts], "h": [b], "l": [b], "c": [b]})
        assert crossed(level, bar, InvalidationTrigger.TRADE_THROUGH) is None, (start, end)
