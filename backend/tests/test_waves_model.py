from __future__ import annotations

import math
from dataclasses import replace
from datetime import timedelta

import pytest

from swellchart.domain import Degree, Direction, Pattern, PivotKind
from swellchart.settings import WaveSettings
from swellchart.waves.measure import Geometry, from_scale, orient, scale_for, to_scale
from swellchart.waves.model import (
    ALLOWED_POSITIONS,
    COMPLETE_AT,
    PATTERN_STRUCTURE,
    PATTERN_WAVES,
    Point,
    Structure,
    WaveCount,
    wave_contents,
)
from tests.wave_fakes import DOWN, T0, UP, points, wave_count

IMPULSE = [100, 110, 104, 125, 118, 130]


def test_every_pattern_has_waves_and_positions() -> None:
    assert set(PATTERN_WAVES) == set(ALLOWED_POSITIONS)
    assert [lab for lab, _ in PATTERN_WAVES[Pattern.FLAT]] == ["A", "B", "C"]


def test_every_pattern_is_supported() -> None:
    assert set(PATTERN_WAVES) == set(Pattern)
    assert set(PATTERN_STRUCTURE) == set(Pattern)
    for pattern, waves in PATTERN_WAVES.items():
        count = wave_count(pattern, [10, 20, 15, 25, 18, 28][: len(waves) + 1])
        assert count.waves == len(waves)


def test_a_three_wave_combination_is_complete() -> None:
    c = wave_count(Pattern.COMBINATION, [100, 110, 105, 118])
    assert c.labels == ("W", "X", "Y")
    assert list(c.complete_waves()) == [1, 2, 3]
    assert COMPLETE_AT[Pattern.COMBINATION] == frozenset({3, 5})


def test_complete_at_is_the_last_wave_but_for_combinations() -> None:
    for pattern, waves in PATTERN_WAVES.items():
        if pattern is not Pattern.COMBINATION:
            assert COMPLETE_AT[pattern] == frozenset({len(waves)})


def test_pattern_structure() -> None:
    five = {Pattern.IMPULSE, Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL}
    for pattern, structure in PATTERN_STRUCTURE.items():
        assert structure is (Structure.FIVE if pattern in five else Structure.THREE)


IMP, LD, ED = Pattern.IMPULSE, Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL
ZZ, FL, TRI, CMB = (
    Pattern.ZIGZAG,
    Pattern.FLAT,
    Pattern.CONTRACTING_TRIANGLE,
    Pattern.COMBINATION,
)

# The grammar written out once more, by hand (parent, wave) -> patterns.
CONTENTS = {
    (IMP, 1): {IMP, LD},
    (IMP, 2): {ZZ, FL, CMB},
    (IMP, 3): {IMP},
    (IMP, 4): {ZZ, FL, TRI, CMB},
    (IMP, 5): {IMP, ED},
    (ZZ, 1): {IMP, LD},
    (ZZ, 2): {ZZ, FL, TRI, CMB},
    (ZZ, 3): {IMP, ED},
    (FL, 1): {ZZ},
    (FL, 2): {ZZ, FL, TRI, CMB},
    (FL, 3): {IMP, ED},
    (LD, 1): {IMP, ZZ},
    (LD, 2): {ZZ},
    (LD, 3): {IMP, ZZ},
    (LD, 4): {ZZ},
    (LD, 5): {IMP, ZZ},
    **{(ED, w): {ZZ} for w in range(1, 6)},
    **{(TRI, w): {ZZ, FL} for w in range(1, 6)},
    (CMB, 1): {ZZ, FL},
    (CMB, 2): {ZZ, FL, TRI},
    (CMB, 3): {ZZ, FL, TRI},
    (CMB, 4): {ZZ, FL, TRI},
    (CMB, 5): {ZZ, FL, TRI},
}


@pytest.mark.parametrize(("key", "held"), sorted(CONTENTS.items(), key=str))
def test_wave_contents_table(key: tuple[Pattern, int], held: set[Pattern]) -> None:
    assert wave_contents(*key) == held


def test_a_combination_y_is_a_triangle_only_when_it_ends_the_count() -> None:
    assert TRI in wave_contents(CMB, 3)
    assert TRI in wave_contents(CMB, 3, last=True)
    assert TRI not in wave_contents(CMB, 3, last=False)
    assert TRI in wave_contents(CMB, 5, last=False)


def test_allowed_positions_are_derived_from_the_grammar() -> None:
    assert {"1", "A"} <= ALLOWED_POSITIONS[LD]
    assert {"5", "C"} <= ALLOWED_POSITIONS[ED]
    assert ALLOWED_POSITIONS[TRI] == {"4", "B", "X", "Y", "Z"}
    assert ALLOWED_POSITIONS[CMB] == {"2", "4", "B"}
    assert ALLOWED_POSITIONS[IMP] >= {"1", "3", "5", "A", "C"}


def test_too_many_or_too_few_points() -> None:
    with pytest.raises(ValueError, match="points"):
        wave_count(Pattern.IMPULSE, [1, 2, 1.5, 3, 2, 4, 3])
    with pytest.raises(ValueError, match="points"):
        WaveCount(Pattern.IMPULSE, UP, points([1]), "linear")


def test_timestamps_must_increase() -> None:
    pts = list(points([1, 2, 1.5]))
    pts[2] = replace(pts[2], ts=pts[1].ts)
    with pytest.raises(ValueError, match="increasing"):
        WaveCount(Pattern.ZIGZAG, UP, tuple(pts), "linear")


def test_kinds_must_start_right_and_alternate() -> None:
    pts = list(points([1, 2, 1.5]))
    with pytest.raises(ValueError, match="P0"):
        WaveCount(Pattern.ZIGZAG, DOWN, tuple(pts), "linear")
    pts[1] = replace(pts[1], kind=PivotKind.LOW)
    with pytest.raises(ValueError, match="P1"):
        WaveCount(Pattern.ZIGZAG, UP, tuple(pts), "linear")


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf])
def test_prices_must_be_positive_and_finite(bad: float) -> None:
    with pytest.raises(ValueError, match="price"):
        WaveCount(Pattern.ZIGZAG, UP, points([1, 2, bad]), "linear")


def test_only_the_last_point_may_be_unconfirmed() -> None:
    pts = list(points([1, 2, 1.5]))
    pts[1] = replace(pts[1], confirmed_at=None)
    with pytest.raises(ValueError, match="unconfirmed"):
        WaveCount(Pattern.ZIGZAG, UP, tuple(pts), "linear", True)
    with pytest.raises(ValueError, match="last_in_progress"):
        WaveCount(Pattern.ZIGZAG, UP, points([1, 2, 1.5], provisional_last=True), "linear")


def test_complete_waves_labels_structure_direction() -> None:
    c = wave_count(Pattern.IMPULSE, IMPULSE)
    assert c.waves == 5
    assert list(c.complete_waves()) == [1, 2, 3, 4, 5]
    assert c.labels == ("1", "2", "3", "4", "5")
    assert [c.structure(w) for w in range(1, 6)] == [Structure.FIVE, Structure.THREE] * 2 + [
        Structure.FIVE
    ]
    assert c.wave_direction(1) is UP
    assert c.wave_direction(2) is DOWN
    part = wave_count(Pattern.IMPULSE, IMPULSE[:4], in_progress=True)
    assert list(part.complete_waves()) == [1, 2]
    assert part.labels == ("1", "2", "3")
    flat = wave_count(Pattern.FLAT, [100, 110, 100.5, 111], UP)
    assert flat.structure(1) is Structure.THREE
    assert flat.structure(3) is Structure.FIVE
    down = wave_count(Pattern.ZIGZAG, [200, 190, 195, 180], DOWN)
    assert down.wave_direction(1) is DOWN
    assert down.wave_direction(2) is UP


def test_check_as_of() -> None:
    c = wave_count(Pattern.IMPULSE, IMPULSE)
    last = c.points[-1].confirmed_at
    assert last is not None
    c.check_as_of(last)
    with pytest.raises(ValueError, match="confirmed after"):
        c.check_as_of(last - timedelta(microseconds=1))
    prog = wave_count(Pattern.IMPULSE, IMPULSE[:4], in_progress=True)
    prog.check_as_of(prog.points[-1].ts + timedelta(days=1))
    with pytest.raises(ValueError, match="not before"):
        prog.check_as_of(prog.points[-1].ts)


def test_geometry_scales_and_directions() -> None:
    up = wave_count(Pattern.ZIGZAG, [100, 200, 150, 300])
    lin = Geometry.of(up)
    assert lin.y == (100, 200, 150, 300)
    assert lin.length(1) == 100
    assert lin.duration(2) == 10 * 86400
    assert lin.price(150) == 150
    log = Geometry.of(replace(up, scale="log"))
    assert log.y[1] == pytest.approx(math.log(200))
    assert log.price(log.y[3]) == pytest.approx(300)
    down = wave_count(Pattern.ZIGZAG, [300, 200, 250, 100], DOWN)
    gd = Geometry.of(down)
    assert gd.y == (-300, -200, -250, -100)
    assert gd.price(-250) == 250
    gl = Geometry.of(replace(down, scale="log"))
    assert gl.price(gl.y[2]) == pytest.approx(250)


def test_log_mirror_is_the_reciprocal() -> None:
    prices = [100.0, 200.0, 150.0, 300.0]
    up = wave_count(Pattern.ZIGZAG, prices, UP, "log")
    down = wave_count(Pattern.ZIGZAG, [1 / p for p in prices], DOWN, "log")
    assert Geometry.of(down).y == pytest.approx(Geometry.of(up).y)


def test_scale_helpers() -> None:
    assert from_scale(to_scale(123.0, "log"), "log") == pytest.approx(123.0)
    assert orient(orient(5.0, DOWN), DOWN) == 5.0
    s = WaveSettings()
    assert scale_for(Degree.CYCLE, s) == "log"
    assert scale_for(Degree.PRIMARY, s) == "log"
    assert scale_for(Degree.MINOR, s) == "linear"


def test_point_is_a_pivot() -> None:
    p = Point(T0, 1.0, PivotKind.LOW)
    assert p.confirmed_at is None
    assert Direction.UP.value == "up"
