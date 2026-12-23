from __future__ import annotations

import math
from datetime import timedelta

import pytest

from swellchart.domain import Pattern, PivotKind
from swellchart.settings import WaveSettings
from swellchart.waves.position import hard_level
from swellchart.waves.search import count_thrust
from swellchart.waves.subwaves import SubwaveChecker
from swellchart.waves.thrust import thrust_of, triangle_thrust
from tests.plan_fakes import finer, snapshot
from tests.wave_fakes import DOWN, T0, UP, mirror_linear, points, wave_count

TRI = Pattern.CONTRACTING_TRIANGLE
H, L = PivotKind.HIGH, PivotKind.LOW
BASE = [100.0, 110.0, 103.0, 109.0, 105.0, 108.0]  # A 10, B 7, C 6, D 4, E 3; ten days apart


def day(n: float):  # type: ignore[no-untyped-def]
    return T0 + timedelta(days=n)


def test_an_upward_triangle_thrusts_down() -> None:
    t = triangle_thrust(wave_count(TRI, BASE))
    assert t is not None
    assert t.direction is DOWN
    assert t.widest == 10  # the longer of A (10) and B (7)
    assert t.e_complete
    assert (t.b_end.price, t.d_end.price, t.e_end.price) == (103, 105, 108)
    assert t.stop == 108


def test_a_downward_triangle_thrusts_up() -> None:
    t = triangle_thrust(mirror_linear(wave_count(TRI, BASE), 300.0))
    assert t is not None
    assert t.direction is UP
    assert t.stop == 300 - 108


def test_line_at_interpolates_and_extrapolates_in_a_linear_scale() -> None:
    t = triangle_thrust(wave_count(TRI, BASE))
    assert t is not None
    assert t.line_at(day(20)) == pytest.approx(103)  # B
    assert t.line_at(day(40)) == pytest.approx(105)  # D
    assert t.line_at(day(30)) == pytest.approx(104)
    assert t.line_at(day(50)) == pytest.approx(106)  # E's time: extrapolated
    assert t.line_at(day(10)) == pytest.approx(102)


def test_line_at_follows_the_log_scale() -> None:
    from dataclasses import replace

    count = replace(wave_count(TRI, BASE), scale="log")
    t = triangle_thrust(count)
    assert t is not None
    assert t.line_at(day(30)) == pytest.approx(math.sqrt(103 * 105))
    assert t.line_at(day(50)) == pytest.approx(105 * math.sqrt(105 / 103))
    assert t.widest == pytest.approx(math.log(1.1))
    assert t.target_from(106) == pytest.approx(106 / 1.1)


def test_broken_is_strict_and_goes_the_thrust_way() -> None:
    down = triangle_thrust(wave_count(TRI, BASE))
    assert down is not None
    assert down.broken(103.9, day(30))
    assert not down.broken(104.0, day(30))
    assert not down.broken(110, day(30))
    up = triangle_thrust(mirror_linear(wave_count(TRI, BASE), 300.0))
    assert up is not None
    assert up.broken(196.1, day(30))  # the mirror of 103.9 is 196.1; the line is at 196
    assert not up.broken(196.0, day(30))


def test_target_from_and_projection() -> None:
    t = triangle_thrust(wave_count(TRI, BASE))
    assert t is not None
    assert t.target_from(104) == pytest.approx(94)
    assert t.target_from(104, 1.618) == pytest.approx(104 - 16.18)
    assert t.projection() == pytest.approx(96)  # 106 - 10
    # Not a price: the linear thrust runs below zero.
    assert t.target_from(8) is None
    tiny = triangle_thrust(wave_count(TRI, [5, 15, 6, 14, 8, 12]))
    assert tiny is not None
    assert tiny.projection() is None


def test_the_stop_is_the_complete_triangles_hard_level() -> None:
    for count in (wave_count(TRI, BASE), mirror_linear(wave_count(TRI, BASE), 300.0)):
        t = triangle_thrust(count)
        assert t is not None
        assert t.stop == hard_level(count).price


def test_a_triangle_in_wave_e_is_not_yet_complete() -> None:
    t = triangle_thrust(wave_count(TRI, BASE, in_progress=True))
    assert t is not None
    assert not t.e_complete


def test_no_thrust_for_other_patterns_or_fewer_waves() -> None:
    assert triangle_thrust(wave_count(Pattern.IMPULSE, [100, 110, 104, 125, 118, 130])) is None
    assert triangle_thrust(wave_count(TRI, BASE[:5])) is None
    assert triangle_thrust(wave_count(TRI, BASE[:4], in_progress=True)) is None


def test_thrust_of_a_fits_points() -> None:
    pts = points(BASE)
    t = thrust_of(pts, "linear")
    assert t is not None
    assert t.direction is DOWN
    assert t.e_complete
    assert t.b_end is pts[2]
    assert thrust_of(pts, "linear", e_complete=False) is not None
    assert thrust_of(pts[:5], "linear") is None
    assert thrust_of([], "linear") is None


def test_count_thrust_finds_the_triangle_inside_an_impulses_wave_4() -> None:
    """The impulse's wave 4 (160 to 148) is made of the legs 140, 154, 144, 153.5, 148."""
    hour = timedelta(hours=1)
    s = snapshot(Pattern.IMPULSE, UP, [100, 130, 112, 160, 148, 150], step=10 * hour)
    fine, _ = finer(
        s.points[3].ts,
        [(p, L if i % 2 == 0 else H) for i, p in enumerate([140, 154, 144, 153.5, 148])],
        step=2 * hour,
    )
    count = s.count()
    found = count_thrust(count, WaveSettings(), SubwaveChecker(fine, WaveSettings()))
    assert found is not None
    assert (found.b_end.price, found.d_end.price, found.e_end.price) == (154, 153.5, 148)
    assert found.e_complete
    off = WaveSettings(triangles=False)
    assert count_thrust(count, off, SubwaveChecker(fine, off)) is None
