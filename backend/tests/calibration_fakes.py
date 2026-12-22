"""Fakes for the calibration tests: observations, and a made-up finished run whose outcomes really
do depend on one guideline, so tuning has something to find."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import numpy as np
import polars as pl

from swellchart import ENGINE_VERSION
from swellchart.backtest.model import (
    ChunkRow,
    PlannedTrade,
    ReportInputs,
    RunRow,
    ScenarioOutcome,
    TradeResult,
)
from swellchart.calibration.features import feature_schema
from swellchart.calibration.model import Observation
from swellchart.domain import (
    BacktestStatus,
    ChunkStatus,
    Degree,
    Direction,
    EntryKind,
    Guideline,
    Pattern,
    ScenarioEnd,
    SetupType,
    Side,
    Timeframe,
    TradeOutcome,
)
from swellchart.settings import AnalysisSettings, UserSettings
from swellchart.waves.scoring import combine
from swellchart.waves.search import softmax
from tests.backtest_fakes import ALICE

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
