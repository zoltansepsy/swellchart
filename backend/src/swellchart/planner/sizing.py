"""Position sizing, leverage and liquidation for a planned trade.

Spec: Trade planner > Stop; Size, leverage and liquidation; Portfolio guard; Config defaults.
Pure and deterministic: no I/O, no clock. Longs and shorts are mirrored. Every share (risk, fees,
slippage, funding rate, margin budget) is a fraction: 0.01 means 1%.

The spec's rule "lower the leverage step by step while the margin stays within budget, then shrink
the size" is computed in closed form: the highest leverage on the exchange's grid that keeps
liquidation at least the safety multiple x the stop distance away (within the caps), then the
largest size whose margin fits the budget at that leverage. Both give the same result.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Final

from swellchart.domain import Side
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP, PerpSpec, RiskTier
from swellchart.settings import RiskSettings

HARD_RISK_CAP: Final = 0.02  # spec: "hard cap 2%". RiskSettings enforces the same (le=0.02).
MIN_LEVERAGE: Final = 1.0

_MAX_LEVERAGE_FOR_STEPS: Final = 1e6  # far above any exchange cap, far below float overflow
_TOL: Final = 1e-12  # relative; absorbs float noise such as 2.35 / 0.01 = 235.00000000000003


class SizingLimit(StrEnum):
    """Why the size is below the one the requested risk gives."""

    MAX_LEVERAGE = "max_leverage"  # the user's leverage cap
    LIQUIDATION_SAFETY = "liquidation_safety"  # liquidation >= k x stop distance
    EXCHANGE_MAX_LEVERAGE = "exchange_max_leverage"  # the risk tier's max leverage
    EXCHANGE_RISK_LIMIT = "exchange_risk_limit"  # the tiers' position-value limits


class SizingWarningCode(StrEnum):
    RISK_REDUCED = "risk_reduced"
    FUNDING_RATE_ASSUMED = "funding_rate_assumed"
    PORTFOLIO_RISK = "portfolio_risk"
    ACCOUNT_EQUITY_OLD = "account_equity_old"  # sized on an old figure of the Bybit account
    ACCOUNT_FEE_OLD = "account_fee_old"


class SizingErrorCode(StrEnum):
    INVALID_INPUT = "invalid_input"
    STOP_WRONG_SIDE = "stop_wrong_side"
    LIQUIDATION_INFEASIBLE = "liquidation_infeasible"
    BELOW_MIN_ORDER = "below_min_order"


class SizingError(ValueError):
    def __init__(self, code: SizingErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class SizingWarning:
    code: SizingWarningCode
    message: str


@dataclass(frozen=True, slots=True)
class SizingInputs:
    side: Side
    entry: float
    stop: float
    equity_usd: float
    risk_per_trade: float
    risk_per_trade_cap: float
    max_leverage: float
    margin_budget_per_trade: float
    liquidation_safety_multiple: float
    fee_per_side: float
    slippage: float
    funding_rate: float | None  # per funding interval, signed; None: spec.baseline_funding_rate
    holding_hours: float

    @classmethod
    def from_settings(
        cls,
        risk: RiskSettings,
        *,
        side: Side,
        entry: float,
        stop: float,
        equity_usd: float,
        funding_rate: float | None = None,
        holding_hours: float | None = None,
    ) -> SizingInputs:
        return cls(
            side=side,
            entry=entry,
            stop=stop,
            equity_usd=equity_usd,
            risk_per_trade=risk.risk_per_trade,
            risk_per_trade_cap=risk.risk_per_trade_cap,
            max_leverage=risk.max_leverage,
            margin_budget_per_trade=risk.margin_budget_per_trade,
            liquidation_safety_multiple=risk.liquidation_safety_multiple,
            fee_per_side=risk.fee_per_side,
            slippage=risk.slippage,
            funding_rate=funding_rate,
            holding_hours=(
                risk.default_holding_days_for_funding * 24
                if holding_hours is None
                else holding_hours
            ),
        )


@dataclass(frozen=True, slots=True)
class SizingResult:
    instrument: str  # spec.key
    side: Side
    entry: float
    stop: float
    equity_usd: float
    qty: float  # base coin (BTC), a multiple of qty_step
    notional_usd: float  # qty * entry
    leverage: float  # a multiple of leverage_step, >= 1
    margin_usd: float  # notional / leverage (isolated initial margin)
    margin_budget_usd: float  # margin_budget_per_trade * equity
    liquidation_price: float
    maintenance_margin_rate: float
    risk_tier: int  # tier_id used for the MMR
    risk_usd: float  # qty * (stop distance + per-unit cost)
    risk_pct: float  # risk_usd / equity (fraction)
    requested_risk_pct: float  # inputs.risk_per_trade
    fees_usd: float  # qty * per-unit cost (both fees + slippage at the stop)
    funding_rate: float  # the rate used
    funding_interval_hours: float
    holding_hours: float
    funding_estimate_usd: float  # > 0: the position pays; < 0: it receives
    limits: tuple[SizingLimit, ...]
    warnings: tuple[SizingWarning, ...]


# Step-grid helpers. Never use round(x, 2) or int(x / step) for steps.


def _floor_steps(x: float, step: Decimal) -> int:
    v = x / float(step)
    return math.floor(v + _TOL * max(1.0, abs(v)))


def _ceil_steps(x: float, step: Decimal) -> int:
    v = x / float(step)
    return math.ceil(v - _TOL * max(1.0, abs(v)))


def _from_steps(n: int, step: Decimal) -> float:
    return float(n * step)  # exact decimal -> nearest float: 235 * 0.01 -> 2.35


def _invalid(message: str) -> SizingError:
    return SizingError(SizingErrorCode.INVALID_INPUT, message)


# Formulas -------------------------------------------------------------------------------------


def per_unit_cost(entry: float, stop: float, fee_per_side: float, slippage: float) -> float:
    """Cost per base unit of a round trip that ends at the stop: the entry fee at the entry price,
    the exit fee at the stop price, and slippage once, on the stop's market exit."""
    return fee_per_side * entry + (fee_per_side + slippage) * stop


def liquidation_price(
    side: Side, entry: float, leverage: float, maintenance_margin_rate: float
) -> float:
    """Approximate isolated-margin liquidation of a linear perpetual (not Bybit's own figure)."""
    distance = entry * (1 / leverage - maintenance_margin_rate)
    return entry - distance if side is Side.LONG else entry + distance


def funding_estimate(
    side: Side,
    notional_usd: float,
    funding_rate: float,
    holding_hours: float,
    interval_hours: float,
) -> float:
    """Positive: the position pays; negative: it receives."""
    sign = 1.0 if side is Side.LONG else -1.0
    return sign * notional_usd * funding_rate * holding_hours / interval_hours


def stop_buffer(invalidation: float, atr: float, *, atr_multiple: float, min_pct: float) -> float:
    return max(atr_multiple * atr, min_pct * invalidation)


def stop_price(
    side: Side,
    invalidation: float,
    atr: float,
    *,
    atr_multiple: float,
    min_pct: float,
    tick_size: Decimal | None = None,
) -> float:
    """The invalidation price plus a buffer on the far side, rounded outward to the tick."""
    if not (math.isfinite(invalidation) and math.isfinite(atr)):
        raise _invalid("Invalidation price and ATR must be finite numbers")
    if invalidation <= 0 or atr < 0:
        raise _invalid("Invalidation price must be positive and ATR must not be negative")
    buffer = stop_buffer(invalidation, atr, atr_multiple=atr_multiple, min_pct=min_pct)
    if side is Side.LONG:
        raw = invalidation - buffer
        if tick_size is not None and raw > 0:
            raw = _from_steps(_floor_steps(raw, tick_size), tick_size)
        if raw <= 0:
            raise _invalid("The stop buffer is larger than the invalidation price")
        return raw
    raw = invalidation + buffer
    if tick_size is not None:
        raw = _from_steps(_ceil_steps(raw, tick_size), tick_size)
    return raw


def _percent(fraction: float) -> str:
    """0.025 -> "2.5%", 0.05 -> "5%"."""
    return f"{round(fraction * 100, 2):g}%"


def portfolio_guard(
    risks_usd: Iterable[float],
    equity_usd: float,
    *,
    limit: float,
    what: str = "Armed and taken plans",
    at_least: bool = False,
) -> SizingWarning | None:
    """Warn when the summed risk of the armed and taken plans is above `limit` x equity (equal is
    allowed). `at_least`: the sum is a lower bound."""
    total = sum(risks_usd)
    if total > limit * equity_usd:
        share, cap = _percent(total / equity_usd), _percent(limit)
        # Barely over, both round to the same figure.
        above = "just above" if share == cap else "above"
        return SizingWarning(
            SizingWarningCode.PORTFOLIO_RISK,
            f"{what} risk {'at least ' if at_least else ''}{share} of equity, {above} your {cap} "
            "limit",
        )
    return None


# The sizing engine ----------------------------------------------------------------------------


def _validate(i: SizingInputs) -> None:
    floats = [
        i.entry,
        i.stop,
        i.equity_usd,
        i.risk_per_trade,
        i.risk_per_trade_cap,
        i.max_leverage,
        i.margin_budget_per_trade,
        i.liquidation_safety_multiple,
        i.fee_per_side,
        i.slippage,
        i.holding_hours,
    ]
    if i.funding_rate is not None:
        floats.append(i.funding_rate)
    if not all(math.isfinite(x) for x in floats):
        raise _invalid("Every number must be finite")
    if i.entry <= 0 or i.stop <= 0 or i.equity_usd <= 0:
        raise _invalid("Entry, stop and equity must be greater than 0")
    if not 0 < i.risk_per_trade <= i.risk_per_trade_cap <= HARD_RISK_CAP:
        raise _invalid(
            "Risk per trade must be above 0 and at most the cap, "
            f"which is at most {HARD_RISK_CAP:.0%}"
        )
    if i.max_leverage < MIN_LEVERAGE:
        raise _invalid("Max leverage must be at least 1")
    if not 0 < i.margin_budget_per_trade <= 1:
        raise _invalid("Margin budget per trade must be above 0 and at most 1")
    if i.liquidation_safety_multiple < 1:
        raise _invalid("Liquidation safety multiple must be at least 1")
    if i.fee_per_side < 0 or i.slippage < 0 or i.holding_hours < 0:
        raise _invalid("Fees, slippage and holding hours must not be negative")
    if i.side is Side.LONG and i.stop >= i.entry:
        raise SizingError(SizingErrorCode.STOP_WRONG_SIDE, "A long's stop must be below its entry")
    if i.side is Side.SHORT and i.stop <= i.entry:
        raise SizingError(SizingErrorCode.STOP_WRONG_SIDE, "A short's stop must be above its entry")


@dataclass(frozen=True, slots=True)
class _Candidate:
    q: float
    tier: RiskTier
    safe_n: int
    upper: int
    user_cap_n: int
    tier_cap_n: int
    bound: str | None  # None: the requested risk; "budget"; "tier"


def _limit_phrases(limits: tuple[SizingLimit, ...], i: SizingInputs, cand: _Candidate) -> str:
    phrases: list[str] = []
    for limit in limits:
        if limit is SizingLimit.MAX_LEVERAGE:
            phrases.append(f"your max leverage of {i.max_leverage:g}×")
        elif limit is SizingLimit.LIQUIDATION_SAFETY:
            k = i.liquidation_safety_multiple
            phrases.append(f"the liquidation safety rule ({k:g}× the stop distance)")
        elif limit is SizingLimit.EXCHANGE_MAX_LEVERAGE:
            phrases.append(f"Bybit's max leverage of {cand.tier.max_leverage:g}× at this size")
        else:
            phrases.append("Bybit's risk limit tiers")
    return " and ".join(phrases)


def size_position(inputs: SizingInputs, spec: PerpSpec = BYBIT_BTCUSDT_PERP) -> SizingResult:
    i = inputs
    _validate(i)
    step = spec.leverage_step
    p = i.entry
    d = abs(p - i.stop)
    c = per_unit_cost(p, i.stop, i.fee_per_side, i.slippage)
    u = d + c
    q_risk = i.equity_usd * i.risk_per_trade / u
    budget = i.margin_budget_per_trade * i.equity_usd
    k = i.liquidation_safety_multiple

    n_min = _ceil_steps(MIN_LEVERAGE, step)
    # Clamp before converting to steps: a huge finite cap would overflow the division.
    user_cap_n = _floor_steps(min(i.max_leverage, _MAX_LEVERAGE_FOR_STEPS), step)

    best: _Candidate | None = None
    for tier in spec.risk_tiers:
        mmr = tier.maintenance_margin_rate
        tier_cap_n = _floor_steps(tier.max_leverage, step)
        upper = min(user_cap_n, tier_cap_n)
        safe_n = min(upper, _floor_steps(1 / (mmr + k * d / p), step))
        while safe_n >= n_min and p * (1 / _from_steps(safe_n, step) - mmr) < k * d:
            safe_n -= 1
        if safe_n < n_min:
            break
        q_budget = budget * _from_steps(safe_n, step) / p
        q_tier = tier.risk_limit_value / p
        q, bound = min(((q_risk, None), (q_budget, "budget"), (q_tier, "tier")), key=lambda t: t[0])
        if best is None or q > best.q:
            best = _Candidate(q, tier, safe_n, upper, user_cap_n, tier_cap_n, bound)
        if bound != "tier":
            break
    if best is None:
        raise SizingError(
            SizingErrorCode.LIQUIDATION_INFEASIBLE,
            f"Even at 1× leverage the liquidation price would be closer than {k:g}× the stop "
            "distance: move the stop closer.",
        )

    limits: list[SizingLimit] = []
    if best.bound == "tier":
        limits.append(SizingLimit.EXCHANGE_RISK_LIMIT)
    elif best.bound == "budget":
        if best.safe_n < best.upper:
            limits.append(SizingLimit.LIQUIDATION_SAFETY)
        else:
            if best.user_cap_n == best.safe_n:
                limits.append(SizingLimit.MAX_LEVERAGE)
            if best.tier_cap_n == best.safe_n:
                limits.append(SizingLimit.EXCHANGE_MAX_LEVERAGE)

    lots = _floor_steps(best.q, spec.qty_step)
    qty = _from_steps(lots, spec.qty_step)
    if qty < float(spec.min_qty) or qty * p < spec.min_notional:
        raise SizingError(
            SizingErrorCode.BELOW_MIN_ORDER,
            f"The size that fits your risk is {best.q:.6f} BTC, below Bybit's minimum order "
            f"({spec.min_qty} BTC and {spec.min_notional:g} USDT). Raise your equity or risk, "
            "or move the stop closer.",
        )

    notional = qty * p
    tier = spec.tier_for(min(notional, best.tier.risk_limit_value)) or best.tier
    lev_n = min(max(n_min, _ceil_steps(notional / budget, step)), best.safe_n)
    leverage = _from_steps(lev_n, step)
    margin = notional / leverage
    liq = liquidation_price(i.side, p, leverage, tier.maintenance_margin_rate)
    risk_usd = qty * u
    risk_pct = risk_usd / i.equity_usd
    fees_usd = qty * c

    warnings: list[SizingWarning] = []
    if i.funding_rate is None:
        rate = spec.baseline_funding_rate
        warnings.append(
            SizingWarning(
                SizingWarningCode.FUNDING_RATE_ASSUMED,
                f"No funding rate given: assumed Bybit's baseline {rate:.2%} per "
                f"{spec.funding_interval_hours:g} h",
            )
        )
    else:
        rate = i.funding_rate
    funding = funding_estimate(i.side, notional, rate, i.holding_hours, spec.funding_interval_hours)

    result_limits = tuple(limits)
    if result_limits:
        warnings.append(
            SizingWarning(
                SizingWarningCode.RISK_REDUCED,
                f"Risk lowered from {i.risk_per_trade:.2%} to {risk_pct:.2%} of equity by "
                f"{_limit_phrases(result_limits, i, best)}",
            )
        )

    return SizingResult(
        instrument=spec.key,
        side=i.side,
        entry=p,
        stop=i.stop,
        equity_usd=i.equity_usd,
        qty=qty,
        notional_usd=notional,
        leverage=leverage,
        margin_usd=margin,
        margin_budget_usd=budget,
        liquidation_price=liq,
        maintenance_margin_rate=tier.maintenance_margin_rate,
        risk_tier=tier.tier_id,
        risk_usd=risk_usd,
        risk_pct=risk_pct,
        requested_risk_pct=i.risk_per_trade,
        fees_usd=fees_usd,
        funding_rate=rate,
        funding_interval_hours=spec.funding_interval_hours,
        holding_hours=i.holding_hours,
        funding_estimate_usd=funding,
        limits=result_limits,
        warnings=tuple(warnings),
    )
