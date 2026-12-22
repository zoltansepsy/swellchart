"""Contracting triangles: the hard rules, one pass and one fail each, in the four ways a count is
run (up, down, linear, log)."""

from __future__ import annotations

import pytest

from swellchart.domain import Direction, Pattern
from swellchart.settings import PriceScale
from swellchart.waves.rules import RuleStatus, WaveRule
from tests.test_waves_rules import boundary, run, status
from tests.wave_fakes import DOWN, VARIANTS, oriented

PASS, FAIL = RuleStatus.PASS, RuleStatus.FAIL
TRI = Pattern.CONTRACTING_TRIANGLE
R = WaveRule

# A 10, B 7, C 6, D 4, E 3: every leg inside the one before, the lines converge.
BASE: list[float] = [100, 110, 103, 109, 105, 108]
A_END, B_END, C_END = 110, 103, 109

CASES: list[tuple[WaveRule, list[float], bool, RuleStatus]] = [
    (R.TRIANGLE_B_MAX, [100, 110, 96.5], False, PASS),  # 135% of A
    (R.TRIANGLE_B_MAX, [100, 110, 95], False, FAIL),  # 150%
    (R.TRIANGLE_B_MAX, [100, 110, 95], True, FAIL),  # the growing wave only retraces more
    (R.TRIANGLE_C_WITHIN_A, [100, 110, 103, 109.5], False, PASS),
    (R.TRIANGLE_C_WITHIN_A, [100, 110, 103, 110.5], False, FAIL),
    (R.TRIANGLE_C_WITHIN_A, [100, 110, 103, 110.5], True, FAIL),
    (R.TRIANGLE_D_WITHIN_B, [*BASE[:4], 103.5], False, PASS),
    (R.TRIANGLE_D_WITHIN_B, [*BASE[:4], 102.5], False, FAIL),
    (R.TRIANGLE_D_WITHIN_B, [*BASE[:4], 102.5], True, FAIL),
    (R.TRIANGLE_E_WITHIN_C, [*BASE[:5], 108.5], False, PASS),
    (R.TRIANGLE_E_WITHIN_C, [*BASE[:5], 109.5], False, FAIL),
    (R.TRIANGLE_E_WITHIN_C, [*BASE[:5], 109.5], True, FAIL),
    (R.TRIANGLE_CONVERGE, BASE[:5], False, PASS),
]


@pytest.mark.parametrize(("direction", "scale"), VARIANTS)
@pytest.mark.parametrize(("rule", "prices", "prog", "want"), CASES)
def test_each_rule_passes_and_fails(
    direction: Direction,
    scale: PriceScale,
    rule: WaveRule,
    prices: list[float],
    prog: bool,
    want: RuleStatus,
) -> None:
    v = run(TRI, oriented(prices, direction, scale), prog=prog, scale=scale, direction=direction)
    assert status(v, rule) is want


@pytest.mark.parametrize(("direction", "scale"), VARIANTS)
def test_the_base_triangle_is_accepted(direction: Direction, scale: PriceScale) -> None:
    v = run(TRI, oriented(BASE, direction, scale), scale=scale, direction=direction)
    assert all(r.status is PASS for r in v.results if r.rule is not R.SUBWAVES)
    assert v.accepted


def test_ties_pass_the_inclusive_limits() -> None:
    assert status(run(TRI, [100, 110, 103, 110]), R.TRIANGLE_C_WITHIN_A) is PASS  # C level with A
    assert status(run(TRI, [*BASE[:4], 103]), R.TRIANGLE_D_WITHIN_B) is PASS  # D level with B
    assert status(run(TRI, [*BASE[:5], 109]), R.TRIANGLE_E_WITHIN_C) is PASS  # E level with C
    # B at exactly 138.2% of A passes (as the flat's B limit does).
    assert status(run(TRI, [100, 110, 110 - 13.82]), R.TRIANGLE_B_MAX) is PASS


def test_two_flat_lines_do_not_converge() -> None:
    # C level with A and D level with B: the lines A-C and B-D are parallel.
    v = run(TRI, [100, 110, 103, 110, 103])
    assert status(v, R.TRIANGLE_CONVERGE) is FAIL
    assert not v.accepted
    # One of them flat is still converging.
    assert status(run(TRI, [100, 110, 103, 110, 104]), R.TRIANGLE_CONVERGE) is PASS
    assert status(run(TRI, [100, 110, 103, 109, 103]), R.TRIANGLE_CONVERGE) is PASS
    # In progress a deeper D can only break D-within-B: the convergence failure never revives.
    assert status(run(TRI, [100, 110, 103, 110, 103], prog=True), R.TRIANGLE_CONVERGE) is FAIL


def test_a_failed_convergence_never_revives_when_the_extreme_moves_on() -> None:
    # Wave 4 in progress, C level with A: D at B's level fails, a lower D fails too (D within B).
    for d in (103, 102.5, 101):
        v = run(TRI, [100, 110, 103, 110, d], prog=True)
        assert not v.accepted


def test_boundaries_are_raw_prices() -> None:
    assert boundary(run(TRI, [100, 110, 103]), R.TRIANGLE_B_MAX) == pytest.approx(110 - 13.82)
    assert boundary(run(TRI, BASE[:4]), R.TRIANGLE_C_WITHIN_A) == A_END
    assert boundary(run(TRI, BASE[:5]), R.TRIANGLE_D_WITHIN_B) == B_END
    assert boundary(run(TRI, BASE), R.TRIANGLE_E_WITHIN_C) == C_END
    down = run(TRI, oriented(BASE, DOWN, "linear"), direction=DOWN)
    assert boundary(down, R.TRIANGLE_E_WITHIN_C) == 300 - C_END
