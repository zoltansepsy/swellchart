"""The backtester's data shapes: frozen dataclasses, no I/O."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from uuid import UUID

import polars as pl

from swellchart.domain import (
    BacktestStatus,
    ChunkStatus,
    CountResolution,
    Degree,
    Direction,
    EntryKind,
    Pattern,
    ScenarioEnd,
    SetupType,
    Side,
    Timeframe,
    TradeOutcome,
)
from swellchart.planner.lifecycle import StoredPlan


@dataclass(frozen=True, slots=True)
class ChunkSpec:
    year: int
    record_start: datetime  # aware UTC; max(run start, Jan 1 of year)
    record_end: datetime  # min(run end, Jan 1 of year + 1)
    warmup_start: datetime  # record_start - warmup_days


@dataclass(frozen=True, slots=True)
class ChunkJob:
    """What a child process gets (pickled)."""

    run_id: int
    user_id: UUID
    attempt: int  # the claim that owns the run; the chunk's writes name it
    chunk: ChunkSpec
    instrument: str  # the wave series key
    plan_instrument: str  # the perpetual key
    analysis_settings: dict[str, Any]  # the run's snapshot, AnalysisSettings dump (mode="json")
    user_settings: dict[str, Any]  # the run's snapshot, UserSettings dump with the run's equity
    max_rss_mb: int
    features: bool = False  # keep the scoring data (`calibration.features`)


@dataclass(frozen=True, slots=True)
class ReplayStats:
    bar_closes: int
    searched: int
    tracked: int
    skipped: int
    plans_made: int  # every plan the replay made, warm-up and run-out included
    scenarios_created: int  # created in the record range, shown or not
    seconds: float
    peak_rss_mb: int
    replay_end: datetime
    perp_first_minute: datetime | None
    closes_recorded: int = 0  # closes inside the record range
    closes_without_basis: int = 0  # of those, without a minute both series have: no plan there
    # The 1m data of the record range (`coverage.count_minutes`); missing minutes by instrument.
    covered_days: float = 0.0
    missing_minutes: dict[str, int] = field(default_factory=dict)
    # Setups first detected in the record range, by what became of each (`replay.SetupTracker`).
    setups: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ScenarioOutcome:
    """One `backtest_scenario` row (only counts shown in the top N)."""

    scenario_id: str
    timeframe: Timeframe
    degree: Degree
    pattern: Pattern
    direction: Direction
    created_at: datetime
    shown_at: datetime
    confidence: float  # relative confidence when first shown (rank <= shown_per_timeframe)
    best_rank: int
    target_hit_at: datetime | None
    invalidated_at: datetime | None
    completed_at: datetime | None
    ended: ScenarioEnd | None
    ended_at: datetime | None
    open: bool  # still in the stored set when the replay ended
    # Whether it could still reach its first target when first shown: in progress, with target
    # zones and none reached. None: recorded before this was kept.
    open_target: bool | None = None
    # For a count shown with an open target: what price decided first, when (the close of that
    # bar), and whether the count had left the stored set by then. None: not such a count, or
    # recorded before this was kept.
    resolution: CountResolution | None = None
    resolved_at: datetime | None = None
    resolved_away: bool | None = None


@dataclass(frozen=True, slots=True)
class PlannedTrade:
    """What the simulation needs from one recorded plan; perpetual prices."""

    plan_id: int
    scenario_id: str
    timeframe: Timeframe
    setup_type: SetupType
    side: Side
    entry_kind: EntryKind
    counter_trend: bool
    confidence: float
    scenario_rank: int | None
    made_at: datetime  # draft.as_of
    window_end: datetime  # when the order stops being valid
    entry: float
    stop: float
    target: float  # near edge of targets[0]: long its low, short its high
    rr_planned: float
    qty: float
    risk_usd: float
    proxy: bool  # made before the perpetual's first 1m bar (spot stood in)
    # A moving entry only: (entry, near target edge) per bar of the plan's timeframe from
    # `made_at`; `entry` and `target` are the first. Not stored: only the simulation reads it.
    steps: tuple[tuple[float, float], ...] | None = None


@dataclass(frozen=True, slots=True)
class TradeResult:
    trade: PlannedTrade
    outcome: TradeOutcome
    filled_at: datetime | None
    exit_at: datetime | None
    exit_price: float | None
    r: float | None  # target and stop only: realised R incl. fees, slippage, funding
    funding_usd: float | None
    pnl_usd: float | None
    mark_r: float | None  # open only: R at the last close seen
    fill_price: float | None = None  # filled only: the entry, or the open that gapped past it
    funding_filled: int = 0  # settlements the history is missing, charged at the baseline rate


@dataclass(frozen=True, slots=True)
class ClosedTrade:
    """One closed trade of a finished run, for the running total of R."""

    exit_at: datetime
    r: float
    setup_type: SetupType
    timeframe: Timeframe
    proxy: bool


@dataclass(frozen=True, slots=True)
class ReplayOutput:
    plans: tuple[StoredPlan, ...]  # recorded: draft.as_of in the record range, by id
    scenarios: tuple[ScenarioOutcome, ...]  # by (created_at, scenario_id)
    stats: ReplayStats
    # None unless the job asked for it. Not compared: DataFrames have no plain `==`.
    features: pl.DataFrame | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class ChunkOutput:
    trades: tuple[TradeResult, ...]
    scenarios: tuple[ScenarioOutcome, ...]
    # ReplayStats as JSON + trades, proxy_trades, scenarios_recorded, feature_sets, feature_rows
    summary: dict[str, Any]
    features: pl.DataFrame | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class NewRun:
    instrument_id: int
    plan_instrument_id: int
    start: date
    end: date
    equity_usd: float
    analysis_settings: dict[str, Any]
    user_settings: dict[str, Any]
    engine_version: str
    # What was asked for, why the range differs from it and the estimated duration.
    request: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RunRow:
    id: int
    user_id: UUID
    status: BacktestStatus
    instrument: str
    plan_instrument: str
    start: date
    end: date
    equity_usd: float
    analysis_settings: dict[str, Any]
    user_settings: dict[str, Any]
    engine_version: str
    chunks_total: int
    chunks_done: int
    attempts: int
    report: dict[str, Any] | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    heartbeat_at: datetime | None
    finished_at: datetime | None
    request: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ReportInputs:
    """What a report is built from, read as of one moment."""

    run: RunRow
    chunks: list[ChunkRow]
    trades: list[TradeResult]
    scenarios: list[ScenarioOutcome]


@dataclass(frozen=True, slots=True)
class ChunkRow:
    year: int
    record_start: datetime
    record_end: datetime
    status: ChunkStatus
    progress: float
    summary: dict[str, Any] | None
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    engine_version: str | None = None
