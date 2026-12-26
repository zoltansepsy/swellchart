"""Backtests of the signed-in user (spec: UI, alerts and API › API; Walk-forward replay):
POST /backtests queues a run, POST /backtests/estimate says what one would cover and cost without
storing anything, GET /backtests lists them, GET /backtests/{id} shows one with its progress and
report, GET /backtests/{id}/curve gives the closed trades of a finished one, and POST
/backtests/{id}/cancel stops one (its owner or an admin).

The API only queues: the backtest service (`swellchart-backtest drain`) runs the replay. A run
keeps a snapshot of the shared settings and of its owner's settings, and belongs to that user alone:
another user's id answers 404 exactly as an unknown id does. Analysis, not advice.

A run covers only the days with 1m data: the range asked for is trimmed to them when it is queued,
and refused when there are none.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from swellchart import ENGINE_VERSION
from swellchart.account.figures import figures
from swellchart.account.store import AccountReader, get_account_store
from swellchart.api.auth import UserDep
from swellchart.api.gaps import NowDep
from swellchart.backtest.chunks import plan_chunks
from swellchart.backtest.coverage import CoverageReader, PostgresCoverageReader, covered, trim
from swellchart.backtest.estimate import DEFAULT_WORKERS, cpu_seconds, estimate_seconds
from swellchart.backtest.model import ChunkRow, NewRun, RunRow
from swellchart.backtest.store import ActiveRunExists, BacktestStore, get_backtest_store
from swellchart.calibration.model import Reliability
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.db import (
    AnalysisSettingsStore,
    UserSettingsStore,
    get_analysis_settings_store,
    get_user_settings_store,
)
from swellchart.domain import (
    BacktestStatus,
    CalibrationBasis,
    ChunkStatus,
    SetupType,
    Timeframe,
)
from swellchart.planner.step import plan_instrument_for
from swellchart.settings import INTERFACE_ONLY, AnalysisSettings, UserSettings

router = APIRouter(tags=["backtests"])

DEFAULT_START = date(2018, 1, 1)
LIST_LIMIT = 50
WAITS = "Waiting: the backtest service is working on another run."


def get_today() -> date:
    return datetime.now(UTC).date()


def get_coverage_reader() -> CoverageReader:
    return PostgresCoverageReader()


BacktestStoreDep = Annotated[BacktestStore, Depends(get_backtest_store)]
MarketReaderDep = Annotated[MarketReader, Depends(get_market_reader)]
AnalysisStoreDep = Annotated[AnalysisSettingsStore, Depends(get_analysis_settings_store)]
UserStoreDep = Annotated[UserSettingsStore, Depends(get_user_settings_store)]
AccountReaderDep = Annotated[AccountReader, Depends(get_account_store)]
TodayDep = Annotated[date, Depends(get_today)]
CoverageDep = Annotated[CoverageReader, Depends(get_coverage_reader)]


class RangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    # default: the BTC wave series (data.wave_series_btc)
    instrument: Annotated[str, StringConstraints(max_length=100)] | None = None
    start: date = DEFAULT_START
    end: date | None = None  # default: today (UTC); the range is [start, end)


class BacktestIn(RangeIn):
    equity_usd: float | None = Field(default=None, gt=0)  # default: the user's account equity
    # default: every analysed timeframe. Fewer is much faster; nesting then sees only these.
    timeframes: list[Timeframe] | None = Field(default=None, min_length=1)


class TimeframeCostOut(BaseModel):
    timeframe: Timeframe
    seconds: int  # wall time it adds: a run takes the sum of its timeframes
    cpu_seconds: int


class EstimateOut(BaseModel):
    instrument: str
    plan_instrument: str
    start: date  # what a run would cover, [start, end)
    end: date
    requested_start: date
    requested_end: date
    trim_reason: str | None
    years: int  # replayed separately, `workers` at a time
    workers: int
    service_seen: bool  # false: no backtest service has reported yet
    timeframes: list[TimeframeCostOut]  # every analysed one


class CurveTradesOut(BaseModel):
    """The closed trades in exit order, as columns: a long run has thousands."""

    exit_at: list[int]  # Unix seconds
    r: list[float]  # rounded to 4 decimals
    setup_type: list[SetupType]
    timeframe: list[Timeframe]
    proxy: list[bool]


class ChunkOut(BaseModel):
    year: int
    status: ChunkStatus
    progress: float
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def of(cls, c: ChunkRow) -> Self:
        return cls(
            year=c.year,
            status=c.status,
            progress=c.progress,
            error=c.error,
            started_at=c.started_at,
            finished_at=c.finished_at,
        )


class PlanStatsOut(BaseModel):
    plans: int
    plans_per_month: float
    filled: int
    closed: int
    open: int
    expired: int
    missed: int
    unknown: int
    wins: int
    losses: int
    win_rate: float | None
    avg_r: float | None
    avg_win_r: float | None
    avg_loss_r: float | None
    expectancy_r: float | None
    total_r: float
    max_drawdown_r: float
    avg_hours_in_trade: float | None
    median_hours_in_trade: float | None
    pnl_usd: float


class ScenarioStatsOut(BaseModel):
    scenarios: int
    resolved: int
    unresolved: int
    invalidated: int
    target_first: int
    share_invalidated: float | None
    share_target_first: float | None
    superseded: int
    dropped: int
    neither: int


class PlanGroupsOut(BaseModel):
    all: PlanStatsOut
    by_setup: dict[SetupType, PlanStatsOut]
    by_setup_and_confidence: dict[SetupType, dict[str, PlanStatsOut]]
    by_timeframe: dict[Timeframe, PlanStatsOut]
    by_confidence: dict[str, PlanStatsOut]
    proxy: PlanStatsOut  # plans priced on the wave series, before the perpetual's history


class ScenarioGroupsOut(BaseModel):
    all: ScenarioStatsOut
    by_timeframe: dict[Timeframe, ScenarioStatsOut]
    by_confidence: dict[str, ScenarioStatsOut]
    by_timeframe_and_confidence: dict[Timeframe, dict[str, ScenarioStatsOut]]


class YearCoverageOut(BaseModel):
    year: int
    months_in_range: int
    months_with_data: int
    missing_months: list[str]  # YYYY-MM
    covered_days: float
    missing_minutes: dict[str, int]  # by instrument
    closes: int
    closes_without_basis: int


class ReportOut(BaseModel):
    version: int
    engine_version: str
    instrument: str
    plan_instrument: str
    range: dict[str, Any]
    requested: dict[str, date]
    trim_reason: str | None
    coverage: list[YearCoverageOut]
    warnings: list[str]
    equity_usd: float
    costs: dict[str, float]
    confidence_buckets: list[float]
    proxy_until: datetime | None
    plans: PlanGroupsOut
    scenarios: ScenarioGroupsOut
    chunks: list[dict[str, Any]]
    # How often each relative likelihood reached its first target. None: a version 1 report.
    calibration: dict[CalibrationBasis, Reliability] | None = None
    # The distinct setups by what became of them. None: a report from before version 3.
    setups: dict[str, int] | None = None


class BacktestSummaryOut(BaseModel):
    id: int
    status: BacktestStatus
    instrument: str
    plan_instrument: str
    start: date  # what the run covers
    end: date
    requested_start: date
    requested_end: date
    trim_reason: str | None
    timeframes: list[Timeframe] | None  # None in the list
    estimated_seconds: int | None  # without the time in the queue
    equity_usd: float
    # Where the equity and fee came from when the run was queued; null for runs from before.
    equity_source: Literal["manual", "bybit", "request"] | None = None
    equity_read_at: datetime | None = None  # of a Bybit figure
    fee_source: Literal["own", "account", "default"] | None = None
    progress: float  # 0 to 1
    chunks_total: int
    chunks_done: int
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class BacktestOut(BacktestSummaryOut):
    chunks: list[ChunkOut]
    report: ReportOut | None
    detail: str | None = None  # why it is still queued


class BacktestListOut(BaseModel):
    runs: list[BacktestSummaryOut]


class BacktestCancelOut(BaseModel):
    """Only the id and the status: an admin may cancel a run whose contents are not theirs."""

    id: int
    status: BacktestStatus


def _summary(run: RunRow, chunks: list[ChunkRow] | None) -> dict[str, Any]:
    """Without the chunks (the list), progress is the share of finished years."""
    if run.status is BacktestStatus.SUCCEEDED:
        progress = 1.0
    elif chunks:
        progress = sum(c.progress for c in chunks) / len(chunks)
    elif chunks is None and run.chunks_total:
        progress = run.chunks_done / run.chunks_total
    else:
        progress = 0.0
    return {
        "id": run.id,
        "status": run.status,
        "instrument": run.instrument,
        "plan_instrument": run.plan_instrument,
        "start": run.start,
        "end": run.end,
        "requested_start": run.request.get("requested_start", run.start),
        "requested_end": run.request.get("requested_end", run.end),
        "trim_reason": run.request.get("trim_reason"),
        # The list does not read the settings snapshot.
        "timeframes": run.analysis_settings.get("data", {}).get("timeframes"),
        "estimated_seconds": run.request.get("estimated_seconds"),
        "equity_usd": run.equity_usd,
        "equity_source": run.request.get("equity_source"),
        "equity_read_at": run.request.get("equity_read_at"),
        "fee_source": run.request.get("fee_source"),
        "progress": progress,
        "chunks_total": run.chunks_total,
        "chunks_done": run.chunks_done,
        "error": run.error,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
    }


def _out(run: RunRow, chunks: list[ChunkRow], store: BacktestStore) -> BacktestOut:
    waits = run.status is BacktestStatus.QUEUED and store.busy()
    return BacktestOut(
        detail=WAITS if waits else None,
        **_summary(run, chunks),
        chunks=[ChunkOut.of(c) for c in chunks],
        report=None if run.report is None else ReportOut.model_validate(run.report),
    )


def _refused(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


@dataclass(frozen=True, slots=True)
class _Cover:
    instrument: str
    plan_instrument: str
    instrument_id: int
    plan_instrument_id: int
    start: date
    end: date
    requested_end: date
    trim_reason: str | None


def _covered_range(
    body: RangeIn,
    settings: AnalysisSettings,
    reader: MarketReader,
    today: date,
    coverage: CoverageReader,
) -> _Cover:
    """What a run asked for like this would cover; the start and the estimate share it."""
    key = body.instrument or settings.data.wave_series_btc
    perp = plan_instrument_for(key, settings)
    if key not in settings.waves.instruments or perp is None:
        raise _refused(
            "Backtests need an analysed instrument with a plan instrument "
            "(the BTC wave series in v1)"
        )
    ids = {i.key: i.id for i in reader.instruments()}
    if key not in ids or perp not in ids:
        raise _refused("Unknown instrument")
    end = body.end or today
    if end > today:
        raise _refused("end is in the future")
    if end <= body.start:
        raise _refused("end must be after start")
    if body.start < date.fromisoformat(settings.data.backfill_start):
        raise _refused(f"start is before the stored history ({settings.data.backfill_start})")
    cut = trim(covered(coverage.minute_spans(key), coverage.minute_spans(perp)), body.start, end)
    if cut is None:
        raise _refused(f"There is no 1m price data between {body.start} and {end}")
    start, covered_end = cut
    reason = None
    if cut != (body.start, end):
        reason = (
            f"Trimmed to {start} to {covered_end}: outside that there is no 1m price data for "
            f"{key} and {perp}, so no plan could be made or simulated."
        )
    return _Cover(key, perp, ids[key], ids[perp], start, covered_end, end, reason)


@router.post("/backtests", status_code=status.HTTP_202_ACCEPTED)
def start_backtest(
    member: UserDep,
    body: BacktestIn,
    store: BacktestStoreDep,
    reader: MarketReaderDep,
    analysis_store: AnalysisStoreDep,
    user_store: UserStoreDep,
    accounts: AccountReaderDep,
    today: TodayDep,
    coverage: CoverageDep,
    now: NowDep,
) -> BacktestOut:
    settings = AnalysisSettings.from_overrides(analysis_store.load_overrides())
    stored = user_store.load_overrides(member.user_id)
    user = UserSettings.from_overrides(stored)
    cover = _covered_range(body, settings, reader, today, coverage)
    analysed = settings.data.timeframes
    chosen = body.timeframes or analysed
    if not set(chosen) <= set(analysed):
        raise _refused(
            "timeframes must be among the analysed ones: " + ", ".join(t.value for t in analysed)
        )
    data = settings.model_dump(mode="json")
    data["data"]["timeframes"] = [t.value for t in analysed if t in chosen]
    settings = AnalysisSettings.model_validate(data)
    used = figures(user.risk, stored, accounts.connection(member.user_id), now)
    equity = body.equity_usd or used.equity.usd
    if equity is None:
        if used.equity.source == "manual" or used.equity.message is None:
            raise _refused("Set your account equity in Settings or pass equity_usd")
        raise _refused(used.equity.message)
    read_at = None if body.equity_usd else used.equity.read_at
    # Plain numbers: a replay never reads the account.
    risk = used.risk.model_copy(update={"equity_source": "manual", "account_equity_usd": equity})
    snapshot = UserSettings.model_validate(
        user.model_copy(update={"risk": risk}).model_dump(mode="json")
    )
    estimate = estimate_seconds(
        plan_chunks(cover.start, cover.end, settings.backtest),
        settings.data.timeframes,
        runout_days=settings.backtest.runout_days,
        workers=store.service_workers() or DEFAULT_WORKERS,
    )
    new = NewRun(
        cover.instrument_id,
        cover.plan_instrument_id,
        cover.start,
        cover.end,
        equity,
        settings.model_dump(mode="json"),
        snapshot.model_dump(mode="json", exclude=INTERFACE_ONLY),
        ENGINE_VERSION,
        {
            "requested_start": body.start.isoformat(),
            "requested_end": cover.requested_end.isoformat(),
            "trim_reason": cover.trim_reason,
            "estimated_seconds": estimate,
            "equity_source": "request" if body.equity_usd else used.equity.source,
            "equity_read_at": None if read_at is None else read_at.isoformat(),
            "fee_source": used.fee.source,
            # Scoring data for tuning: only an admin can use it, and Storage is not free.
            "features": member.is_admin,
        },
    )
    try:
        run = store.create(member.user_id, new, datetime.now(UTC))
    except ActiveRunExists:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "You already have a backtest queued or running"
        ) from None
    return _out(run, [], store)


@router.post("/backtests/estimate")
def estimate_backtest(
    _: UserDep,
    body: RangeIn,
    store: BacktestStoreDep,
    reader: MarketReaderDep,
    analysis_store: AnalysisStoreDep,
    today: TodayDep,
    coverage: CoverageDep,
) -> EstimateOut:
    """Stores nothing and queues nothing."""
    settings = AnalysisSettings.from_overrides(analysis_store.load_overrides())
    cover = _covered_range(body, settings, reader, today, coverage)
    chunks = plan_chunks(cover.start, cover.end, settings.backtest)
    seen = store.service_workers()
    workers = seen or DEFAULT_WORKERS
    runout = settings.backtest.runout_days
    return EstimateOut(
        instrument=cover.instrument,
        plan_instrument=cover.plan_instrument,
        start=cover.start,
        end=cover.end,
        requested_start=body.start,
        requested_end=cover.requested_end,
        trim_reason=cover.trim_reason,
        years=len(chunks),
        workers=workers,
        service_seen=seen is not None,
        timeframes=[
            TimeframeCostOut(
                timeframe=tf,
                seconds=estimate_seconds(chunks, [tf], runout_days=runout, workers=workers),
                cpu_seconds=cpu_seconds(chunks, [tf], runout_days=runout),
            )
            for tf in settings.data.timeframes
        ],
    )


@router.get("/backtests")
def list_backtests(member: UserDep, store: BacktestStoreDep) -> BacktestListOut:
    runs = store.list_runs(member.user_id, LIST_LIMIT)
    return BacktestListOut(runs=[BacktestSummaryOut(**_summary(r, None)) for r in runs])


@router.get("/backtests/{backtest_id}")
def get_backtest(member: UserDep, backtest_id: int, store: BacktestStoreDep) -> BacktestOut:
    found = store.get(member.user_id, backtest_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Backtest not found")
    return _out(*found, store)


@router.get("/backtests/{backtest_id}/curve")
def get_curve(member: UserDep, backtest_id: int, store: BacktestStoreDep) -> CurveTradesOut:
    trades = store.closed_trades(member.user_id, backtest_id)
    if trades is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Backtest not found")
    return CurveTradesOut(
        exit_at=[int(t.exit_at.timestamp()) for t in trades],
        r=[round(t.r, 4) for t in trades],
        setup_type=[t.setup_type for t in trades],
        timeframe=[t.timeframe for t in trades],
        proxy=[t.proxy for t in trades],
    )


@router.post("/backtests/{backtest_id}/cancel")
def cancel_backtest(
    member: UserDep, backtest_id: int, store: BacktestStoreDep
) -> BacktestCancelOut:
    """A queued run is cancelled at once; a running one stops within a minute."""
    found = store.cancel(member.user_id, backtest_id, datetime.now(UTC), any_user=member.is_admin)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Backtest not found")
    cancelled, state = found
    if not cancelled:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The run has already {state.value}")
    return BacktestCancelOut(id=backtest_id, status=state)
