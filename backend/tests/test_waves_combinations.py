"""Combinations (W-X-Y(-X-Z)): the hard rules, one pass and one fail each, in the four ways a
count is run (up, down, linear, log)."""

from __future__ import annotations

import pytest

from swellchart.domain import Direction, Pattern
from swellchart.settings import PriceScale
from swellchart.waves.rules import RuleStatus, WaveRule
from tests.test_waves_rules import boundary, run, status
from tests.wave_fakes import DOWN, VARIANTS, oriented

PASS, FAIL, PENDING = RuleStatus.PASS, RuleStatus.FAIL, RuleStatus.PENDING
CMB = Pattern.COMBINATION
R = WaveRule

DOUBLE: list[float] = [100, 110, 105, 118]
# A triple three: W 10, X 5, Y 10, X 6, Z 8; the second X overlaps W.
TRIPLE: list[float] = [100, 110, 105, 115, 109, 117]

CASES: list[tuple[WaveRule, list[float], bool, RuleStatus]] = [
    (R.COMBINATION_X_RETRACE, [100, 110, 101], False, PASS),
    (R.COMBINATION_X_RETRACE, [100, 110, 99], False, FAIL),
    (R.COMBINATION_X_RETRACE, [100, 110, 99], True, FAIL),
    (R.COMBINATION_X2_ABOVE_X, [*TRIPLE[:4], 106], False, PASS),
    (R.COMBINATION_X2_ABOVE_X, [*TRIPLE[:4], 104], False, FAIL),
    (R.COMBINATION_X2_ABOVE_X, [*TRIPLE[:4], 104], True, FAIL),
    (R.COMBINATION_OVERLAP, [*TRIPLE[:4], 109], False, PASS),
    (R.COMBINATION_OVERLAP, [*TRIPLE[:4], 111], False, FAIL),
    (R.COMBINATION_OVERLAP, [*TRIPLE[:4], 111], True, PENDING),
    (R.COMBINATION_NOT_TRIANGLE, TRIPLE, False, PASS),  # Y beyond W
    (R.COMBINATION_NOT_TRIANGLE, [100, 110, 105, 109, 106, 112], False, PASS),  # Z beyond Y
    (R.COMBINATION_NOT_TRIANGLE, [100, 110, 105, 109, 106, 108.5], False, FAIL),
    (R.COMBINATION_NOT_TRIANGLE, [100, 110, 105, 109, 106, 108.5], True, PENDING),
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
    v = run(CMB, oriented(prices, direction, scale), prog=prog, scale=scale, direction=direction)
    assert status(v, rule) is want


@pytest.mark.parametrize(("direction", "scale"), VARIANTS)
@pytest.mark.parametrize("prices", [DOUBLE, TRIPLE])
def test_double_and_triple_threes_are_accepted(
    prices: list[float], direction: Direction, scale: PriceScale
) -> None:
    v = run(CMB, oriented(prices, direction, scale), scale=scale, direction=direction)
    assert all(r.status is PASS for r in v.results if r.rule is not R.SUBWAVES)
    assert v.accepted


def test_ties() -> None:
    assert status(run(CMB, [*TRIPLE[:4], 110]), R.COMBINATION_OVERLAP) is PASS  # level with W
    assert status(run(CMB, [*TRIPLE[:4], 105]), R.COMBINATION_X2_ABOVE_X) is FAIL  # level with X
    assert status(run(CMB, [100, 110, 100]), R.COMBINATION_X_RETRACE) is FAIL
    # Y level with W and Z level with Y: five legs inside each other read as a triangle.
    assert status(run(CMB, [100, 110, 105, 110, 106, 110]), R.COMBINATION_NOT_TRIANGLE) is FAIL


def test_a_sideways_five_that_meets_every_triangle_rule_is_no_triple_three() -> None:
    triangle_like = [100, 110, 103, 109, 105, 108]
    v = run(CMB, triangle_like)
    assert not v.accepted
    assert status(v, R.COMBINATION_NOT_TRIANGLE) is FAIL
    triangle = run(Pattern.CONTRACTING_TRIANGLE, triangle_like)
    assert triangle.accepted


def test_boundaries_are_raw_prices() -> None:
    assert boundary(run(CMB, [100, 110, 105]), R.COMBINATION_X_RETRACE) == 100
    assert boundary(run(CMB, TRIPLE[:5]), R.COMBINATION_X2_ABOVE_X) == 105
    assert boundary(run(CMB, TRIPLE[:5]), R.COMBINATION_OVERLAP) == 110
    assert boundary(run(CMB, TRIPLE), R.COMBINATION_NOT_TRIANGLE) == 115
    down = run(CMB, oriented(TRIPLE, DOWN, "linear"), direction=DOWN)
    assert boundary(down, R.COMBINATION_NOT_TRIANGLE) == 300 - 115
