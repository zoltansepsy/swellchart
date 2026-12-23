"""Fakes for the backtester tests: price paths as 1m bars, replay sources over the memory stores,
chunk jobs, plan drafts and a scripted `plans` step."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl

from swellchart.backtest.coverage import MonthSpan, merge_spans, months_in
from swellchart.backtest.model import (
    ChunkJob,
    ChunkOutput,
    ChunkRow,
    ChunkSpec,
    ClosedTrade,
    NewRun,
    ReportInputs,
    RunRow,
    ScenarioOutcome,
    TradeResult,
)
from swellchart.backtest.sources import ReplaySources
from swellchart.backtest.store import ActiveRunExists
from swellchart.calibration.model import FeatureRow
from swellchart.data.archive import next_month
from swellchart.data.exchanges import FundingRate
from swellchart.data.frame import CANDLE_SCHEMA, Instrument
from swellchart.data.history import OneMinuteHistory
from swellchart.data.timeframes import DURATION, POLARS_EVERY
from swellchart.domain import (
    BacktestStatus,
    ChunkStatus,
    Degree,
    Direction,
    EntryKind,
    GapKind,
    GapTier,
    Pattern,
    SetupType,
    Side,
    Timeframe,
)
from swellchart.pipeline import BarClose
from swellchart.planner.exchange import RiskTier
from swellchart.planner.plans import (
    Basis,
    PlanDraft,
    PlanEntry,
    PlanSizing,
    PlanTarget,
    Price2,
    ScenarioRef,
)
from swellchart.planner.store import MemoryPlanStore
from swellchart.settings import AnalysisSettings, UserSettings
from swellchart.waves.refs import RawGap
from tests.archive_fakes import MemoryArchiveStore, MemoryStorage
from tests.crypto_fakes import MemoryPerpStore
from tests.data_fakes import BINANCE, BYBIT, MemoryCandleStore

ALICE = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
_MINUTE = timedelta(minutes=1)


def minutes_from_path(
    start: datetime, prices: Sequence[float], *, spike_at: Sequence[int] = ()
) -> pl.DataFrame:
    """One 1m bar per step of the path: o = p[i], c = p[i+1], h and l their extremes."""
    n = len(prices) - 1
    return pl.DataFrame(
        {
            "ts_open": [start + i * _MINUTE for i in range(n)],
            "o": [float(prices[i]) for i in range(n)],
            "h": [float(max(prices[i], prices[i + 1])) for i in range(n)],
            "l": [float(min(prices[i], prices[i + 1])) for i in range(n)],
            "c": [float(prices[i + 1]) for i in range(n)],
            "v": [1.0] * n,
            "contract_symbol": [None] * n,
            "is_spike": [i in set(spike_at) for i in range(n)],
        },
        schema=CANDLE_SCHEMA,
    )


def _leg(a: float, b: float, steps: int) -> list[float]:
    return [a + (b - a) * i / steps for i in range(1, steps + 1)]


def minutes_of_bars(bars: pl.DataFrame, tf: Timeframe) -> pl.DataFrame:
    """Each bar as minutes: open, one extreme at 1/3, the other at 2/3, close (low first when the
    bar closed up)."""
    n = int(DURATION[tf] / _MINUTE)
    third = n // 3
    frames = []
    for ts, o, h, low, c in bars.select("ts_open", "o", "h", "l", "c").iter_rows():
        first, second = (low, h) if c >= o else (h, low)
        path = [o, *_leg(o, first, third), *_leg(first, second, third)]
        path += _leg(second, c, n - 2 * third)
        frames.append(minutes_from_path(ts, path))
    return pl.concat(frames)


def bars_from_minutes(minutes: pl.DataFrame, tf: Timeframe) -> pl.DataFrame:
    return (
        minutes.sort("ts_open")
        .group_by_dynamic("ts_open", every=POLARS_EVERY[tf])
        .agg(
            pl.col("o").first(),
            pl.col("h").max(),
            pl.col("l").min(),
            pl.col("c").last(),
            pl.col("v").sum(),
            pl.col("contract_symbol").first(),
            pl.col("is_spike").all(),
        )
        .cast(CANDLE_SCHEMA)  # type: ignore[arg-type]
    )


def shifted(frame: pl.DataFrame, by: float) -> pl.DataFrame:
    return frame.with_columns([pl.col(c) + by for c in ("o", "h", "l", "c")])


class ListGapSource:
    def __init__(self, gaps: Sequence[RawGap] = ()) -> None:
        self.gaps = list(gaps)

    def raw_gaps(
        self,
        wave_id: int,
        cme_ids: Sequence[int],
        fvg_tfs: Sequence[Timeframe],
        start: datetime,
        end: datetime,
    ) -> list[RawGap]:
        session = (GapKind.CME_SESSION, GapKind.MAINTENANCE)
        return sorted(
            (
                g
                for g in self.gaps
                if g.formed_at < end
                and (g.filled_at is None or g.filled_at > start)
                and (
                    (g.instrument_id in cme_ids and g.kind in session and g.tier is GapTier.PRIMARY)
                    or (g.instrument_id == wave_id and g.kind is GapKind.FVG and g.tf in fvg_tfs)
                )
            ),
            key=lambda g: g.gap_id,
        )


def sources(
    candles: MemoryCandleStore,
    *,
    gaps: Sequence[RawGap] = (),
    funding: Mapping[int, Sequence[FundingRate]] | None = None,
    tiers: Sequence[RiskTier] = (),
) -> ReplaySources:
    archive = MemoryArchiveStore(candles)
    perps = MemoryPerpStore(keys={BYBIT.key: BYBIT.id}, tiers={BYBIT.id: tuple(tiers)})
    for instrument_id, rates in (funding or {}).items():
        perps.upsert_funding(instrument_id, list(rates))
    return ReplaySources(
        candles,
        archive,
        OneMinuteHistory(archive, MemoryStorage(), cached_months=1),
        ListGapSource(gaps),
        perps,
    )


def job(
    *,
    record_start: datetime,
    record_end: datetime,
    warmup_days: int = 0,
    runout_days: int = 0,
    timeframes: Sequence[str] = ("1h",),
    user: uuid.UUID = ALICE,
    equity: float = 10_000,
    analysis: Mapping[str, Any] | None = None,
    wave: Instrument = BINANCE,
    perp: Instrument = BYBIT,
    **risk: Any,
) -> ChunkJob:
    overrides: dict[str, Any] = {
        "data": {"timeframes": list(timeframes)},
        "backtest": {"warmup_days": warmup_days, "runout_days": runout_days},
        **(analysis or {}),
    }
    if analysis and "data" in analysis:
        overrides["data"] = {"timeframes": list(timeframes), **analysis["data"]}
    settings = AnalysisSettings.from_overrides(overrides)
    user_settings = UserSettings.from_overrides({"risk": {"account_equity_usd": equity, **risk}})
    return ChunkJob(
        1,
        user,
        1,
        ChunkSpec(
            record_start.year,
            record_start,
            record_end,
            record_start - timedelta(days=warmup_days),
        ),
        wave.key,
        perp.key,
        settings.model_dump(mode="json"),
        user_settings.model_dump(mode="json"),
        4096,
    )


def draft(
    as_of: datetime,
    *,
    side: Side = Side.LONG,
    entry: float = 100.0,
    stop: float = 95.0,
    target: float = 112.0,
    kind: EntryKind = EntryKind.LIMIT,
    expires_at: datetime | None = None,
    scenario_id: str = "s1",
    setup: SetupType = SetupType.WAVE_3,
    confidence: float = 0.6,
    qty: float = 1.0,
) -> PlanDraft:
    """A draft with neutral values; prices are perpetual prices (spot is 10 below)."""

    def pair(p: float) -> Price2:
        return Price2(p, p - 10)

    sizing = PlanSizing(
        qty=qty,
        notional_usd=qty * entry,
        leverage=1,
        margin_usd=qty * entry,
        margin_budget_usd=1000,
        liquidation_price=1,
        maintenance_margin_rate=0.005,
        risk_tier=1,
        risk_usd=qty * abs(entry - stop),
        risk_pct=0.01,
        requested_risk_pct=0.01,
        equity_usd=10_000,
        fees_usd=0,
        funding_rate=0,
        funding_interval_hours=8,
        holding_hours=8,
        funding_estimate_usd=0,
        limits=(),
    )
    ref = ScenarioRef(
        scenario_id,
        as_of,
        Timeframe.H1,
        Degree.MINOR,
        Pattern.IMPULSE,
        Direction.UP if side is Side.LONG else Direction.DOWN,
        "in wave 3",
        1,
        confidence,
        1.0,
    )
    return PlanDraft(
        instrument_id=BYBIT.id,
        instrument=BYBIT.key,
        analysis_instrument_id=BINANCE.id,
        analysis_instrument=BINANCE.key,
        timeframe=Timeframe.H1,
        as_of=as_of,
        scenario=ref,
        setup_type=setup,
        side=side,
        counter_trend=False,
        entry=PlanEntry(kind, pair(entry), None, "test"),
        stop=pair(stop),
        invalidation=pair(stop),
        invalidation_rule="test",
        targets=(PlanTarget(pair(target), pair(target), ("x",), 1.0, (), 2.0),),
        rr_tp1=2.0,
        sizing=sizing,
        basis=Basis(10.0, as_of),
        warnings=(),
        entry_wave=None,
        traded_wave=None,
        expires_at=expires_at or as_of + timedelta(days=1),
        armed_on_creation=False,
    )


@dataclass
class ScriptedPlans:
    """A `plans` step that inserts the drafts scripted for a bar's as_of."""

    drafts: Mapping[datetime, Sequence[PlanDraft]]
    store: MemoryPlanStore
    user: uuid.UUID = ALICE
    name: str = "plans"

    def __call__(self, bar: BarClose) -> None:
        found = self.drafts.get(bar.as_of)
        if found:
            self.store.apply(self.user, [], found, bar.as_of, None)


class MemoryBacktestStore:
    """`BacktestStore` in memory, with the rules of the SQL: one active run per user, compare-and-
    set from running, events for the run's user and per-user filtering. `user_ids` records the
    user of every call for one user."""

    def __init__(self) -> None:
        self.runs: dict[int, RunRow] = {}
        self.chunks: dict[tuple[int, int], ChunkRow] = {}
        self.trades: dict[tuple[int, int], tuple[TradeResult, ...]] = {}
        self.scenarios: dict[tuple[int, int], tuple[ScenarioOutcome, ...]] = {}
        self.events: list[tuple[uuid.UUID, dict[str, Any]]] = []
        self.user_ids: list[uuid.UUID] = []
        self.instruments = {BINANCE.id: BINANCE.key, BYBIT.id: BYBIT.key}
        self.stalls: dict[int, int] = {}
        self.interruptions: dict[int, tuple[int, str]] = {}
        self.workers: int | None = None
        self.features: dict[tuple[int, int], FeatureRow] = {}

    def _event(self, user_id: uuid.UUID, run_id: int, kind: str, **payload: Any) -> None:
        self.events.append((user_id, {"kind": kind, "run_id": run_id, **payload}))

    def _mine(self, user_id: uuid.UUID, run_id: int) -> RunRow | None:
        run = self.runs.get(run_id)
        return run if run is not None and run.user_id == user_id else None

    def create(self, user_id: uuid.UUID, new: NewRun, now: datetime) -> RunRow:
        self.user_ids.append(user_id)
        active = (BacktestStatus.QUEUED, BacktestStatus.RUNNING)
        if any(r.user_id == user_id and r.status in active for r in self.runs.values()):
            raise ActiveRunExists
        run = RunRow(
            len(self.runs) + 1,
            user_id,
            BacktestStatus.QUEUED,
            self.instruments[new.instrument_id],
            self.instruments[new.plan_instrument_id],
            new.start,
            new.end,
            new.equity_usd,
            new.analysis_settings,
            new.user_settings,
            new.engine_version,
            0,
            0,
            0,
            None,
            None,
            now,
            None,
            None,
            None,
            new.request,
        )
        self.runs[run.id] = run
        self._event(user_id, run.id, "queued", status="queued")
        return run

    def get(self, user_id: uuid.UUID, run_id: int) -> tuple[RunRow, list[ChunkRow]] | None:
        self.user_ids.append(user_id)
        run = self._mine(user_id, run_id)
        if run is None:
            return None
        return run, [c for (i, _), c in sorted(self.chunks.items()) if i == run_id]

    def list_runs(self, user_id: uuid.UUID, limit: int) -> list[RunRow]:
        self.user_ids.append(user_id)
        mine = [r for r in self.runs.values() if r.user_id == user_id]
        newest = sorted(mine, key=lambda r: (r.created_at, r.id), reverse=True)[:limit]
        return [replace(r, analysis_settings={}, user_settings={}, report=None) for r in newest]

    def closed_trades(self, user_id: uuid.UUID, run_id: int) -> list[ClosedTrade] | None:
        self.user_ids.append(user_id)
        run = self._mine(user_id, run_id)
        if run is None or run.status is not BacktestStatus.SUCCEEDED:
            return None
        rows = [
            ClosedTrade(x.exit_at, x.r, x.trade.setup_type, x.trade.timeframe, x.trade.proxy)
            for x in self._inputs(run).trades
            if x.exit_at is not None and x.r is not None
        ]
        return sorted(rows, key=lambda t: t.exit_at)

    def claim(self, now: datetime, engine_version: str) -> RunRow | None:
        queued = [r for r in self.runs.values() if r.status is BacktestStatus.QUEUED]
        if not queued:
            return None
        run = min(queued, key=lambda r: (r.created_at, r.id))
        run = replace(
            run,
            status=BacktestStatus.RUNNING,
            started_at=run.started_at or now,
            heartbeat_at=now,
            attempts=run.attempts + 1,
            engine_version=engine_version,
        )
        self.runs[run.id] = run
        self.stalls[run.id] = self.stalls.get(run.id, 0) + 1
        self._event(run.user_id, run.id, "started", chunks_total=run.chunks_total)
        return run

    def recover_stale(self, now: datetime, stale_after: timedelta, max_attempts: int) -> int:
        n = 0
        for run in list(self.runs.values()):
            if run.status is not BacktestStatus.RUNNING or run.heartbeat_at is None:
                continue
            if run.heartbeat_at >= now - stale_after:
                continue
            n += 1
            if self.stalls[run.id] >= max_attempts:
                error = f"The backtest service stopped {max_attempts} times in a row "
                error += "without finishing a year"
                if last := self.interruptions.get(run.id):
                    error += (
                        f". Last recorded error, from attempt {last[0]} of {run.attempts}: "
                        f"{last[1]}"
                    )
                self.fail(run.user_id, run.id, run.attempts, error, now)
                continue
            self.runs[run.id] = replace(run, status=BacktestStatus.QUEUED)
            for key, c in list(self.chunks.items()):
                if key[0] == run.id and c.status is ChunkStatus.RUNNING:
                    self.chunks[key] = replace(c, status=ChunkStatus.PENDING)
        return n

    def record_service(self, workers: int, now: datetime) -> None:
        self.workers = workers

    def service_workers(self) -> int | None:
        return self.workers

    def busy(self) -> bool:
        return any(r.status is BacktestStatus.RUNNING for r in self.runs.values())

    def _owned(self, user_id: uuid.UUID, run_id: int, attempt: int) -> RunRow | None:
        run = self._mine(user_id, run_id)
        if run is None or run.attempts != attempt or run.status is not BacktestStatus.RUNNING:
            return None
        return run

    def heartbeat(self, user_id: uuid.UUID, run_id: int, attempt: int, now: datetime) -> None:
        self.user_ids.append(user_id)
        if (run := self._owned(user_id, run_id, attempt)) is not None:
            self.runs[run_id] = replace(run, heartbeat_at=now)

    def status(self, user_id: uuid.UUID, run_id: int, attempt: int) -> BacktestStatus | None:
        self.user_ids.append(user_id)
        run = self._mine(user_id, run_id)
        return None if run is None or run.attempts != attempt else run.status

    def cancel(
        self, user_id: uuid.UUID, run_id: int, now: datetime, *, any_user: bool = False
    ) -> tuple[bool, BacktestStatus] | None:
        self.user_ids.append(user_id)
        run = self.runs.get(run_id) if any_user else self._mine(user_id, run_id)
        if run is None:
            return None
        if run.status not in (BacktestStatus.QUEUED, BacktestStatus.RUNNING):
            return False, run.status
        self.runs[run_id] = replace(run, status=BacktestStatus.CANCELLED, finished_at=now)
        self._close_chunks(run_id, "The run was cancelled", now)
        self._event(run.user_id, run_id, "cancelled")
        return True, BacktestStatus.CANCELLED

    def _close_chunks(self, run_id: int, error: str, now: datetime) -> None:
        for key, c in list(self.chunks.items()):
            if key[0] == run_id and c.status in (ChunkStatus.PENDING, ChunkStatus.RUNNING):
                self.chunks[key] = replace(
                    c, status=ChunkStatus.FAILED, error=error, finished_at=now
                )

    def ensure_chunks(
        self,
        user_id: uuid.UUID,
        run_id: int,
        attempt: int,
        chunks: Sequence[ChunkSpec],
        engine_version: str,
    ) -> list[ChunkRow] | None:
        self.user_ids.append(user_id)
        if self._owned(user_id, run_id, attempt) is None:
            return None
        for c in chunks:
            old = self.chunks.get((run_id, c.year))
            if (
                old is None
                or old.status is not ChunkStatus.SUCCEEDED
                or old.engine_version != engine_version
            ):
                self.chunks[(run_id, c.year)] = ChunkRow(
                    c.year,
                    c.record_start,
                    c.record_end,
                    ChunkStatus.PENDING,
                    0,
                    None,
                    None,
                    None,
                    None,
                )
        done = sum(
            1
            for (i, _), c in self.chunks.items()
            if i == run_id and c.status is ChunkStatus.SUCCEEDED
        )
        self.runs[run_id] = replace(self.runs[run_id], chunks_total=len(chunks), chunks_done=done)
        return [c for (i, _), c in sorted(self.chunks.items()) if i == run_id]

    def chunk_progress(
        self,
        user_id: uuid.UUID,
        run_id: int,
        attempt: int,
        year: int,
        fraction: float,
        now: datetime,
    ) -> None:
        self.user_ids.append(user_id)
        if self._owned(user_id, run_id, attempt) is None:
            return
        c = self.chunks[(run_id, year)]
        if c.status is not ChunkStatus.SUCCEEDED:
            self.chunks[(run_id, year)] = replace(
                c, status=ChunkStatus.RUNNING, progress=fraction, started_at=c.started_at or now
            )
            self._event(user_id, run_id, "progress", year=year, chunk_progress=fraction)

    def save_chunk(
        self,
        user_id: uuid.UUID,
        run_id: int,
        attempt: int,
        year: int,
        out: ChunkOutput,
        engine_version: str,
        now: datetime,
    ) -> str | None:
        self.user_ids.append(user_id)
        if self._owned(user_id, run_id, attempt) is None:
            return None
        stale = self.features.pop((run_id, year), None)
        self.stalls[run_id] = 0
        self.trades[(run_id, year)] = out.trades
        self.scenarios[(run_id, year)] = out.scenarios
        c = self.chunks[(run_id, year)]
        self.chunks[(run_id, year)] = replace(
            c,
            status=ChunkStatus.SUCCEEDED,
            progress=1,
            summary=out.summary,
            engine_version=engine_version,
            error=None,
            finished_at=now,
        )
        done = sum(
            1
            for (i, _), c in self.chunks.items()
            if i == run_id and c.status is ChunkStatus.SUCCEEDED
        )
        run = replace(self.runs[run_id], chunks_done=done)
        self.runs[run_id] = run
        self._event(
            user_id,
            run_id,
            "chunk",
            year=year,
            status="succeeded",
            chunks_done=done,
            chunks_total=run.chunks_total,
        )
        return None if stale is None else stale.object_path

    def save_features(
        self, user_id: uuid.UUID, run_id: int, attempt: int, row: FeatureRow
    ) -> list[str]:
        self.user_ids.append(user_id)
        if self._owned(user_id, run_id, attempt) is None:
            return [row.object_path]
        old = self.features.get((run_id, row.year))
        self.features[(run_id, row.year)] = row
        return [] if old is None or old.object_path == row.object_path else [old.object_path]

    def feature_rows(self, user_id: uuid.UUID, run_id: int) -> list[FeatureRow]:
        self.user_ids.append(user_id)
        if self._mine(user_id, run_id) is None:
            return []
        return [r for (i, _), r in sorted(self.features.items()) if i == run_id]

    def features_beyond(self, user_id: uuid.UUID, keep: int) -> list[FeatureRow]:
        self.user_ids.append(user_id)
        status = {
            i: run.status for i, _ in self.features if (run := self._mine(user_id, i)) is not None
        }
        succeeded = sorted(
            (i for i, s in status.items() if s is BacktestStatus.SUCCEEDED), reverse=True
        )
        ended = (BacktestStatus.FAILED, BacktestStatus.CANCELLED)
        old = {i for i, s in status.items() if s in ended} | set(succeeded[keep:])
        return [r for (i, _), r in sorted(self.features.items()) if i in old]

    def delete_features(self, user_id: uuid.UUID, run_id: int) -> None:
        self.user_ids.append(user_id)
        if self._mine(user_id, run_id) is not None:
            for key in [k for k in self.features if k[0] == run_id]:
                del self.features[key]

    def chunk_failed(
        self, user_id: uuid.UUID, run_id: int, attempt: int, year: int, error: str, now: datetime
    ) -> None:
        self.user_ids.append(user_id)
        if self._owned(user_id, run_id, attempt) is None:
            return
        c = self.chunks[(run_id, year)]
        if c.status is not ChunkStatus.SUCCEEDED:
            self.chunks[(run_id, year)] = replace(
                c, status=ChunkStatus.FAILED, error=error, finished_at=now
            )

    def results(self, user_id: uuid.UUID, run_id: int) -> ReportInputs | None:
        self.user_ids.append(user_id)
        run = self._mine(user_id, run_id)
        if run is None or run.status is not BacktestStatus.SUCCEEDED:
            return None
        return self._inputs(run)

    def report_inputs(self, user_id: uuid.UUID, run_id: int, attempt: int) -> ReportInputs | None:
        self.user_ids.append(user_id)
        run = self._owned(user_id, run_id, attempt)
        if run is None:
            return None
        return self._inputs(run)

    def _inputs(self, run: RunRow) -> ReportInputs:
        run_id = run.id
        keys = sorted(k for k in self.trades if k[0] == run_id)
        return ReportInputs(
            run,
            [c for (i, _), c in sorted(self.chunks.items()) if i == run_id],
            [t for k in keys for t in self.trades[k]],
            [s for k in keys for s in self.scenarios[k]],
        )

    def finish(
        self,
        user_id: uuid.UUID,
        run_id: int,
        attempt: int,
        report: dict[str, Any],
        now: datetime,
    ) -> None:
        self.user_ids.append(user_id)
        if (run := self._owned(user_id, run_id, attempt)) is not None:
            self.runs[run_id] = replace(
                run, status=BacktestStatus.SUCCEEDED, report=report, finished_at=now
            )
            self._event(user_id, run_id, "succeeded")

    def interrupted(self, user_id: uuid.UUID, run_id: int, attempt: int, error: str) -> None:
        self.user_ids.append(user_id)
        if self._owned(user_id, run_id, attempt) is not None:
            self.interruptions[run_id] = (attempt, error[:2000])

    def fail(
        self, user_id: uuid.UUID, run_id: int, attempt: int, error: str, now: datetime
    ) -> None:
        self.user_ids.append(user_id)
        if (run := self._owned(user_id, run_id, attempt)) is not None:
            self.runs[run_id] = replace(
                run, status=BacktestStatus.FAILED, error=error[:2000], finished_at=now
            )
            self._close_chunks(run_id, "The run failed before this year finished", now)
            self._event(user_id, run_id, "failed", error=error[:2000])


class MemoryCoverageReader:
    """`CoverageReader` over the memory candle store's 1m bars, or over spans given by key."""

    def __init__(
        self,
        candles: MemoryCandleStore | None = None,
        spans: Mapping[str, Sequence[MonthSpan]] | None = None,
    ) -> None:
        self._candles = candles
        self._spans = spans

    def minute_spans(self, key: str) -> list[MonthSpan]:
        if self._spans is not None:
            return list(self._spans.get(key, ()))
        assert self._candles is not None
        ids = {i.key: i.id for i in self._candles.instruments()}
        frame = self._candles.read_candles(
            ids[key], Timeframe.M1, start=None, end=None, limit=2**31 - 1
        )
        return merge_spans(
            [MonthSpan(ts.date().replace(day=1), ts, ts + _MINUTE) for ts in frame["ts_open"]]
        )


def month_spans(first: datetime, last: datetime) -> list[MonthSpan]:
    """Unbroken 1m data from `first` to `last`."""
    return [
        MonthSpan(
            month,
            max(first, datetime(month.year, month.month, 1, tzinfo=UTC)),
            min(last, next_month(datetime(month.year, month.month, 1, tzinfo=UTC))),
        )
        for month in months_in(first, last)
    ]
