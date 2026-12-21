from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest

from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP, PerpSpec, RiskTier
from swellchart.settings import AnalysisSettings

SPEC = BYBIT_BTCUSDT_PERP


def _tier(tier_id: int, limit: float, mmr: float, imr: float, lev: float) -> RiskTier:
    return RiskTier(tier_id, limit, mmr, imr, lev, 0)


def _spec(*tiers: RiskTier) -> PerpSpec:
    return replace(SPEC, risk_tiers=tiers)


def test_default_tier_table() -> None:
    tiers = SPEC.risk_tiers
    assert len(tiers) == 35
    first, second, last = tiers[0], tiers[1], tiers[-1]
    assert (
        first.risk_limit_value,
        first.maintenance_margin_rate,
        first.initial_margin_rate,
        first.max_leverage,
        first.mm_deduction,
    ) == (300_000, 0.0033, 0.0066, 150.0, 0)
    assert (second.risk_limit_value, second.maintenance_margin_rate, second.max_leverage) == (
        2_000_000,
        0.005,
        100.0,
    )
    assert second.initial_margin_rate == 0.01
    assert second.mm_deduction == 510
    assert (
        last.risk_limit_value,
        last.maintenance_margin_rate,
        last.initial_margin_rate,
        last.max_leverage,
        last.mm_deduction,
    ) == (1_200_000_000, 0.6, 1.0, 1.0, 242_382_510)
    assert all(t.maintenance_margin_rate < t.initial_margin_rate for t in tiers)


def test_contract_facts() -> None:
    assert SPEC.leverage_step == Decimal("0.01")
    assert SPEC.qty_step == Decimal("0.001")
    assert SPEC.min_qty == Decimal("0.001")
    assert SPEC.min_notional == 5
    assert SPEC.tick_size == Decimal("0.1")
    assert SPEC.funding_interval_hours == 8
    assert SPEC.baseline_funding_rate == 0.0001
    assert SPEC.key == AnalysisSettings().data.plan_instrument


@pytest.mark.parametrize(
    ("notional", "tier_id"),
    [(0, 1), (300_000, 1), (300_000.01, 2), (1_200_000_000, 35)],
)
def test_tier_for(notional: float, tier_id: int) -> None:
    tier = SPEC.tier_for(notional)
    assert tier is not None
    assert tier.tier_id == tier_id


def test_tier_for_above_the_last_tier() -> None:
    assert SPEC.tier_for(1_200_000_001) is None


@pytest.mark.parametrize(
    "tiers",
    [
        (),
        (_tier(1, 100, 0.01, 0.02, 10), _tier(2, 100, 0.02, 0.04, 5)),
        (_tier(1, 200, 0.01, 0.02, 10), _tier(2, 100, 0.02, 0.04, 5)),
        (_tier(1, 100, 0.02, 0.04, 10), _tier(2, 200, 0.01, 0.04, 5)),
        (_tier(1, 100, 0.02, 0.02, 10),),
        (_tier(1, 100, 0.01, 0.02, 0.5),),
        (_tier(1, 100, 0.01, 0.02, 5), _tier(2, 200, 0.02, 0.04, 10)),
    ],
)
def test_invalid_specs_are_refused(tiers: tuple[RiskTier, ...]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        _spec(*tiers)
