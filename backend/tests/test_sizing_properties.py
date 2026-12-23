from __future__ import annotations

import math
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import assume, example, given, settings
from hypothesis import strategies as st

from swellchart.domain import Side
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP, PerpSpec, RiskTier
from swellchart.planner.sizing import (
    HARD_RISK_CAP,
    SizingError,
    SizingErrorCode,
    SizingInputs,
    SizingLimit,
    SizingResult,
    SizingWarningCode,
    liquidation_price,
    per_unit_cost,
    size_position,
    stop_price,
)

HIGH_MMR_SPEC = replace(
    BYBIT_BTCUSDT_PERP,
    risk_tiers=(
        RiskTier(1, 50_000, 0.02, 0.04, 25.0, 0),
        RiskTier(2, 1e9, 0.05, 0.1, 10.0, 0),
    ),
)


def _f(lo: float, hi: float) -> st.SearchStrategy[float]:
    return st.floats(lo, hi, allow_nan=False, allow_infinity=False)


@st.composite
def _cases(draw: st.DrawFn) -> tuple[SizingInputs, PerpSpec]:
    side = draw(st.sampled_from(Side))
    entry = draw(_f(1_000, 300_000))
    distance = entry * draw(_f(0.0005, 0.2))
    stop = entry - distance if side is Side.LONG else entry + distance
    r = draw(_f(0.005, 0.02))
    inputs = SizingInputs(
        side=side,
        entry=entry,
        stop=stop,
        equity_usd=draw(_f(20_000, 5_000_000)),
        risk_per_trade=r,
        risk_per_trade_cap=draw(_f(r, 0.02)),
        max_leverage=draw(_f(1, 50)),
        margin_budget_per_trade=draw(_f(0.05, 1)),
        liquidation_safety_multiple=draw(_f(1, 4)),
        fee_per_side=draw(_f(0, 0.002)),
        slippage=draw(_f(0, 0.002)),
        funding_rate=draw(_f(-0.003, 0.003)),
        holding_hours=draw(_f(0, 720)),
    )
    spec = draw(st.sampled_from([BYBIT_BTCUSDT_PERP, HIGH_MMR_SPEC]))
    return inputs, spec


PROP = settings(max_examples=200, deadline=None)


def _size(inputs: SizingInputs, spec: PerpSpec) -> SizingResult:
    """size_position, discarding the two refusals that are legitimate for the inputs."""
    try:
        return size_position(inputs, spec)
    except SizingError as exc:
        if exc.code is SizingErrorCode.BELOW_MIN_ORDER:
            assume(False)
        if exc.code is SizingErrorCode.LIQUIDATION_INFEASIBLE:
            d = abs(inputs.entry - inputs.stop)
            mmr = spec.risk_tiers[0].maintenance_margin_rate
            assert inputs.liquidation_safety_multiple * d > inputs.entry * (1 - mmr) * (1 - 1e-9)
            assume(False)
        raise


def _on_grid(x: float, step: float) -> bool:
    return abs(x / step - round(x / step)) < 1e-6


@PROP
@given(_cases(), st.sampled_from(Side), st.booleans())
def test_wrong_side_is_always_refused(
    case: tuple[SizingInputs, PerpSpec], side: Side, equal: bool
) -> None:
    inputs, spec = case
    d = abs(inputs.entry - inputs.stop)
    wrong = inputs.entry + d if side is Side.LONG else inputs.entry - d
    stop = inputs.entry if equal else wrong
    with pytest.raises(SizingError) as exc:
        size_position(replace(inputs, side=side, stop=stop), spec)
    assert exc.value.code is SizingErrorCode.STOP_WRONG_SIDE


@PROP
@given(_cases())
def test_risk_within_cap(case: tuple[SizingInputs, PerpSpec]) -> None:
    inputs, spec = case
    r = _size(inputs, spec)
    assert r.risk_usd <= inputs.equity_usd * inputs.risk_per_trade * (1 + 1e-9)
    assert r.risk_pct <= inputs.risk_per_trade_cap * (1 + 1e-9)
    assert r.risk_pct <= HARD_RISK_CAP * (1 + 1e-9)


def _at_tier_limit(equity_usd: float) -> tuple[SizingInputs, PerpSpec]:
    """A position of tier 1's limit, a rounding error above it (50000.00000000001)."""
    inputs = SizingInputs(
        side=Side.LONG,
        entry=1000.0000000000001,
        stop=996.0937500000001,
        equity_usd=equity_usd,
        risk_per_trade=0.015625,
        risk_per_trade_cap=0.015625,
        max_leverage=5.0,
        margin_budget_per_trade=0.5,
        liquidation_safety_multiple=1.0,
        fee_per_side=0.0,
        slippage=0.0,
        funding_rate=0.0,
        holding_hours=0.0,
    )
    return inputs, HIGH_MMR_SPEC


@PROP
@given(_cases())
# Sized to the limit and rounded up over it (tier 1), and the same notional from a hair more
# equity, which is tier 2.
@example(_at_tier_limit(20_000.0))
@example(_at_tier_limit(math.nextafter(20_000.0, 1e9)))
def test_liquidation_beyond_the_stop_by_the_safety_multiple(
    case: tuple[SizingInputs, PerpSpec],
) -> None:
    inputs, spec = case
    r = _size(inputs, spec)
    k = inputs.liquidation_safety_multiple
    # A rounding error above a tier's limit, the position can be in either of the two tiers.
    n = r.notional_usd
    near = (spec.tier_for(n * (1 - 1e-9)), spec.tier_for(n))
    tier = next((t for t in near if t is not None and t.tier_id == r.risk_tier), None)
    assert tier is not None
    assert r.liquidation_price == pytest.approx(
        liquidation_price(r.side, r.entry, r.leverage, tier.maintenance_margin_rate)
    )
    assert abs(r.entry - r.liquidation_price) >= k * abs(r.entry - r.stop) * (1 - 1e-9)
    if r.side is Side.LONG:
        assert r.liquidation_price < r.stop
    else:
        assert r.liquidation_price > r.stop


@PROP
@given(_cases())
def test_leverage_within_bounds(case: tuple[SizingInputs, PerpSpec]) -> None:
    inputs, spec = case
    r = _size(inputs, spec)
    tier = next(t for t in spec.risk_tiers if t.tier_id == r.risk_tier)
    assert 1 <= r.leverage <= inputs.max_leverage * (1 + 1e-12)
    assert r.leverage <= tier.max_leverage
    assert _on_grid(r.leverage, 0.01)


@PROP
@given(_cases())
def test_margin_within_budget(case: tuple[SizingInputs, PerpSpec]) -> None:
    inputs, spec = case
    r = _size(inputs, spec)
    assert r.margin_usd <= r.margin_budget_usd * (1 + 1e-9)
    assert r.margin_usd == pytest.approx(r.notional_usd / r.leverage)


@PROP
@given(_cases())
def test_lot_size(case: tuple[SizingInputs, PerpSpec]) -> None:
    inputs, spec = case
    r = _size(inputs, spec)
    assert r.qty >= 0.001
    assert _on_grid(r.qty, 0.001)
    assert r.notional_usd >= 5


@PROP
@given(_cases())
def test_limits_and_warnings_agree(case: tuple[SizingInputs, PerpSpec]) -> None:
    inputs, spec = case
    r = _size(inputs, spec)
    reduced = any(w.code is SizingWarningCode.RISK_REDUCED for w in r.warnings)
    assert reduced == bool(r.limits)
    if not r.limits:
        u = abs(inputs.entry - inputs.stop) + per_unit_cost(
            inputs.entry, inputs.stop, inputs.fee_per_side, inputs.slippage
        )
        target = inputs.equity_usd * inputs.risk_per_trade
        assert r.risk_usd >= target - 0.001 * u - 1e-9 * target
    assert all(isinstance(limit, SizingLimit) for limit in r.limits)


@PROP
@given(_cases())
def test_mirror_symmetry(case: tuple[SizingInputs, PerpSpec]) -> None:
    inputs, spec = case
    d = abs(inputs.entry - inputs.stop)
    base: dict[str, Any] = {"fee_per_side": 0.0, "slippage": 0.0}
    long_in = replace(inputs, side=Side.LONG, stop=inputs.entry - d, **base)
    short_in = replace(inputs, side=Side.SHORT, stop=inputs.entry + d, **base)
    long_r = _size(long_in, spec)
    short_r = _size(short_in, spec)
    assert (long_r.qty, long_r.leverage, long_r.limits) == (
        short_r.qty,
        short_r.leverage,
        short_r.limits,
    )
    assert inputs.entry - long_r.liquidation_price == pytest.approx(
        short_r.liquidation_price - inputs.entry
    )
    assert long_r.funding_estimate_usd == pytest.approx(-short_r.funding_estimate_usd)


@PROP
@given(_cases(), _f(0.005, 0.02))
def test_monotone_in_risk(case: tuple[SizingInputs, PerpSpec], other: float) -> None:
    inputs, spec = case
    low, high = sorted((inputs.risk_per_trade, other))
    cap = max(inputs.risk_per_trade_cap, high)
    low_r = _size(replace(inputs, risk_per_trade=low, risk_per_trade_cap=cap), spec)
    high_r = _size(replace(inputs, risk_per_trade=high, risk_per_trade_cap=cap), spec)
    assert high_r.qty >= low_r.qty


@PROP
@given(
    st.sampled_from(Side),
    _f(1_000, 300_000),
    _f(0, 20_000),
    st.sampled_from([None, Decimal("0.1")]),
)
def test_stop_helper(side: Side, invalidation: float, atr: float, tick: Decimal | None) -> None:
    buffer = max(0.25 * atr, 0.001 * invalidation) * (1 - 1e-9)
    if side is Side.LONG and invalidation - buffer <= 0:
        # A long's stop would be at or below zero: refused, as it must be.
        with pytest.raises(SizingError) as exc:
            stop_price(side, invalidation, atr, atr_multiple=0.25, min_pct=0.001, tick_size=tick)
        assert exc.value.code is SizingErrorCode.INVALID_INPUT
        return
    assume(side is Side.SHORT or invalidation - buffer > 0.2)  # tick rounding can reach 0
    stop = stop_price(side, invalidation, atr, atr_multiple=0.25, min_pct=0.001, tick_size=tick)
    if side is Side.LONG:
        assert stop < invalidation
        assert invalidation - stop >= buffer
    else:
        assert stop > invalidation
        assert stop - invalidation >= buffer


def _one_more_lot_is_clearly_feasible(inputs: SizingInputs, spec: PerpSpec, qty: float) -> bool:
    """Whether qty + one lot meets every rule, each with a 1e-9 margin (a brute-force reference)."""
    q2 = qty + float(spec.qty_step)
    p = inputs.entry
    d = abs(p - inputs.stop)
    u = d + per_unit_cost(p, inputs.stop, inputs.fee_per_side, inputs.slippage)
    notional = q2 * p
    tier = spec.tier_for(notional * (1 + 1e-9))
    if tier is None or q2 * u > inputs.equity_usd * inputs.risk_per_trade * (1 - 1e-9):
        return False
    step = float(spec.leverage_step)
    top = min(inputs.max_leverage, tier.max_leverage)
    n = int(top / step)
    while n >= 100:
        lev = n * step
        safe = p * (1 / lev - tier.maintenance_margin_rate) >= (
            inputs.liquidation_safety_multiple * d * (1 + 1e-9)
        )
        if safe and lev <= top * (1 - 1e-12):
            # Highest safe leverage found: does the margin budget cover the larger size?
            return notional <= inputs.margin_budget_per_trade * inputs.equity_usd * lev * (1 - 1e-9)
        n -= 1
    return False


@PROP
@given(_cases())
def test_size_is_the_largest_allowed(case: tuple[SizingInputs, PerpSpec]) -> None:
    inputs, spec = case
    r = _size(inputs, spec)
    assert not _one_more_lot_is_clearly_feasible(inputs, spec, r.qty)
