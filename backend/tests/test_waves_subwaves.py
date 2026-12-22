from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from itertools import pairwise

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.domain import Direction, PivotKind
from swellchart.settings import WaveSettings
from swellchart.waves.model import Point, Structure
from swellchart.waves.subwaves import (
    SubwaveChecker,
    SubwaveStatus,
    flat_three,
    impulse_five,
    leg_points,
    overlapping_five,
    zigzag_three,
)
from tests.wave_fakes import DOWN, T0, UP, brute_five, brute_three, other, points

S = WaveSettings()
H, L = PivotKind.HIGH, PivotKind.LOW


def pt(day: float, price: float, kind: PivotKind, *, conf: bool = True) -> Point:
    ts = T0 + timedelta(days=day)
    return Point(ts, price, kind, ts + timedelta(hours=1) if conf else None)


# ---- leg_points --------------------------------------------------------------------------------


def test_leg_points_without_inner() -> None:
    a, b = pt(0, 1, L), pt(10, 5, H)
    assert leg_points(a, b, []) == [a, b]


def test_leg_points_same_kind_runs_keep_the_more_extreme() -> None:
    a, b = pt(0, 1, L), pt(10, 9, H)
    h1, h2, h3 = pt(1, 4, H), pt(2, 6, H), pt(3, 6, H)
    l1 = pt(4, 3, L)
    out = leg_points(a, b, [h1, h2, h3, l1])
    assert out == [a, h2, l1, b]  # the tie keeps the first of 6 and 6
    l2, l3 = pt(5, 2, L), pt(6, 3, L)
    assert leg_points(a, b, [h1, l2, l3, pt(7, 5, H)])[1:3] == [h1, l2]


def test_leg_points_edges() -> None:
    a, b = pt(0, 1, L), pt(10, 9, H)
    lead = pt(1, 0.5, L)  # same kind as start: never replaces it
    trail = pt(9, 12, H)  # same kind as end: dropped
    mid = pt(5, 5, H)
    out = leg_points(a, b, [lead, mid, pt(6, 3, L), trail])
    assert out[0] is a
    assert out[-1] is b
    assert trail not in out
    assert len(out) % 2 == 0  # odd number of legs = even number of points
    kinds = [p.kind for p in out]
    assert all(x != y for x, y in pairwise(kinds))


def test_leg_points_needs_opposite_kinds() -> None:
    with pytest.raises(ValueError, match="opposite"):
        leg_points(pt(0, 1, L), pt(1, 2, L), [])


# ---- fits --------------------------------------------------------------------------------------


def test_impulse_five_exact() -> None:
    assert impulse_five([0, 10, 5, 20, 14, 25], S) == (1, 2, 3, 4)


@pytest.mark.parametrize(
    "y",
    [
        [0, 10, 5, 20, 9, 25],  # overlap
        [0, 10, 5, 13, 11, 25],  # wave 3 shortest
        [0, 10, 5, 20, 14, 19],  # a truncated sub-five
        [0, 10, -1, 20, 14, 25],  # wave 2 below the start
    ],
)
def test_impulse_five_rejects(y: list[float]) -> None:
    assert impulse_five(y, S) is None


def test_impulse_five_with_seven_legs() -> None:
    # An extra wiggle inside wave 1: the grouping skips the wiggle.
    assert impulse_five([0, 4, 2, 10, 5, 20, 14, 25], S) == (1, 2, 3, 4)
    assert impulse_five([0, 4, 2, 6, 3, 14, 10, 20, 15, 30], S) is not None
    # Seven legs, no valid grouping: wave 3 is always the shortest.
    assert impulse_five([0, 10, 5, 12, 8, 13, 9, 20], S) is None


def test_zigzag_and_flat_fits() -> None:
    assert zigzag_three([0, 10, 5, 16], S) == (1, 2)
    assert flat_three([0, 10, 5, 16], S) is None  # B 50% is under the flat minimum
    assert flat_three([0, 10, 5, 16], WaveSettings(flat_min_b_retracement=0.5)) == (1, 2)
    assert zigzag_three([0, 10, 0.5, 16], S) == (1, 2)
    assert flat_three([0, 10, 0.5, 16], S) == (1, 2)  # B 0.95 passes both
    assert zigzag_three([0, 10, 1.5, 6], S) is None  # C short of A
    assert flat_three([0, 10, 1.5, 6], S) is None  # B 0.85 < 0.9
    assert flat_three([0, 10, 1.5, 6], WaveSettings(flat_min_b_retracement=0.618)) == (1, 2)
    assert flat_three([0, 10, -4, 6], S) is None  # B 1.4
    assert flat_three([0, 10, -3.82, 6], S) == (1, 2)  # B 1.382 inclusive
    assert zigzag_three([0, 10, 0, 16], S) is None  # B 100%


# ---- brute force -------------------------------------------------------------------------------


@settings(max_examples=300, deadline=None)
@given(y=st.lists(st.integers(0, 12), min_size=6, max_size=14).filter(lambda v: len(v) % 2 == 0))
def test_impulse_five_agrees_with_brute_force(y: list[int]) -> None:
    assert (impulse_five(y, S) is not None) == brute_five(y)


@settings(max_examples=300, deadline=None)
@given(y=st.lists(st.integers(0, 12), min_size=4, max_size=14).filter(lambda v: len(v) % 2 == 0))
def test_threes_agree_with_brute_force(y: list[int]) -> None:
    assert (zigzag_three(y, S) is not None) == brute_three(y, flat=False)
    assert (flat_three(y, S) is not None) == brute_three(y, flat=True)


# ---- checker -----------------------------------------------------------------------------------


def _wave_pair(prices: tuple[float, float], direction: Direction = UP) -> tuple[Point, Point]:
    p = points(list(prices), direction)
    return p[0], p[1]


def _checker(start: Point, end: Point, inner: Sequence[float], **kw: object) -> SubwaveChecker:
    """A checker over `inner` prices spread evenly between start and end."""
    pts = [start]
    step = (end.ts - start.ts) / (len(inner) + 1)
    kind = other(start.kind)
    for j, price in enumerate(inner, start=1):
        ts = start.ts + step * j
        pts.append(Point(ts, float(price), kind, ts + timedelta(days=1)))
        kind = other(kind)
    return SubwaveChecker(pts, S, **kw)  # type: ignore[arg-type]


def test_check_unresolved_and_match_and_mismatch() -> None:
    s, e = _wave_pair((100, 125))
    assert (
        _checker(s, e, []).check(s, e, Structure.FIVE, "linear").status is SubwaveStatus.UNRESOLVED
    )
    three = _checker(s, e, [110, 105]).check(s, e, Structure.FIVE, "linear")
    assert (three.status, three.legs) == (SubwaveStatus.UNRESOLVED, 3)
    ok = _checker(s, e, [110, 105, 120, 114]).check(s, e, Structure.FIVE, "linear")
    assert ok.status is SubwaveStatus.MATCH
    assert ok.points is not None
    assert [p.price for p in ok.points] == [100, 110, 105, 120, 114, 125]
    bad = _checker(s, e, [110, 105, 109, 107]).check(s, e, Structure.FIVE, "linear")
    assert bad.status is SubwaveStatus.MISMATCH
    t = _checker(s, e, [110, 105]).check(s, e, Structure.THREE, "linear")
    assert t.status is SubwaveStatus.MATCH
    assert [p.price for p in t.points or ()] == [100, 110, 105, 125]


def test_check_mirror_gives_the_same_status() -> None:
    s, e = _wave_pair((200, 175), DOWN)
    inner = [190, 195, 180, 186]  # the mirror of the exact five around 150
    c = _checker(s, e, inner).check(s, e, Structure.FIVE, "linear")
    assert c.status is SubwaveStatus.MATCH


def test_check_log_differs_from_linear() -> None:
    # Wave 3 is 4 shorter than wave 1 in price terms is a linear pass but a log failure.
    s, e = _wave_pair((100, 400))
    inner = [200, 150, 260, 210]  # waves 1,3,5: 100, 110, 190 -> L3 > L1 in linear
    assert _checker(s, e, inner).check(s, e, Structure.FIVE, "linear").status is SubwaveStatus.MATCH
    inner2 = [200, 150, 245, 200]  # linear: 100, 95, 200 -> wave 3 shortest; use log below
    lin = _checker(s, e, inner2).check(s, e, Structure.FIVE, "linear").status
    log = _checker(s, e, inner2).check(s, e, Structure.FIVE, "log").status
    assert lin is SubwaveStatus.MISMATCH
    assert log is SubwaveStatus.MISMATCH
    inner3 = [200, 150, 270, 215]  # linear L1=100,L3=120,L5=185 pass; log L3=ln1.8<ln2: fail
    assert (
        _checker(s, e, inner3).check(s, e, Structure.FIVE, "linear").status is SubwaveStatus.MATCH
    )
    assert (
        _checker(s, e, inner3).check(s, e, Structure.FIVE, "log").status is SubwaveStatus.MISMATCH
    )


def test_checker_ignores_unconfirmed_and_late_pivots() -> None:
    s, e = _wave_pair((100, 125))
    base = [
        pt(1, 110, H),
        pt(2, 105, L),
        pt(3, 120, H),
        pt(4, 114, L),
    ]
    assert (
        SubwaveChecker(base, S).check(s, e, Structure.FIVE, "linear").status is SubwaveStatus.MATCH
    )
    late = [*base[:3], pt(4, 114, L, conf=False)]
    assert (
        SubwaveChecker(late, S).check(s, e, Structure.FIVE, "linear").status
        is SubwaveStatus.UNRESOLVED
    )
    as_of = base[-1].confirmed_at
    assert as_of is not None
    early = SubwaveChecker(base, S, as_of=as_of - timedelta(minutes=1))
    assert early.as_of == as_of - timedelta(minutes=1)
    assert early.check(s, e, Structure.FIVE, "linear").status is SubwaveStatus.UNRESOLVED
    assert SubwaveChecker.empty(S).check(s, e, Structure.THREE, "linear").legs == 1


def test_checker_caches() -> None:
    s, e = _wave_pair((100, 125))
    ch = _checker(s, e, [110, 105, 120, 114])
    first = ch.check(s, e, Structure.FIVE, "linear")
    assert ch.check(s, e, Structure.FIVE, "linear") is first


def test_a_five_that_only_overlaps_might_be_a_diagonal() -> None:
    s, e = _wave_pair((118, 130))
    ch = _checker(s, e, [124, 121, 127, 123.5])
    c = ch.check(s, e, Structure.FIVE, "linear", diagonal_ok=True)
    assert (c.status, c.legs) == (SubwaveStatus.UNRESOLVED, 5)
    # a wave that cannot be a diagonal (an impulse's wave 3) is rejected, and cached separately
    no = ch.check(s, e, Structure.FIVE, "linear")
    assert no.status is SubwaveStatus.MISMATCH
    assert ch.check(s, e, Structure.FIVE, "linear", diagonal_ok=True) is c
    assert impulse_five([118, 124, 121, 127, 123.5, 130], S) is None
    assert overlapping_five([118, 124, 121, 127, 123.5, 130], S) == (1, 2, 3, 4)
    assert overlapping_five([0, 10, 5, 13, 11, 25], S) is None  # wave 3 shortest: still no
    assert overlapping_five([0, 10, 5, 20, 3, 25], S) is None  # wave 4 below wave 2


def test_a_three_of_five_legs_without_a_grouping_might_be_a_triangle() -> None:
    s, e = _wave_pair((125, 120), DOWN)
    c = _checker(s, e, [117, 123, 119, 122]).check(s, e, Structure.THREE, "linear")
    assert (c.status, c.legs) == (SubwaveStatus.UNRESOLVED, 5)
    s3, e3 = _wave_pair((100, 108))
    three = _checker(s3, e3, [110, 105]).check(s3, e3, Structure.THREE, "linear")
    assert three.status is SubwaveStatus.MISMATCH  # three legs: no triangle possible


def test_a_subwave_five_ending_level_with_its_third_wave_is_not_truncated() -> None:
    assert impulse_five([0, 10, 5, 20, 14, 20], S) is not None
    assert impulse_five([0, 10, 5, 20, 14, 19.9], S) is None
