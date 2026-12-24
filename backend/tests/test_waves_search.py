from __future__ import annotations

import logging
import math
import random
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from swellchart.domain import Direction, Guideline, Pattern, PivotKind, Sensitivity
from swellchart.settings import WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.model import Structure
from swellchart.waves.rules import validate
from swellchart.waves.scoring import Evaluation, Penalty, Score, combine, oversized
from swellchart.waves.search import (
    FAMILY,
    Candidate,
    LevelInput,
    LevelState,
    SearchInput,
    SearchOutput,
    history_hash,
    merge_duplicates,
    run_search,
    select_anchors,
    softmax,
)
from swellchart.waves.subwaves import SubwaveCheck, SubwaveChecker, SubwaveStatus
from tests.scenario_fakes import INSTRUMENT, T0, level, pivots, search_input
from tests.wave_fakes import ALL_FAMILIES, wave_count

S = ALL_FAMILIES
COARSE, MEDIUM, FINE = Sensitivity.COARSE, Sensitivity.MEDIUM, Sensitivity.FINE
STEP = timedelta(hours=4)
NEVER = 1e18


def as_of_after(pivs: tuple[Pivot, ...], extra: int = 3) -> datetime:
    return pivs[-1].ts + extra * STEP


def search(
    prices: list[float],
    *,
    provisional: float | None = None,
    anchors_at: tuple[int, ...] = (0,),
    settings: WaveSettings = S,
    previous: dict[Sensitivity, LevelState] | None = None,
    clock: Callable[[], float] = lambda: 0.0,
    deadline: float = NEVER,
) -> SearchOutput:
    """One coarse level over `prices` (alternating from a low), anchors at the given indices."""
    pivs = pivots(prices)
    prov = None
    if provisional is not None:
        last = pivs[-1]
        kind = PivotKind.LOW if last.kind is PivotKind.HIGH else PivotKind.HIGH
        prov = Pivot(last.ts + STEP, provisional, kind, None)
    lv = level(COARSE, pivs, prov)
    inp = search_input({COARSE: lv}, as_of_after(pivs, 3))
    anchors = {COARSE: tuple(pivs[i] for i in anchors_at)}
    return run_search(inp, settings, previous, anchors, clock=clock, deadline=deadline)


def points_of(c: Candidate) -> list[float]:
    return [p.price for p in c.count.points]


def found(out: SearchOutput, pattern: Pattern, prices: list[float]) -> Candidate | None:
    for c in out.candidates:
        if c.count.pattern is pattern and points_of(c) == prices:
            return c
    return None


IMPULSE = [100.0, 110.0, 104.0, 130.0, 120.0, 140.0]


# ---- anchors ----


def test_anchors_are_suffix_extremes() -> None:
    pivs = pivots([100, 110, 95, 120, 98, 105])
    out = select_anchors({COARSE: level(COARSE, pivs)}, 8)
    assert sorted(p.price for p in out[COARSE]) == [95, 98, 105, 120]


def test_the_window_extremes_are_always_anchors() -> None:
    pivs = pivots([100, 140, 90, 130, 95, 120, 99, 118, 101, 110, 103, 108])
    anchors = {p.price for p in select_anchors({COARSE: level(COARSE, pivs)}, 8)[COARSE]}
    assert 140 in anchors
    assert 90 in anchors


def test_at_most_n_anchors_across_both_levels() -> None:
    rising = [100.0 + i for i in range(20)]  # every low is a suffix extreme
    pivs = pivots([p for v in rising for p in (v, v + 50)])
    levels = {COARSE: level(COARSE, pivs), MEDIUM: level(MEDIUM, pivs)}
    out = select_anchors(levels, 5)
    assert len(out[COARSE]) + len(out[MEDIUM]) <= 10  # shared pivots count once per level
    keys = {(p.ts, p.kind) for lv in out.values() for p in lv}
    assert len(keys) == 5


def test_anchors_rank_by_the_log_ratio_to_the_farthest_later_price() -> None:
    pivs = pivots([100, 150, 101, 160, 103, 170, 110, 180])
    out = select_anchors({COARSE: level(COARSE, pivs)}, 2)
    # Of the lows, 100 has the largest ratio to a later high; 180 (the last high) has none.
    assert sorted(p.price for p in out[COARSE]) == [100, 101]


def test_anchors_use_confirmed_pivots_only() -> None:
    pivs = pivots([100, 110, 95])
    lv = level(COARSE, pivs, Pivot(pivs[-1].ts + STEP, 50.0, PivotKind.HIGH, None))
    anchors = select_anchors({COARSE: lv}, 8)[COARSE]
    assert all(p.confirmed_at is not None for p in anchors)


def random_pivots(r: random.Random, start: datetime = T0) -> tuple[Pivot, ...]:
    price, prices = 100.0, []
    for i in range(r.randint(2, 40)):
        price *= 1 + (-1) ** (i + 1) * r.uniform(0.01, 0.3)
        prices.append(price)
    return pivots(prices, start=start)


def by_size_alone(levels: dict[Sensitivity, LevelInput], n: int) -> set[float]:
    """The rule before recent places, written out again: of both levels' suffix extremes, the
    prices of the n farthest (as a log ratio) from a later price of their level."""
    ranked: list[tuple[float, datetime, float]] = []
    for lv in levels.values():
        for i, p in enumerate(lv.pivots):
            later = [q.price for q in lv.pivots[i + 1 :]]
            low = p.kind is PivotKind.LOW
            if any(q < p.price if low else q > p.price for q in later):
                continue
            far = (max(later) if low else min(later)) if later else p.price
            ranked.append((-abs(math.log(far / p.price)), p.ts, p.price))
    return {price for _, _, price in sorted(ranked)[:n]}


def chosen(levels: dict[Sensitivity, LevelInput], n: int, recent: int) -> set[float]:
    return {p.price for lv in select_anchors(levels, n, recent).values() for p in lv}


def test_no_recent_places_leaves_the_anchors_to_size() -> None:
    r = random.Random(96)  # noqa: S311
    for _ in range(50):
        # The medium pivots are an hour off the coarse ones: no pivot is on both levels.
        levels = {
            COARSE: level(COARSE, random_pivots(r)),
            MEDIUM: level(MEDIUM, random_pivots(r, T0 + timedelta(hours=1))),
        }
        assert chosen(levels, 8, 0) == by_size_alone(levels, 8)


def test_recent_places_never_exceed_the_limit() -> None:
    r = random.Random(97)  # noqa: S311
    for _ in range(200):
        levels = {COARSE: level(COARSE, random_pivots(r)), MEDIUM: level(MEDIUM, random_pivots(r))}
        n, recent = r.randint(1, 10), r.randint(0, 6)
        keys = {(p.ts, p.kind) for lv in select_anchors(levels, n, recent).values() for p in lv}
        everything = select_anchors(levels, 1000)
        available = {(p.ts, p.kind) for lv in everything.values() for p in lv}
        assert len(keys) == min(n, len(available))


# Narrowing swings, then a small impulse: every pivot but 450 and 520 is a suffix extreme, and
# the old ones are by far the largest.
NARROWING = [100.0, 1000, 150, 900, 200, 800, 250, 700, 300, 600]
SMALL_IMPULSE = [350.0, 450, 400, 520, 480, 560]


def test_the_last_pivot_is_never_taken_as_recent() -> None:
    pivs = pivots(NARROWING + SMALL_IMPULSE)
    levels = {COARSE: level(COARSE, pivs)}
    assert chosen(levels, 1, 1) == {480}  # 560 is newer, but no wave has closed from it


def test_recent_places_are_taken_in_rounds_coarse_first() -> None:
    coarse = pivots([100, 200, 110, 190, 120, 180])
    medium = pivots([100, 200, 111, 189, 121, 179], start=coarse[0].ts + timedelta(hours=1))
    levels = {COARSE: level(COARSE, coarse), MEDIUM: level(MEDIUM, medium)}
    assert chosen(levels, 1, 2) == {120}
    assert chosen(levels, 2, 2) == {120, 121}
    assert chosen(levels, 3, 2) == {120, 121, 190}
    assert chosen(levels, 4, 2) == {120, 121, 190, 189}


def test_a_pivot_on_both_levels_takes_one_place() -> None:
    pivs = pivots(NARROWING + SMALL_IMPULSE)
    levels = {COARSE: level(COARSE, pivs), MEDIUM: level(MEDIUM, pivs)}
    assert chosen(levels, 2, 2) == {480, 400}
    assert chosen(levels, 8, 2) == {480, 400, 100, 1000, 150, 900, 200, 800}  # the rest by size


def test_fewer_recent_turns_than_places_is_fine() -> None:
    assert chosen({COARSE: level(COARSE, pivots([100, 110]))}, 8, 5) == {100, 110}
    assert chosen({COARSE: level(COARSE, pivots([100]))}, 8, 5) == {100}


def test_a_huge_number_of_recent_places_is_as_good_as_enough() -> None:
    pivs = pivots(NARROWING + SMALL_IMPULSE)
    levels = {COARSE: level(COARSE, pivs), MEDIUM: level(MEDIUM, pivs)}
    assert select_anchors(levels, 8, 10**12) == select_anchors(levels, 8, 8)


def test_a_small_recent_count_needs_the_third_recent_place() -> None:
    """By size all 8 places are old, so the search cannot even start the small impulse."""
    pivs = pivots(NARROWING + SMALL_IMPULSE)
    lv = level(COARSE, pivs)
    inp = search_input({COARSE: lv}, as_of_after(pivs))
    for recent, there in ((0, False), (2, False), (3, True)):
        anchors = select_anchors({COARSE: lv}, 8, recent)
        assert (350 in {p.price for p in anchors[COARSE]}) is there
        out = run_search(inp, S, None, anchors, clock=lambda: 0.0, deadline=NEVER)
        assert any(points_of(c)[0] == 350 for c in out.candidates) is there
        if there:
            assert found(out, Pattern.IMPULSE, [350.0, 450, 400, 560]) is not None


# ---- the walk ----


def test_an_impulse_is_found_with_its_wave_in_progress() -> None:
    out = search(IMPULSE)
    c = found(out, Pattern.IMPULSE, IMPULSE)
    assert c is not None
    assert c.count.last_in_progress
    assert c.count.direction is Direction.UP


def test_a_zigzag_and_a_flat_are_found_too() -> None:
    zz = search([100, 120, 108, 130])
    assert found(zz, Pattern.ZIGZAG, [100, 120, 108, 130]) is not None
    flat = search([100, 120, 101, 125])
    assert found(flat, Pattern.FLAT, [100, 120, 101, 125]) is not None


def test_a_down_anchor_seeds_down_patterns() -> None:
    pivs = pivots([140, 120, 130, 100], first=PivotKind.HIGH)
    inp = search_input({COARSE: level(COARSE, pivs)}, as_of_after(pivs))
    out = run_search(inp, S, None, {COARSE: (pivs[0],)}, clock=lambda: 0.0, deadline=NEVER)
    assert {c.count.direction for c in out.candidates} == {Direction.DOWN}


def test_a_branch_that_breaks_a_hard_rule_never_appears() -> None:
    # Wave 2 goes below the start of wave 1: no impulse starting at 100 survives it.
    out = search([100, 110, 99, 130, 120, 140])
    assert not any(
        c.count.pattern is Pattern.IMPULSE and c.count.points[0].price == 100
        for c in out.candidates
    )


def test_an_inner_pivot_does_not_end_the_wave() -> None:
    # Wave 3 has inner pullbacks (116, 122) above the wave's start: it is still one wave 3, whose
    # extreme is the latest high.
    out = search([100, 110, 104, 120, 116, 130, 122, 140])
    assert found(out, Pattern.IMPULSE, [100.0, 110.0, 104.0, 140.0]) is not None


def test_an_against_pivot_beyond_the_wave_start_kills_the_inner_branch() -> None:
    # After 130, a low of 103 is below wave 3's start (104): wave 3 closed at 130, wave 4 began.
    out = search([100, 110, 104, 130, 103, 125])
    for c in out.candidates:
        if c.count.pattern is Pattern.IMPULSE and points_of(c)[:3] == [100, 110, 104]:
            assert 130 in points_of(c)


def test_an_equal_low_is_an_inner_retrace_not_a_close() -> None:
    out = search([100, 110, 104, 130, 104, 128, 125, 135])
    c = [
        x
        for x in out.candidates
        if x.count.pattern is Pattern.IMPULSE and points_of(x)[:3] == [100, 110, 104]
    ]
    assert c  # the wave that started at 104 is still extendable after the equal low


def test_a_complete_count_lives_one_pivot_after_its_last_wave() -> None:
    # Pivots after the fifth wave's end: the closing low (126) keeps the complete count; the next
    # pivot drops it.
    one = search([*IMPULSE, 126])
    done = found(one, Pattern.IMPULSE, IMPULSE)
    assert done is not None
    two = search([*IMPULSE, 126, 135])
    assert not any(
        c.count.pattern is Pattern.IMPULSE
        and not c.count.last_in_progress
        and points_of(c) == IMPULSE
        for c in two.candidates
    )


def test_the_provisional_reads_the_last_wave_as_in_progress_or_complete_and_merges() -> None:
    out = search(IMPULSE, provisional=135.0)
    same = [
        c for c in out.candidates if c.count.pattern is Pattern.IMPULSE and points_of(c) == IMPULSE
    ]
    assert len(same) == 1  # in-progress and complete readings of one count merge


def test_a_provisional_extreme_that_extends_the_wave_moves_the_end() -> None:
    out = search([100, 110, 104, 130], provisional=None)
    base = found(out, Pattern.IMPULSE, [100, 110, 104, 130])
    assert base is not None
    pivs = pivots([100, 110, 104])
    prov = Pivot(pivs[-1].ts + STEP, 131.0, PivotKind.HIGH, None)
    inp = search_input({COARSE: level(COARSE, pivs, prov)}, as_of_after(pivs, 3))
    ext = run_search(inp, S, None, {COARSE: (pivs[0],)}, clock=lambda: 0.0, deadline=NEVER)
    assert found(ext, Pattern.IMPULSE, [100, 110, 104, 131]) is not None


def test_a_count_with_no_closed_wave_is_not_emitted() -> None:
    out = search([100, 110])
    assert out.candidates == ()


# ---- merging, ranking, confidence ----


def candidates_for(prices: list[float]) -> tuple[Candidate, ...]:
    return search(prices).candidates


def shifted(c: Candidate, *, by: timedelta, price: float, score: float) -> Candidate:
    from dataclasses import replace

    from swellchart.waves.model import Point, WaveCount

    pts = tuple(
        Point(
            p.ts + (by if i == 0 else timedelta(0)),
            p.price + (price if i == 0 else 0),
            p.kind,
            p.confirmed_at,
        )
        for i, p in enumerate(c.count.points)
    )
    count = WaveCount(
        c.count.pattern, c.count.direction, pts, c.count.scale, c.count.last_in_progress
    )
    return replace(c, count=count, score=score)


def test_duplicates_within_one_bar_and_one_tick_merge() -> None:
    base = candidates_for([100, 120, 108, 130])[0]
    near = shifted(base, by=-STEP, price=0.005, score=base.score + 0.1)
    far_time = shifted(base, by=-3 * STEP, price=0.0, score=base.score + 0.2)
    far_price = shifted(base, by=timedelta(0), price=0.5, score=base.score + 0.3)
    merged = merge_duplicates([base, near, far_time, far_price], STEP, INSTRUMENT.tick_size)
    assert near in merged
    assert base not in merged  # the better scoring neighbour won
    assert far_time in merged
    assert far_price in merged


def test_coarse_wins_a_tie() -> None:
    from dataclasses import replace

    base = candidates_for([100, 120, 108, 130])[0]
    medium = replace(base, sensitivity=MEDIUM)
    out = merge_duplicates([medium, base], STEP, 0.01)
    assert [c.sensitivity for c in out] == [base.sensitivity]


def triangle_twins(weight: float) -> tuple[Candidate, Candidate]:
    """One finished triangle as the medium level reads it, with legs enough for the full size
    penalty and a wave E that fits badly, and the coarse level's reading with wave E still open:
    fewer legs on its coarser pivots, and the better guideline score."""
    s = ALL_FAMILIES.model_copy(update={"oversized_wave_penalty": weight})
    base = candidates_for([100, 120, 108, 130])[0]
    prices = [100.0, 200, 130, 180, 145, 170]
    out = []
    for sens, open_e, fit, legs in (
        (MEDIUM, False, 0.2, (31, 55, 25, 13, 3)),
        (COARSE, True, 0.9, (7, 13, 7, 3)),
    ):
        count = wave_count(Pattern.CONTRACTING_TRIANGLE, prices, in_progress=open_e)
        waves = [SubwaveCheck(Structure.THREE, n, SubwaveStatus.UNRESOLVED, None) for n in legs]
        validation = replace(
            validate(count, s),
            subwaves=(*waves, *([None] * (5 - len(waves)))),
            open_legs=3 if open_e and weight else None,
        )
        penalties = {Penalty.OVERSIZED_WAVE: weight * oversized(validation)}
        got = combine(
            {Guideline.TRIANGLE_LEGS: fit},
            {k: v for k, v in penalties.items() if v > 0},
            s,
        )
        evaluation = Evaluation(count, validation, got)
        out.append(
            replace(base, sensitivity=sens, count=count, evaluation=evaluation, score=got.value)
        )
    return out[0], out[1]


def test_a_finished_triangle_keeps_its_own_size_penalty_under_its_twins_score() -> None:
    done, running = triangle_twins(0.3)
    own, theirs = done.evaluation.score, running.evaluation.score
    assert own is not None
    assert theirs is not None
    assert own.penalties == {Penalty.OVERSIZED_WAVE: pytest.approx(0.3)}
    assert not theirs.penalties
    (kept,) = merge_duplicates([done, running], STEP, 0.01)
    assert kept.count == done.count
    got = kept.evaluation.score
    assert got is not None
    assert got.breakdown == theirs.breakdown
    assert got.penalties == own.penalties
    assert kept.score == got.value == pytest.approx(theirs.value - 0.3)
    # The stored breakdown still adds up to the score.
    assert combine(got.breakdown, got.penalties, ALL_FAMILIES).value == pytest.approx(kept.score)


# No prior, so a score's mean is its one guideline score.
BARE = ALL_FAMILIES.model_copy(update={"score_prior_weight": 0.0})


def rescored(c: Candidate, fit: float, penalties: dict[Penalty, float]) -> Candidate:
    got = combine({Guideline.TRIANGLE_LEGS: fit}, penalties, BARE)
    return replace(c, evaluation=replace(c.evaluation, score=got), score=got.value)


def finished(done: Candidate, *running: Candidate) -> Score:
    (kept,) = merge_duplicates([done, *running], STEP, 0.01)
    assert kept.count == done.count
    got = kept.evaluation.score
    assert got is not None
    assert kept.score == got.value
    return got


def test_a_twin_that_is_only_higher_without_the_size_penalty_is_not_taken() -> None:
    done, running = triangle_twins(0.3)
    done = rescored(done, 0.8, {Penalty.OVERSIZED_WAVE: 0.3})
    got = finished(done, rescored(running, 0.7, {}))  # 0.7 - 0.3 is below the own 0.5
    assert got == done.evaluation.score


def test_a_twins_other_penalties_come_with_its_score() -> None:
    done, running = triangle_twins(0.3)
    done = rescored(done, 0.2, {Penalty.OVERSIZED_WAVE: 0.3})
    got = finished(done, rescored(running, 0.9, {Penalty.UNRESOLVED_SUBWAVES: 0.05}))
    assert got.penalties == {Penalty.UNRESOLVED_SUBWAVES: 0.05, Penalty.OVERSIZED_WAVE: 0.3}
    assert got.value == pytest.approx(0.9 - 0.05 - 0.3)


@pytest.mark.parametrize("order", [1, -1], ids=["best first", "best last"])
def test_of_two_twins_the_better_score_is_taken(order: int) -> None:
    done, running = triangle_twins(0.3)
    done = rescored(done, 0.2, {Penalty.OVERSIZED_WAVE: 0.3})
    twins = [rescored(running, 0.9, {}), rescored(running, 0.6, {})][::order]
    assert finished(done, *twins).value == pytest.approx(0.9 - 0.3)


def test_at_weight_zero_a_finished_triangle_takes_its_twins_score_as_before() -> None:
    done, running = triangle_twins(0.0)
    (kept,) = merge_duplicates([done, running], STEP, 0.01)
    assert kept.count == done.count
    assert kept.evaluation.score == running.evaluation.score
    assert kept.score == running.score


def test_softmax_sums_to_one_and_follows_the_temperature() -> None:
    cool = softmax([0.9, 0.8, 0.5], 0.1)
    warm = softmax([0.9, 0.8, 0.5], 1.0)
    assert sum(cool) == pytest.approx(1.0)
    assert cool[0] > warm[0]
    assert cool[0] == pytest.approx(1 / (1 + math.exp(-1) + math.exp(-4)))
    assert softmax([], 0.1) == ()
    assert softmax([0.4, 0.4], 0.1) == (0.5, 0.5)


def test_candidates_are_ranked_and_limited() -> None:
    small = ALL_FAMILIES.model_copy(update={"stored_per_timeframe": 3})
    out = search([100, 110, 104, 130, 120, 140, 126, 150, 140], settings=small)
    assert len(out.candidates) <= 3
    scores = [c.score for c in out.candidates]
    assert scores == sorted(scores, reverse=True)
    assert len(out.confidences) == len(out.candidates)
    assert sum(out.confidences) == pytest.approx(1.0)


def test_the_beam_width_is_honoured() -> None:
    narrow = ALL_FAMILIES.model_copy(update={"beam_width": 2, "pattern_beam_width": 1})
    out = search([100, 110, 104, 130, 120, 140, 126, 150, 140], settings=narrow)
    beam = out.levels[COARSE].beam
    assert sum(FAMILY[e.pattern] == 0 for e in beam) <= 2
    for family in (1, 2, 3):
        assert sum(FAMILY[e.pattern] == family for e in beam) <= 1
    assert len(beam) <= 5


# ---- incremental ----


def test_feeding_one_pivot_at_a_time_equals_one_restart() -> None:
    prices = [100.0, 110, 104, 130, 120, 140, 126, 150, 138, 160]
    pivs = pivots(prices)
    anchors = {COARSE: (pivs[0],)}
    big = ALL_FAMILIES.model_copy(update={"beam_width": 10_000})
    state: dict[Sensitivity, LevelState] | None = None
    for n in range(2, len(pivs) + 1):
        part = pivs[:n]
        inp = search_input({COARSE: level(COARSE, part)}, as_of_after(part))
        out = run_search(inp, big, state, anchors, clock=lambda: 0.0, deadline=NEVER)
        state = out.levels
    once = search_input({COARSE: level(COARSE, pivs)}, as_of_after(pivs))
    whole = run_search(once, big, None, anchors, clock=lambda: 0.0, deadline=NEVER)
    assert state is not None
    assert [(c.count.pattern, points_of(c), c.score) for c in out.candidates] == [
        (c.count.pattern, points_of(c), c.score) for c in whole.candidates
    ]
    assert state[COARSE].frontier == whole.levels[COARSE].frontier
    assert state[COARSE].history_hash == whole.levels[COARSE].history_hash


def staircase(prices: list[float], legs: dict[int, int]) -> tuple[Pivot, ...]:
    """Finer pivots of `prices`: the wave ending at index i in `legs` climbs to it in that many
    small legs, the others in one."""
    coarse = pivots(prices)
    out = [coarse[0]]
    for i in range(1, len(coarse)):
        a, b = coarse[i - 1], coarse[i]
        n = legs.get(i, 1)
        for j in range(1, n):
            share = (j + 1 if j % 2 else j - 1) / (n + 1)
            ts = a.ts + (b.ts - a.ts) * j / n
            kind = b.kind if j % 2 else a.kind
            out.append(Pivot(ts, a.price + share * (b.price - a.price), kind, ts))
        out.append(b)
    return tuple(out)


def test_extending_equals_restarting_when_size_is_scored() -> None:
    prices = [100.0, 110, 104, 130, 120, 140, 126, 150, 138, 160]
    pivs = pivots(prices)
    fine = staircase(prices, {3: 37, 7: 31, 9: 45})
    anchors = {COARSE: (pivs[0],)}
    s = ALL_FAMILIES.model_copy(
        update={
            "beam_width": 10_000,
            "recent_anchors_per_level": 3,
            "oversized_wave_penalty": 0.3,
        }
    )

    def at(n: int) -> SearchInput:
        part = pivs[:n]
        known = tuple(p for p in fine if p.ts <= part[-1].ts)
        levels = {COARSE: level(COARSE, part), MEDIUM: level(MEDIUM, known)}
        return search_input(levels, as_of_after(part))

    state: dict[Sensitivity, LevelState] | None = None
    for n in range(2, len(pivs) + 1):
        out = run_search(at(n), s, state, anchors, clock=lambda: 0.0, deadline=NEVER)
        state = out.levels
    whole = run_search(at(len(pivs)), s, None, anchors, clock=lambda: 0.0, deadline=NEVER)

    def read(o: SearchOutput) -> list[object]:
        return [
            (c.count.pattern, points_of(c), c.score, c.evaluation.validation.open_legs)
            for c in o.candidates
        ]

    assert read(out) == read(whole)
    assert state is not None
    assert state[COARSE].beam == whole.levels[COARSE].beam
    assert state[COARSE].history_hash == whole.levels[COARSE].history_hash
    # The penalty is at work, for a finished wave and for the one in progress.
    assert any((c.evaluation.validation.open_legs or 0) > 25 for c in out.candidates)
    assert SubwaveChecker(fine, s).legs(pivs[2], pivs[3]) == 37
    scores = [c.evaluation.score for c in whole.candidates]
    assert any(x is not None and Penalty.OVERSIZED_WAVE in x.penalties for x in scores)


def test_the_history_hash_changes_when_a_pivot_is_revised() -> None:
    pivs = pivots([100, 110, 104, 130])
    base = history_hash(level(COARSE, pivs), None, pivs[0].ts, pivs[-1].ts)
    revised = list(pivs)
    revised[2] = Pivot(pivs[2].ts, 103.0, pivs[2].kind, pivs[2].confirmed_at)
    assert history_hash(level(COARSE, revised), None, pivs[0].ts, pivs[-1].ts) != base
    # Pivots outside the range do not matter.
    longer = pivots([100, 110, 104, 130, 120])
    assert history_hash(level(COARSE, longer), None, pivs[0].ts, pivs[-1].ts) == base


# ---- the budget ----


class Ticker:
    """A clock that advances one second per call."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 1.0
        return self.now


def test_over_budget_narrows_the_beam_and_still_returns_a_current_result(
    caplog: pytest.LogCaptureFixture,
) -> None:
    prices = [100.0 + (i % 2) * 10 + i * 2 for i in range(30)]
    settings = ALL_FAMILIES.model_copy(update={"stored_per_timeframe": 4, "beam_width": 200})
    with caplog.at_level(logging.WARNING, logger="swellchart.waves.search"):
        out = search(prices, settings=settings, clock=Ticker(), deadline=2.5)
    assert out.timed_out
    assert len(out.levels[COARSE].beam) <= 4
    assert out.levels[COARSE].frontier is not None
    assert out.levels[COARSE].frontier == pivots(prices)[-1].ts  # the walk reached as_of
    warnings = [r for r in caplog.records if "over budget" in r.getMessage()]
    assert len(warnings) == 1
    assert "beam narrowed to 4" in warnings[0].getMessage()
    assert out.candidates  # the best found so far


def test_the_budget_is_a_hard_limit(caplog: pytest.LogCaptureFixture) -> None:
    prices = [100.0 + (i % 2) * 10 + i * 2 for i in range(60)]
    settings = ALL_FAMILIES.model_copy(
        update={"stored_per_timeframe": 8, "shown_per_timeframe": 3, "beam_width": 200}
    )
    with caplog.at_level(logging.WARNING, logger="swellchart.waves.search"):
        out = search(prices, settings=settings, clock=Ticker(), deadline=3.5)
    assert out.timed_out
    # Past the budget the beam is a shown set, not the stored one, and the walk still reached as_of.
    assert len(out.levels[COARSE].beam) <= 3
    assert out.levels[COARSE].frontier == pivots(prices)[-1].ts
    assert out.candidates  # the first entries are always read
    messages = [r.getMessage() for r in caplog.records]
    assert any("hard limit" in m for m in messages)
    assert any("overran" in m for m in messages)  # and the overrun is logged


def test_within_budget_does_not_narrow() -> None:
    out = search([100, 110, 104, 130, 120, 140])
    assert not out.timed_out
