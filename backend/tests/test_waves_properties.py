"""Property tests for the wave rules and scores (Hypothesis)."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

import pytest
from hypothesis import HealthCheck, assume, example, given, settings
from hypothesis import strategies as st

from swellchart.data.timeframes import DURATION
from swellchart.domain import Direction, Pattern, PivotKind
from swellchart.settings import PriceScale, WaveSettings
from swellchart.waves import (
    BarContext,
    Evaluation,
    FlatShape,
    ImpulseShape,
    Point,
    SubwaveChecker,
    SyntheticSpec,
    ZigzagShape,
    evaluate,
    fib_closeness,
    generate,
    validate,
)
from swellchart.waves.model import PATTERN_WAVES, PivotLike, Structure, WaveCount
from swellchart.waves.rules import RuleStatus, WaveRule
from tests.wave_fakes import DOWN, T0, UP, brute_five, brute_three, finer, wave_count

S = WaveSettings()


def props(examples: int) -> Callable[[Callable[..., None]], Callable[..., None]]:
    return settings(
        max_examples=examples,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
    )


SCALES: tuple[PriceScale, ...] = ("linear", "log")


@dataclass(frozen=True)
class Case:
    pattern: Pattern
    direction: Direction
    scale: PriceScale
    prices: tuple[float, ...]
    in_progress: bool
    inner: tuple[tuple[int, tuple[float, ...]], ...]  # (wave, finer prices)


@st.composite
def cases(
    draw: st.DrawFn,
    *,
    scales: Sequence[PriceScale] = SCALES,
    with_finer: bool = True,
    in_progress: bool | None = None,
) -> Case:
    pattern = draw(st.sampled_from([Pattern.IMPULSE, Pattern.ZIGZAG, Pattern.FLAT]))
    k = draw(st.integers(1, len(PATTERN_WAVES[pattern])))
    direction = draw(st.sampled_from([UP, DOWN]))
    scale = draw(st.sampled_from(list(scales)))
    prog = draw(st.booleans()) if in_progress is None else in_progress
    if draw(st.booleans()):
        up = draw(st.lists(st.integers(1000, 1_000_000), min_size=k + 1, max_size=k + 1))
    else:
        base = draw(st.integers(100_000, 500_000))
        l1 = draw(st.integers(5_000, 100_000))
        if pattern is Pattern.IMPULSE:
            w2 = draw(st.sampled_from([0.3, 0.5, 0.618, 0.786, 0.95]))
            w3 = draw(st.sampled_from([0.8, 1.0, 1.618, 2.0, 2.618]))
            w4 = draw(st.sampled_from([0.2, 0.382, 0.5, 0.7, 1.0]))
            w5 = draw(st.sampled_from([0.5, 0.786, 1.0, 1.618]))
            p3 = 1 - w2 + w3
            p4 = p3 - w4 * w3
            unit = [0.0, 1.0, 1 - w2, p3, p4, p4 + w5]
        else:
            b = draw(st.sampled_from([0.382, 0.5, 0.618, 0.786, 0.9, 0.95, 1.0, 1.236, 1.382, 1.5]))
            c = draw(st.sampled_from([0.618, 1.0, 1.1, 1.618]))
            unit = [0.0, 1.0, 1 - b, 1 - b + c]
        up = [round(base + l1 * u) for u in unit[: k + 1]]
    prices = tuple(float(p if direction is UP else 2_000_000 - p) for p in up)
    inner: list[tuple[int, tuple[float, ...]]] = []
    if with_finer:
        for w in range(1, k + 1):
            m = draw(st.sampled_from([0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9]))
            if m == 0:
                continue
            lo, hi = sorted((int(prices[w - 1]), int(prices[w])))
            vals = draw(st.lists(st.integers(lo, hi), min_size=m, max_size=m))
            inner.append((w, tuple(float(v) for v in vals)))
    return Case(pattern, direction, scale, prices, prog, tuple(inner))


def build(
    case: Case,
    *,
    price_fn: Callable[[float], float] | None = None,
    direction: Direction | None = None,
    scale: PriceScale | None = None,
    with_inner: bool = True,
    time_fn: Callable[[datetime], datetime] | None = None,
) -> tuple[WaveCount, tuple[Point, ...]]:
    f = price_fn or (lambda p: p)
    count = wave_count(
        case.pattern,
        [f(p) for p in case.prices],
        direction or case.direction,
        scale or case.scale,
        in_progress=case.in_progress,
    )
    inner = {w: [f(p) for p in ps] for w, ps in case.inner} if with_inner else {}
    fine = finer(count, inner)
    if time_fn is not None:
        count = replace(count, points=tuple(_retime(p, time_fn) for p in count.points))
        fine = tuple(_retime(p, time_fn) for p in fine)
    return count, fine


def _retime(p: PivotLike, fn: Callable[[datetime], datetime]) -> Point:
    return Point(fn(p.ts), p.price, p.kind, None if p.confirmed_at is None else fn(p.confirmed_at))


def judge(
    count: WaveCount,
    fine: Sequence[PivotLike],
    settings_: WaveSettings = S,
    *,
    first_failure: bool = False,
) -> Evaluation:
    checker = SubwaveChecker(fine, settings_) if fine else None
    if first_failure:
        raise AssertionError("use validate directly")
    return evaluate(count, settings_, subwaves=checker)


def signature(ev: Evaluation) -> tuple[object, ...]:
    v = ev.validation
    return (
        tuple((r.rule, r.status) for r in v.results),
        v.flat_variant,
        v.truncated,
        ev.score,
    )


# ---- the independent oracle -----------------------------------------------------------------


def oracle_violations(count: WaveCount, fine: Sequence[PivotLike], min_b: float) -> list[str]:
    """The spec's hard rules, written again from the price list with their own transform."""

    def t(p: float) -> float:
        return math.log(p) if count.scale == "log" else p

    sgn = 1.0 if count.direction is UP else -1.0
    y = [sgn * t(p.price) for p in count.points]
    k = len(y) - 1
    done = k - 1 if count.last_in_progress else k  # waves 1..done are complete
    out: list[str] = []
    for i in range(1, done + 1):
        ok = y[i] > y[i - 1] if i % 2 == 1 else y[i] < y[i - 1]
        if not ok:
            out.append(f"wave {i} does not move its way")
    pat = count.pattern
    if pat is Pattern.IMPULSE:
        if k >= 2 and not y[2] > y[0]:
            out.append("wave 2 below the start")
        if done >= 3 and not y[3] > y[1]:
            out.append("wave 3 not beyond wave 1")
        if k >= 4 and not y[4] > y[1]:
            out.append("overlap")
        if k == 5:
            l1, l3, l5 = y[1] - y[0], y[3] - y[2], y[5] - y[4]
            if l3 < l1 and l3 < l5:
                out.append("wave 3 shortest")
    elif pat is Pattern.ZIGZAG:
        if k >= 2 and not y[2] > y[0]:
            out.append("B retraces all of A")
        if done >= 3 and not y[3] > y[1]:
            out.append("C not beyond A")
    else:
        if k >= 2:
            l1, l2 = y[1] - y[0], y[1] - y[2]
            if done >= 2 and not l2 >= min_b * l1 * (1 - 1e-9):
                out.append("B too shallow")
            if not l2 <= 1.382 * l1 * (1 + 1e-9):
                out.append("B too deep")
    for i in range(1, done + 1):
        start, end = count.points[i - 1], count.points[i]
        inner = [p for p in fine if start.ts < p.ts < end.ts]
        m = len(inner) - len(inner) % 2  # an inner pivot of the end's kind is dropped
        legs = [start, *inner[:m], end]
        wave_sign = 1.0 if end.kind is PivotKind.HIGH else -1.0
        yy = [wave_sign * t(p.price) for p in legs]
        n = len(legs) - 1
        needs = 5 if count.structure(i) is Structure.FIVE else 3
        # v1 cannot tell a diagonal (a five that only overlaps) or a triangle (a three of five
        # legs or more) from a mismatch: those stay unresolved, not rejected.
        may_be_diagonal = not (pat is Pattern.IMPULSE and i == 3)
        if (
            needs == 5
            and n >= 5
            and not (brute_five(yy) or (may_be_diagonal and brute_five(yy, overlap=True)))
        ):
            out.append(f"wave {i} subwaves")
        if needs == 3 and n == 3 and not (brute_three(yy, False) or brute_three(yy, True, min_b)):
            out.append(f"wave {i} subwaves")
        if i == 5 and y[5] < y[3] and (n < 5 or not brute_five(yy)):
            out.append("truncated fifth without five subwaves")
    return out


@props(300)
@example(
    Case(Pattern.IMPULSE, UP, "linear", (1000.0, 1001.0, 1001.0, 1000.0), True, ())
)  # a zero-length even wave
@given(case=cases())
def test_no_accepted_count_breaks_a_hard_rule(case: Case) -> None:
    count, fine = build(case)
    v = validate(count, S, SubwaveChecker(fine, S))
    violations = oracle_violations(count, fine, S.flat_min_b_retracement)
    if v.accepted:
        assert not violations, violations
    else:
        # the oracle is complete as well: whatever the code rejects, it finds a breach in
        assert violations, v.failures


# ---- invariances -------------------------------------------------------------------------------


@props(150)
@given(
    case=cases(scales=["linear"]),
    a=st.sampled_from([0.5, 2.0, 4.0]),
    shift=st.integers(-900, 5_000_000),
)
def test_linear_scale_and_shift_change_nothing(case: Case, a: float, shift: int) -> None:
    assume(all(a * p + shift > 0 for p in (*case.prices, *(x for _, ps in case.inner for x in ps))))
    base = judge(*build(case))
    moved = judge(*build(case, price_fn=lambda p: a * p + shift))
    assert signature(moved) == signature(base)


def _ratios(count: WaveCount) -> list[float]:
    """Everything the rules and pivot-only guidelines compare, in log space, for tie guards."""
    y = [math.log(p.price) for p in count.points]
    d = [y[i] - y[i - 1] for i in range(1, len(y))]
    return d


def near(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1e-300)


def clear_of_ties(count: WaveCount) -> bool:
    """False when two compared quantities are within 1e-9 of each other (a float coin toss)."""
    y = [math.log(p.price) for p in count.points]
    lens = [y[i] - y[i - 1] for i in range(1, len(y))]
    l1 = lens[0]
    # lengths of the odd waves (rule: wave 3 shortest) and the ratio checks
    odd = lens[0::2]
    if any(near(odd[i], odd[j]) for i in range(len(odd)) for j in range(i + 1, len(odd))):
        return False
    if len(lens) >= 2 and l1 != 0:
        r2 = -lens[1] / l1
        if any(near(r2, t) for t in (0.9, 1.05, 1.382)):
            return False
        if len(lens) >= 4 and lens[2] != 0 and near(r2, -lens[3] / lens[2]):
            return False
    return not (len(lens) >= 3 and l1 != 0 and near(lens[2] / l1, 1.618))


def _isclose(a: object, b: object) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_isclose(a[k], b[k]) for k in a)
    if isinstance(a, tuple) and isinstance(b, tuple):
        return len(a) == len(b) and all(_isclose(x, y) for x, y in zip(a, b, strict=True))
    if hasattr(a, "__dataclass_fields__") and type(a) is type(b):
        return all(_isclose(getattr(a, f), getattr(b, f)) for f in a.__dataclass_fields__)
    return a == b


@props(150)
@given(case=cases(scales=["log"], with_finer=False), a=st.sampled_from([0.5, 2.0, 3.0, 7.0]))
def test_log_scale_ignores_the_price_level(case: Case, a: float) -> None:
    count, fine = build(case)
    assume(clear_of_ties(count))
    base = judge(count, fine)
    moved = judge(*build(case, price_fn=lambda p: a * p))
    assert _isclose(signature(moved), signature(base))


@props(150)
@given(case=cases(scales=["linear"]), c=st.integers(2_000_000, 3_000_000))
def test_linear_mirror_gives_the_same_verdict(case: Case, c: int) -> None:
    flipped = DOWN if case.direction is UP else UP
    base = judge(*build(case))
    mirror = judge(*build(case, price_fn=lambda p: c - p, direction=flipped))
    assert signature(mirror) == signature(base)


@props(150)
@given(case=cases(scales=["log"], with_finer=False))
def test_log_mirror_is_the_reciprocal_price(case: Case) -> None:
    count, fine = build(case)
    assume(clear_of_ties(count))
    flipped = DOWN if case.direction is UP else UP
    mirror = judge(*build(case, price_fn=lambda p: 1.0 / p, direction=flipped))
    assert _isclose(signature(mirror), signature(judge(count, fine)))


@props(150)
@given(case=cases(), hours=st.integers(-1000, 1000), stretch=st.sampled_from([1, 2, 4]))
def test_time_shift_and_stretch_change_nothing(case: Case, hours: int, stretch: int) -> None:
    base = judge(*build(case))

    def fn(ts: datetime) -> datetime:
        return T0 + (ts - T0) * stretch + timedelta(hours=hours)

    assert signature(judge(*build(case, time_fn=fn))) == signature(base)


@props(200)
@given(case=cases())
def test_a_looser_flat_minimum_never_rejects_more(case: Case) -> None:
    count, fine = build(case)
    strict = evaluate(count, WaveSettings(flat_min_b_retracement=0.9), subwaves=_checker(fine, 0.9))
    loose = evaluate(
        count, WaveSettings(flat_min_b_retracement=0.618), subwaves=_checker(fine, 0.618)
    )
    if strict.validation.accepted:
        assert loose.validation.accepted


def _checker(fine: Sequence[PivotLike], min_b: float) -> SubwaveChecker:
    return SubwaveChecker(fine, WaveSettings(flat_min_b_retracement=min_b))


TARGET_RULES = {
    WaveRule.IMPULSE_W3_BEYOND_W1,
    WaveRule.IMPULSE_TRUNCATION,
    WaveRule.ZIGZAG_C_BEYOND_A,
    WaveRule.FLAT_B_MIN,
    WaveRule.SHAPE,
}


@props(250)
@given(case=cases(in_progress=True), delta=st.integers(1, 200_000))
def test_moving_the_unfinished_extreme_on_never_revives_a_rule(case: Case, delta: int) -> None:
    count, fine = build(case)
    k = count.waves
    up = count.wave_direction(k) is UP
    last = count.points[-1]
    price = last.price + delta if up else last.price - delta
    assume(price > 0)
    moved = replace(
        count,
        points=(*count.points[:-1], Point(last.ts, price, last.kind, None)),
    )
    before = {r.rule: r.status for r in validate(count, S, SubwaveChecker(fine, S)).results}
    after = {r.rule: r.status for r in validate(moved, S, SubwaveChecker(fine, S)).results}
    for rule, status in before.items():
        if status is RuleStatus.FAIL:
            assert after[rule] is RuleStatus.FAIL, rule
        if status is RuleStatus.PASS and rule in TARGET_RULES:
            assert after[rule] is RuleStatus.PASS, rule


# ---- no look-ahead ----------------------------------------------------------------------------


@props(25)
@given(
    shape=st.sampled_from([ImpulseShape(), ZigzagShape(), FlatShape()]),
    seed=st.integers(0, 50),
    waves=st.integers(2, 5),
    later=st.integers(0, 40),
)
def test_data_after_the_as_of_never_matters(
    shape: object, seed: int, waves: int, later: int
) -> None:
    spec = SyntheticSpec(shape=shape, ratio_noise=0.02, path_noise=0.3, seed=seed)  # type: ignore[arg-type]
    sw = generate(spec)
    waves = min(waves, len(sw.points) - 1)
    count = sw.count(waves)
    confirmed = [p.confirmed_at for p in count.points if p.confirmed_at is not None]
    as_of = max(confirmed) + DURATION[spec.timeframe] * later
    full = evaluate(
        count,
        S,
        subwaves=SubwaveChecker(sw.finer(1), S, as_of=as_of),
        bars=BarContext.of(sw.bars, timeframe=spec.timeframe, as_of=as_of),
        as_of=as_of,
    )
    known_fine = [p for p in sw.finer(1) if p.confirmed_at is not None and p.confirmed_at <= as_of]
    closed = sw.bars.filter(sw.bars["ts_open"] + DURATION[spec.timeframe] <= as_of)
    cut = evaluate(
        count,
        S,
        subwaves=SubwaveChecker(known_fine, S, as_of=as_of),
        bars=BarContext.of(closed, timeframe=spec.timeframe, as_of=as_of),
        as_of=as_of,
    )
    assert full == cut


# ---- bounds ------------------------------------------------------------------------------------


@props(200)
@given(case=cases())
def test_scores_stay_in_bounds(case: Case) -> None:
    ev = judge(*build(case))
    if ev.score is None:
        return
    sc = ev.score
    assert all(0.0 <= v <= 1.0 for v in sc.breakdown.values())
    assert 0.0 <= sc.mean <= 1.0
    assert sc.value == pytest.approx(sc.mean - sum(sc.penalties.values()))
    assert all(v > 0 for v in sc.penalties.values())


@given(
    x=st.floats(0, 5),
    d1=st.floats(0, 1),
    d2=st.floats(0, 1),
    s1=st.floats(0.01, 1),
    s2=st.floats(0.01, 1),
)
def test_fib_closeness_shape(x: float, d1: float, d2: float, s1: float, s2: float) -> None:
    near, far = sorted((d1, d2))
    assert fib_closeness(x + near, [x], s1) >= fib_closeness(x + far, [x], s1) - 1e-12
    lo, hi = sorted((s1, s2))
    assert fib_closeness(x + far, [x], hi) >= fib_closeness(x + far, [x], lo) - 1e-12
    assert 0.0 <= fib_closeness(x + far, [x], s1) <= 1.0
    assert fib_closeness(x, [x], s1) == 1.0


@props(250)
@given(case=cases())
def test_first_failure_never_changes_the_verdict(case: Case) -> None:
    count, fine = build(case)
    full = validate(count, S, SubwaveChecker(fine, S))
    quick = validate(count, S, SubwaveChecker(fine, S), first_failure=True)
    assert quick.accepted == full.accepted
    if not full.accepted:
        assert quick.failures[0] == full.failures[0]
