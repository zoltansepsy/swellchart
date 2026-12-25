from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from swellchart.domain import Direction, Pattern, PivotKind, Sensitivity
from swellchart.settings import WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.model import PATTERN_STRUCTURE, Structure
from swellchart.waves.search import (
    FAMILY,
    Candidate,
    LevelState,
    Partial,
    SearchOutput,
    _Budget,
    _trim,
    history_hash,
    merge_duplicates,
    run_search,
    select_anchors,
    softmax,
)
from tests.scenario_fakes import INSTRUMENT, level, pivots, search_input
from tests.wave_fakes import ALL_FAMILIES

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


# ---- counts move on (#104) ----

MOVING = S.model_copy(update={"move_on_retrace": 0.382})
PEAK = [100.0, 110, 104, 130, 120, 200]  # an impulse whose wave 5 runs from 120 to 200


def readings(out: SearchOutput, pattern: Pattern, prices: list[float]) -> list[Candidate]:
    return [c for c in out.candidates if c.count.pattern is pattern and points_of(c) == prices]


def test_a_finished_count_stays_while_its_correction_runs() -> None:
    prices = [*IMPULSE, 118.0, 131.0]
    assert not readings(search(prices, provisional=112), Pattern.IMPULSE, IMPULSE)
    out = search(prices, provisional=112, settings=MOVING)
    (done,) = readings(out, Pattern.IMPULSE, IMPULSE)
    assert not done.count.last_in_progress
    c = done.correction
    assert c is not None
    assert c.a is not None
    assert c.b is not None
    assert (c.a.price, c.b.price, c.extreme.price) == (118, 131, 112)


def test_a_wave_that_ended_gives_way_to_its_finished_reading() -> None:
    off = readings(search(PEAK, provisional=160), Pattern.IMPULSE, PEAK)
    assert [c.count.last_in_progress for c in off] == [True]
    on = readings(search(PEAK, provisional=160, settings=MOVING), Pattern.IMPULSE, PEAK)
    assert [(c.count.last_in_progress, c.overrun) for c in on] == [(False, False)]


def test_a_wave_that_has_not_ended_stays() -> None:
    on = readings(search(PEAK, provisional=180, settings=MOVING), Pattern.IMPULSE, PEAK)
    assert [(c.count.last_in_progress, c.overrun) for c in on] == [(True, False)]


def test_without_a_finished_reading_the_count_stays_with_one_penalty() -> None:
    # Wave 3 up to 130, then below the end of wave 1: no wave 4 fits, and three waves finish
    # nothing.
    prices = [100.0, 110, 104, 130]
    (before,) = readings(search(prices, provisional=108), Pattern.IMPULSE, prices)
    out = search(prices, provisional=108, settings=MOVING)
    (after,) = readings(out, Pattern.IMPULSE, prices)
    assert after.count.last_in_progress
    assert (after.overrun, after.penalised, after.soft_crossed) == (True, True, False)
    assert after.score == pytest.approx(before.score - S.soft_invalidation_penalty)


def test_a_finished_count_goes_after_three_legs_and_the_stale_one_stays_away() -> None:
    out = search([*PEAK, 160, 180, 165], provisional=175, settings=MOVING)
    assert readings(out, Pattern.IMPULSE, PEAK) == []


def test_a_finished_count_goes_once_most_of_the_move_is_recovered() -> None:
    # 87.5% of the fall is back: the finished reading goes, and the wave was not over.
    out = search([*PEAK, 160], provisional=195, settings=MOVING)
    left = readings(out, Pattern.IMPULSE, PEAK)
    assert [(c.count.last_in_progress, c.overrun) for c in left] == [(True, False)]


def test_the_finished_counts_have_a_beam_family_of_their_own() -> None:
    narrow = MOVING.model_copy(update={"pattern_beam_width": 1})
    prices = [100.0, 110, 104, 130, 120, 140, 126, 135]
    wide = search(prices, settings=MOVING).levels[COARSE].beam
    assert sum(e.complete for e in wide) > 2
    beam = search(prices, settings=narrow).levels[COARSE].beam
    kept = [PATTERN_STRUCTURE[e.pattern] for e in beam if e.complete]
    assert sorted(kept, key=str) == sorted([Structure.FIVE, Structure.THREE], key=str)


def test_many_finished_corrective_counts_do_not_crowd_out_a_finished_impulse() -> None:
    pivs = pivots([100.0 + i for i in range(70)])
    zigzags = [
        Partial(Pattern.ZIGZAG, Direction.UP, tuple(pivs[i : i + 4]), None, True, None, 0.9)
        for i in range(60)
    ]
    impulse = Partial(Pattern.IMPULSE, Direction.UP, tuple(pivs[:6]), None, True, None, 0.1)
    budget = _Budget.start(MOVING, lambda: 0.0, NEVER)
    kept = _trim([*zigzags, impulse], budget, MOVING)
    assert impulse in kept
    assert len(kept) == MOVING.pattern_beam_width + 1


def test_a_finished_reading_the_beam_cut_is_put_back() -> None:
    prices = [*PEAK, 160.0]
    state = dict(search(prices, provisional=170, settings=MOVING).levels)
    cut = tuple(e for e in state[COARSE].beam if not e.complete)
    state[COARSE] = replace(state[COARSE], beam=cut)
    out = search(prices, provisional=170, settings=MOVING, previous=state)
    (done,) = readings(out, Pattern.IMPULSE, PEAK)
    assert (done.count.last_in_progress, done.overrun) == (False, False)
    assert done.correction is not None


def test_an_ended_wave_never_beats_a_finished_reading_from_another_level() -> None:
    (done,) = readings(search(PEAK, provisional=160, settings=MOVING), Pattern.IMPULSE, PEAK)
    (running,) = readings(search(PEAK, provisional=180, settings=MOVING), Pattern.IMPULSE, PEAK)
    stale = replace(running, sensitivity=Sensitivity.MEDIUM, score=done.score + 0.1)
    bar, tick = timedelta(hours=4), 0.1
    assert merge_duplicates([done, replace(stale, overrun=True)], bar, tick) == [done]
    # A count that has not ended on its own scale competes by score.
    assert merge_duplicates([done, stale], bar, tick) == [stale]


def test_one_pivot_at_a_time_equals_one_restart_while_counts_move_on() -> None:
    prices = [100.0, 110, 104, 130, 120, 140, 118, 131, 112, 125]
    pivs = pivots(prices)
    anchors = {COARSE: (pivs[0],)}
    big = MOVING.model_copy(update={"beam_width": 10_000, "pattern_beam_width": 10_000})
    state: dict[Sensitivity, LevelState] | None = None
    for n in range(2, len(pivs) + 1):
        part = pivs[:n]
        inp = search_input({COARSE: level(COARSE, part)}, as_of_after(part))
        out = run_search(inp, big, state, anchors, clock=lambda: 0.0, deadline=NEVER)
        state = out.levels
    once = search_input({COARSE: level(COARSE, pivs)}, as_of_after(pivs))
    whole = run_search(once, big, None, anchors, clock=lambda: 0.0, deadline=NEVER)
    assert [(c.count.pattern, points_of(c), c.score, c.correction) for c in out.candidates] == [
        (c.count.pattern, points_of(c), c.score, c.correction) for c in whole.candidates
    ]
    assert any(c.correction is not None for c in whole.candidates)
