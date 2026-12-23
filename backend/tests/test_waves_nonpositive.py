"""A projection at or below zero never becomes a target (#73): a linear scale runs on below zero,
and another timeframe's price can reach a count on a log scale."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import timedelta

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from swellchart.domain import Degree, Direction, Pattern, PivotKind, Sensitivity, Timeframe
from swellchart.settings import PriceScale
from swellchart.swings.levels import degree_for
from swellchart.waves.context import NestContext, build_context
from swellchart.waves.model import COMPLETE_AT, PATTERN_WAVES
from swellchart.waves.nest_store import NestInputs
from swellchart.waves.notation import lower_degree
from swellchart.waves.position import projections, soft_level, target_zones
from swellchart.waves.scoring import evaluate
from swellchart.waves.search import Candidate, SearchOutput, run_search
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.targets import Member, cluster_targets, foreign_members, own_members
from swellchart.waves.thrust import TriangleThrust
from tests.data_fakes import BINANCE
from tests.nest_fakes import snap
from tests.scenario_fakes import T0, level, pivots, search_input
from tests.test_waves_context import NO_BARS, S
from tests.wave_fakes import ALL_FAMILIES, points

H1, H4, D1, W1 = Timeframe.H1, Timeframe.H4, Timeframe.D1, Timeframe.W1
SCALES: tuple[PriceScale, PriceScale] = ("linear", "log")
STEP = timedelta(hours=4)
AS_OF = T0 + timedelta(days=200)


def _context(tf: Timeframe, sets: dict[Timeframe, tuple[Snapshot, ...]]) -> NestContext:
    inputs = NestInputs(sets=sets, gaps=(), cme_ids=(4,), basis={})
    return build_context(inputs, BINANCE, tf, AS_OF, NO_BARS, S)


def _candidate(s: Snapshot) -> Candidate:
    count = s.count()
    ev = evaluate(count, S.waves)
    assert ev.score is not None, ev.validation
    soft = soft_level(count, S.waves)
    return Candidate(Sensitivity.COARSE, s.degree, count, ev, ev.score.value, soft, False, None)


def _assert_positive(c: Candidate) -> None:
    zones = c.targets if c.targets is not None else target_zones(c.count, S.waves, thrust=c.thrust)
    for z in zones:
        assert 0 < z.low <= z.high, z
        for ref in z.confluence:
            for price in (ref.price, ref.low, ref.high):
                assert price is None or price > 0, ref
    for p in projections(c.count, S.waves, thrust=c.thrust):
        assert min(p.price, p.price if p.end is None else p.end) > 0, p


def _issue_zigzag(tf: Timeframe, degree: Degree) -> Snapshot:
    """The issue's zigzag, 69,000 → 33,000 → 48,000, wave C in progress: (C) = 1.618 × (A) is at
    -10,248."""
    legs = [(336, 69_000), (504, 33_000), (672, 48_000), (800, 40_000)]
    return snap("s", tf, degree, legs, pattern=Pattern.ZIGZAG, direction=Direction.DOWN)


@pytest.mark.parametrize(
    ("tf", "other", "degree", "other_degree"),
    [
        # A 1d count in the wave of a weekly one (1w is on a log scale by default) ...
        (W1, D1, Degree.PRIMARY, Degree.INTERMEDIATE),
        # ... and the same zigzag as the parent of a 4h count, here on a log scale.
        (H4, D1, Degree.MINOR, Degree.INTERMEDIATE),
    ],
)
def test_another_timeframes_projection_below_zero_is_dropped(
    tf: Timeframe, other: Timeframe, degree: Degree, other_degree: Degree
) -> None:
    zigzag = _issue_zigzag(other, other_degree)
    if tf is W1:  # wave 2 down from 69,000; the zigzag is its child
        legs = [(0, 15_000), (336, 69_000), (840, 32_000)]
        direction = Direction.UP
    else:  # inside the zigzag's wave C, down from 48,000
        legs = [(672, 48_000), (700, 44_000), (720, 46_000), (760, 41_000)]
        direction = Direction.DOWN
    count = snap("x", tf, degree, legs, direction=direction, scale="log")
    ctx = _context(tf, {other: (zigzag,)})
    # The zigzag's projections join the count's clusters: as its child's or its parent's.
    assert ctx.parents if tf is H4 else ctx.children
    out = ctx.rescore([_candidate(count)])[0]
    assert out.targets
    _assert_positive(out)
    foreign = foreign_members(zigzag.count(), other_degree, other, "child", 1.0, S.waves)
    bases = [m.basis for m in foreign]
    assert any("1 × (A)" in b for b in bases), bases
    assert not any("1.618 × (A)" in b for b in bases), bases
    assert all(m.price > 0 for m in foreign)


@pytest.mark.parametrize(
    ("pattern", "prices"),
    [  # a long fall, then a rally: the far projections of the next fall run below zero
        (Pattern.ZIGZAG, [40_000, 4_000, 30_000, 20_000]),
        (Pattern.FLAT, [40_000, 4_000, 39_000, 30_000]),
        (Pattern.IMPULSE, [40_000, 20_000, 30_000, 25_000]),
    ],
)
def test_a_linear_count_keeps_no_projection_at_or_below_zero(
    pattern: Pattern, prices: list[float]
) -> None:
    legs = [(24 * i, price) for i, price in enumerate(prices)]
    down = Direction.DOWN
    count = snap("x", D1, Degree.INTERMEDIATE, legs, pattern=pattern, direction=down).count()
    for got in (
        [p.price for p in projections(count, S.waves)],
        [m.price for m in own_members(count, S.waves)],
        [z.low for z in target_zones(count, S.waves)],
    ):
        assert got
        assert all(p > 0 for p in got)


def test_a_band_that_reaches_below_zero_is_dropped_as_a_whole() -> None:
    # Flat B down after an A up of 4.5 times its start: the expanded band is below zero.
    count = snap("x", D1, Degree.INTERMEDIATE, [(0, 1_000), (24, 5_500), (48, 5_000)],
                 pattern=Pattern.FLAT).count()  # fmt: skip
    got = projections(count, S.waves)
    assert got
    assert all(p.price > 0 and p.end is not None and p.end > 0 for p in got)
    assert "B = 1.236–1.382 × A" not in [p.basis for p in got]


def test_clusters_drop_members_at_or_below_zero() -> None:
    members = [Member(p, 1.0, f"at {p}", "own") for p in (-50.0, 0.0, 40.0)]
    zones = cluster_targets(members, (), start=100.0, up=False, atr=1_000.0, settings=S.waves)
    assert [(z.low, z.high) for z in zones] == [(40.0, 40.0)]


@pytest.mark.parametrize("scale", SCALES)
def test_a_thrust_from_a_line_below_zero_has_no_target(scale: PriceScale) -> None:
    # B-D falls from 100 to 10: by wave E's end a linear line is below zero, a log one is not.
    b, d, e = points([100, 10, 20], Direction.DOWN, gap_days=10)
    late = replace(e, ts=e.ts + timedelta(days=100))
    widest = 1_000.0 if scale == "linear" else 1.0  # in the scale: a difference, or a log ratio
    thrust = TriangleThrust(Direction.UP, scale, b, d, late, widest, True)
    got = thrust.projection()
    assert got is None if scale == "linear" else got is not None and got > 0


# The whole search, with a parent and a child ---------------------------------------------------

_MOVES = st.floats(min_value=0.05, max_value=1.6)
# Long earlier waves in the parent, so that its projections often run below zero.
_PARENT_MOVES = st.floats(min_value=0.3, max_value=3.0)
_PATTERNS = st.sampled_from(sorted(PATTERN_WAVES, key=str))


def _zigzagging(start: float, moves: Sequence[float], up: bool) -> list[float]:
    """Alternating prices from `start`: each move a multiple of the price going up, and the same
    as a share of it going down (never to zero)."""
    out = [start]
    for m in moves:
        out.append(out[-1] * (1 + 2 * m) if up else out[-1] / (1 + 2 * m))
        up = not up
    return out


@dataclass(frozen=True)
class Nest:
    prices: list[float]  # the searched pivots
    up: bool  # the first pivot is a low
    scales: tuple[PriceScale, PriceScale, PriceScale]  # parent, searched level, child
    parent: tuple[Pattern, int, list[float]]  # pattern, wave in progress, earlier moves
    child: tuple[Pattern, list[float]]  # pattern, move of each wave


@st.composite
def nests(draw: st.DrawFn) -> Nest:
    up = draw(st.booleans())
    prices = _zigzagging(10_000.0, draw(st.lists(_MOVES, min_size=3, max_size=9)), up)
    scale = st.sampled_from(SCALES)
    pattern = draw(_PATTERNS)
    # Waves 3 and 5 go on from the one before and can run below zero; 2 and 4 retrace.
    last = len(PATTERN_WAVES[pattern])
    forward = st.sampled_from([w for w in (3, 5) if w <= last])
    wave = draw(forward | st.integers(min_value=2, max_value=last))
    parent_moves = draw(st.lists(_PARENT_MOVES, min_size=wave - 1, max_size=wave - 1))
    kid = draw(_PATTERNS)
    # The child must be in a wave its pattern may end with.
    kid_waves = draw(st.sampled_from(sorted(COMPLETE_AT[kid])))
    kid_moves = draw(st.lists(_MOVES, min_size=kid_waves, max_size=kid_waves))
    return Nest(
        prices,
        up,
        (draw(scale), draw(scale), draw(scale)),
        (pattern, wave, parent_moves),
        (kid, kid_moves),
    )


def _parent(
    prices: list[float],
    up: bool,
    scale: PriceScale,
    pattern: Pattern,
    wave: int,
    moves: list[float],
) -> Snapshot:
    """A count whose wave `wave` is in progress from the first pivot, the way the counts under it
    go, so that they can nest in it."""
    last_up = up  # counts from a low go up
    first_up = last_up if wave % 2 else not last_up
    legs = [prices[0]]
    # Built backwards from the wave in progress's start.
    for i, m in enumerate(reversed(moves)):
        rising = first_up if (wave - 2 - i) % 2 == 0 else not first_up
        legs.insert(0, legs[0] / (1 + 2 * m) if rising else legs[0] * (1 + 2 * m))
    end = prices[0] * (1.5 if last_up else 1 / 1.5)
    timed = [(-24 * (wave - 1 - i), p) for i, p in enumerate(legs)] + [(2_000, end)]
    direction = Direction.UP if first_up else Direction.DOWN
    return snap(
        "p", D1, Degree.PRIMARY, timed, pattern=pattern, direction=direction, scale=scale
    )  # fmt: skip


def _child(
    prices: list[float], up: bool, scale: PriceScale, pattern: Pattern, moves: list[float]
) -> Snapshot:
    """A count inside the wave that starts at the last pivot but one, which is the wave in
    progress of the counts that end at the last: it goes their way and stays beyond its start."""
    n = len(prices) - 2
    rising = up if n % 2 == 0 else not up
    sign = 1.0 if rising else -1.0
    distance = [0.0]
    for i, m in enumerate(moves):  # with the wave, then back by less than it gained
        step = m / (1 + m)
        if i % 2 == 0:
            distance.append(distance[-1] + step)
        else:
            distance.append(distance[-1] - min(step, 0.9) * (distance[-1] - distance[-2]))
    legs = [prices[n] * (1 + d / 4) if sign > 0 else prices[n] / (1 + d) for d in distance]
    timed = [(4 * n + 8 * i, p) for i, p in enumerate(legs)]
    direction = Direction.UP if rising else Direction.DOWN
    degree = lower_degree(degree_for(H4, Sensitivity.COARSE))
    assert degree is not None
    return snap("k", H1, degree, timed, pattern=pattern, direction=direction, scale=scale)


def _search(case: Nest) -> SearchOutput:
    parent_scale, scale, kid_scale = case.scales
    first = PivotKind.LOW if case.up else PivotKind.HIGH
    pivs = pivots(case.prices, first=first, step=STEP)
    ctx = _context(
        H4,
        {
            D1: (_parent(case.prices, case.up, parent_scale, *case.parent),),
            H1: (_child(case.prices, case.up, kid_scale, *case.child),),
        },
    )
    coarse = level(Sensitivity.COARSE, pivs, scale=scale)
    inp = search_input({Sensitivity.COARSE: coarse}, pivs[-1].ts + 2 * STEP, tf=H4)
    return run_search(
        inp,
        ALL_FAMILIES,
        None,
        {Sensitivity.COARSE: (pivs[0],)},
        clock=lambda: 0.0,
        deadline=1e9,
        rescore=ctx.rescore_within,
    )


@settings(
    max_examples=200,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(case=nests())
@example(  # a linear parent's wave C runs below zero under a log count
    case=Nest(
        [10_000.0, 2_000.0, 6_000.0, 3_000.0],
        False,
        ("linear", "log", "linear"),
        (Pattern.ZIGZAG, 3, [1.5, 0.3]),
        (Pattern.ZIGZAG, [1.0, 0.6, 0.2]),
    )
)
def test_a_search_with_a_parent_and_a_child_never_targets_zero_or_less(case: Nest) -> None:
    for c in _search(case).candidates:
        _assert_positive(c)
