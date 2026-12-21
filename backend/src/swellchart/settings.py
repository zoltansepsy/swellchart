"""Owner-editable settings (spec: Config defaults and open questions).

The defaults live here and only here. The `settings` table stores just the owner's overrides as
one JSON row; `AppSettings.from_overrides` merges them over these defaults. Values the spec marks
*calibrate* are tuned after the first backtest.
"""

from __future__ import annotations

from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from swellchart.domain import Degree, InvalidationTrigger, Timeframe

PriceScale = Literal["log", "linear"]


_PRICE_SCALE: dict[Degree, PriceScale] = {
    Degree.CYCLE: "log",
    Degree.PRIMARY: "log",
    Degree.INTERMEDIATE: "linear",
    Degree.MINOR: "linear",
    Degree.MINUTE: "linear",
    Degree.MINUETTE: "linear",
}


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class RiskSettings(_Section):
    # Where sizing reads equity from. M9 (Bybit account sync) adds "bybit"; until then only the
    # manual figure exists, so a setting that cannot be honoured is rejected.
    equity_source: Literal["manual"] = "manual"
    account_equity_usd: float | None = Field(default=None, gt=0)
    risk_per_trade: float = Field(default=0.01, gt=0, description="Share of equity risked per plan")
    risk_per_trade_cap: float = Field(default=0.02, gt=0, le=0.02, description="Hard cap")
    max_leverage: float = Field(default=10.0, ge=1)
    liquidation_safety_multiple: float = Field(default=2.0, ge=1)
    margin_budget_per_trade: float = Field(default=0.20, gt=0, le=1)
    stop_buffer_atr_multiple: float = Field(default=0.25, ge=0)
    stop_buffer_min_pct: float = Field(default=0.001, ge=0)
    min_reward_to_risk: float = Field(default=2.0, gt=0)
    min_relative_confidence: float = Field(default=0.35, ge=0, le=1)  # calibrate
    max_opposing_confidence: float = Field(default=0.5, ge=0, le=1)
    fee_per_side: float = Field(default=0.0005, ge=0)
    slippage: float = Field(default=0.0002, ge=0)
    margin_mode: Literal["isolated"] = "isolated"
    default_holding_days_for_funding: float = Field(default=3.0, gt=0)
    portfolio_risk_warning: float = Field(default=0.05, gt=0)

    @model_validator(mode="after")
    def _risk_within_cap(self) -> Self:
        if self.risk_per_trade > self.risk_per_trade_cap:
            raise ValueError("risk_per_trade cannot exceed risk_per_trade_cap")
        return self


class SwingSettings(_Section):
    atr_period: int = Field(default=14, ge=2)
    atr_multiples: list[float] = Field(default_factory=lambda: [1.5, 2.5, 4.0, 6.0])
    percent_levels: list[float] = Field(default_factory=lambda: [0.05, 0.10, 0.20, 0.35])
    # Coarse, medium, fine threshold per timeframe (spec: Sensitivity levels per timeframe).
    # A value ending in "%" is a percent reversal, a value ending in "atr" an ATR multiple.
    sensitivity: dict[Timeframe, tuple[str, str, str]] = Field(
        default_factory=lambda: {
            Timeframe.W1: ("35%", "20%", "10%"),
            Timeframe.D1: ("20%", "10%", "5%"),
            Timeframe.H4: ("6atr", "4atr", "2.5atr"),
            Timeframe.H1: ("6atr", "4atr", "2.5atr"),
            Timeframe.M15: ("4atr", "2.5atr", "1.5atr"),
        }
    )


class WaveSettings(_Section):
    beam_width: int = Field(default=200, ge=1)
    stored_per_timeframe: int = Field(default=20, ge=1)
    shown_per_timeframe: int = Field(default=5, ge=1)
    max_anchors_per_timeframe: int = Field(default=8, ge=1)
    search_budget_seconds: float = Field(default=5.0, gt=0)
    fib_sigma: float = Field(default=0.05, gt=0)  # calibrate
    confidence_temperature: float = Field(default=0.1, gt=0)  # calibrate
    flat_min_b_retracement: float = Field(default=0.90, ge=0.5, le=1.0)
    invalidation_trigger: InvalidationTrigger = InvalidationTrigger.TRADE_THROUGH
    target_cluster_min_pct: float = Field(default=0.005, ge=0)
    target_cluster_atr_multiple: float = Field(default=0.5, ge=0)
    # Log scale for Primary degree and above (used on 1d and 1w), linear below.
    price_scale: dict[Degree, PriceScale] = Field(default_factory=lambda: dict(_PRICE_SCALE))
    # Guideline weights, tuned by the backtester. Empty means equal weights.
    guideline_weights: dict[str, float] = Field(default_factory=dict)


class GapSettings(_Section):
    markets: list[str] = Field(default_factory=lambda: ["BTC", "ES", "NQ", "GC", "CL"])
    min_session_gap_pct: float = Field(default=0.002, ge=0)  # calibrate against the seed list
    min_maintenance_gap_pct: float = Field(default=0.0015, ge=0)  # calibrate
    min_fvg_atr_multiple: float = Field(default=0.25, ge=0)
    fvg_timeframes: list[Timeframe] = Field(
        default_factory=lambda: [Timeframe.M15, Timeframe.H1, Timeframe.H4, Timeframe.D1]
    )
    # Hide FVGs older than this many bars on their timeframe (they are kept, not deleted).
    fvg_max_age_bars: dict[Timeframe, int] = Field(
        default_factory=lambda: {
            Timeframe.M15: 500,
            Timeframe.H1: 500,
            Timeframe.H4: 300,
            Timeframe.D1: 200,
        }
    )
    show_minor_gaps: bool = False
    alert_minor_gaps: bool = False
    seed_match_tolerance_pct: float = Field(default=0.005, ge=0)


class AlertSettings(_Section):
    dedupe_window_minutes: int = Field(default=30, ge=0)
    quiet_hours: tuple[str, str] | None = None  # ("23:00", "07:00") in `timezone`
    timezone: str = "UTC"  # the owner sets their own time zone in Settings
    gap_proximity_pct: float = Field(default=0.01, ge=0)
    gap_proximity_rearm_pct: float = Field(default=0.02, ge=0)
    new_plan: bool = True
    plan_entry_zone: bool = True
    scenario_invalidated_top_n: int = Field(default=2, ge=0)
    target_reached: bool = True
    gap_filled: bool = True
    new_primary_gap: bool = True
    gap_proximity: bool = True


class DataSettings(_Section):
    timeframes: list[Timeframe] = Field(
        default_factory=lambda: [
            Timeframe.W1,
            Timeframe.D1,
            Timeframe.H4,
            Timeframe.H1,
            Timeframe.M15,
        ]
    )
    wave_series_btc: str = "BTCUSDT@binance-spot"
    wave_series_btc_history: str = "BTCUSD@bitstamp-spot"
    plan_instrument: str = "BTCUSDT@bybit-perp"
    one_minute_days_in_postgres: int = Field(default=90, ge=1)
    backfill_start: str = "2017-12-01"


class CopilotSettings(_Section):
    model: str = "claude-opus-5-5"
    max_candles_per_tool_call: int = Field(default=300, ge=1)
    daily_brief_enabled: bool = False
    daily_brief_time: str = "08:00"


class AppSettings(_Section):
    risk: RiskSettings = Field(default_factory=RiskSettings)
    swings: SwingSettings = Field(default_factory=SwingSettings)
    waves: WaveSettings = Field(default_factory=WaveSettings)
    gaps: GapSettings = Field(default_factory=GapSettings)
    alerts: AlertSettings = Field(default_factory=AlertSettings)
    data: DataSettings = Field(default_factory=DataSettings)
    copilot: CopilotSettings = Field(default_factory=CopilotSettings)

    @classmethod
    def from_overrides(cls, overrides: dict[str, Any] | None) -> AppSettings:
        """Merge the stored overrides over the defaults."""
        return cls.model_validate(merge_overrides(cls().model_dump(), overrides or {}))


def merge_overrides(base: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """Merge `changes` into `base` at every depth. Dicts merge key by key, so changing one
    timeframe's sensitivity keeps the others; any other value, lists included, is replaced."""
    merged = {**base}
    for key, value in changes.items():
        current = merged.get(key)
        if isinstance(value, dict) and isinstance(current, dict):
            merged[key] = merge_overrides(current, value)
        else:
            merged[key] = value
    return merged
