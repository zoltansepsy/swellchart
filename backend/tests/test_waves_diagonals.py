"""Contracting diagonals (leading and ending): the hard rules, one pass and one fail each, in the
four ways a count is run (up, down, linear, log), and the leading diagonal's subwave variants."""

from __future__ import annotations

import pytest

from swellchart.domain import Direction, Pattern
from swellchart.settings import PriceScale
from swellchart.waves.model import Structure
from swellchart.waves.rules import RuleStatus, WaveRule, validate
from swellchart.waves.subwaves import SubwaveChecker, SubwaveStatus
from tests.test_waves_rules import S, boundary, run, status
from tests.wave_fakes import DOWN, VARIANTS, finer, oriented, wave_count

PASS, FAIL, PENDING = RuleStatus.PASS, RuleStatus.FAIL, RuleStatus.PENDING
LD, ED = Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL
R = WaveRule

# Waves of 10, 7, 8.5, 6 and 7 (each of 3 and 5 shorter than the one before): the 1-3 line rises
# 1.5 over 20 days, the 2-4 line 2.5, so they converge. Halves only, so mirrors stay exact.
BASE: list[float] = [100, 110, 103, 111.5, 105.5, 112.5]

# (rule, prices, in progress, expected status): written for an up count on a linear scale.
CASES: list[tuple[WaveRule, list[float], bool, RuleStatus]] = [
    (R.DIAGONAL_W2_START, [100, 110, 99], False, FAIL),
    (R.DIAGONAL_W2_START, [100, 110, 99], True, FAIL),
    (R.DIAGONAL_W2_START, [100, 110, 101], True, PASS),
    (R.DIAGONAL_W3_BEYOND_W1, [*BASE[:3], 109], False, FAIL),
    (R.DIAGONAL_W3_BEYOND_W1, [*BASE[:3], 109], True, PENDING),
    (R.DIAGONAL_W3_BEYOND_W1, [*BASE[:3], 111], True, PASS),
    (R.DIAGONAL_W3_SHORTER, [*BASE[:3], 114], False, FAIL),
    (R.DIAGONAL_W3_SHORTER, [*BASE[:3], 114], True, FAIL),  # the growing wave only gets longer
    (R.DIAGONAL_W3_SHORTER, [*BASE[:3], 112.5], True, PASS),
    (R.DIAGONAL_W4_OVERLAP, [*BASE[:4], 111], False, FAIL),
    (R.DIAGONAL_W4_OVERLAP, [*BASE[:4], 111], True, PENDING),
    (R.DIAGONAL_W4_OVERLAP, [*BASE[:4], 108], True, PASS),
    (R.DIAGONAL_W4_SHORTER, [*BASE[:4], 104], False, FAIL),
    (R.DIAGONAL_W4_SHORTER, [*BASE[:4], 104], True, FAIL),
    (R.DIAGONAL_W4_SHORTER, [*BASE[:4], 105], True, PASS),
    (R.DIAGONAL_CONVERGE, [*BASE[:4], 105.5], False, PASS),
    (R.DIAGONAL_W5_BEYOND_W3, [*BASE[:5], 111], False, FAIL),
    (R.DIAGONAL_W5_BEYOND_W3, [*BASE[:5], 111], True, PENDING),
    (R.DIAGONAL_W5_BEYOND_W3, [*BASE[:5], 112], True, PASS),
    (R.DIAGONAL_W5_SHORTER, [*BASE[:5], 115], False, FAIL),
    (R.DIAGONAL_W5_SHORTER, [*BASE[:5], 115], True, FAIL),
    (R.DIAGONAL_W5_SHORTER, [*BASE[:5], 113], True, PASS),
]


@pytest.mark.parametrize("pattern", [LD, ED])
@pytest.mark.parametrize(("direction", "scale"), VARIANTS)
@pytest.mark.parametrize(("rule", "prices", "prog", "want"), CASES)
def test_each_rule_passes_and_fails(
    pattern: Pattern,
    direction: Direction,
    scale: PriceScale,
    rule: WaveRule,
    prices: list[float],
    prog: bool,
    want: RuleStatus,
) -> None:
    v = run(
        pattern, oriented(prices, direction, scale), prog=prog, scale=scale, direction=direction
    )
    assert status(v, rule) is want


@pytest.mark.parametrize("pattern", [LD, ED])
@pytest.mark.parametrize(("direction", "scale"), VARIANTS)
def test_the_base_diagonal_is_accepted_and_complete(
    pattern: Pattern, direction: Direction, scale: PriceScale
) -> None:
    v = run(pattern, oriented(BASE, direction, scale), scale=scale, direction=direction)
    assert v.results[0].rule is WaveRule.SHAPE
    assert all(r.status is PASS for r in v.results if r.rule is not R.SUBWAVES)
    assert v.accepted


def test_ties_fail_the_strict_rules() -> None:
    # Wave 3 as long as wave 1, wave 4 as long as wave 2, wave 5 as long as wave 3.
    assert status(run(LD, [100, 110, 103, 113]), R.DIAGONAL_W3_SHORTER) is FAIL
    assert status(run(LD, [*BASE[:4], 104.5]), R.DIAGONAL_W4_SHORTER) is FAIL
    assert status(run(LD, [*BASE[:5], 114]), R.DIAGONAL_W5_SHORTER) is FAIL
    # Parallel 1-3 and 2-4 lines do not converge: y3 - y1 == y4 - y2 over equal times.
    assert status(run(LD, [*BASE[:4], 104.5]), R.DIAGONAL_CONVERGE) is FAIL
    # Level with wave 1 / wave 3 passes the inclusive overlap, fails the strict "beyond" rules.
    assert status(run(LD, [*BASE[:4], 110]), R.DIAGONAL_W4_OVERLAP) is PASS
    assert status(run(LD, [*BASE[:3], 110]), R.DIAGONAL_W3_BEYOND_W1) is FAIL
    assert status(run(LD, [*BASE[:5], 111.5]), R.DIAGONAL_W5_BEYOND_W3) is FAIL


def test_convergence_reads_the_times() -> None:
    # The same prices: a long wave 4 flattens the 2-4 line below the 1-3 line.
    even = [0, 240, 480, 720, 960, 1200]
    slow = [0, 240, 480, 720, 4800, 5000]
    assert status(run(LD, BASE[:5], hours=even[:5]), R.DIAGONAL_CONVERGE) is PASS
    assert status(run(LD, BASE[:5], hours=slow[:5]), R.DIAGONAL_CONVERGE) is FAIL
    # In progress, a wave 4 that fell further only lowers the slope: it fails at once.
    assert status(run(LD, BASE[:5], prog=True, hours=slow[:5]), R.DIAGONAL_CONVERGE) is FAIL


def test_convergence_is_invariant_to_an_affine_time_map() -> None:
    hours = [0, 100, 250, 330, 700, 760]
    stretched = [3 * h + 17 for h in hours]
    a = run(LD, BASE, hours=hours)
    b = run(LD, BASE, hours=stretched)
    assert status(a, R.DIAGONAL_CONVERGE) is status(b, R.DIAGONAL_CONVERGE)


def test_boundaries_are_raw_prices() -> None:
    v = run(LD, BASE[:4], prog=True)
    assert boundary(v, R.DIAGONAL_W3_SHORTER) == pytest.approx(113)  # y2 + l1
    assert boundary(v, R.DIAGONAL_W3_BEYOND_W1) == 110
    w4 = run(LD, BASE[:5], prog=True)
    assert boundary(w4, R.DIAGONAL_W4_SHORTER) == pytest.approx(104.5)  # y3 - l2
    assert boundary(w4, R.DIAGONAL_W4_OVERLAP) == 110
    w5 = run(LD, BASE, prog=True)
    assert boundary(w5, R.DIAGONAL_W5_SHORTER) == pytest.approx(114)  # y4 + l3
    assert boundary(w5, R.DIAGONAL_W5_BEYOND_W3) == 111.5
    mirrored = run(
        LD, oriented(BASE[:4], DOWN, "linear"), prog=True, direction=DOWN
    )  # 300 - 113 = 187
    assert boundary(mirrored, R.DIAGONAL_W3_SHORTER) == pytest.approx(187)


# ---- the leading diagonal's variant: 5-3-5-3-5 or 3-3-3-3-3 -----------------------------------

FIVES: dict[int, list[float]] = {
    1: [104, 102, 108, 106],
    3: [106, 104.5, 110, 108],
    5: [108.5, 107, 111, 109.5],
}
THREES: dict[int, list[float]] = {1: [108, 104], 3: [109, 105.5], 5: [110.5, 108]}


def variant_run(
    inner: dict[int, list[float]],
) -> tuple[Structure | None, bool, list[SubwaveStatus]]:
    count = wave_count(LD, BASE)
    v = validate(count, S, SubwaveChecker(finer(count, inner), S))
    statuses = [c.status for c in v.subwaves if c is not None]
    return v.diagonal_subwaves, v.accepted, statuses


def test_five_three_five_three_five_reads_as_fives() -> None:
    structure, accepted, statuses = variant_run(FIVES)
    assert structure is Structure.FIVE
    assert accepted
    assert statuses[0] is SubwaveStatus.MATCH


def test_three_three_three_three_three_reads_as_threes() -> None:
    # Three legs as a five are too few to say: that variant is unresolved, the threes match.
    structure, accepted, _ = variant_run(THREES)
    assert structure is Structure.THREE
    assert accepted


def test_a_mixed_diagonal_with_no_feasible_variant_fails_its_subwaves() -> None:
    # Wave 1 three legs that are no zigzag or flat; wave 3 five legs that are no impulse.
    inner: dict[int, list[float]] = {1: [108, 94], 3: [104, 103.5, 105, 103.8]}
    count = wave_count(LD, BASE)
    v = validate(count, S, SubwaveChecker(finer(count, inner), S))
    assert v.diagonal_subwaves is Structure.FIVE  # the fives stand, so the mismatch is the fives'
    assert not v.accepted
    assert status(v, R.SUBWAVES) is FAIL


def test_the_variant_with_more_matches_wins_and_ties_go_to_the_fives() -> None:
    count = wave_count(LD, BASE)
    # Only wave 1 has finer legs, five of them: both variants match it (a five's legs also read
    # as a zigzag), so the tie goes to the fives.
    v = validate(count, S, SubwaveChecker(finer(count, {1: FIVES[1]}), S))
    assert v.diagonal_subwaves is Structure.FIVE
    # Waves 1 and 3 with three legs each: fives are unresolved, threes match twice.
    v = validate(count, S, SubwaveChecker(finer(count, {1: THREES[1], 3: THREES[3]}), S))
    assert v.diagonal_subwaves is Structure.THREE


def test_no_variant_without_a_complete_odd_wave() -> None:
    v = run(LD, BASE[:2], prog=True)
    assert v.diagonal_subwaves is None
    assert run(ED, BASE).diagonal_subwaves is None
    assert run(Pattern.IMPULSE, [100, 110, 104, 125, 118, 130]).diagonal_subwaves is None


def test_an_ending_diagonal_reads_threes_only() -> None:
    count = wave_count(ED, BASE)
    v = validate(count, S, SubwaveChecker(finer(count, THREES), S))
    assert v.accepted
    assert all(c is not None and c.structure is Structure.THREE for c in v.subwaves)
