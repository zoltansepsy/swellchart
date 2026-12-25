from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

import polars as pl
import pytest

from swellchart.domain import (
    Degree,
    Direction,
    GapKind,
    Guideline,
    Pattern,
    PivotKind,
    ScenarioStatus,
    Sensitivity,
    Timeframe,
)
from swellchart.settings import AnalysisSettings
from swellchart.swings.model import Pivot
from swellchart.waves.context import NestContext, build_context, empty_context
from swellchart.waves.model import WaveCount
from swellchart.waves.nest_store import NestInputs
from swellchart.waves.position import soft_level
from swellchart.waves.progress import Correction
from swellchart.waves.refs import RawGap
from swellchart.waves.scoring import evaluate
from swellchart.waves.search import Candidate, run_search
from swellchart.waves.snapshot import Snapshot
from tests.data_fakes import BINANCE
from tests.nest_fakes import raw_gap, snap
from tests.scenario_fakes import level, pivots, search_input
from tests.wave_fakes import ALL_FAMILIES, T0

S = AnalysisSettings.from_overrides({"waves": ALL_FAMILIES.model_dump()})
H4, D1 = Timeframe.H4, Timeframe.D1
AS_OF = T0 + timedelta(days=60)
NO_BARS = pl.DataFrame()
G = Guideline

# A 1d parent: wave 3 in progress, from 100 at hour 480.
PARENT_LEGS = [(0, 100), (240, 120), (480, 110), (720, 140)]
# A 4h child count inside it: wave 3 in progress from 110 (wave 1 is 8 long, so wave 3 starts
# from 113 at 121 / 125.9 / 133.9 for 1 / 1.618 / 2.618).
CHILD_LEGS = [(480, 110), (504, 118), (516, 113), (580, 126)]
FIVE_LEGS = [(480, 110), (504, 118), (516, 113), (560, 128), (570, 122), (590, 126)]


def parent_snap(rank: int = 1, sid: str = "btc-1d-000001", **kw: object) -> Snapshot:
    return snap(sid, D1, Degree.PRIMARY, PARENT_LEGS, rank=rank, **kw)  # type: ignore[arg-type]


def cand(
    legs: Sequence[tuple[float, float]] = CHILD_LEGS,
    *,
    degree: Degree = Degree.INTERMEDIATE,
    pattern: Pattern = Pattern.IMPULSE,
    direction: Direction = Direction.UP,
    in_progress: bool = True,
) -> Candidate:
    s = snap("x", H4, degree, legs, pattern=pattern, direction=direction, in_progress=in_progress)
    count: WaveCount = s.count()
    ev = evaluate(count, S.waves)
    assert ev.score is not None, ev.validation
    soft = soft_level(count, S.waves)
    return Candidate(Sensitivity.COARSE, degree, count, ev, ev.score.value, soft, False, None)


def ctx(
    parents: Sequence[Snapshot] = (),
    *,
    children: Sequence[Snapshot] = (),
    higher: dict[Timeframe, list[Snapshot]] | None = None,
    gaps: Sequence[RawGap] = (),
    basis: dict[int, float | None] | None = None,
    cme_ids: tuple[int, ...] = (4,),
    tf: Timeframe = H4,
    settings: AnalysisSettings = S,
) -> NestContext:
    sets: dict[Timeframe, tuple[Snapshot, ...]] = {}
    if parents:
        sets[D1] = tuple(parents)
    if children:
        sets[Timeframe.H1] = tuple(children)
    for t, v in (higher or {}).items():
        sets[t] = tuple(v)
    inputs = NestInputs(sets=sets, gaps=tuple(gaps), cme_ids=cme_ids, basis=basis or {})
    return build_context(inputs, BINANCE, tf, AS_OF, NO_BARS, settings)


def test_a_fitting_parent_adds_fit_with_parent_to_the_score() -> None:
    c = cand()
    out = ctx([parent_snap()]).rescore([c])[0]
    assert out.parent_id == "btc-1d-000001"
    assert out.evaluation.score is not None
    assert c.evaluation.score is not None
    assert out.evaluation.score.breakdown[G.FIT_WITH_PARENT] == 1.0
    assert out.score == pytest.approx(out.evaluation.score.value)
    assert out.score != c.score
    assert G.FIT_WITH_PARENT not in c.evaluation.score.breakdown


def test_a_count_that_fits_no_parent_scores_zero_on_it() -> None:
    other = cand([(10, 110), (20, 118), (30, 113), (40, 126)])  # before the parent's wave 3
    out = ctx([parent_snap()]).rescore([other])[0]
    assert out.parent_id is None
    assert out.evaluation.score is not None
    assert out.evaluation.score.breakdown[G.FIT_WITH_PARENT] == 0.0


def test_no_parent_context_leaves_the_score_alone() -> None:
    c = cand()
    out = empty_context(BINANCE, H4, AS_OF, S).rescore([c])[0]
    assert out.evaluation.score == c.evaluation.score
    assert out.score == c.score
    assert out.parent_id is None
    assert G.FIT_WITH_PARENT not in out.evaluation.score.breakdown  # type: ignore[union-attr]
    # Only the targets are new: the count's own projections, clustered.
    assert out.targets is not None
    assert replace(out, targets=None, gaps_beyond=()) == c


def test_a_timeframe_without_a_parent_timeframe_has_no_fit() -> None:
    c = cand(degree=Degree.PRIMARY)
    w1 = ctx([], tf=Timeframe.W1)
    assert G.FIT_WITH_PARENT not in w1.rescore([c])[0].evaluation.score.breakdown  # type: ignore[union-attr]


def test_a_parent_outside_the_analysed_timeframes_is_ignored() -> None:
    narrow = AnalysisSettings.from_overrides(
        {"data": {"timeframes": ["1w", "4h", "1h", "15m"]}, "waves": ALL_FAMILIES.model_dump()}
    )
    out = ctx([parent_snap()], settings=narrow).rescore([cand()])[0]
    assert out.parent_id is None
    assert G.FIT_WITH_PARENT not in out.evaluation.score.breakdown  # type: ignore[union-attr]


def test_ended_parents_are_not_considered() -> None:
    dead = parent_snap(status=ScenarioStatus.INVALIDATED)
    out = ctx([dead]).rescore([cand()])[0]
    assert out.parent_id is None


# Gap confluence ---------------------------------------------------------------------------------


def zone_levels(c: Candidate) -> list[tuple[float, float]]:
    assert c.targets is not None
    return [(round(z.low, 3), round(z.high, 3)) for z in c.targets]


def test_own_projections_become_clustered_zones() -> None:
    out = ctx().rescore([cand()])[0]
    # wave 3 from 113 with wave 1 = 8: 121, 125.944, 133.944
    assert zone_levels(out) == [(121.0, 121.0), (125.944, 125.944), (133.944, 133.944)]
    assert [z.strength for z in out.targets or ()] == [1.0, 1.0, 1.0]


def test_a_cme_gap_in_a_zone_adds_the_gap_bonus_and_is_named() -> None:
    gap = raw_gap(12, 121.2, formed_at=T0 + timedelta(days=30))
    out = ctx(gaps=[gap]).rescore([cand()])[0]
    zone = (out.targets or ())[0]
    assert zone.strength == 2.0
    assert [r.kind for r in zone.confluence] == ["cme_gap"]
    assert zone.confluence[0].name.startswith("CME gap fill target, ")
    assert out.evaluation.score is not None
    assert out.evaluation.score.breakdown[G.GAP_CONFLUENCE] == 1.0


def test_no_gap_in_a_zone_means_no_gap_guideline() -> None:
    far = raw_gap(12, 150.0)
    out = ctx(gaps=[far]).rescore([cand()])[0]
    assert G.GAP_CONFLUENCE not in out.evaluation.score.breakdown  # type: ignore[union-attr]


def test_a_higher_timeframe_target_alone_is_no_gap_bonus() -> None:
    # A 1w count in progress whose wave 3 projection 121 (from 100/110/...) meets the zone.
    top = snap(
        "btc-1w-000001",
        Timeframe.W1,
        Degree.CYCLE,
        [(0, 100), (240, 110), (480, 105), (720, 115)],
        rank=1,
    )
    out = ctx(higher={Timeframe.W1: [top]}).rescore([cand()])[0]
    kinds = {r.kind for z in out.targets or () for r in z.confluence}
    assert kinds <= {"higher_tf"}
    assert G.GAP_CONFLUENCE not in out.evaluation.score.breakdown  # type: ignore[union-attr]


def test_the_cme_level_is_adjusted_by_the_basis() -> None:
    gap = raw_gap(12, 1121.2)
    with_basis = ctx(gaps=[gap], basis={4: 1000.0}).rescore([cand()])[0]
    assert (with_basis.targets or ())[0].confluence[0].raw_price == 1121.2
    assert (with_basis.targets or ())[0].confluence[0].price == pytest.approx(121.2)
    without = ctx(gaps=[gap], basis={4: None}).rescore([cand()])[0]
    assert all(not z.confluence for z in without.targets or ())  # the raw 1121.2 is far away


def test_only_primary_computed_cme_gaps_of_this_series_count() -> None:
    from swellchart.domain import GapTier

    minor = raw_gap(1, 121.0, tier=GapTier.MINOR)
    other_series = raw_gap(2, 121.0, instrument_id=5)
    out = ctx(gaps=[minor, other_series]).rescore([cand()])[0]
    assert all(not z.confluence for z in out.targets or ())


def test_fvg_eligibility_by_timeframe_and_age() -> None:
    def fvg(i: int, tf: Timeframe, days_ago: float) -> RawGap:
        return raw_gap(
            i, 121.2, kind=GapKind.FVG, tf=tf, formed_at=AS_OF - timedelta(days=days_ago),
            zone=(120.8, 121.2), instrument_id=BINANCE.id,
        )  # fmt: skip

    gaps = [
        fvg(1, Timeframe.H1, 1),  # below this timeframe
        fvg(2, Timeframe.H4, 1),  # eligible
        fvg(3, Timeframe.D1, 1),  # eligible
        fvg(4, Timeframe.H4, 60),  # older than 300 bars of 4h (50 days): hidden
    ]
    c = ctx(gaps=gaps)
    assert [g.gap.gap_id for g in c.gaps] == [2, 3]
    w1 = ctx(gaps=gaps, tf=Timeframe.W1)  # a 1w count sees the 1d FVGs
    assert [g.gap.gap_id for g in w1.gaps] == [3]
    m15 = ctx(gaps=gaps, tf=Timeframe.M15)
    assert [g.gap.gap_id for g in m15.gaps] == [1, 2, 3]


def test_a_gap_formed_or_filled_after_as_of_is_not_open() -> None:
    later = raw_gap(1, 121.0, formed_at=AS_OF + timedelta(hours=1))
    filled_before = raw_gap(2, 121.0, filled_at=AS_OF - timedelta(hours=1))
    filled_after = raw_gap(3, 121.0, filled_at=AS_OF + timedelta(hours=1))
    assert [g.gap.gap_id for g in ctx(gaps=[later, filled_before, filled_after]).gaps] == [3]


def test_gaps_beyond_the_invalidation_level_are_flagged() -> None:
    # The count's hard level is the end of wave 2, 113, below. A gap at 112.4 is 0.53% below it.
    out = ctx(gaps=[raw_gap(5, 112.4), raw_gap(6, 100.0)]).rescore([cand()])[0]
    assert [g.gap_id for g in out.gaps_beyond] == [5]


# Parent and child members ----------------------------------------------------------------------


def test_the_parents_projections_join_in_the_last_wave_only() -> None:
    five = cand(FIVE_LEGS)  # wave 5 in progress, inside the parent's wave 3
    out = ctx([parent_snap()]).rescore([five])[0]
    basis = [b for z in out.targets or () for b in z.basis]
    assert any(b.startswith("1d: ③ = ") for b in basis)
    early = ctx([parent_snap()]).rescore([cand()])[0]  # wave 3 of the child: not its last wave
    assert not any(b.startswith("1d:") for z in early.targets or () for b in z.basis)


def test_the_parent_is_not_counted_twice_as_a_higher_timeframe_target() -> None:
    five = cand(FIVE_LEGS)
    p = parent_snap()
    out = ctx([p], higher={D1: [p]}).rescore([five])[0]
    refs = [r for z in out.targets or () for r in z.confluence if r.kind == "higher_tf"]
    assert refs == []


def test_a_childs_projections_join() -> None:
    child_legs = [(560, 120), (566, 124), (570, 122), (580, 130), (584, 127), (590, 133)]
    kid = snap("btc-1h-000007", Timeframe.H1, Degree.MINOR, child_legs, rank=1)
    # The candidate is at wave 3 in progress; the 1h child lies in it, in its last wave.
    parent_wave_3 = cand([(480, 110), (504, 118), (516, 113), (560, 119)])
    out = ctx(children=[kid]).rescore([parent_wave_3])[0]
    texts = [b for z in out.targets or () for b in z.basis]
    assert any(b.startswith("1h: ") for b in texts)


# Fingerprint ------------------------------------------------------------------------------------


def test_the_fingerprint_ignores_order_and_the_basis() -> None:
    gaps = [raw_gap(1, 121.0), raw_gap(2, 130.0)]
    a = ctx([parent_snap(1), parent_snap(2, "btc-1d-000002")], gaps=gaps, basis={4: 10.0})
    b = ctx(
        [parent_snap(2, "btc-1d-000002"), parent_snap(1)],
        gaps=list(reversed(gaps)),
        basis={4: 55.0},
    )
    assert a.fingerprint == b.fingerprint


def test_the_fingerprint_changes_with_a_parents_rank_or_a_fill() -> None:
    base = ctx([parent_snap(1)], gaps=[raw_gap(1, 121.0)])
    assert ctx([parent_snap(2)], gaps=[raw_gap(1, 121.0)]).fingerprint != base.fingerprint
    filled = raw_gap(1, 121.0, filled_at=AS_OF - timedelta(hours=1))
    assert ctx([parent_snap(1)], gaps=[filled]).fingerprint != base.fingerprint
    assert ctx([], gaps=[raw_gap(1, 121.0)]).fingerprint != base.fingerprint


def test_the_in_progress_end_of_a_parent_is_not_in_the_fingerprint() -> None:
    moved = snap("btc-1d-000001", D1, Degree.PRIMARY, [*PARENT_LEGS[:3], (730, 150)], rank=1)
    assert ctx([moved]).fingerprint == ctx([parent_snap()]).fingerprint


# The hook inside run_search --------------------------------------------------------------------

PRICES = [100.0, 110.0, 104.0, 130.0, 120.0, 140.0]


def searched(rescore: object = None) -> object:
    pivs = pivots(PRICES)
    lv = level(Sensitivity.COARSE, pivs)
    inp = search_input({Sensitivity.COARSE: lv}, pivs[-1].ts + timedelta(hours=12))
    return run_search(
        inp, S.waves, None, {Sensitivity.COARSE: (pivs[0],)},
        clock=lambda: 0.0, deadline=1e18, rescore=rescore,  # type: ignore[arg-type]
    )  # fmt: skip


def test_the_hook_changes_only_targets_with_an_empty_context() -> None:
    from swellchart.waves.search import SearchOutput

    plain = searched()
    hooked = searched(empty_context(BINANCE, H4, AS_OF, S).rescore_within)
    assert isinstance(plain, SearchOutput)
    assert isinstance(hooked, SearchOutput)
    assert [c.count.points for c in hooked.candidates] == [c.count.points for c in plain.candidates]
    assert [c.score for c in hooked.candidates] == [c.score for c in plain.candidates]
    assert hooked.confidences == plain.confidences
    for a, b in zip(hooked.candidates, plain.candidates, strict=True):
        assert a.targets is not None
        assert replace(a, targets=None, gaps_beyond=()) == b


def test_a_fitting_count_ranks_first_and_confidence_is_recomputed() -> None:
    from swellchart.waves.search import SearchOutput

    # A parent whose wave 3 starts where the pivots start: only counts that nest in it keep a fit.
    start = pivots(PRICES)[0]
    parent = snap(
        "btc-1d-000001", D1, Degree.PRIMARY,
        [(-480, 50), (-240, 80), (0, 100), (240, 200)],  # hours relative to T0 = pivots' start
        rank=1,
    )  # fmt: skip
    assert start.ts == T0
    context = ctx([parent])
    plain = searched()
    hooked = searched(context.rescore_within)
    assert isinstance(plain, SearchOutput)
    assert isinstance(hooked, SearchOutput)
    top = hooked.candidates[0]
    assert top.parent_id == "btc-1d-000001"
    assert sum(hooked.confidences) == pytest.approx(1.0)
    assert hooked.confidences != plain.confidences
    scores = [c.score for c in hooked.candidates]
    assert scores == sorted(scores, reverse=True)
    for c in hooked.candidates:
        assert c.evaluation.score is not None
        assert G.FIT_WITH_PARENT in c.evaluation.score.breakdown


def test_rescore_is_deterministic_for_shuffled_pools() -> None:
    context = ctx([parent_snap()], gaps=[raw_gap(1, 121.2)])
    pool = [cand(), cand(FIVE_LEGS)]
    first = context.rescore(pool)
    rng = random.Random(3)  # noqa: S311
    rng.shuffle(pool)
    assert sorted(context.rescore(pool), key=lambda c: c.score) == sorted(
        first, key=lambda c: c.score
    )


def test_an_fvg_is_hidden_once_more_than_the_limit_of_bars_closed_after_it() -> None:
    from swellchart.data.timeframes import DURATION

    limit = S.gaps.fvg_max_age_bars[H4]
    assert limit == 300

    def fvg(i: int, bars: int) -> RawGap:
        return raw_gap(
            i, 121.2, kind=GapKind.FVG, tf=H4, formed_at=AS_OF - bars * DURATION[H4],
            zone=(120.8, 121.2), instrument_id=BINANCE.id,
        )  # fmt: skip

    # `fvg.hide_through`: exactly `limit` bars closed after it is still shown; one more hides it.
    shown = ctx(gaps=[fvg(1, limit), fvg(2, limit + 1)]).gaps
    assert [g.gap.gap_id for g in shown] == [1]


def test_the_confluence_items_are_built_once_per_context() -> None:
    top = snap("btc-1w-000001", Timeframe.W1, Degree.CYCLE, PARENT_LEGS, rank=1)
    context = ctx(gaps=[raw_gap(1, 121.2)], higher={Timeframe.W1: [top]})
    assert context._items(None) is context._items(None)
    assert context._items("btc-1w-000001") is context._items("btc-1w-000001")
    assert len(context._items("btc-1w-000001")) < len(context._items(None))


def test_rescore_within_keeps_base_scores_past_the_deadline_best_first() -> None:
    context = ctx([parent_snap()], gaps=[raw_gap(1, 121.2)])
    weak, strong = cand(FIVE_LEGS), cand()
    weak = replace(weak, score=0.1)
    strong = replace(strong, score=0.9)
    calls = iter([False, True, True])  # time for one candidate only
    out, left = context.rescore_within([weak, strong], lambda: next(calls))
    assert left == 1
    assert out[1] == context.rescore([strong])[0]  # the best was rescored, in its own position
    assert out[0] == weak  # the other keeps what the search gave it
    everything, none_left = context.rescore_within([weak, strong], lambda: False)
    assert none_left == 0
    assert everything == context.rescore([weak, strong])


def test_run_search_logs_the_candidates_left_unrescored(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from swellchart.waves.search import SearchOutput

    context = ctx([parent_snap()])
    pivs = pivots(PRICES)
    inp = search_input(
        {Sensitivity.COARSE: level(Sensitivity.COARSE, pivs)}, pivs[-1].ts + timedelta(hours=12)
    )
    ticks = iter(range(10_000))
    with caplog.at_level("WARNING"):
        out = run_search(
            inp, S.waves, None, {Sensitivity.COARSE: (pivs[0],)},
            clock=lambda: float(next(ticks)), deadline=3.0, rescore=context.rescore_within,
        )  # fmt: skip
    assert isinstance(out, SearchOutput)
    assert any("kept their scores" in r.getMessage() for r in caplog.records)


# The triangle thrust (#23) ---------------------------------------------------------------------


def test_the_thrust_reaches_the_target_zones() -> None:
    from swellchart.domain import PivotKind
    from swellchart.waves.model import Point
    from swellchart.waves.thrust import TriangleThrust

    def flat_line_thrust(level: float, widest: float) -> TriangleThrust:
        def pt(day: int) -> Point:
            ts = T0 + timedelta(days=day)
            return Point(ts, level, PivotKind.HIGH, ts + timedelta(hours=1))

        return TriangleThrust(Direction.UP, "linear", pt(1), pt(3), pt(4), widest, True)

    # A combination in wave Y from 105: Y = 0.618 / 1 / 1.618 x W (111.18, 115, 121.18); a thrust
    # that projects 115 as well lands in the same zone, which is then the strongest.
    legs = [(0, 100), (24, 110), (48, 105), (96, 112)]
    c = replace(cand(legs, pattern=Pattern.COMBINATION), thrust=flat_line_thrust(110.0, 5.0))
    out = ctx().rescore([c])[0]
    assert out.targets is not None
    zone = next(z for z in out.targets if "Y = 1 × W" in z.basis)
    assert "Y = 1 × widest of X" in zone.basis
    assert zone.strength == 2.0
    plain = ctx().rescore([cand(legs, pattern=Pattern.COMBINATION)])[0]
    assert plain.targets is not None
    assert all("widest" not in b for z in plain.targets for b in z.basis)


@pytest.mark.parametrize(
    ("parent_legs", "legs", "pattern", "direction", "limit"),
    [
        (
            # A 4h triangle in wave E down, inside a 1d wave 4 that projects below C's end.
            [(0, 100), (240, 120), (480, 112), (720, 152), (900, 142.4)],
            [(720, 152), (760, 142), (790, 149), (810, 144), (825, 147.6), (835, 146)],
            Pattern.CONTRACTING_TRIANGLE,
            Direction.DOWN,
            144.0,
        ),
        (
            # A 4h ending diagonal in wave 5, inside a 1d wave 5 that projects past its cap.
            [(0, 100), (240, 120), (480, 112), (720, 152), (900, 140), (1000, 146)],
            [(900, 140), (930, 150), (950, 143), (975, 151.5), (990, 145.61), (1000, 150)],
            Pattern.ENDING_DIAGONAL,
            Direction.UP,
            154.11,
        ),
    ],
    ids=["triangle", "ending_diagonal"],
)
def test_no_zone_of_a_nested_count_lies_beyond_its_own_rules(
    parent_legs: list[tuple[float, float]],
    legs: list[tuple[float, float]],
    pattern: Pattern,
    direction: Direction,
    limit: float,
) -> None:
    parent = snap("btc-1d-000001", D1, Degree.PRIMARY, parent_legs, rank=1)
    out = ctx([parent]).rescore([cand(legs, pattern=pattern, direction=direction)])[0]
    assert out.parent_id == parent.id
    zones = out.targets or ()
    assert zones
    if direction is Direction.UP:
        assert max(z.high for z in zones) <= limit
    else:
        assert min(z.low for z in zones) >= limit


# ---- finished counts whose correction runs (#104) ----

# A complete impulse from 110 to 200, in 4h and 1d steps.
DONE_LEGS = [(480, 110), (504, 130), (516, 120), (560, 160), (570, 145), (590, 200)]


def correction(a: float | None = 160.0, b: float = 180.0, extreme: float = 165.0) -> Correction:
    def pivot(hours: float, price: float, kind: PivotKind) -> Pivot:
        ts = T0 + timedelta(hours=hours)
        return Pivot(ts, price, kind, ts + timedelta(hours=1))

    last = pivot(640, extreme, PivotKind.LOW)
    if a is None:
        return Correction(last)
    return Correction(last, pivot(600, a, PivotKind.LOW), pivot(620, b, PivotKind.HIGH))


def done_snap(tf: Timeframe = D1, c: Correction | None = None) -> Snapshot:
    s = snap(
        "btc-1d-000009",
        tf,
        Degree.PRIMARY,
        DONE_LEGS,
        in_progress=False,
        status=ScenarioStatus.COMPLETED,
    )
    return replace(s, correction=c)


def test_a_finished_count_with_a_correction_gets_its_zones() -> None:
    done = replace(cand(DONE_LEGS, in_progress=False), correction=correction())
    (out,) = ctx().rescore([done])
    assert out.targets
    assert all(z.high < 160 for z in out.targets)  # beyond A's end
    assert all(b.startswith(("Correction", "C = ")) for z in out.targets for b in z.basis)
    (plain,) = ctx().rescore([cand(DONE_LEGS, in_progress=False)])
    assert plain.targets == ()


def test_a_rank_one_correction_feeds_higher_timeframe_confluence() -> None:
    assert ctx(higher={D1: [done_snap()]}).higher == ()
    built = ctx(higher={D1: [done_snap(c=correction())]})
    assert [n.id for n in built.higher] == ["btc-1d-000009"]
    names = [i.name for i in built._items(None) if i.kind == "higher_tf"]
    assert "1d target Correction at the end of ④ (btc-1d-000009)" in names


def test_the_fingerprint_follows_a_and_b_but_not_the_extreme() -> None:
    def mark(c: Correction) -> str:
        return ctx([done_snap(c=c)]).fingerprint

    assert mark(correction()) == mark(correction(extreme=150))
    assert mark(correction()) != mark(correction(b=185))
    assert mark(correction()) != mark(correction(a=None))
