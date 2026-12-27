"""Session gap rules (spec: Gap module step 4) and the basis at formation. Pure."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

import polars as pl

from swellchart.data.frame import Instrument
from swellchart.domain import BreakKind, Direction, GapKind, GapTier
from swellchart.gaps.breaks import FoundBreak
from swellchart.settings import AnalysisSettings, GapSettings

BASIS_LOOKBACK = timedelta(minutes=5)
_MIN = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class GapRule:
    kind: GapKind
    tier: GapTier
    min_pct: float


def rule_for(kind: BreakKind, settings: GapSettings) -> GapRule | None:
    match kind:
        case BreakKind.WEEKEND | BreakKind.HOLIDAY:
            return GapRule(GapKind.CME_SESSION, GapTier.PRIMARY, settings.min_session_gap_pct)
        case BreakKind.SAT_MAINT:
            return GapRule(GapKind.MAINTENANCE, GapTier.PRIMARY, settings.min_maintenance_gap_pct)
        case BreakKind.DAILY_MAINT:
            return GapRule(GapKind.MAINTENANCE, GapTier.MINOR, settings.min_maintenance_gap_pct)
        case _:
            return None  # unscheduled: never a gap


@dataclass(frozen=True, slots=True)
class FoundGap:
    kind: GapKind
    tier: GapTier
    formed_at: datetime
    direction: Direction
    zone_low: float
    zone_high: float
    fill_target: float
    contract_symbol: str
    basis_at_formation: float | None

    def identity(self) -> tuple[object, ...]:
        """Every field but basis_at_formation: a change resets the gap's fill state."""
        return (
            self.kind,
            self.tier,
            self.formed_at,
            self.direction,
            self.zone_low,
            self.zone_high,
            self.fill_target,
            self.contract_symbol,
        )


def session_gap(b: FoundBreak, settings: GapSettings, basis: float | None) -> FoundGap | None:
    """None when the break kind makes no gap, a price is missing, the size is zero, or
    |after - before| / before < the rule's minimum (equal to the minimum counts)."""
    rule = rule_for(b.kind, settings)
    before, after = b.last_price_before, b.first_price_after
    if rule is None or before is None or after is None or b.first_bar_at is None or before <= 0:
        return None
    size = abs(after - before) / before
    if size == 0 or (size < rule.min_pct and not math.isclose(size, rule.min_pct, rel_tol=1e-9)):
        return None
    return FoundGap(
        kind=rule.kind,
        tier=rule.tier,
        # The close of the first bar after the break: an analysis as of T sees the gap only once
        # that bar has closed.
        formed_at=b.first_bar_at + _MIN,
        direction=Direction.UP if after > before else Direction.DOWN,
        zone_low=min(before, after),
        zone_high=max(before, after),
        fill_target=before,
        contract_symbol=b.contract_symbol,
        basis_at_formation=basis,
    )


def basis_at(cme_price: float, minute: datetime, spot: pl.DataFrame) -> float | None:
    """CME price minus spot at the same minute (spec: Spot and perpetual equivalent): the spot bar
    opening at `minute` (its open), else the close of the newest spot bar in the BASIS_LOOKBACK
    before it. Spike bars are skipped; None without one."""
    if spot.is_empty():
        return None
    real = spot.filter(~pl.col("is_spike"))
    same = real.filter(pl.col("ts_open") == minute)
    if not same.is_empty():
        return cme_price - float(same["o"][0])
    prior = real.filter(
        (pl.col("ts_open") < minute) & (pl.col("ts_open") >= minute - BASIS_LOOKBACK)
    ).sort("ts_open")
    if prior.is_empty():
        return None
    return cme_price - float(prior["c"][-1])


# Not a setting, unlike Bitcoin's: nothing is counted or planned on it.
ETH_SPOT = "ETHUSDT@binance-spot"


def spot_key_for(instrument: Instrument, settings: AnalysisSettings) -> str | None:
    """BTC -> settings.data.wave_series_btc (BTCUSDT on Binance by default); ETH -> Binance's
    ether spot; other roots have no spot series: None."""
    if instrument.symbol == "BTC":
        return settings.data.wave_series_btc
    if instrument.symbol == "ETH":
        return ETH_SPOT
    return None
