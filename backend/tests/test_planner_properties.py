"""Properties of plans and setups: a stop is always beyond its entry, risk never exceeds the cap."""

from __future__ import annotations

from typing import Any

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from swellchart.domain import Direction, EntryKind, Pattern, PivotKind, SetupType, Side
from swellchart.planner.plans import Basis, PlanDraft, make_plan
from swellchart.planner.setups import Setup, detect_setups
from swellchart.settings import RiskSettings, WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.position import Zone
from tests.plan_fakes import HOUR, T0, bars, context, snapshot


def _f(lo: float, hi: float) -> st.SearchStrategy[float]:
    return st.floats(lo, hi, allow_nan=False, allow_infinity=False)


@st.composite
def risks(draw: st.DrawFn) -> RiskSettings:
    cap = draw(_f(0.001, 0.02))
    return RiskSettings(
        risk_per_trade=draw(_f(0.0005, 1.0)) * cap,
        risk_per_trade_cap=cap,
        max_leverage=draw(_f(1, 150)),
        liquidation_safety_multiple=draw(_f(1, 5)),
        margin_budget_per_trade=draw(_f(0.01, 1)),
        fee_per_side=draw(_f(0, 0.002)),
        slippage=draw(_f(0, 0.002)),
    )


@st.composite
def setups(draw: st.DrawFn) -> tuple[Setup, float, float | None]:
    side = draw(st.sampled_from([Side.LONG, Side.SHORT]))
    long = side is Side.LONG
    entry = draw(_f(1_000, 200_000))
    distance = draw(_f(0.001, 0.30))
    stop_level = entry * (1 - distance) if long else entry * (1 + distance)
    zones: list[Zone] = []
    reach = 0.0
    for _ in range(draw(st.integers(1, 3))):
        reach += draw(_f(0.002, 0.6)) * entry
        near = entry + reach if long else entry - reach
        far = near + 0.01 * entry if long else near - 0.01 * entry
        low, high = (near, far) if long else (far, near)
        zones.append(Zone(low, high, ("x",), 1.0))
    direction = Direction.UP if long else Direction.DOWN
    prices = [100.0, 110.0, 104.0] if long else [200 - 100.0, 200 - 110.0, 200 - 104.0]
    s = snapshot(Pattern.IMPULSE, direction, prices)
    kind = draw(st.sampled_from([EntryKind.LIMIT, EntryKind.STOP]))
    setup = Setup(
        s,
        SetupType.WAVE_3,
        side,
        kind,
        entry,
        None,
        "rule",
        stop_level,
        "start of wave 1",
        tuple(zones),
        None,
        3,
    )
    basis = draw(_f(-500, 500))
    atr = draw(st.one_of(st.none(), _f(0.0, 0.05).map(lambda x: x * entry)))
    return setup, basis, atr


@st.composite
def drafts(draw: st.DrawFn) -> tuple[PlanDraft, RiskSettings, float]:
    setup, basis, atr = draw(setups())
    risk = draw(risks())
    equity = draw(_f(100, 10_000_000))
    ctx = context(basis=Basis(basis, T0), atr=atr, last_close=setup.entry)
    result = make_plan(setup, risk, equity, ctx)
    assume(isinstance(result, PlanDraft))
    assert isinstance(result, PlanDraft)
    return result, risk, equity


@settings(max_examples=200, deadline=None)
@given(drafts())
def test_a_long_plans_stop_is_below_its_entry(case: tuple[PlanDraft, RiskSettings, float]) -> None:
    d, risk, _ = case
    if d.side is Side.LONG:
        assert d.stop.perp < d.entry.price.perp
        assert d.stop.spot < d.entry.price.spot
        assert d.sizing.liquidation_price < d.stop.perp
        assert all(t.low.perp > d.entry.price.perp for t in d.targets)
    else:
        assert d.stop.perp > d.entry.price.perp
        assert d.stop.spot > d.entry.price.spot
        assert d.sizing.liquidation_price > d.stop.perp
        assert all(t.high.perp < d.entry.price.perp for t in d.targets)
    assert d.rr_tp1 >= risk.min_reward_to_risk


@settings(max_examples=200, deadline=None)
@given(drafts())
def test_risk_never_exceeds_the_cap(case: tuple[PlanDraft, RiskSettings, float]) -> None:
    d, risk, equity = case
    s = d.sizing
    assert s.risk_pct <= risk.risk_per_trade_cap + 1e-12 <= 0.02 + 1e-12
    assert s.risk_usd <= equity * risk.risk_per_trade_cap * (1 + 1e-9)
    k = risk.liquidation_safety_multiple
    assert abs(d.entry.price.perp - s.liquidation_price) >= (
        k * abs(d.entry.price.perp - d.stop.perp) * (1 - 1e-9)
    )


# Detection ------------------------------------------------------------------------------------

H, L = PivotKind.HIGH, PivotKind.LOW


@st.composite
def counts(draw: st.DrawFn) -> tuple[Any, Any, Any, float, float]:
    """An impulse or zigzag in some position, with finer legs after its in-progress wave's start
    (or after a complete zigzag's end)."""
    up = draw(st.booleans())
    sign = 1.0 if up else -1.0
    base = draw(_f(1_000, 100_000))
    unit = base * draw(_f(0.02, 0.1))
    pattern = draw(st.sampled_from([Pattern.IMPULSE, Pattern.ZIGZAG]))
    wave = draw(st.integers(2, 5 if pattern is Pattern.IMPULSE else 3))
    complete = pattern is Pattern.ZIGZAG and draw(st.booleans())
    n_points = 4 if complete else wave + 1
    # Oriented levels (an upward pattern): P0 = base, then the waves.
    ys = [base, base + unit, base + unit * (1 - draw(_f(0.3, 1.0)))]
    if pattern is Pattern.IMPULSE:
        ys.append(ys[2] + unit * draw(_f(1.0, 3.0)))
        ys.append(ys[3] - (ys[3] - ys[0]) * draw(_f(0.05, 0.3)))
        ys.append(ys[4] + unit * draw(_f(0.3, 1.5)))
    else:
        ys.append(ys[2] + unit * draw(_f(0.4, 1.6)))
    prices = [base + sign * (y - base) for y in ys[:n_points]]
    far = [Zone(3 * base, 3.1 * base, ("up",), 1.0), Zone(0.05 * base, 0.06 * base, ("down",), 1.0)]
    s = snapshot(
        pattern,
        Direction.UP if up else Direction.DOWN,
        prices,
        in_progress=not complete,
        targets=far,
    )
    start = s.points[-1] if complete else s.points[-2]
    # The direction of the leg run after `start`: along the wave in progress, or the new trend.
    leg_sign = -sign if complete else (sign if wave % 2 == 1 else -sign)
    kind1 = H if leg_sign > 0 else L
    kind2 = L if kind1 is H else H
    leg1 = start.price + leg_sign * unit * draw(_f(0.05, 0.6))
    leg2 = leg1 - (leg1 - start.price) * draw(_f(0.1, 0.9))
    step = HOUR / 6
    legs = (
        Pivot(start.ts + step, leg1, kind1, start.ts + 2 * step),
        Pivot(start.ts + 2 * step, leg2, kind2, start.ts + 3 * step),
    )
    provisional = None
    if draw(st.booleans()):
        provisional = Pivot(
            start.ts + 3 * step, leg2 + (leg1 - leg2) * draw(_f(0.1, 0.9)), kind1, None
        )
    close = draw(_f(0.9, 1.1)) * s.points[-1].price
    return s, legs, provisional, close, unit


@settings(max_examples=200, deadline=None)
@given(counts(), st.sampled_from([None, 0.0, 5.0]))
def test_detected_setups_put_the_stop_beyond_the_entry(
    case: tuple[Any, Any, Any, float, float], atr: float | None
) -> None:
    s, legs, provisional, close, _ = case
    found = detect_setups(
        s,
        finer=legs,
        finer_provisional=provisional,
        bars=bars([]),
        last_close=close,
        atr=atr,
        tick=0.01,
        settings=WaveSettings(),
    )
    for setup in found:
        long = setup.side is Side.LONG
        assert (setup.stop_level < setup.entry) if long else (setup.stop_level > setup.entry)
        assert setup.targets
        for z in setup.targets:
            assert (z.low > setup.entry) if long else (z.high < setup.entry)
        if setup.entry_zone is not None:
            lo, hi = setup.entry_zone
            assert lo * (1 - 1e-9) <= setup.entry <= hi * (1 + 1e-9)
        if setup.entry_kind is EntryKind.STOP:
            assert (close < setup.entry) if long else (close > setup.entry)
