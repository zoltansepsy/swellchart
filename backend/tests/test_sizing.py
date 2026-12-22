from __future__ import annotations

import math
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from swellchart.domain import Side
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP, PerpSpec, RiskTier
from swellchart.planner.sizing import (
    HARD_RISK_CAP,
    SizingError,
    SizingErrorCode,
    SizingInputs,
    SizingLimit,
    SizingWarningCode,
    liquidation_price,
    portfolio_guard,
    size_position,
    stop_price,
)
from swellchart.settings import RiskSettings


def _inputs(**changes: Any) -> SizingInputs:
    base: dict[str, Any] = {
        "side": Side.LONG,
        "entry": 100_000.0,
        "stop": 98_000.0,
        "equity_usd": 10_000.0,
        "risk_per_trade": 0.01,
        "risk_per_trade_cap": 0.02,
        "max_leverage": 10.0,
        "margin_budget_per_trade": 0.20,
        "liquidation_safety_multiple": 2.0,
        "fee_per_side": 0.0005,
        "slippage": 0.0002,
        "funding_rate": 0.0001,
        "holding_hours": 72.0,
    }
    return SizingInputs(**{**base, **changes})


def _spec(*tiers: tuple[float, float, float, float]) -> PerpSpec:
    return replace(
        BYBIT_BTCUSDT_PERP,
        risk_tiers=tuple(RiskTier(n, *t, 0) for n, t in enumerate(tiers, start=1)),
    )


def _approx(x: float) -> Any:
    return pytest.approx(x, rel=1e-9)


def _code(exc: pytest.ExceptionInfo[SizingError]) -> SizingErrorCode:
    return exc.value.code


def test_long_nothing_binds() -> None:
    r = size_position(_inputs())
    assert r.instrument == "BTCUSDT@bybit-perp"
    assert r.qty == 0.047
    assert r.notional_usd == _approx(4_700)
    assert r.leverage == 2.35
    assert r.margin_usd == _approx(2_000)
    assert r.risk_tier == 1
    assert r.maintenance_margin_rate == 0.0033
    assert r.liquidation_price == _approx(57_776.8085106383)
    assert r.risk_usd == _approx(99.5742)
    assert r.risk_pct == _approx(0.00995742)
    assert r.fees_usd == _approx(5.5742)
    assert r.funding_estimate_usd == _approx(4.23)
    assert r.limits == ()
    assert r.warnings == ()


def test_short_is_the_mirror() -> None:
    r = size_position(_inputs(side=Side.SHORT, stop=102_000.0))
    assert r.qty == 0.047
    assert r.leverage == 2.35
    assert r.liquidation_price == _approx(142_223.191489362)
    assert r.risk_usd == _approx(99.7058)
    assert r.fees_usd == _approx(5.7058)
    assert r.funding_estimate_usd == _approx(-4.23)


def test_the_users_leverage_cap_binds() -> None:
    r = size_position(_inputs(stop=99_800.0))
    assert r.qty == 0.2
    assert r.notional_usd == _approx(20_000)
    assert r.leverage == 10.0
    assert r.margin_usd == _approx(2_000)
    assert r.liquidation_price == _approx(90_330.0)
    assert r.risk_usd == _approx(63.972)
    assert r.risk_pct == _approx(0.0063972)
    assert r.fees_usd == _approx(23.972)
    assert r.funding_estimate_usd == _approx(18.0)
    assert r.limits == (SizingLimit.MAX_LEVERAGE,)
    [warning] = r.warnings
    assert warning.code is SizingWarningCode.RISK_REDUCED
    assert "0.64%" in warning.message


def test_the_safety_rule_binds() -> None:
    spec = _spec((1e9, 0.005, 0.01, 100.0))
    r = size_position(
        _inputs(
            risk_per_trade=0.02,
            margin_budget_per_trade=0.02,
            fee_per_side=0.0,
            slippage=0.0,
            stop=95_000.0,
        ),
        spec,
    )
    assert r.qty == 0.019
    assert r.notional_usd == _approx(1_900)
    assert r.leverage == 9.5
    assert r.liquidation_price == _approx(89_973.6842105263)
    assert r.risk_usd == _approx(95.0)
    assert r.risk_pct == _approx(0.0095)
    assert r.limits == (SizingLimit.LIQUIDATION_SAFETY,)


def test_the_exchanges_max_leverage_binds() -> None:
    spec = _spec((1e9, 0.05, 0.2, 5.0))
    r = size_position(_inputs(stop=99_800.0), spec)
    assert r.qty == 0.1
    assert r.leverage == 5.0
    assert r.liquidation_price == _approx(85_000.0)
    assert r.risk_usd == _approx(31.986)
    assert r.limits == (SizingLimit.EXCHANGE_MAX_LEVERAGE,)


def test_tier_two_is_used_for_a_large_position() -> None:
    r = size_position(_inputs(equity_usd=2_000_000.0))
    assert r.qty == 9.44
    assert r.notional_usd == _approx(944_000)
    assert r.leverage == 2.36
    assert r.risk_tier == 2
    assert r.maintenance_margin_rate == 0.005
    assert r.liquidation_price == _approx(58_127.1186440678)
    assert r.limits == ()


def test_the_exchanges_risk_limit_binds() -> None:
    spec = _spec((3_000, 0.0033, 0.0066, 150.0))
    r = size_position(_inputs(), spec)
    assert r.qty == 0.03
    assert r.notional_usd == _approx(3_000)
    assert r.leverage == 1.5
    assert r.liquidation_price == _approx(33_663.3333333333)
    assert r.limits == (SizingLimit.EXCHANGE_RISK_LIMIT,)


def test_leverage_floor_of_one() -> None:
    r = size_position(_inputs(stop=80_000.0))
    assert r.qty == 0.004
    assert r.notional_usd == _approx(400)
    assert r.leverage == 1.0
    assert r.margin_usd == _approx(400)
    assert r.liquidation_price == _approx(330.0)


def test_infeasibility_boundary() -> None:
    r = size_position(_inputs(stop=50_200.0))
    assert (r.qty, r.leverage) == (0.002, 1.0)
    with pytest.raises(SizingError) as exc:
        size_position(_inputs(stop=50_000.0))
    assert _code(exc) is SizingErrorCode.LIQUIDATION_INFEASIBLE
    r = size_position(_inputs(side=Side.SHORT, stop=149_800.0))
    assert r.leverage == 1.0
    with pytest.raises(SizingError) as exc:
        size_position(_inputs(side=Side.SHORT, stop=150_000.0))
    assert _code(exc) is SizingErrorCode.LIQUIDATION_INFEASIBLE


def test_below_the_minimum_order() -> None:
    with pytest.raises(SizingError) as exc:
        size_position(_inputs(equity_usd=1_000.0, stop=90_000.0))
    assert _code(exc) is SizingErrorCode.BELOW_MIN_ORDER
    # 0.001 BTC at 2,000 is 2 USDT, under the 5 USDT minimum.
    with pytest.raises(SizingError) as exc:
        size_position(_inputs(entry=2_000.0, stop=1_500.0, equity_usd=100.0))
    assert _code(exc) is SizingErrorCode.BELOW_MIN_ORDER


@pytest.mark.parametrize(
    ("side", "stop"),
    [
        (Side.LONG, 100_001.0),
        (Side.LONG, 100_000.0),
        (Side.SHORT, 99_999.0),
        (Side.SHORT, 100_000.0),
    ],
)
def test_wrong_side_stop(side: Side, stop: float) -> None:
    with pytest.raises(SizingError) as exc:
        size_position(_inputs(side=side, stop=stop))
    assert _code(exc) is SizingErrorCode.STOP_WRONG_SIDE


@pytest.mark.parametrize(
    "changes",
    [
        {"risk_per_trade": 0.015, "risk_per_trade_cap": 0.01},
        {"risk_per_trade_cap": 0.03},
        {"entry": math.nan},
        {"stop": math.inf},
        {"equity_usd": 0.0},
        {"max_leverage": 0.5},
        {"margin_budget_per_trade": 0.0},
        {"margin_budget_per_trade": 1.5},
        {"liquidation_safety_multiple": 0.5},
        {"fee_per_side": -0.0001},
        {"holding_hours": -1.0},
        {"funding_rate": math.nan},
    ],
)
def test_invalid_inputs(changes: dict[str, Any]) -> None:
    with pytest.raises(SizingError) as exc:
        size_position(_inputs(**changes))
    assert _code(exc) is SizingErrorCode.INVALID_INPUT


def test_funding() -> None:
    assert size_position(_inputs(funding_rate=-0.0001)).funding_estimate_usd == _approx(-4.23)
    assert size_position(_inputs(holding_hours=0.0)).funding_estimate_usd == 0.0
    r = size_position(_inputs(funding_rate=None))
    assert r.funding_rate == 0.0001
    assert r.funding_estimate_usd == _approx(4.23)
    assert [w.code for w in r.warnings] == [SizingWarningCode.FUNDING_RATE_ASSUMED]


def test_from_settings_maps_every_field() -> None:
    i = SizingInputs.from_settings(
        RiskSettings(), side=Side.LONG, entry=100.0, stop=90.0, equity_usd=5_000.0
    )
    assert i == SizingInputs(
        side=Side.LONG,
        entry=100.0,
        stop=90.0,
        equity_usd=5_000.0,
        risk_per_trade=0.01,
        risk_per_trade_cap=0.02,
        max_leverage=10.0,
        margin_budget_per_trade=0.2,
        liquidation_safety_multiple=2.0,
        fee_per_side=0.0005,
        slippage=0.0002,
        funding_rate=None,
        holding_hours=72.0,
    )


def test_liquidation_price() -> None:
    assert liquidation_price(Side.LONG, 100, 10, 0.005) == _approx(90.5)
    assert liquidation_price(Side.SHORT, 100, 10, 0.005) == _approx(109.5)


@pytest.mark.parametrize(
    ("side", "invalidation", "atr", "tick", "expected"),
    [
        (Side.LONG, 95_000.0, 1_000.0, None, 94_750.0),
        (Side.LONG, 95_000.0, 200.0, None, 94_905.0),
        (Side.SHORT, 105_000.0, 1_000.0, None, 105_250.0),
        # 95,000.05 - 95.00005 = 94,905.04995, which rounds down to 94,905.0.
        (Side.LONG, 95_000.05, 0.0, Decimal("0.1"), 94_905.0),
        (Side.SHORT, 105_000.05, 0.0, Decimal("0.1"), 105_105.1),
    ],
)
def test_stop_price(
    side: Side, invalidation: float, atr: float, tick: Decimal | None, expected: float
) -> None:
    got = stop_price(side, invalidation, atr, atr_multiple=0.25, min_pct=0.001, tick_size=tick)
    assert got == _approx(expected)


@pytest.mark.parametrize(
    ("invalidation", "atr"), [(0.0, 10.0), (100.0, -1.0), (1.0, 10.0), (math.nan, 1.0)]
)
def test_stop_price_invalid(invalidation: float, atr: float) -> None:
    with pytest.raises(SizingError) as exc:
        stop_price(Side.LONG, invalidation, atr, atr_multiple=0.25, min_pct=0.001)
    assert _code(exc) is SizingErrorCode.INVALID_INPUT


def test_portfolio_guard() -> None:
    assert portfolio_guard([200, 300], 10_000, limit=0.05) is None
    warning = portfolio_guard([200, 301], 10_000, limit=0.05)
    assert warning is not None
    assert warning.code is SizingWarningCode.PORTFOLIO_RISK
    assert warning.message == "Armed and taken plans risk 5.01% of equity, above your 5% limit"
    barely = portfolio_guard([500.4], 10_000, limit=0.05)
    assert barely is not None
    assert barely.message == "Armed and taken plans risk 5% of equity, just above your 5% limit"
    half = portfolio_guard([620], 10_000, limit=0.025)
    assert half is not None
    assert half.message == "Armed and taken plans risk 6.2% of equity, above your 2.5% limit"


def test_hard_cap_matches_settings() -> None:
    assert HARD_RISK_CAP == 0.02
    with pytest.raises(ValidationError):
        RiskSettings(risk_per_trade_cap=0.0201)


def test_deterministic() -> None:
    assert size_position(_inputs()) == size_position(_inputs())


def test_a_huge_max_leverage_is_clamped() -> None:
    assert size_position(_inputs(max_leverage=1e308)) == size_position(_inputs(max_leverage=150.0))
