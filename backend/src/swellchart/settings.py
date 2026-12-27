"""Settings (spec: Config defaults and open questions; Users and access).

Two kinds, because analysis is shared and trading is personal:

- `AnalysisSettings`: how the shared engines run (swings, waves, gaps, data, copilot limits). One
  set for everyone, changed only by an admin. Stored in the `analysis_settings` table.
- `UserSettings`: each user's risk, plan filters, fees, alerts and display. Stored per user in the
  `user_settings` table.

The defaults live here and only here. The tables store just the overrides; `from_overrides` merges
them over these defaults. Values the spec marks *calibrate* are tuned after the first backtest.
"""

from __future__ import annotations

import itertools
import re
from functools import cache
from typing import Annotated, Any, Literal, Self, get_args
from zoneinfo import available_timezones

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from swellchart.domain import Degree, Guideline, InvalidationTrigger, Timeframe

PriceScale = Literal["log", "linear"]
# A time of day, "HH:MM" on a 24-hour clock.
ClockTime = Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]

_THRESHOLD = re.compile(r"^(\d+(?:\.\d+)?)(%|atr)$")


def threshold_parts(text: str) -> tuple[float, Literal["%", "atr"]]:
    """'35%' -> (35.0, '%'); '2.5atr' -> (2.5, 'atr'). Raises ValueError for anything else, for a
    value of 0 or less, and for a percent of 100 or more."""
    match = _THRESHOLD.fullmatch(text)
    if match is None:
        raise ValueError(f"threshold {text!r} must look like '6atr' or '35%'")
    value = float(match.group(1))
    unit: Literal["%", "atr"] = "%" if match.group(2) == "%" else "atr"
    if value <= 0:
        raise ValueError(f"threshold {text!r} must be positive")
    if unit == "%" and value >= 100:
        raise ValueError(f"threshold {text!r} must be below 100%")
    return value, unit


_DEGREE_WEIGHTS: dict[Degree, float] = {
    Degree.CYCLE: 2.0,
    Degree.PRIMARY: 1.8,
    Degree.INTERMEDIATE: 1.6,
    Degree.MINOR: 1.4,
    Degree.MINUTE: 1.2,
    Degree.MINUETTE: 1.0,
}

_PRICE_SCALE: dict[Degree, PriceScale] = {
    Degree.CYCLE: "log",
    Degree.PRIMARY: "log",
    Degree.INTERMEDIATE: "linear",
    Degree.MINOR: "linear",
    Degree.MINUTE: "linear",
    Degree.MINUETTE: "linear",
}


# The default of a new road map (#105); each road map stores its own.
ROAD_MAP_REVERSAL = 0.10


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, allow_inf_nan=False)


class RiskSettings(_Section):
    # Where sizing reads equity from: the member's own figure below, or the equity of their
    # connected Bybit account (M9). Never one in place of the other: `account.figures`.
    equity_source: Literal["manual", "bybit"] = "manual"
    account_equity_usd: float | None = Field(default=None, gt=0)
    risk_per_trade: float = Field(default=0.01, gt=0, description="Share of equity risked per plan")
    risk_per_trade_cap: float = Field(default=0.02, gt=0, le=0.02, description="Hard cap")
    max_leverage: float = Field(default=10.0, ge=1, le=1000)
    liquidation_safety_multiple: float = Field(default=2.0, ge=1)
    margin_budget_per_trade: float = Field(default=0.20, gt=0, le=1)
    stop_buffer_atr_multiple: float = Field(default=0.25, ge=0)
    stop_buffer_min_pct: float = Field(default=0.001, ge=0)
    min_reward_to_risk: float = Field(default=2.0, gt=0)
    # A share of the timeframe's stored counts: 20 counts share 1.0, so an average one has 0.05 and
    # the best is never below that. `tests/test_plan_limits.py` fails if the default can't be met.
    min_relative_confidence: float = Field(default=0.05, ge=0, le=1)  # calibrate
    # The share of the parent timeframe's likelihood whose next move opposes the plan.
    max_opposing_confidence: float = Field(default=0.5, ge=0, le=1)  # calibrate
    fee_per_side: float = Field(default=0.0005, ge=0)
    slippage: float = Field(default=0.0002, ge=0)
    margin_mode: Literal["isolated"] = "isolated"
    default_holding_days_for_funding: float = Field(default=3.0, gt=0)
    portfolio_risk_warning: float = Field(default=0.05, gt=0)
    # A plan that is proposed or armed expires after this many bars of its timeframe (spec:
    # Management hints, "after a set number of bars").
    plan_expiry_bars: int = Field(default=20, ge=1, le=1000)
    # A plan with more than max_opposing_confidence of the parent timeframe's likelihood against it
    # is dropped unless this is on; then it is proposed and labelled counter-trend (spec: Filters).
    propose_counter_trend: bool = False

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

    @field_validator("sensitivity")
    @classmethod
    def _thresholds_parse(
        cls, value: dict[Timeframe, tuple[str, str, str]]
    ) -> dict[Timeframe, tuple[str, str, str]]:
        # A bad value would fail every bar close in the worker, so refuse it when it is saved.
        for texts in value.values():
            for text in texts:
                threshold_parts(text)
        return value


class WaveSettings(_Section):
    beam_width: int = Field(default=200, ge=1)
    stored_per_timeframe: int = Field(default=20, ge=1)
    shown_per_timeframe: int = Field(default=5, ge=1)
    max_anchors_per_timeframe: int = Field(default=8, ge=1)
    # The hard limit; the beam narrows at half of it, about 15% above what a restart is estimated
    # to need on the production worker. The backtester searches without a limit (#73).
    search_budget_seconds: float = Field(default=15.0, gt=0)
    fib_sigma: float = Field(default=0.05, gt=0)  # calibrate
    confidence_temperature: float = Field(default=0.1, gt=0)  # calibrate
    flat_min_b_retracement: float = Field(default=0.90, ge=0.5, le=1.0)
    invalidation_trigger: InvalidationTrigger = InvalidationTrigger.TRADE_THROUGH
    target_cluster_min_pct: float = Field(default=0.005, ge=0)
    target_cluster_atr_multiple: float = Field(default=0.5, ge=0)
    # Log scale for Primary degree and above (used on 1d and 1w), linear below.
    price_scale: dict[Degree, PriceScale] = Field(default_factory=lambda: dict(_PRICE_SCALE))
    # Guideline weights, tuned by the backtester. A guideline missing here weighs 1; 0 turns it off.
    guideline_weights: dict[Guideline, Annotated[float, Field(ge=0, allow_inf_nan=False)]] = Field(
        default_factory=dict
    )
    # Subtracted from the weighted mean of the guideline scores (spec: Hard rules).
    running_flat_penalty: float = Field(default=0.25, ge=0, le=1)  # calibrate
    # Scaled by the share of completed waves whose subwaves finer pivots could not check.
    unresolved_subwave_penalty: float = Field(default=0.10, ge=0, le=1)  # calibrate
    # Weight of a neutral 0.5 score added to the weighted mean, so a count with few complete waves
    # (one guideline, or none) is pulled toward the middle instead of the extremes.
    score_prior_weight: float = Field(default=2.0, ge=0, allow_inf_nan=False)  # calibrate
    # Instruments the wave engine analyses; the pipeline skips the step for others (worker CPU).
    instruments: list[str] = Field(default_factory=lambda: ["BTCUSDT@binance-spot"])
    # Subtracted from a count's score once price closes beyond its soft invalidation level.
    soft_invalidation_penalty: float = Field(default=0.15, ge=0, le=1)  # calibrate
    # Weight of each degree in a tree's score, a weighted geometric mean of its counts' scores
    # (spec: Degrees and timeframes). A degree missing here weighs 1.
    degree_weights: dict[Degree, Annotated[float, Field(ge=0, allow_inf_nan=False)]] = Field(
        default_factory=lambda: dict(_DEGREE_WEIGHTS)
    )  # calibrate
    # Added to a target zone's strength (spec: Targets, invalidation and confluence).
    target_weight_parent: float = Field(default=1.0, ge=0, allow_inf_nan=False)  # calibrate
    target_weight_child: float = Field(default=0.5, ge=0, allow_inf_nan=False)  # calibrate
    confluence_weight_cme_gap: float = Field(default=1.0, ge=0, allow_inf_nan=False)  # calibrate
    confluence_weight_fvg: float = Field(default=0.5, ge=0, allow_inf_nan=False)  # calibrate
    confluence_weight_higher_tf: float = Field(default=0.5, ge=0, allow_inf_nan=False)  # calibrate
    # An open gap whose fill target lies this close beyond a count's invalidation level is flagged
    # (the same 1% as the gap proximity alert).
    invalidation_gap_warning_pct: float = Field(default=0.01, ge=0, allow_inf_nan=False)
    # Pattern families the search proposes and the subwave check fits (#23). Off: the family is
    # neither seeded nor fitted (its waves stay unresolved, as in v1). Diagonals and combinations
    # miss the acceptance rate and are off until calibrated (M7).
    diagonals: bool = False
    triangles: bool = True
    combinations: bool = False
    # Beam width of each of those families, next to beam_width for impulses, zigzags and flats.
    pattern_beam_width: int = Field(default=50, ge=1)  # calibrate
    # A wave in progress counts as ended once price took back this share of it and its finished
    # reading is valid (#104). 0: off, waves stay in progress as before.
    move_on_retrace: float = Field(default=0.0, ge=0, le=0.9)


class GapSettings(_Section):
    markets: list[str] = Field(default_factory=lambda: ["BTC", "ES", "NQ", "GC", "CL", "ETH"])
    min_session_gap_pct: float = Field(default=0.002, ge=0)  # calibrate against the seed list
    min_maintenance_gap_pct: float = Field(default=0.0015, ge=0)  # calibrate
    min_fvg_atr_multiple: float = Field(default=0.25, ge=0)
    fvg_timeframes: list[Timeframe] = Field(
        default_factory=lambda: [Timeframe.M15, Timeframe.H1, Timeframe.H4, Timeframe.D1]
    )
    # Hide FVGs older than this many bars on their timeframe (they are kept, not deleted).
    fvg_max_age_bars: dict[Timeframe, Annotated[int, Field(ge=1)]] = Field(
        default_factory=lambda: {
            Timeframe.M15: 500,
            Timeframe.H1: 500,
            Timeframe.H4: 300,
            Timeframe.D1: 200,
        }
    )
    seed_match_tolerance_pct: float = Field(default=0.005, ge=0)
    # Boundaries between the size buckets of the fill statistics, as fractions of price, strictly
    # ascending. A gap's size is its zone height over its fill target. Bucket 0 is below the first
    # boundary; a size equal to a boundary (within 1e-9 relative) belongs to the bucket above it.
    size_buckets_pct: list[float] = Field(
        default_factory=lambda: [0.001, 0.0025, 0.005, 0.01, 0.02, 0.05],
        min_length=1,
        max_length=12,
    )

    @field_validator("size_buckets_pct")
    @classmethod
    def _ascending_buckets(cls, value: list[float]) -> list[float]:
        if any(not 0 < b < 1 for b in value):
            raise ValueError("size bucket boundaries must be between 0 and 1 (fractions of price)")
        if any(a >= b for a, b in itertools.pairwise(value)):
            raise ValueError("size bucket boundaries must be strictly ascending")
        return value


@cache
def _time_zones() -> frozenset[str]:
    return frozenset(available_timezones())


class AlertSettings(_Section):
    dedupe_window_minutes: int = Field(default=30, ge=0)
    quiet_hours: tuple[ClockTime, ClockTime] | None = None  # ("23:00", "07:00") in `timezone`
    timezone: str = "UTC"  # an IANA name such as Europe/Budapest; each user sets their own
    gap_proximity_pct: float = Field(default=0.01, ge=0)
    gap_proximity_rearm_pct: float = Field(default=0.02, ge=0)
    new_plan: bool = True
    plan_entry_zone: bool = True
    scenario_invalidated_top_n: int = Field(default=2, ge=0)
    target_reached: bool = True
    gap_filled: bool = True
    new_primary_gap: bool = True
    gap_proximity: bool = True
    # Minor gaps (daily maintenance breaks) are stored for statistics but never alerted by default.
    minor_gaps: bool = False
    daily_brief: bool = False
    daily_brief_time: ClockTime = "08:00"
    # The member's Bybit account. A refused key and an expiring key are always alerted.
    account_sync_failing: bool = True
    account_margin_mode: bool = True
    position_no_stop: bool = True  # on the plan instrument
    position_no_stop_other_symbols: bool = False
    position_near_liquidation: bool = True
    # The member's own road maps (#105): zone reached, stage done, cancelled.
    road_map: bool = True
    trend_filter: bool = True  # the trend filter's size limit changed (#112)
    # A message before each scheduled US release (#113). Off unless the member asks for it.
    release_heads_up: bool = False
    release_heads_up_minutes: int = Field(default=60, ge=5, le=1440)
    # News alerts per topic (#114). Off unless the member asks for them. Context, not a signal.
    news_hack_outage: bool = False
    news_etf: bool = False
    news_regulation: bool = False
    news_macro: bool = False
    news_exchange: bool = False
    news_per_hour: int = Field(default=4, ge=1, le=20)
    # Tree News headlines in the news alerts above, on the same topics and within the same limit
    # (#140). Off unless the member asks: posts are fast and anyone may be wrong.
    news_tree: bool = False
    # A message on each sudden move of Bitcoin (#140). Off unless the member asks for it; its
    # limits are fixed (`moves/alerts.py`).
    price_move: bool = False

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        # Users set this themselves; an unknown zone would break their alerts in the worker.
        # A set lookup, because ZoneInfo() accepts or chokes on directory and odd file names.
        if value not in _time_zones():
            raise ValueError(f"Unknown time zone: {value}")
        return value


# What a member has been shown once: the tour, the offer of the Simple view, the first-visit hint of
# each screen (#132). A stored key that is not listed here (written by a newer version) is ignored;
# a change that names one is refused.
SeenKey = Literal[
    "tour",
    "view-offer",
    "screen-counts",
    "screen-count",
    "screen-plans",
    "screen-gaps",
    "screen-news",
    "screen-road-maps",
    "screen-backtests",
    "screen-bybit",
    "screen-copilot",
    "pro",
]


ViewName = Literal["simple", "pro"]


class DisplaySettings(_Section):
    show_minor_gaps: bool = False
    # The Simple or the Pro view (#132). None: not chosen, the web app decides.
    view: ViewName | None = None
    seen: list[SeenKey] = Field(default_factory=list, max_length=len(get_args(SeenKey)))

    @field_validator("seen")
    @classmethod
    def _no_doubles(cls, value: list[SeenKey]) -> list[SeenKey]:
        if len(set(value)) != len(value):
            raise ValueError("seen holds a key twice")
        return value


# Personal settings that only change what a member sees: no run or calculation keeps them.
INTERFACE_ONLY: dict[str, set[str]] = {"display": {"view", "seen"}}


# The CME products the app knows (`swellchart.data.cme.CME_PRODUCTS`; a test keeps them equal).
CmeRoot = Literal["BTC", "ES", "NQ", "GC", "CL", "ETH"]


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
    # The 1m archive (#11). A month's 1m bars are archived once the month has been over this many
    # days, so late fixes are in first (live hole re-fetches cover 72 hours).
    archive_after_days: int = Field(default=7, ge=1, le=28)
    # The nightly retention delete skips an instrument while a backfill of it or of one of its
    # spike peers stored a step this recently: a backfill resamples a week right after storing it.
    archive_backfill_quiet_minutes: int = Field(default=60, ge=0, le=1440)
    backfill_start: str = "2017-12-01"
    # Data quality (spec: Data layer › Data quality). A 1m bar whose range exceeds
    # spike_atr_multiple × ATR(14) is a spike unless a peer venue's same minute confirms it.
    spike_atr_multiple: float = Field(default=10.0, gt=0)
    # A peer confirms when its relative range is at least this share of the bar's.
    spike_confirm_ratio: float = Field(default=0.5, gt=0, le=1)
    # Instrument key -> peer keys checked for the same minute. No entry: never flagged.
    spike_peers: dict[str, list[str]] = Field(
        default_factory=lambda: {
            "BTCUSDT@binance-spot": ["BTCUSDT@bybit-perp"],
            "BTCUSDT@bybit-perp": ["BTCUSDT@binance-spot"],
            "ETHUSDT@binance-spot": ["ETHUSDT@bybit-perp"],
            "ETHUSDT@bybit-perp": ["ETHUSDT@binance-spot"],
            "BTC@cme-continuous": ["BTCUSDT@binance-spot", "BTCUSDT@bybit-perp"],
            "ETH@cme-continuous": ["ETHUSDT@binance-spot", "ETHUSDT@bybit-perp"],
        }
    )
    # Liquid instruments, where a missing minute is a hole (re-fetched once, then recorded).
    hole_check_instruments: list[str] = Field(
        default_factory=lambda: [
            "BTCUSDT@binance-spot",
            "BTCUSDT@bybit-perp",
            "ETHUSDT@binance-spot",
            "ETHUSDT@bybit-perp",
        ]
    )
    # A feed is stale after this many bar-lengths (its cadence) without a bar during trading hours.
    stale_after_bars: float = Field(default=2.0, gt=0)
    # Closed bars the pipeline's data step loads per instrument and timeframe.
    analysis_lookback_bars: int = Field(default=5000, ge=100)
    # Live crypto feeds (#9). Each poll re-requests this many already-stored minutes, so a minute
    # an exchange revised or published late is stored again.
    live_overlap_minutes: int = Field(default=2, ge=0, le=60)
    # Every 10 minutes the worker re-fetches, once, the missing minutes of this trailing window.
    hole_check_hours: int = Field(default=72, ge=1, le=336)
    # Wait this long after a bar closes before analysing it, so the other venue's same minute
    # (and the spike check it triggers) is in first.
    dispatch_settle_seconds: float = Field(default=10.0, ge=0, le=120)
    # CME futures through Databento (#10). Every Databento data request is first estimated
    # (metadata.get_cost) and logged in `databento_cost`. A backfill run refuses to start, or
    # stops, once its estimates exceed this; `swellchart-data cme backfill --max-cost` raises it
    # for one run.
    cme_backfill_budget_usd: float = Field(default=25.0, ge=0)
    # The 15-minute CME polls stop for the rest of the UTC month once their estimates reach this.
    cme_live_monthly_budget_usd: float = Field(default=10.0, ge=0)
    # Each poll asks again for this many minutes before the newest stored bar, so late bars and
    # MBT fill-ins at the window's edge are reconsidered.
    cme_poll_overlap_minutes: int = Field(default=15, ge=0, le=120)
    # The CME products that are polled, backfilled and checked by default, and whose feeds are
    # watched. Every one costs money at Databento; an inactive one costs nothing. Empty: CME off.
    cme_products: list[CmeRoot] = Field(default_factory=lambda: list[CmeRoot](["BTC"]))
    # Databento's pay-as-you-go data ends 8 hours before now. A CME feed is judged against that
    # end, up to this far behind; a source that lags more counts as stale. After buying a plan
    # with recent data, set it to 1.
    cme_max_delay_hours: float = Field(default=8.0, ge=0, le=48)


class CopilotSettings(_Section):
    model: str = "claude-opus-5-5"
    # How much the model thinks before answering (the API's output_config.effort): higher is
    # slower and costs more.
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    max_candles_per_tool_call: int = Field(default=300, ge=1)
    # The Anthropic key is shared, so each user's copilot use is capped.
    max_messages_per_user_per_day: int = Field(default=100, ge=0)


class BacktestSettings(_Section):
    # Each yearly chunk first replays this many days before its year, recording nothing (spec:
    # "each with a one-year warm-up").
    warmup_days: int = Field(default=365, ge=0, le=730)
    # After its year, a chunk's replay goes on this long so the counts and plans it recorded can
    # be invalidated, reach targets or expire; nothing made then is recorded.
    runout_days: int = Field(default=30, ge=0, le=365)
    # A filled plan still open this long after its fill is reported as open.
    max_holding_days: int = Field(default=365, ge=1, le=3650)
    # Boundaries of the relative-confidence buckets in the report, strictly ascending, each in
    # (0, 1). A value equal to a boundary (within 1e-9) belongs to the bucket above it.
    confidence_buckets: list[float] = Field(
        default_factory=lambda: [0.05, 0.06, 0.07, 0.08, 0.1, 0.15], min_length=1, max_length=12
    )

    @field_validator("confidence_buckets")
    @classmethod
    def _ascending_confidence(cls, value: list[float]) -> list[float]:
        if any(not 0 < b < 1 for b in value):
            raise ValueError("confidence bucket boundaries must be between 0 and 1")
        if any(a >= b for a, b in itertools.pairwise(value)):
            raise ValueError("confidence bucket boundaries must be strictly ascending")
        return value


class TrendFilterSettings(_Section):
    """The daily trend filter (#112): a size limit for the long side. Risk control only."""

    base_lookback_days: int = Field(default=20, ge=1, le=200)  # doubled 3 times: 20, 40, 80, 160
    volatility_days: int = Field(default=30, ge=2, le=365)
    target_volatility: float = Field(default=0.30, gt=0, le=5)  # a year
    change_band: float = Field(default=0.05, ge=0, lt=1)


class ContextSettings(_Section):
    """Market context (#113): shown beside the analysis, read by nothing in it. Starting values,
    not measured ones."""

    warn_before_minutes: int = Field(default=120, ge=0, le=1440)
    warn_after_minutes: int = Field(default=60, ge=0, le=1440)
    # Dates the worker reads that were last read longer ago than this may be out of date.
    # Dates loaded by hand have their own limits (`releases.rules`).
    calendar_max_age_days: int = Field(default=45, ge=8, le=400)
    # The exchange the long/short ratio is read from. Never mixed, and never changed by itself.
    ratio_source: Literal["binance", "bybit"] = "binance"
    # Standard deviations from the 30-day mean at which the ratio is called crowded.
    crowded_spread: float = Field(default=1.5, gt=0, le=5)
    # The volatility index against its 30-day mean.
    calm_below: float = Field(default=0.85, gt=0, lt=1)
    tense_above: float = Field(default=1.15, gt=1, le=5)
    # Whether the worker reads the total crypto market cap (#142), every five minutes, from
    # both sources.
    market_cap_enabled: bool = True


class _Root(_Section):
    @classmethod
    def from_overrides(cls, overrides: dict[str, Any] | None) -> Self:
        """Merge the stored overrides over the defaults."""
        return cls.changed(overrides or {}, {})

    @classmethod
    def changed(cls, stored: dict[str, Any], changes: dict[str, Any]) -> Self:
        """The settings after `changes` to the stored overrides; changes are checked strictly."""
        overrides = merge_overrides(cls.readable(stored), changes)
        return cls.model_validate(merge_overrides(cls().model_dump(), overrides))

    @classmethod
    def readable(cls, stored: dict[str, Any]) -> dict[str, Any]:
        """The stored overrides, without what this version may ignore."""
        return stored


class AnalysisSettings(_Root):
    """Shared by every user; only an admin changes them."""

    swings: SwingSettings = Field(default_factory=SwingSettings)
    waves: WaveSettings = Field(default_factory=WaveSettings)
    gaps: GapSettings = Field(default_factory=GapSettings)
    data: DataSettings = Field(default_factory=DataSettings)
    copilot: CopilotSettings = Field(default_factory=CopilotSettings)
    backtest: BacktestSettings = Field(default_factory=BacktestSettings)
    trend_filter: TrendFilterSettings = Field(default_factory=TrendFilterSettings)
    context: ContextSettings = Field(default_factory=ContextSettings)


class UserSettings(_Root):
    """One set per user."""

    risk: RiskSettings = Field(default_factory=RiskSettings)
    alerts: AlertSettings = Field(default_factory=AlertSettings)
    display: DisplaySettings = Field(default_factory=DisplaySettings)

    @classmethod
    def readable(cls, stored: dict[str, Any]) -> dict[str, Any]:
        """An unknown view or `seen` key, which a newer version wrote, must not stop the member's
        plans and alerts: it is read as not chosen or not seen. Everything else stays as stored."""
        display = stored.get("display")
        if not isinstance(display, dict):
            return stored
        display = dict(display)
        if display.get("view") not in (None, *get_args(ViewName)):
            del display["view"]
        if isinstance(display.get("seen"), list):
            display["seen"] = [key for key in display["seen"] if key in get_args(SeenKey)]
        return {**stored, "display": display}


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
