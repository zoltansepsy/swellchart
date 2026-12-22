from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

import pytest

from swellchart.domain import Degree, Direction, Pattern, PivotKind, Timeframe
from swellchart.waves.model import Point, WaveCount
from swellchart.waves.nesting import (
    Node,
    allowed_children,
    best_child,
    best_parent,
    in_last_wave,
    nest_in,
    standing,
)
from tests.wave_fakes import T0

IMP, ZIG, FLAT = Pattern.IMPULSE, Pattern.ZIGZAG, Pattern.FLAT
UP, DOWN = Direction.UP, Direction.DOWN
TICK = 0.01
D1, H4 = Timeframe.D1, Timeframe.H4


def count(
    pattern: Pattern,
    legs: Sequence[tuple[float, float]],
    direction: Direction = UP,
    *,
    in_progress: bool = False,
) -> WaveCount:
    """Points from (hours since T0, price)."""
    kind = PivotKind.LOW if direction is UP else PivotKind.HIGH
    pts: list[Point] = []
    for i, (hours, price) in enumerate(legs):
        ts = T0 + timedelta(hours=hours)
        last = i == len(legs) - 1
        pts.append(
            Point(ts, price, kind, None if last and in_progress else ts + timedelta(hours=1))
        )
        kind = PivotKind.HIGH if kind is PivotKind.LOW else PivotKind.LOW
    return WaveCount(pattern, direction, tuple(pts), "linear", in_progress)


def node(
    cnt: WaveCount,
    *,
    tf: Timeframe,
    degree: Degree,
    rank: int | None = 1,
    id: str | None = None,
) -> Node:
    return Node(id or f"{tf.value}-{rank}", tf, degree, cnt, rank)


# A parent on 1d: wave 3 in progress, wave 2 ended at day 20 (hours 480) at 110.
PARENT_LEGS = [(0, 100), (240, 120), (480, 110), (720, 140)]


def parent(rank: int | None = 1, degree: Degree = Degree.PRIMARY) -> Node:
    return node(count(IMP, PARENT_LEGS, in_progress=True), tf=D1, degree=degree, rank=rank)


def child_in_wave_3(
    start: tuple[float, float] = (480, 110), *, degree: Degree = Degree.INTERMEDIATE, rank: int = 1
) -> Node:
    h, p = start
    legs = [(h, p), (h + 24, p + 8), (h + 36, p + 3), (h + 100, p + 25), (h + 124, p + 17)]
    return node(count(IMP, legs, in_progress=True), tf=H4, degree=degree, rank=rank)


LD, ED, TRI, CMB = (
    Pattern.LEADING_DIAGONAL,
    Pattern.ENDING_DIAGONAL,
    Pattern.CONTRACTING_TRIANGLE,
    Pattern.COMBINATION,
)


def test_allowed_children_follow_the_catalogue() -> None:
    imp = count(IMP, [(0, 100), (10, 120), (20, 110), (30, 140), (40, 130), (50, 160)])
    assert [allowed_children(imp, i) for i in range(1, 6)] == [
        frozenset({IMP, LD}),
        frozenset({ZIG, FLAT, CMB}),
        frozenset({IMP}),
        frozenset({ZIG, FLAT, TRI, CMB}),
        frozenset({IMP, ED}),
    ]
    zig = count(ZIG, [(0, 100), (10, 120), (20, 110), (30, 140)])
    assert [allowed_children(zig, i) for i in range(1, 4)] == [
        frozenset({IMP, LD}),
        frozenset({ZIG, FLAT, TRI, CMB}),
        frozenset({IMP, ED}),
    ]
    flat = count(FLAT, [(0, 100), (10, 120), (20, 105), (30, 130)])
    assert [allowed_children(flat, i) for i in range(1, 4)] == [
        frozenset({ZIG}),  # a flat is not allowed in wave A
        frozenset({ZIG, FLAT, TRI, CMB}),
        frozenset({IMP, ED}),
    ]


def test_a_combination_y_holds_a_triangle_only_when_it_ends_the_count() -> None:
    legs = [(0, 100), (10, 120), (20, 110), (30, 130), (40, 120), (50, 135)]
    done = count(CMB, legs[:4])
    assert TRI in allowed_children(done, 3)
    going = count(CMB, legs[:4], in_progress=True)
    assert TRI in allowed_children(going, 3)  # unknown yet: permissive
    triple = count(CMB, legs)
    assert TRI not in allowed_children(triple, 3)  # more waves follow
    assert TRI in allowed_children(triple, 5)


def test_in_last_wave() -> None:
    assert in_last_wave(
        count(IMP, [(0, 1), (1, 3), (2, 2), (3, 5), (4, 4), (5, 6)], in_progress=True)
    )
    assert not in_last_wave(count(IMP, [(0, 1), (1, 3), (2, 2), (3, 5)], in_progress=True))
    assert in_last_wave(count(ZIG, [(0, 100), (1, 120), (2, 110), (3, 130)], in_progress=True))
    assert not in_last_wave(count(ZIG, [(0, 100), (1, 120), (2, 110), (3, 130)]))
    # A combination may end at Y (3) or Z (5).
    legs = [(0, 100), (1, 120), (2, 110), (3, 130), (4, 120), (5, 135)]
    assert in_last_wave(count(CMB, legs[:4], in_progress=True))
    assert not in_last_wave(count(CMB, legs[:3], in_progress=True))
    assert in_last_wave(count(CMB, legs, in_progress=True))


def test_an_aligned_child_in_the_wave_in_progress() -> None:
    fit = nest_in(child_in_wave_3(), parent(), TICK)
    assert (fit.wave, fit.aligned) == (3, True)  # type: ignore[union-attr]


def test_an_open_wave_has_no_far_bound() -> None:
    # The stored end of wave 3 is 140, but the child already trades above it.
    high = node(
        count(IMP, [(480, 110), (504, 118), (516, 113), (580, 150), (604, 145)], in_progress=True),
        tf=H4,
        degree=Degree.INTERMEDIATE,
    )
    assert nest_in(high, parent(), TICK) is not None


def test_a_child_inside_a_closed_wave() -> None:
    child = node(
        count(ZIG, [(240, 120), (260, 114), (280, 118), (300, 110.5)], DOWN),
        tf=H4,
        degree=Degree.INTERMEDIATE,
    )
    fit = nest_in(child, parent(), TICK)
    assert (fit.wave, fit.aligned) == (2, True)  # type: ignore[union-attr]


def test_a_child_that_starts_off_the_wave_start_is_not_aligned() -> None:
    fit = nest_in(child_in_wave_3((500, 111)), parent(), TICK)
    assert (fit.wave, fit.aligned) == (3, False)  # type: ignore[union-attr]


def test_before_the_start_bar_and_past_the_start_price_do_not_nest() -> None:
    assert nest_in(child_in_wave_3((470, 112)), parent(), TICK) is None
    below = child_in_wave_3((500, 109.5))
    assert nest_in(below, parent(), TICK) is None
    # Within one tick of the start price is fine.
    assert nest_in(child_in_wave_3((500, 109.995)), parent(), TICK) is not None


def test_a_child_that_ends_after_a_closed_waves_end_does_not_nest() -> None:
    late = node(
        count(ZIG, [(240, 120), (260, 114), (280, 118), (500, 108)], DOWN),
        tf=H4,
        degree=Degree.INTERMEDIATE,
    )
    assert nest_in(late, parent(), TICK) is None
    # Price beyond a closed wave's end (below the end of wave 2 at 110) does not fit either.
    deep = node(
        count(ZIG, [(240, 120), (260, 114), (280, 118), (300, 105)], DOWN),
        tf=H4,
        degree=Degree.INTERMEDIATE,
    )
    assert nest_in(deep, parent(), TICK) is None


def test_the_pattern_and_direction_must_fit_the_wave() -> None:
    p = parent()
    zig_up = node(
        count(ZIG, [(480, 110), (500, 118), (510, 114), (560, 130)], UP, in_progress=True),
        tf=H4,
        degree=Degree.INTERMEDIATE,
    )
    assert nest_in(zig_up, p, TICK) is None  # a zigzag does not belong in wave 3
    impulse_in_2 = node(
        count(IMP, [(240, 120), (250, 115), (260, 118), (280, 108), (290, 111), (300, 106)], DOWN),
        tf=H4,
        degree=Degree.INTERMEDIATE,
    )
    assert nest_in(impulse_in_2, p, TICK) is None  # an impulse does not belong in wave 2
    flat_in_a = parent()
    flat_parent = node(
        count(FLAT, [(0, 100), (240, 120), (480, 105), (720, 130)], in_progress=True),
        tf=D1,
        degree=Degree.PRIMARY,
    )
    flat_child = node(
        count(FLAT, [(0, 100), (20, 110), (40, 102), (60, 108)], UP, in_progress=True),
        tf=H4,
        degree=Degree.INTERMEDIATE,
    )
    assert flat_in_a is not None
    assert nest_in(flat_child, flat_parent, TICK) is None  # no flat in wave A of a flat
    down = node(
        count(IMP, [(480, 110), (500, 100), (510, 105), (560, 90)], DOWN, in_progress=True),
        tf=H4,
        degree=Degree.INTERMEDIATE,
    )
    assert nest_in(down, p, TICK) is None  # wrong direction for wave 3


@pytest.mark.parametrize("degree", [Degree.PRIMARY, Degree.MINOR, Degree.MINUTE])
def test_only_one_degree_down_nests(degree: Degree) -> None:
    assert nest_in(child_in_wave_3(degree=degree), parent(), TICK) is None


def test_a_downward_parent_mirrors() -> None:
    p = node(
        count(IMP, [(0, 200), (240, 180), (480, 190), (720, 160)], DOWN, in_progress=True),
        tf=D1,
        degree=Degree.PRIMARY,
    )
    child = node(
        count(
            IMP,
            [(480, 190), (504, 182), (516, 186), (580, 168), (604, 172)],
            DOWN,
            in_progress=True,
        ),
        tf=H4,
        degree=Degree.INTERMEDIATE,
    )
    fit = nest_in(child, p, TICK)
    assert (fit.wave, fit.aligned) == (3, True)  # type: ignore[union-attr]
    above = node(
        count(
            IMP,
            [(480, 191), (504, 182), (516, 186), (580, 168), (604, 172)],
            DOWN,
            in_progress=True,
        ),
        tf=H4,
        degree=Degree.INTERMEDIATE,
    )
    assert nest_in(above, p, TICK) is None


def test_standing() -> None:
    assert standing(parent(rank=5), 5) == 1.0
    assert standing(parent(rank=6), 5) == 0.5
    assert standing(parent(rank=None), 5) == 0.5


def test_best_parent_values() -> None:
    p1 = parent(1)
    aligned = child_in_wave_3()
    off = child_in_wave_3((500, 111))
    assert best_parent(aligned, [p1], TICK, 5)[2] == 1.0
    assert best_parent(off, [p1], TICK, 5)[2] == 0.5
    assert best_parent(aligned, [parent(7)], TICK, 5)[2] == 0.5
    assert best_parent(off, [parent(7)], TICK, 5)[2] == 0.25
    none = best_parent(child_in_wave_3((470, 112)), [p1], TICK, 5)
    assert none == (None, None, 0.0)


def test_best_parent_prefers_fit_then_rank_then_id() -> None:
    a = parent(3)
    b = node(
        count(IMP, PARENT_LEGS, in_progress=True), tf=D1, degree=Degree.PRIMARY, rank=2, id="z"
    )
    c = node(
        count(IMP, PARENT_LEGS, in_progress=True), tf=D1, degree=Degree.PRIMARY, rank=2, id="a"
    )
    chosen, fit, value = best_parent(child_in_wave_3(), [a, b, c], TICK, 5)
    assert chosen is c
    assert value == 1.0
    assert fit is not None
    low = node(
        count(IMP, PARENT_LEGS, in_progress=True), tf=D1, degree=Degree.PRIMARY, rank=9, id="a"
    )
    assert best_parent(child_in_wave_3(), [low, a], TICK, 5)[0] is a


def test_fit_is_absent_without_a_parent_at_the_degree_above() -> None:
    assert best_parent(child_in_wave_3(), [], TICK, 5) == (None, None, None)
    other = parent(degree=Degree.CYCLE)
    assert best_parent(child_in_wave_3(), [other], TICK, 5) == (None, None, None)
    top = node(count(IMP, PARENT_LEGS, in_progress=True), tf=Timeframe.W1, degree=Degree.CYCLE)
    assert best_parent(top, [parent()], TICK, 5) == (None, None, None)  # nothing above Cycle


def last_wave_child(rank: int, id: str, *, base: float = 110) -> Node:
    legs = [
        (480, base),
        (500, base + 5),
        (510, base + 2),
        (540, base + 12),
        (550, base + 8),
        (570, base + 16),
    ]
    return node(
        count(IMP, legs, in_progress=True), tf=H4, degree=Degree.INTERMEDIATE, rank=rank, id=id
    )


def test_best_child_is_the_best_ranked_in_its_last_wave() -> None:
    p = parent()
    early = child_in_wave_3(rank=1)  # wave 4 in progress, not in its last wave
    assert best_child(p, [early], TICK) is None
    got = best_child(
        p, [early, last_wave_child(3, "c"), last_wave_child(2, "b"), last_wave_child(2, "a")], TICK
    )
    assert got is not None
    assert got.id == "a"
    elsewhere = last_wave_child(1, "x", base=90)  # starts below the parent's wave start
    assert best_child(p, [elsewhere], TICK) is None
