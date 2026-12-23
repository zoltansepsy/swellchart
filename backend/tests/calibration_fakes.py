"""Fakes for the calibration tests: observations, and a made-up finished run whose outcomes really
do depend on one guideline, so tuning has something to find."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import numpy as np
import polars as pl

from swellchart import ENGINE_VERSION
from swellchart.backtest.model import (
    ChunkJob,
    ChunkOutput,
    ChunkRow,
    ChunkSpec,
    NewRun,
    PlannedTrade,
    ReportInputs,
    RunRow,
    ScenarioOutcome,
    TradeResult,
)
from swellchart.backtest.store import BacktestStore
from swellchart.calibration.apply import prepare_apply, prepare_revert
from swellchart.calibration.features import FeatureFiles, feature_schema
from swellchart.calibration.model import CalibrationRow, Change, FitRow, Observation
from swellchart.calibration.report import build_fit_report
from swellchart.calibration.store import (
    MAX_ATTEMPTS,
    STALE_AFTER,
    ActiveFitExists,
    FitNotFound,
    check_expected,
)
from swellchart.domain import (
    BacktestStatus,
    ChunkStatus,
    CountResolution,
    Degree,
    Direction,
    EntryKind,
    FitStatus,
    Guideline,
    Pattern,
    ScenarioEnd,
    SetupType,
    Side,
    Timeframe,
    TradeOutcome,
)
from swellchart.settings import AnalysisSettings, UserSettings
from swellchart.users import Member
from swellchart.waves.scoring import combine
from swellchart.waves.search import softmax
from tests.backtest_fakes import ALICE
from tests.conftest import MemoryAnalysisSettingsStore

PLANTED = Guideline.CHANNEL
_USED = (Guideline.W2_RETRACE, PLANTED, Guideline.MOMENTUM, Guideline.VOLUME)
YEARS = range(2018, 2027)


def at(year: int, month: int = 1, day: int = 1) -> datetime:
    return datetime(year, month, day, tzinfo=UTC)


def observation(
    confidence: float = 0.5,
    hit: bool = True,
    *,
    tf: Timeframe = Timeframe.H1,
    made_at: datetime | None = None,
    days: float = 1,
    key: str = "",
) -> Observation:
    made = made_at or at(2024)
    return Observation(tf, confidence, hit, made, made + timedelta(days=days), made.year, key)


@dataclass
class SyntheticRun:
    inputs: ReportInputs
    years: dict[int, pl.DataFrame]  # the scoring data, as the files hold it

    @property
    def features(self) -> pl.DataFrame:
        """As `FeatureFiles.load` returns it."""
        out, offset = [], 0
        for year, frame in sorted(self.years.items()):
            out.append(frame.with_columns(pl.col("set_id") + offset, year=pl.lit(year, pl.Int16)))
            offset += frame["set_id"].n_unique()
        return pl.concat(out)


def synthetic_run(
    signal: bool = True,
    seed: int = 1,
    *,
    sets_per_year: int = 80,
    counts: int = 5,
    user_id: UUID = ALICE,
    run_id: int = 1,
    timeframes: tuple[Timeframe, ...] = (Timeframe.H1, Timeframe.H4),
) -> SyntheticRun:
    """2018 to 2026. With `signal`, a count reaches its target about as often as the likelihood
    it would have with the planted guideline weighted 4; without, at random."""
    rng = np.random.default_rng(seed)
    analysis = AnalysisSettings.from_overrides(
        {"data": {"timeframes": [t.value for t in timeframes]}}
    )
    waves = analysis.waves
    truth = waves.model_copy(update={"guideline_weights": {PLANTED: 4.0}})
    user = UserSettings.from_overrides(
        {"risk": {"account_equity_usd": 10_000, "min_relative_confidence": 0.1}}
    )
    scenarios: list[ScenarioOutcome] = []
    trades: list[TradeResult] = []
    chunks: list[ChunkRow] = []
    years: dict[int, pl.DataFrame] = {}
    plan_id = 0
    for year in YEARS:
        rows = []
        start = at(year)
        for n in range(sets_per_year):
            tf = timeframes[n % len(timeframes)]
            made = start + timedelta(days=360 * n / sets_per_year, hours=1)
            values = [dict(zip(_USED, rng.uniform(0, 1, len(_USED)), strict=True))
                      for _ in range(counts)]  # fmt: skip
            breakdowns = [{g: float(v) for g, v in b.items()} for b in values]
            confidences = softmax(
                [combine(b, {}, waves).value for b in breakdowns], waves.confidence_temperature
            )
            true = softmax(
                [combine(b, {}, truth).value for b in breakdowns], truth.confidence_temperature
            )
            top = int(np.argmax(confidences))
            for i, (b, confidence, likely) in enumerate(
                zip(breakdowns, confidences, true, strict=True)
            ):
                p = min(0.95, 2.5 * likely) if signal else 0.4
                hit = bool(rng.uniform() < p)
                sid = f"BTC:{tf.value}:{year}:{n}:{i}"
                resolved = made + timedelta(days=2)
                scenarios.append(
                    ScenarioOutcome(
                        sid,
                        tf,
                        Degree.MINOR,
                        Pattern.IMPULSE,
                        Direction.UP,
                        made,
                        made,
                        confidence,
                        i + 1,
                        resolved if hit else None,
                        None if hit else resolved,
                        None,
                        ScenarioEnd.INVALIDATED if not hit else ScenarioEnd.DROPPED,
                        resolved,
                        False,
                        True,
                        CountResolution.TARGET if hit else CountResolution.BROKEN,
                        resolved,
                        False,
                    )
                )
                plans: list[int] = []
                if i == top:
                    plan_id += 1
                    plans = [plan_id]
                    trades.append(_trade(plan_id, sid, tf, made, confidence, hit))
                rows.append(
                    {
                        "set_id": n,
                        "tf": tf.value,
                        "scenario_id": sid,
                        "as_of": made,
                        "confidence": confidence,
                        "first_shown": True,
                        "plan_ids": plans,
                        "penalty": 0.0,
                    }
                    | {g.value: b.get(g) for g in Guideline}
                )
        years[year] = pl.DataFrame(rows, schema=feature_schema())
        chunks.append(
            ChunkRow(
                year,
                start,
                at(year + 1),
                ChunkStatus.SUCCEEDED,
                1.0,
                {"covered_days": 365.0, "missing_minutes": {}},
                None,
                start,
                start,
                ENGINE_VERSION,
            )
        )
    now = at(2026, 12, 22)
    run = RunRow(
        run_id,
        user_id,
        BacktestStatus.SUCCEEDED,
        "BTCUSDT@binance-spot",
        "BTCUSDT@bybit-perp",
        date(2018, 1, 1),
        date(2026, 12, 22),
        10_000,
        analysis.model_dump(mode="json"),
        user.model_dump(mode="json"),
        ENGINE_VERSION,
        len(chunks),
        len(chunks),
        1,
        None,
        None,
        now,
        now,
        now,
        now,
        {"features": True},
    )
    return SyntheticRun(ReportInputs(run, chunks, trades, scenarios), years)


def _trade(
    plan_id: int, sid: str, tf: Timeframe, made: datetime, confidence: float, hit: bool
) -> TradeResult:
    trade = PlannedTrade(
        plan_id,
        sid,
        tf,
        SetupType.WAVE_3,
        Side.LONG,
        EntryKind.LIMIT,
        False,
        confidence,
        1,
        made,
        made + timedelta(days=1),
        100.0,
        95.0,
        112.0,
        2.0,
        1.0,
        100.0,
        False,
    )
    return TradeResult(
        trade,
        TradeOutcome.TARGET if hit else TradeOutcome.STOP,
        made,
        made + timedelta(days=2),
        112.0 if hit else 95.0,
        2.0 if hit else -1.0,
        0.0,
        200.0 if hit else -100.0,
        None,
    )


def without_target(run: SyntheticRun) -> SyntheticRun:
    """The same run with nothing recorded as open: no counts to fit."""
    scenarios = [replace(s, open_target=None) for s in run.inputs.scenarios]
    return SyntheticRun(replace(run.inputs, scenarios=scenarios), run.years)


def flipped(x: TradeResult) -> TradeResult:
    hit = x.outcome is not TradeOutcome.TARGET
    return replace(x, outcome=TradeOutcome.TARGET if hit else TradeOutcome.STOP)


def flipped_count(s: ScenarioOutcome) -> ScenarioOutcome:
    hit = s.target_hit_at is None
    return replace(
        s,
        target_hit_at=s.ended_at if hit else None,
        invalidated_at=None if hit else s.ended_at,
        ended=ScenarioEnd.DROPPED if hit else ScenarioEnd.INVALIDATED,
        resolution=CountResolution.TARGET if hit else CountResolution.BROKEN,
        resolved_at=s.ended_at,
    )


def spliced(base: SyntheticRun, other: SyntheticRun, since: int) -> SyntheticRun:
    """`base` with everything made from the year `since` taken from `other`, every hit flipped."""
    inputs = base.inputs
    scenarios = [s for s in inputs.scenarios if s.created_at.year < since]
    scenarios += [flipped_count(s) for s in other.inputs.scenarios if s.created_at.year >= since]
    trades = [x for x in inputs.trades if x.trade.made_at.year < since]
    trades += [flipped(x) for x in other.inputs.trades if x.trade.made_at.year >= since]
    years = {y: (f if y < since else other.years[y]) for y, f in base.years.items()}
    return SyntheticRun(replace(inputs, scenarios=scenarios, trades=trades), years)


class MemoryCalibrationStore:
    """`CalibrationStore` in memory, with the same rules: `prepare_apply` and `prepare_revert`
    decide, one active fit per admin, per-user filtering."""

    def __init__(self, analysis: MemoryAnalysisSettingsStore) -> None:
        self.analysis = analysis
        self.fits: dict[int, FitRow] = {}
        self.rows: list[CalibrationRow] = []
        self.events: list[tuple[UUID, int, FitStatus]] = []

    def _event(self, fit: FitRow) -> None:
        self.events.append((fit.user_id, fit.id, fit.status))

    def _set(self, fit: FitRow) -> FitRow:
        self.fits[fit.id] = fit
        self._event(fit)
        return fit

    def create_fit(
        self,
        user_id: UUID,
        run_id: int,
        tune: bool,
        engine_version: str,
        settings_hash: str,
        now: datetime,
    ) -> FitRow:
        active = (FitStatus.QUEUED, FitStatus.RUNNING)
        if any(f.user_id == user_id and f.status in active for f in self.fits.values()):
            raise ActiveFitExists
        fit = FitRow(
            len(self.fits) + 1,
            user_id,
            run_id,
            tune,
            FitStatus.QUEUED,
            engine_version,
            settings_hash,
            0,
            None,
            None,
            now,
            None,
            None,
        )
        return self._set(fit)

    def list_fits(self, user_id: UUID, limit: int) -> list[FitRow]:
        mine = [replace(f, report=None) for f in self.fits.values() if f.user_id == user_id]
        return sorted(mine, key=lambda f: (f.created_at, f.id), reverse=True)[:limit]

    def get_fit(self, user_id: UUID, fit_id: int) -> FitRow | None:
        fit = self.fits.get(fit_id)
        return fit if fit is not None and fit.user_id == user_id else None

    def _waiting(self, now: datetime) -> list[FitRow]:
        return sorted(
            (
                f
                for f in self.fits.values()
                if f.status is FitStatus.QUEUED
                or (
                    f.status is FitStatus.RUNNING
                    and f.started_at is not None
                    and f.started_at < now - STALE_AFTER
                )
            ),
            key=lambda f: (f.created_at, f.id),
        )

    def waiting(self, now: datetime) -> bool:
        return bool(self._waiting(now))

    def claim_fit(self, now: datetime) -> FitRow | None:
        for fit in self._waiting(now):
            if fit.attempts >= MAX_ATTEMPTS:
                self._set(replace(fit, status=FitStatus.FAILED, error="lost", finished_at=now))
                continue
            return self._set(
                replace(fit, status=FitStatus.RUNNING, started_at=now, attempts=fit.attempts + 1)
            )
        return None

    def _own(self, fit: FitRow) -> FitRow | None:
        found = self.fits.get(fit.id)
        if found is None or found.status is not FitStatus.RUNNING:
            return None
        return found if found.attempts == fit.attempts else None

    def finish_fit(self, fit: FitRow, report: dict[str, Any], now: datetime) -> None:
        if (mine := self._own(fit)) is not None:
            self._set(
                replace(
                    mine,
                    status=FitStatus.SUCCEEDED,
                    report=report,
                    excluded=report.get("excluded"),
                    error=None,
                    finished_at=now,
                )
            )

    def requeue_fit(self, fit: FitRow, error: str, now: datetime) -> None:
        if (mine := self._own(fit)) is not None:
            self._set(replace(mine, status=FitStatus.QUEUED, error=error))

    def fail_fit(self, fit: FitRow, error: str, now: datetime) -> None:
        if (mine := self._own(fit)) is not None:
            self._set(replace(mine, status=FitStatus.FAILED, error=error, finished_at=now))

    def succeeded_before(self, fit_id: int) -> int:
        return sum(
            1 for f in self.fits.values() if f.status is FitStatus.SUCCEEDED and f.id != fit_id
        )

    def current(self) -> CalibrationRow | None:
        return self.rows[-1] if self.rows else None

    def history(self, limit: int) -> list[CalibrationRow]:
        return self.rows[::-1][:limit]

    def _insert(self, member: Member, change: Change, now: datetime) -> CalibrationRow:
        if change.overrides is not None:
            self.analysis.save_overrides(change.overrides)
        row = CalibrationRow(
            len(self.rows) + 1,
            change.kind,
            now,
            member.user_id,
            member.display_name,
            change.fit_id,
            change.undoes_id,
            change.curves,
            change.method,
            change.engine_version,
            change.settings_hash,
            change.fitted_on,
            change.weights_before,
            change.weights_after,
        )
        self.rows.append(row)
        return row

    def _newest(self) -> int | None:
        return self.rows[-1].id if self.rows else None

    def apply(
        self,
        member: Member,
        fit_id: int,
        *,
        weights: bool,
        expected_current: int | None,
        engine_version: str,
        now: datetime,
    ) -> CalibrationRow:
        check_expected(self._newest(), expected_current)
        fit = self.get_fit(member.user_id, fit_id)
        if fit is None:
            raise FitNotFound
        change = prepare_apply(
            fit, self.analysis.load_overrides(), weights=weights, engine_version=engine_version
        )
        return self._insert(member, change, now)

    def revert(
        self,
        member: Member,
        *,
        before: int | None,
        expected_current: int | None,
        keep_weights: bool,
        now: datetime,
    ) -> CalibrationRow:
        check_expected(self._newest(), expected_current)
        change = prepare_revert(
            self.rows, before, self.analysis.load_overrides(), keep_weights=keep_weights
        )
        return self._insert(member, change, now)


def succeeded_fit(
    run: SyntheticRun, *, fit_id: int = 1, user_id: UUID = ALICE, tune_weights: bool = True
) -> FitRow:
    report = build_fit_report(run.inputs, run.features, tune_weights=tune_weights, earlier_fits=0)
    now = at(2026, 12, 22)
    return FitRow(
        fit_id,
        user_id,
        run.inputs.run.id,
        tune_weights,
        FitStatus.SUCCEEDED,
        ENGINE_VERSION,
        report.fitted_on.settings_hash,
        1,
        report.model_dump(mode="json"),
        None,
        now,
        now,
        now,
    )


def stored_run(
    store: BacktestStore,
    files: FeatureFiles | None,
    run: SyntheticRun,
    user_id: UUID,
    instrument_id: int,
    plan_instrument_id: int,
) -> int:
    """`run` as a succeeded run of the user, written the way the service writes one."""
    now = at(2026, 12, 1)
    source = run.inputs.run
    new = NewRun(
        instrument_id,
        plan_instrument_id,
        source.start,
        source.end,
        source.equity_usd,
        source.analysis_settings,
        source.user_settings,
        ENGINE_VERSION,
        {"features": files is not None},
    )
    run_id = store.create(user_id, new, now).id
    claimed = store.claim(now, ENGINE_VERSION)
    assert claimed is not None
    assert claimed.id == run_id
    specs = [ChunkSpec(c.year, c.record_start, c.record_end, c.record_start)
             for c in run.inputs.chunks]  # fmt: skip
    store.ensure_chunks(user_id, run_id, claimed.attempts, specs, ENGINE_VERSION)
    for chunk in run.inputs.chunks:
        out = ChunkOutput(
            tuple(x for x in run.inputs.trades if x.trade.made_at.year == chunk.year),
            tuple(s for s in run.inputs.scenarios if s.created_at.year == chunk.year),
            chunk.summary or {},
        )
        store.save_chunk(user_id, run_id, claimed.attempts, chunk.year, out, ENGINE_VERSION, now)
        if files is not None:
            job = ChunkJob(
                run_id,
                user_id,
                claimed.attempts,
                ChunkSpec(chunk.year, chunk.record_start, chunk.record_end, now),
                source.instrument,
                source.plan_instrument,
                {},
                {},
                0,
                features=True,
            )
            files.save(job, run.years[chunk.year])
    store.finish(user_id, run_id, claimed.attempts, {"version": 2}, now)
    return run_id
