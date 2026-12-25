from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from itertools import pairwise

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.domain import Direction, Pattern, PivotKind
from swellchart.settings import WaveSettings
from swellchart.waves.model import PivotLike, Point, Structure
from swellchart.waves.subwaves import (
    CORRECTIVE_CANDIDATES,
    CORRECTIVE_KEPT,
    MAX_FIT_LEGS,
    SubwaveCheck,
    SubwaveChecker,
    SubwaveStatus,
    combination_three,
    diagonal_five,
    flat_three,
    impulse_five,
    leg_points,
    overlapping_five,
    triangle_three,
    zigzag_three,
)
from tests.wave_fakes import (
    ALL_FAMILIES,
    DOWN,
    T0,
    UP,
    brute_combination,
    brute_diagonal,
    brute_five,
    brute_three,
    brute_triangle,
    diagonal_holds,
    other,
    points,
    triangle_holds,
)

S = ALL_FAMILIES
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


def _checker(
    start: Point,
    end: Point,
    inner: Sequence[float],
    cfg: WaveSettings = S,
    **kw: object,
) -> SubwaveChecker:
    """A checker over `inner` prices spread evenly between start and end."""
    pts = [start]
    step = (end.ts - start.ts) / (len(inner) + 1)
    kind = other(start.kind)
    for j, price in enumerate(inner, start=1):
        ts = start.ts + step * j
        pts.append(Point(ts, float(price), kind, ts + timedelta(days=1)))
        kind = other(kind)
    return SubwaveChecker(pts, cfg, **kw)  # type: ignore[arg-type]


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


def test_legs_of_a_wave_in_progress_count_like_a_checked_one() -> None:
    s, e = _wave_pair((100, 125))
    for inner in ([], [110, 105], [110, 105, 120, 114], [110, 105, 109, 107]):
        checker = _checker(s, e, inner)
        assert checker.legs(s, e) == checker.check(s, e, Structure.FIVE, "linear").legs
        assert checker.legs(s, e) == len(inner) + 1
    assert SubwaveChecker.empty(S).legs(s, e) == 1


def test_legs_ignore_pivots_confirmed_after_as_of() -> None:
    s, e = _wave_pair((100, 125))
    # `_checker` confirms each inner pivot a day after its own time.
    all_known = _checker(s, e, [110, 105, 120, 114], as_of=e.ts + timedelta(days=2))
    none_known = _checker(s, e, [110, 105, 120, 114], as_of=s.ts)
    assert (all_known.legs(s, e), none_known.legs(s, e)) == (5, 1)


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


# ---- the v2 fits: contracting diagonals, triangles, combinations ---------------------------------

OFF = WaveSettings(diagonals=False, triangles=False, combinations=False)
DIAG = [0, 10, 3, 11.5, 5.5, 12.5]  # legs 10, 7, 8.5, 6, 7: contracting
TRI = [0, 10, 3, 9, 5, 8]  # legs 10, 7, 6, 4, 3
# Sideways: no zigzag or flat reads these legs whole, but W (a zigzag), X and Y (a flat) do.
SIDEWAYS = [0, 10, 5, 10.5, 6, 9, 6.2, 9]
# A triple three whose last seven legs are no zigzag or flat.
TRIPLE = [0, 10, 5, 12, 8, 14, 10, 16, 11, 12.5, 11.5, 13]


def even(n: int) -> list[float]:
    return [float(i) for i in range(n)]


def test_diagonal_five_exact() -> None:
    assert diagonal_five(even(6), DIAG, S) == (1, 2, 3, 4)
    # Seven legs: wave 3 ends at index 5, not at the lower 9 (which does not pass wave 1).
    seven = [0, 10, 3, 9, 8, 11.5, 5.5, 12.5]
    assert diagonal_five(even(8), seven, S) == (1, 2, 5, 6)


@pytest.mark.parametrize(
    "y",
    [
        [0, 10, 0, 11.5, 5.5, 12.5],  # wave 2 back to the start
        [0, 10, 3, 9, 5.5, 12.5],  # wave 3 short of wave 1's end
        [0, 10, 3, 13, 5.5, 14.5],  # wave 3 as long as wave 1
        [0, 10, 3, 11.5, 11, 12.5],  # wave 4 above wave 1: no overlap
        [0, 10, 3, 11.5, 4.5, 12.5],  # wave 4 as long as wave 2
        [0, 10, 3, 11.5, 5.5, 11],  # wave 5 short of wave 3's end
        [0, 10, 3, 11.5, 5.5, 14],  # wave 5 longer than wave 3
    ],
)
def test_diagonal_five_rejects(y: list[float]) -> None:
    assert diagonal_five(even(6), y, S) is None
    assert not brute_diagonal(even(6), y)


def test_diagonal_five_needs_converging_lines() -> None:
    # The same legs with a long wave 4 flatten the 2-4 line below the 1-3 line.
    t = [0.0, 1.0, 2.0, 3.0, 40.0, 41.0]
    assert diagonal_five(t, DIAG, S) is None
    # Parallel lines: y4 - y2 == y3 - y1 over equal times.
    assert diagonal_five(even(6), [0, 10, 3, 11.5, 4.5, 12.5], S) is None


def test_diagonal_five_wants_each_group_to_end_at_its_extreme() -> None:
    inner_beyond = [0, 12, 5, 10, 3, 11.5, 5.5, 12.5]
    # Ending wave 1 at the 10 would fit, but the 12 inside it goes beyond.
    assert not brute_diagonal(even(8), inner_beyond)
    assert diagonal_five(even(8), inner_beyond, S) is None


def test_triangle_three_exact() -> None:
    assert triangle_three(TRI, S) == (1, 2, 3, 4)
    assert triangle_three([0, 10, -3.82, 9, 5, 8], S) == (1, 2, 3, 4)  # B 138.2% passes
    assert triangle_three([0, 10, 3, 10, 4, 8], S) == (1, 2, 3, 4)  # C level with A, D above B


@pytest.mark.parametrize(
    "y",
    [
        [0, 10, -5, 9, 5, 8],  # B 150% of A
        [0, 10, 3, 10.5, 5, 8],  # C beyond A
        [0, 10, 3, 9, 2.5, 8],  # D beyond B
        [0, 10, 3, 9, 5, 9.5],  # E beyond C
        [0, 10, 3, 10, 3, 8],  # A-C and B-D both flat: no convergence
        [0, 10, 3, 9, 5],  # four legs
    ],
)
def test_triangle_three_rejects(y: list[float]) -> None:
    assert triangle_three(y, S) is None
    assert not brute_triangle(y)


def test_combination_three_double_and_triple() -> None:
    assert combination_three(SIDEWAYS, S) == (3, 4)
    # Seven legs of W-X-Y read as one zigzag, so the double three is found first (a triple three
    # is tried only when no double fits).
    assert combination_three(TRIPLE, S) == (7, 8)
    # Y and Z level with W's end each time, X2 overlapping: only the triple reads.
    triple = [0, 10, 5, 12, 8, 11.5, 9, 12, 9.5, 11.5, 10, 12]
    got = combination_three(triple, S)
    assert got is None or len(got) in (2, 4)
    assert (got is not None) == brute_combination(triple)


def test_combination_three_rejects() -> None:
    assert combination_three([0, 10, 5, 12], S) is None  # too few legs
    # X retraces all of W.
    assert combination_three([-1, 10, 5, 12, -2, 9, 4, 9], S) is None
    # W is no zigzag or flat.
    assert combination_three([0, 10, -9, 12, 6, 9, 6.2, 9], S) is None


@settings(max_examples=200, deadline=None)
@given(
    steps=st.lists(st.integers(1, 12), min_size=5, max_size=13).filter(lambda v: len(v) % 2 == 1),
    gaps=st.lists(st.integers(1, 6), min_size=13, max_size=13),
    seed=st.integers(0, 1),
)
def test_diagonal_five_agrees_with_brute_force(
    steps: list[int], gaps: list[int], seed: int
) -> None:
    y = _walk(steps)
    t = _times(gaps, len(y))
    found = diagonal_five(t, y, S)
    assert (found is not None) == brute_diagonal(t, y)
    if found is not None:
        assert diagonal_holds(t, y, found)


@settings(max_examples=200, deadline=None)
@given(
    steps=st.lists(st.integers(1, 12), min_size=5, max_size=13).filter(lambda v: len(v) % 2 == 1)
)
def test_triangle_three_agrees_with_brute_force(steps: list[int]) -> None:
    y = _walk(steps)
    found = triangle_three(y, S)
    assert (found is not None) == brute_triangle(y)
    if found is not None:
        assert triangle_holds(y, found)


@settings(max_examples=200, deadline=None)
@given(
    steps=st.lists(st.integers(1, 12), min_size=7, max_size=13).filter(lambda v: len(v) % 2 == 1)
)
def test_combination_three_agrees_with_brute_force(steps: list[int]) -> None:
    y = _walk(steps)
    assert (combination_three(y, S) is not None) == brute_combination(y, S.flat_min_b_retracement)


def _walk(steps: list[int]) -> list[float]:
    """Alternating legs from 0: up by steps[0], down by steps[1], ... (an upward wave)."""
    y = [0.0]
    for i, step in enumerate(steps):
        y.append(y[-1] + (step if i % 2 == 0 else -step))
    return y


def _times(gaps: list[int], n: int) -> list[float]:
    t = [0.0]
    for g in gaps[: n - 1]:
        t.append(t[-1] + g)
    return t


# ---- the checker uses them -----------------------------------------------------------------------


def _rising(prices: Sequence[float], offset: float = 100) -> tuple[Point, Point, list[float]]:
    s, e = _wave_pair((offset + prices[0], offset + prices[-1]))
    return s, e, [offset + p for p in prices[1:-1]]


def test_a_contracting_diagonal_five_matches_with_its_flag() -> None:
    s, e, inner = _rising(DIAG)
    ch = _checker(s, e, inner)
    c = ch.check(s, e, Structure.FIVE, "linear", diagonal_ok=True)
    assert (c.status, c.fit) == (SubwaveStatus.MATCH, Pattern.LEADING_DIAGONAL)
    assert c.points is not None
    assert [p.price for p in c.points] == [100 + v for v in DIAG]
    # Without the flag (an impulse's wave 3) it is a mismatch; the cache keeps both apart.
    assert ch.check(s, e, Structure.FIVE, "linear").status is SubwaveStatus.MISMATCH
    # With the family off it stays what v1 said: unresolved.
    off = _checker(s, e, inner, OFF).check(s, e, Structure.FIVE, "linear", diagonal_ok=True)
    assert (off.status, off.fit) == (SubwaveStatus.UNRESOLVED, None)


def test_a_contracting_triangle_three_matches_with_its_flag() -> None:
    s, e, inner = _rising(TRI)
    ch = _checker(s, e, inner)
    c = ch.check(s, e, Structure.THREE, "linear", triangle_ok=True)
    assert (c.status, c.fit) == (SubwaveStatus.MATCH, Pattern.CONTRACTING_TRIANGLE)
    assert ch.check(s, e, Structure.THREE, "linear").status is SubwaveStatus.UNRESOLVED
    only_triangles_off = ALL_FAMILIES.model_copy(update={"triangles": False})
    off = _checker(s, e, inner, only_triangles_off).check(
        s, e, Structure.THREE, "linear", triangle_ok=True
    )
    assert off.status is SubwaveStatus.UNRESOLVED


def test_a_combination_matches_with_its_flag() -> None:
    s, e, inner = _rising(SIDEWAYS)
    ch = _checker(s, e, inner)
    assert ch.check(s, e, Structure.THREE, "linear").status is SubwaveStatus.UNRESOLVED
    c = ch.check(s, e, Structure.THREE, "linear", combination_ok=True)
    assert (c.status, c.fit) == (SubwaveStatus.MATCH, Pattern.COMBINATION)
    off = _checker(s, e, inner, ALL_FAMILIES.model_copy(update={"combinations": False})).check(
        s, e, Structure.THREE, "linear", combination_ok=True
    )
    assert off.status is SubwaveStatus.UNRESOLVED


def test_v1_fits_report_their_pattern() -> None:
    s, e = _wave_pair((100, 125))
    five = _checker(s, e, [110, 105, 120, 114]).check(s, e, Structure.FIVE, "linear")
    assert five.fit is Pattern.IMPULSE
    three = _checker(s, e, [110, 105]).check(s, e, Structure.THREE, "linear")
    assert three.fit is Pattern.ZIGZAG


def test_the_new_fits_give_up_above_the_leg_cap() -> None:
    # A contracting triangle with many legs (a 29-leg wave): unresolved, not searched.
    inner = [110, 103, 109, 105] + [106, 107] * 12
    assert len(inner) + 1 > MAX_FIT_LEGS
    s, e = _wave_pair((100, 108))
    c = _checker(s, e, inner).check(s, e, Structure.THREE, "linear", triangle_ok=True)
    assert (c.status, c.fit) == (SubwaveStatus.UNRESOLVED, None)


def test_every_v1_status_is_unchanged_with_the_families_off() -> None:
    cases: list[tuple[tuple[float, float], list[float], Structure]] = [
        ((100, 125), [110, 105, 120, 114], Structure.FIVE),
        ((100, 125), [110, 105, 109, 107], Structure.FIVE),
        ((100, 125), [110, 105], Structure.THREE),
        ((118, 130), [124, 121, 127, 123.5], Structure.FIVE),
        ((100, 108), [110, 103, 109, 105], Structure.THREE),
    ]
    for prices, inner, structure in cases:
        s, e = _wave_pair(prices)
        v1 = _checker(s, e, inner, OFF).check(
            s, e, structure, "linear", diagonal_ok=True, triangle_ok=True, combination_ok=True
        )
        plain = _checker(s, e, inner).check(s, e, structure, "linear")
        assert v1.status is plain.status or plain.status is SubwaveStatus.MISMATCH
        assert v1.status is not SubwaveStatus.MATCH or v1.fit in (
            Pattern.IMPULSE,
            Pattern.ZIGZAG,
            Pattern.FLAT,
        )


# ---- where a wave may really end ----------------------------------------------------------------


class _Spy(SubwaveChecker):
    """Records which ends `corrective` is asked about and answers like a triangle fit."""

    def __init__(self, pivots: Sequence[PivotLike], fits: set[float]) -> None:
        super().__init__(pivots, S)
        self.asked: list[float] = []
        self._fits = fits

    def corrective(
        self,
        start: PivotLike,
        end: PivotLike,
        scale: str,
        *,
        triangle_ok: bool,
        combination_ok: bool,
    ) -> SubwaveCheck | None:
        self.asked.append(end.price)
        if end.price in self._fits:
            return SubwaveCheck(
                Structure.THREE, 5, SubwaveStatus.MATCH, None, Pattern.CONTRACTING_TRIANGLE
            )
        return None


def _highs(prices: Sequence[float], day0: int = 1) -> list[Point]:
    """Alternating highs and lows from day0: the prices at odd positions are the lows between."""
    out: list[Point] = []
    for i, price in enumerate(prices):
        out.append(pt(day0 + i, price, H if i % 2 == 0 else L))
    return out


def test_corrective_ends_picks_suffix_extremes_earliest_first() -> None:
    start = pt(0, 100, L)
    extreme = pt(1, 110, H)
    # highs after the extreme: 109 (day 3), 108 (day 5), 108.5 (day 7: more extreme than 108)
    later = [
        pt(2, 103, L),
        pt(3, 109, H),
        pt(4, 105, L),
        pt(5, 108, H),
        pt(6, 104, L),
        pt(7, 108.5, H),
    ]
    spy = _Spy([extreme, *later], {109.0, 108.5})
    out = spy.corrective_ends(
        start, extreme, T0 + timedelta(days=9), "linear", triangle_ok=True, combination_ok=False
    )
    # 108 is not a suffix extreme (108.5 comes after it): only 108.5 and 109 are tried.
    assert spy.asked == [109.0, 108.5]
    assert [(q.price, f) for q, f in out] == [
        (109.0, Pattern.CONTRACTING_TRIANGLE),
        (108.5, Pattern.CONTRACTING_TRIANGLE),
    ]


def test_corrective_ends_tries_at_most_the_limit_and_skips_pivots_beyond_the_extreme() -> None:
    start = pt(0, 100, L)
    extreme = pt(1, 120, H)
    later: list[Point] = []
    for i, high in enumerate(range(119, 108, -1)):
        later += [pt(2 + 2 * i, 90 + i, L), pt(3 + 2 * i, high, H)]
    beyond = pt(28, 121, L)  # a low: never a candidate for a wave ending at a high
    spy = _Spy([extreme, *later, beyond], set())
    spy.corrective_ends(
        start, extreme, T0 + timedelta(days=40), "linear", triangle_ok=True, combination_ok=True
    )
    assert spy.asked == [119.0 - i for i in range(CORRECTIVE_CANDIDATES)]
    higher = pt(13, 125, H)
    spy2 = _Spy([extreme, *later[:4], higher], set())
    spy2.corrective_ends(
        start, extreme, T0 + timedelta(days=40), "linear", triangle_ok=True, combination_ok=True
    )
    assert 125.0 not in spy2.asked  # beyond the extreme


def test_corrective_ends_only_looks_before_the_closing_pivot_and_caches() -> None:
    start = pt(0, 100, L)
    extreme = pt(1, 110, H)
    later = [pt(2, 103, L), pt(3, 109, H), pt(4, 105, L), pt(5, 108, H)]
    spy = _Spy([extreme, *later], {108.0})
    before = T0 + timedelta(days=5)  # the 108 high is not before it
    first = spy.corrective_ends(
        start, extreme, before, "linear", triangle_ok=True, combination_ok=False
    )
    assert spy.asked == [109.0]
    assert first == ()
    again = spy.corrective_ends(
        start, extreme, before, "linear", triangle_ok=True, combination_ok=False
    )
    assert again is first
    assert spy.asked == [109.0]  # the second call came from the cache


def test_corrective_finds_a_real_triangle_end() -> None:
    start = pt(0, 100, L)
    pivots = [pt(1, 110, H), pt(2, 103, L), pt(3, 109, H), pt(4, 105, L), pt(5, 108, H)]
    ch = SubwaveChecker(pivots, S)
    got = ch.corrective(start, pivots[-1], "linear", triangle_ok=True, combination_ok=False)
    assert got is not None
    assert got.fit is Pattern.CONTRACTING_TRIANGLE
    assert got.points is not None
    assert [p.price for p in got.points] == [100, 110, 103, 109, 105, 108]
    assert (
        ch.corrective(start, pivots[-1], "linear", triangle_ok=False, combination_ok=False) is None
    )
    assert (
        SubwaveChecker(pivots, OFF).corrective(
            start, pivots[-1], "linear", triangle_ok=True, combination_ok=True
        )
        is None
    )
    # A leg too few: no triangle.
    assert ch.corrective(start, pivots[2], "linear", triangle_ok=True, combination_ok=True) is None


def test_corrective_ends_keeps_the_fits_closest_to_the_leg_ratios() -> None:
    """Of the ends that fit, the two whose legs sit best in 0.618 to 0.8 are kept."""

    class Fits(_Spy):
        def corrective(
            self,
            start: PivotLike,
            end: PivotLike,
            scale: str,
            *,
            triangle_ok: bool,
            combination_ok: bool,
        ) -> SubwaveCheck:
            ratio = {119.0: 0.3, 118.0: 0.7, 117.0: 0.95, 116.0: 0.65}[end.price]
            legs = [10.0 * ratio**i for i in range(5)]
            prices = [100.0]
            for i, leg in enumerate(legs):
                prices.append(prices[-1] + leg if i % 2 == 0 else prices[-1] - leg)
            pts = tuple(pt(i, p, L) for i, p in enumerate(prices))
            return SubwaveCheck(
                Structure.THREE, 5, SubwaveStatus.MATCH, pts, Pattern.CONTRACTING_TRIANGLE
            )

    later: list[Point] = []
    for i, high in enumerate([119, 118, 117, 116]):
        later += [pt(2 + 2 * i, 90 + i, L), pt(3 + 2 * i, high, H)]
    spy = Fits([pt(1, 120, H), *later], set())
    out = spy.corrective_ends(
        pt(0, 100, L),
        pt(1, 120, H),
        T0 + timedelta(days=30),
        "linear",
        triangle_ok=True,
        combination_ok=False,
    )
    assert CORRECTIVE_KEPT == 2
    assert [q.price for q, _ in out] == [118.0, 116.0]
