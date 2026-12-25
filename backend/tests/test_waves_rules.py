from __future__ import annotations

from collections.abc import Sequence

import pytest

from swellchart.domain import Direction, Pattern
from swellchart.settings import PriceScale, WaveSettings
from swellchart.waves.model import FlatVariant
from swellchart.waves.rules import RuleStatus, Validation, WaveRule, validate
from swellchart.waves.subwaves import SubwaveChecker
from tests.wave_fakes import ALL_FAMILIES, DOWN, UP, finer, mirror_linear, wave_count

S = ALL_FAMILIES
PASS, FAIL, PENDING = RuleStatus.PASS, RuleStatus.FAIL, RuleStatus.PENDING
IMP, ZIG, FLAT = Pattern.IMPULSE, Pattern.ZIGZAG, Pattern.FLAT


def run(
    pattern: Pattern,
    prices: Sequence[float],
    *,
    prog: bool = False,
    scale: PriceScale = "linear",
    settings: WaveSettings = S,
    inner: dict[int, list[float]] | None = None,
    direction: Direction = UP,
    hours: Sequence[float] | None = None,
) -> Validation:
    count = wave_count(pattern, prices, direction, scale, in_progress=prog, hours=hours)
    checker = SubwaveChecker(finer(count, inner), settings) if inner else None
    return validate(count, settings, checker)


def status(v: Validation, rule: WaveRule) -> RuleStatus:
    (r,) = [r for r in v.results if r.rule is rule]
    return r.status


def boundary(v: Validation, rule: WaveRule) -> float | None:
    (r,) = [r for r in v.results if r.rule is rule]
    return r.boundary


BASE_IMPULSE = [100, 110, 104, 125, 118, 130]
BASE_ZIGZAG = [100, 110, 105, 116]
BASE_FLAT = [100, 110, 100.5, 111]


@pytest.mark.parametrize(
    ("pattern", "prices"), [(IMP, BASE_IMPULSE), (ZIG, BASE_ZIGZAG), (FLAT, BASE_FLAT)]
)
def test_base_cases_are_accepted_and_mirror_the_same(pattern: Pattern, prices: list[float]) -> None:
    v = run(pattern, prices)
    assert v.accepted
    assert not v.pending
    assert all(r.status is PASS for r in v.results)
    count = mirror_linear(wave_count(pattern, prices), 300)
    m = validate(count, S)
    assert [r.status for r in m.results] == [r.status for r in v.results]
    assert count.direction is DOWN


# ---- size ---------------------------------------------------------------------------------------


def test_the_legs_of_the_wave_in_progress_are_counted_only_while_size_is_scored() -> None:
    scored = S.model_copy(update={"oversized_wave_penalty": 0.3})
    unscored = S.model_copy(update={"oversized_wave_penalty": 0.0})
    inner: dict[int, list[float]] = {3: [115, 108, 120, 116]}
    prices = [100, 110, 104, 125]
    on = run(IMP, prices, prog=True, settings=scored, inner=inner)
    off = run(IMP, prices, prog=True, settings=unscored, inner=inner)
    assert (on.open_legs, off.open_legs) == (5, None)
    assert on.results == off.results
    assert on.subwaves == off.subwaves
    assert run(IMP, BASE_IMPULSE, settings=scored, inner=inner).open_legs is None


# ---- impulse ------------------------------------------------------------------------------------


def test_w2_start() -> None:
    w2 = WaveRule.IMPULSE_W2_START
    assert status(run(IMP, [100, 110, 99]), w2) is FAIL
    assert status(run(IMP, [100, 110, 100]), w2) is FAIL  # a tie rejects
    assert status(run(IMP, [100, 110, 100], prog=True), w2) is FAIL
    v = run(IMP, [100, 110, 102], prog=True)
    assert status(v, w2) is PASS
    assert boundary(v, w2) == 100


def test_w3_beyond_w1() -> None:
    w3 = WaveRule.IMPULSE_W3_BEYOND_W1
    assert status(run(IMP, [100, 110, 104, 109]), w3) is FAIL
    v = run(IMP, [100, 110, 104, 109], prog=True)
    assert status(v, w3) is PENDING
    assert boundary(v, w3) == 110
    assert v.accepted


def test_w4_overlap() -> None:
    w4 = WaveRule.IMPULSE_W4_OVERLAP
    base = [100, 110, 104, 125]
    assert status(run(IMP, [*base, 110]), w4) is FAIL
    assert status(run(IMP, [*base, 109]), w4) is FAIL
    assert status(run(IMP, [*base, 111]), w4) is PASS
    assert status(run(IMP, [*base, 110], prog=True), w4) is FAIL


def test_w3_not_shortest() -> None:
    r = WaveRule.IMPULSE_W3_NOT_SHORTEST
    assert status(run(IMP, [100, 110, 104, 113, 111, 124]), r) is FAIL
    assert status(run(IMP, [100, 110, 104, 114, 111, 124]), r) is PASS  # L3 = L1
    assert status(run(IMP, [100, 110, 104, 113, 111, 121], prog=True), r) is FAIL
    v = run(IMP, [100, 110, 104, 113, 111, 119], prog=True)
    assert status(v, r) is PASS
    assert boundary(v, r) == pytest.approx(120)  # P4 + L3 = 111 + 9


def test_w3_not_shortest_depends_on_the_scale() -> None:
    prices = [100, 200, 150, 260, 210, 400]
    r = WaveRule.IMPULSE_W3_NOT_SHORTEST
    assert status(run(IMP, prices), r) is PASS
    assert status(run(IMP, prices, scale="log"), r) is FAIL


def test_truncation() -> None:
    prices = [100, 110, 104, 125, 118, 123]
    t = WaveRule.IMPULSE_TRUNCATION
    ok = run(IMP, prices, inner={5: [120, 119, 122, 121]})
    assert status(ok, t) is PASS
    assert ok.truncated
    assert ok.accepted
    three = run(IMP, prices, inner={5: [121, 119]})
    assert status(three, t) is FAIL
    assert not three.accepted
    assert status(run(IMP, prices), t) is FAIL  # no checker
    prog = run(IMP, prices, prog=True)
    assert status(prog, t) is PENDING
    assert boundary(prog, t) == 125
    assert not prog.truncated
    assert not run(IMP, BASE_IMPULSE).truncated


def test_shape() -> None:
    assert status(run(IMP, [100, 110, 112]), WaveRule.SHAPE) is FAIL
    assert status(run(IMP, [100, 110, 104, 125, 118, 118], prog=True), WaveRule.SHAPE) is PENDING
    v = run(IMP, [100, 110, 112])
    assert "wave 2" in next(r.detail for r in v.results if r.rule is WaveRule.SHAPE)


def test_subwaves_rule() -> None:
    v = run(IMP, BASE_IMPULSE, inner={3: [110, 106, 109, 107]})
    assert status(v, WaveRule.SUBWAVES) is FAIL
    (r,) = v.failures
    assert "wave 3" in r.detail
    ok = run(IMP, BASE_IMPULSE, inner={3: [110, 106, 118, 112]})
    assert ok.accepted
    assert ok.subwaves[2] is not None
    prog = run(IMP, [100, 110, 104, 125, 118, 126], prog=True)
    assert prog.subwaves[-1] is None
    assert all(c is not None for c in prog.subwaves[:-1])


# ---- zigzag -------------------------------------------------------------------------------------


def test_zigzag_rules() -> None:
    b, c = WaveRule.ZIGZAG_B_RETRACE, WaveRule.ZIGZAG_C_BEYOND_A
    assert status(run(ZIG, [100, 110, 100, 116]), b) is FAIL  # B at 100% of A
    assert status(run(ZIG, [100, 110, 99], prog=True), b) is FAIL
    assert status(run(ZIG, [100, 110, 105], prog=True), b) is PASS
    assert status(run(ZIG, [100, 110, 105, 110]), c) is FAIL  # tie
    v = run(ZIG, [100, 110, 105, 109], prog=True)
    assert status(v, c) is PENDING
    assert boundary(v, c) == 110


# ---- flat ---------------------------------------------------------------------------------------


def test_flat_b_min_and_max() -> None:
    lo, hi = WaveRule.FLAT_B_MIN, WaveRule.FLAT_B_MAX
    assert run(FLAT, BASE_FLAT).flat_variant is FlatVariant.REGULAR
    assert status(run(FLAT, [100, 110, 101.5, 111]), lo) is FAIL
    neely = ALL_FAMILIES.model_copy(update={"flat_min_b_retracement": 0.618})
    assert status(run(FLAT, [100, 110, 101.5, 111], settings=neely), lo) is PASS
    assert status(run(FLAT, [100, 110, 101, 111]), lo) is PASS  # exactly 90%
    v = run(FLAT, [100, 110, 101.5], prog=True)
    assert status(v, lo) is PENDING
    assert boundary(v, lo) == pytest.approx(101)
    assert status(run(FLAT, [100, 110, 96.18, 111]), hi) is PASS  # exactly 138.2%
    assert status(run(FLAT, [100, 110, 96, 111]), hi) is FAIL
    assert status(run(FLAT, [100, 110, 96], prog=True), hi) is FAIL
    assert boundary(run(FLAT, [100, 110, 98], prog=True), hi) == pytest.approx(96.18)


def test_flat_variants() -> None:
    assert run(FLAT, [100, 110, 97, 116]).flat_variant is FlatVariant.EXPANDED
    running = run(FLAT, [100, 110, 97, 108])
    assert running.accepted
    assert running.flat_variant is FlatVariant.RUNNING
    assert run(FLAT, [100, 110, 97, 108], prog=True).flat_variant is FlatVariant.EXPANDED
    assert run(FLAT, [100, 110, 100.5], prog=True).flat_variant is None
    assert run(FLAT, [100, 110]).flat_variant is None
    assert run(IMP, BASE_IMPULSE).flat_variant is None


# ---- cross-cutting -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pattern", "prices"),
    [
        (IMP, [100, 110, 99, 105, 98, 97]),
        (ZIG, [100, 110, 100, 99]),
        (FLAT, [100, 110, 90, 80]),
    ],
)
def test_first_failure_stops_early_with_the_same_verdict(
    pattern: Pattern, prices: list[float]
) -> None:
    count = wave_count(pattern, prices)
    full = validate(count, S)
    quick = validate(count, S, first_failure=True)
    assert not full.accepted
    assert quick.accepted == full.accepted
    assert len(quick.results) < len(full.results)
    assert quick.failures[0] == full.failures[0]


def test_down_direction_and_log_scale_base_cases() -> None:
    assert run(IMP, [300 - p for p in BASE_IMPULSE], direction=DOWN).accepted
    assert run(IMP, BASE_IMPULSE, scale="log").accepted


def test_diagonals_and_triangles_in_the_finer_pivots_are_not_rejected() -> None:
    ending = run(IMP, BASE_IMPULSE, inner={5: [124, 121, 127, 123.5]})
    assert ending.accepted
    assert ending.subwaves[4] is not None
    assert ending.subwaves[4].status.value == "unresolved"
    triangle = run(IMP, [100, 110, 104, 125, 120, 135], inner={4: [117, 123, 119, 122]})
    assert triangle.accepted


def test_a_subwave_tie_at_the_end_of_a_five_is_accepted() -> None:
    assert run(IMP, [100, 120, 110, 140, 130, 150], inner={1: [110, 105, 120, 114]}).accepted


def test_boundaries_are_the_pivot_prices_exactly() -> None:
    v = run(IMP, [15476.0, 19871.5, 16102.3], prog=True, scale="log")
    assert boundary(v, WaveRule.IMPULSE_W2_START) == 15476.0
    d = run(IMP, [1000, 1300, 1100, 1400], prog=True, scale="log")
    assert boundary(d, WaveRule.IMPULSE_W3_BEYOND_W1) == 1300
    z = run(ZIG, [15476.0, 19871.5, 16102.3], prog=True, scale="log", direction=UP)
    assert boundary(z, WaveRule.ZIGZAG_B_RETRACE) == 15476.0
    down = run(IMP, [1000, 400, 800, 500, 650, 600], prog=True, scale="log", direction=DOWN)
    assert boundary(down, WaveRule.IMPULSE_W2_START) == 1000
    assert boundary(down, WaveRule.IMPULSE_W4_OVERLAP) == 400
    assert boundary(down, WaveRule.IMPULSE_W3_NOT_SHORTEST) == pytest.approx(406.25, abs=0.01)


def test_flat_boundaries_on_a_down_log_count() -> None:
    v = run(FLAT, [1000, 500, 700], prog=True, scale="log", direction=DOWN)
    assert boundary(v, WaveRule.FLAT_B_MIN) == pytest.approx(933.03, abs=0.01)
    assert boundary(v, WaveRule.FLAT_B_MAX) == pytest.approx(1303.15, abs=0.01)
    t = run(IMP, [100, 110, 104, 125, 118, 123], prog=True)
    assert boundary(t, WaveRule.IMPULSE_TRUNCATION) == 125


def test_wave_3_of_an_impulse_cannot_be_a_diagonal() -> None:
    v = run(IMP, BASE_IMPULSE, inner={3: [112, 108, 118, 111]})  # overlaps, in wave 3
    assert not v.accepted
    (r,) = v.failures
    assert "wave 3" in r.detail
    assert run(IMP, BASE_IMPULSE, inner={5: [124, 121, 127, 123.5]}).accepted  # wave 5 may be


def test_a_truncated_fifth_with_an_unresolved_wave_5_is_rejected() -> None:
    v = run(IMP, [100, 110, 104, 125, 118, 123], inner={5: [121, 119.5, 122.5, 120]})
    assert v.subwaves[4] is not None
    assert v.subwaves[4].status.value == "unresolved"
    assert not v.accepted
    assert "truncated fifth without five subwaves" in v.failures[0].detail
