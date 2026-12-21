"""The exchange facts sizing needs for one perpetual contract.

Source: Bybit's public V5 API, read on 2026-12-21 for BTCUSDT (linear):
`GET /v5/market/instruments-info` (https://bybit-exchange.github.io/docs/v5/market/instrument)
and `GET /v5/market/risk-limit` (https://bybit-exchange.github.io/docs/v5/market/risk-limit).
#9 builds the same shapes from live tiers; this default table is the fallback.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class RiskTier:
    tier_id: int
    risk_limit_value: float  # USDT: the largest position value this tier allows
    maintenance_margin_rate: float
    initial_margin_rate: float
    max_leverage: float
    mm_deduction: float  # USDT. Kept for #9/M9; sizing does not use it (see docs/decisions.md)


@dataclass(frozen=True, slots=True)
class PerpSpec:
    key: str  # instrument key as in settings: "BTCUSDT@bybit-perp"
    leverage_step: Decimal
    qty_step: Decimal  # base coin (BTC)
    min_qty: Decimal
    min_notional: float  # USDT
    tick_size: Decimal
    funding_interval_hours: float
    baseline_funding_rate: float  # per interval: used when no current rate is given
    max_funding_rate: float  # per interval: Bybit's upper/lower funding rate limit, +/-
    risk_tiers: tuple[RiskTier, ...]

    def __post_init__(self) -> None:
        for name in ("leverage_step", "qty_step", "min_qty", "tick_size"):
            if not getattr(self, name) > 0:
                raise ValueError(f"{name} must be positive")
        if not (self.min_notional > 0 and self.funding_interval_hours > 0):
            raise ValueError("min_notional and funding_interval_hours must be positive")
        if not 0 < self.baseline_funding_rate <= self.max_funding_rate:
            raise ValueError("Need 0 < baseline_funding_rate <= max_funding_rate")
        if not self.risk_tiers:
            raise ValueError("A contract needs at least one risk tier")
        for tier in self.risk_tiers:
            if not (0 < tier.maintenance_margin_rate < tier.initial_margin_rate <= 1):
                raise ValueError(f"Tier {tier.tier_id}: need 0 < mmr < imr <= 1")
            if tier.max_leverage < 1 or tier.risk_limit_value <= 0:
                raise ValueError(f"Tier {tier.tier_id}: need max_leverage >= 1 and a limit > 0")
        for lower, higher in zip(self.risk_tiers, self.risk_tiers[1:], strict=False):
            if higher.risk_limit_value <= lower.risk_limit_value:
                raise ValueError("Risk limit values must strictly increase from tier to tier")
            if higher.maintenance_margin_rate < lower.maintenance_margin_rate:
                raise ValueError("The maintenance margin rate must not fall in a higher tier")
            if higher.max_leverage > lower.max_leverage:
                raise ValueError("The max leverage must not rise in a higher tier")

    def tier_for(self, notional: float) -> RiskTier | None:
        """The first tier whose limit is at least the position value; None above the last."""
        for tier in self.risk_tiers:
            if tier.risk_limit_value >= notional:
                return tier
        return None


# id, risk_limit_value, maintenance_margin_rate, initial_margin_rate, max_leverage, mm_deduction
_BYBIT_BTCUSDT_TIERS: tuple[tuple[int, float, float, float, float, float], ...] = (
    (1, 300_000, 0.0033, 0.0066, 150.0, 0),
    (2, 2_000_000, 0.005, 0.01, 100.0, 510),
    (3, 2_600_000, 0.0056, 0.0111, 90.0, 1_710),
    (4, 3_200_000, 0.0063, 0.0125, 80.0, 3_530),
    (5, 3_800_000, 0.0067, 0.0133, 75.0, 4_810),
    (6, 4_400_000, 0.0071, 0.0143, 70.0, 6_330),
    (7, 5_000_000, 0.0077, 0.0154, 65.0, 8_970),
    (8, 5_600_000, 0.0091, 0.0182, 55.0, 15_970),
    (9, 8_500_000, 0.01, 0.02, 50.0, 21_010),
    (10, 10_000_000, 0.013, 0.0222, 45.0, 46_510),
    (11, 14_000_000, 0.015, 0.025, 40.0, 66_510),
    (12, 20_000_000, 0.016, 0.0286, 35.0, 80_510),
    (13, 28_000_000, 0.02, 0.0333, 30.0, 160_510),
    (14, 38_000_000, 0.025, 0.04, 25.0, 300_510),
    (15, 50_000_000, 0.029, 0.05, 20.0, 452_510),
    (16, 55_000_000, 0.03, 0.0526, 19.0, 502_510),
    (17, 60_000_000, 0.035, 0.0556, 18.0, 777_510),
    (18, 65_000_000, 0.036, 0.0588, 17.0, 837_510),
    (19, 70_000_000, 0.038, 0.0625, 16.0, 967_510),
    (20, 75_000_000, 0.04, 0.0667, 15.0, 1_107_510),
    (21, 80_000_000, 0.045, 0.0714, 14.0, 1_482_510),
    (22, 85_000_000, 0.05, 0.0769, 13.0, 1_882_510),
    (23, 90_000_000, 0.055, 0.0833, 12.0, 2_307_510),
    (24, 95_000_000, 0.06, 0.0909, 11.0, 2_757_510),
    (25, 100_000_000, 0.065, 0.1, 10.0, 3_232_510),
    (26, 105_000_000, 0.07, 0.1111, 9.0, 3_732_510),
    (27, 110_000_000, 0.085, 0.125, 8.0, 5_307_510),
    (28, 115_000_000, 0.095, 0.1429, 7.0, 6_407_510),
    (29, 120_000_000, 0.1, 0.1667, 6.0, 6_982_510),
    (30, 150_000_000, 0.12, 0.2, 5.0, 9_382_510),
    (31, 200_000_000, 0.14, 0.25, 4.0, 12_382_510),
    (32, 250_000_000, 0.18, 0.3333, 3.0, 20_382_510),
    (33, 400_000_000, 0.3, 0.5, 2.0, 50_382_510),
    (34, 800_000_000, 0.42, 0.6993, 1.43, 98_382_510),
    (35, 1_200_000_000, 0.6, 1.0, 1.0, 242_382_510),
)

BYBIT_BTCUSDT_PERP: PerpSpec = PerpSpec(
    key="BTCUSDT@bybit-perp",
    leverage_step=Decimal("0.01"),
    qty_step=Decimal("0.001"),
    min_qty=Decimal("0.001"),
    min_notional=5.0,
    tick_size=Decimal("0.1"),
    funding_interval_hours=8.0,
    baseline_funding_rate=0.0001,
    max_funding_rate=0.00333,
    risk_tiers=tuple(RiskTier(*row) for row in _BYBIT_BTCUSDT_TIERS),
)
