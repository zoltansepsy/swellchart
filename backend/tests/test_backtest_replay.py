"""The replay through the real pipeline: known outcomes, no look-ahead, determinism, isolation."""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import polars as pl
import pytest

import swellchart.data.history
import swellchart.db
from swellchart import pipeline
from swellchart.backtest import replay as replay_module
from swellchart.backtest.adapters import FixedUserSettings
from swellchart.backtest.metrics import build_report
from swellchart.backtest.model import ChunkJob, ChunkOutput, ReplayOutput, RunRow
from swellchart.backtest.replay import (
    ChunkMemoryError,
    MemoryGuard,
    ReplayContext,
    UnknownStepError,
    replay_chunk,
    replay_steps,
    run_chunk,
)
from swellchart.backtest.sources import ReplaySources
from swellchart.data.exchanges import FundingRate
from swellchart.data.step import LoadBars
from swellchart.data.timeframes import DURATION
from swellchart.domain import (
    BacktestStatus,
    EntryKind,
    GapKind,
    GapTier,
    Side,
    Timeframe,
    TradeOutcome,
)
from swellchart.pipeline import Step
from swellchart.planner.plans import net_reward_to_risk
from swellchart.planner.step import PlanStepError, PlanTrades
from swellchart.settings import AnalysisSettings, UserSettings
from swellchart.swings.step import DetectSwings
from swellchart.waves.refs import RawGap
from swellchart.waves.step import SearchWaves
from swellchart.waves.synthetic import SyntheticSpec, generate
from tests.backtest_fakes import (
    ALICE,
    ScriptedPlans,
    bars_from_minutes,
    draft,
    job,
    minutes_of_bars,
    shifted,
    sources,
)
from tests.data_fakes import BINANCE, BYBIT, MemoryCandleStore, minute_bars

T0 = datetime(2024, 3, 4, 9, 0, tzinfo=UTC)
H = timedelta(hours=1)
FLAT = (1050.0, 1050.0, 1050.0, 1050.0)


def scripted_market() -> ReplaySources:
    """One hour of perpetual 1m bars per plan, each with its own outcome; spot is 10 below."""
    special: dict[int, dict[int, tuple[float, float, float, float]]] = {
        1: {10: (1050, 1050, 999, 1000), 20: (1000, 1121, 1000, 1121)},
        2: {10: (1050, 1050, 1039, 1045), 20: (1045, 1085, 1045, 1050)},
        3: {10: (1050, 1050, 999, 1000), 11: (1000, 1121, 949, 1050)},
        5: {10: (1050, 1101, 1050, 1060)},
    }
    rows = [special.get(h, {}).get(m, FLAT) for h in range(9) for m in range(60)]
    perp = minute_bars(T0, rows)
    spot = shifted(perp, -10)
    store = MemoryCandleStore()
    store.upsert(BINANCE.id, Timeframe.M1, spot)
    store.upsert(BYBIT.id, Timeframe.M1, perp)
    store.upsert(BINANCE.id, Timeframe.H1, bars_from_minutes(spot, Timeframe.H1))
    return sources(store)


def scripted_drafts() -> dict[datetime, list[Any]]:
    def at(h: int) -> datetime:
        return T0 + h * H

    def one(h: int, sid: str, **kw: Any) -> Any:
        return draft(at(h), scenario_id=sid, expires_at=at(h) + H, **kw)

    return {
        at(0) + H: [one(1, "a", entry=1000, stop=950, target=1120)],
        at(2): [
            one(
                2,
                "b",
                side=Side.SHORT,
                kind=EntryKind.STOP,
                entry=1040,
                stop=1080,
                target=940,
            )
        ],
        at(3): [one(3, "c", entry=1000, stop=950, target=1120)],
        at(4): [one(4, "d", entry=900, stop=850, target=1120)],
        at(5): [one(5, "e", entry=900, stop=850, target=1100)],
        at(7): [one(7, "runout", entry=1000, stop=950, target=1120)],
    }


def scripted_job() -> ChunkJob:
    return job(record_start=T0 + H, record_end=T0 + 6 * H, warmup_days=1, runout_days=1)


def scripted_steps(drafts: dict[datetime, list[Any]]) -> Callable[[ReplayContext], list[Step]]:
    def factory(ctx: ReplayContext) -> list[Step]:
        return [LoadBars(ctx.market), ScriptedPlans(drafts, ctx.plans)]

    return factory


def test_a_small_synthetic_replay_has_known_outcomes() -> None:
    drafts = scripted_drafts()
    # One plan made in the warm-up and one in the run-out are not recorded.
    drafts[T0 + 8 * H] = [draft(T0 + 8 * H, scenario_id="late")]
    drafts[T0 + 6 * H] = [draft(T0 + 6 * H, scenario_id="edge")]
    job_ = dataclasses.replace(
        scripted_job(), chunk=dataclasses.replace(scripted_job().chunk, record_start=T0 + 2 * H)
    )
    early = run_chunk(job_, scripted_market(), steps_factory=scripted_steps(drafts))
    assert [r.trade.scenario_id for r in early.trades] == ["b", "c", "d", "e"]

    out = run_chunk(scripted_job(), scripted_market(), steps_factory=scripted_steps(drafts))
    assert [r.trade.scenario_id for r in out.trades] == ["a", "b", "c", "d", "e"]
    assert [r.outcome for r in out.trades] == [
        TradeOutcome.TARGET,
        TradeOutcome.STOP,
        TradeOutcome.STOP,
        TradeOutcome.EXPIRED,
        TradeOutcome.MISSED,
    ]
    risk = UserSettings.from_overrides(scripted_job().user_settings).risk
    rr = net_reward_to_risk(1000, 950, 1120, risk.fee_per_side, risk.slippage)
    assert out.trades[0].r == pytest.approx(rr, rel=1e-12)
    assert out.trades[1].r == pytest.approx(-1, rel=1e-12)
    assert out.trades[2].r == pytest.approx(-1, rel=1e-12)
    assert not any(r.trade.proxy for r in out.trades)
    assert out.summary["trades"] == 5

    analysis = AnalysisSettings.from_overrides(scripted_job().analysis_settings)
    run = RunRow(
        1,
        ALICE,
        BacktestStatus.RUNNING,
        BINANCE.key,
        BYBIT.key,
        date(2024, 3, 1),
        date(2024, 4, 1),
        10_000,
        analysis.model_dump(mode="json"),
        scripted_job().user_settings,
        "test",
        1,
        1,
        1,
        None,
        None,
        T0,
        T0,
        T0,
        None,
    )
    report = build_report(run=run, trades=out.trades, scenarios=[], chunks=[], settings=analysis)
    everything = report["plans"]["all"]
    assert (everything["plans"], everything["wins"], everything["losses"]) == (5, 1, 2)
    assert (everything["expired"], everything["missed"]) == (1, 1)
    assert everything["expectancy_r"] == pytest.approx((rr - 2) / 5)


START = datetime(2025, 1, 6, tzinfo=UTC)


def synthetic_store() -> MemoryCandleStore:
    wave = generate(
        SyntheticSpec(
            timeframe=Timeframe.H1, bars=150, depth=2, start_price=20_000, size=0.1, seed=1
        )
    )
    minutes = minutes_of_bars(wave.bars, Timeframe.H1)
    store = MemoryCandleStore()
    store.upsert(BINANCE.id, Timeframe.M1, minutes)
    store.upsert(BYBIT.id, Timeframe.M1, shifted(minutes, 10))
    store.upsert(BINANCE.id, Timeframe.H1, wave.bars)
    return store


def pipeline_job(record_end: datetime, *, runout_days: int = 2) -> ChunkJob:
    return job(
        record_start=START + timedelta(days=1),
        record_end=record_end,
        warmup_days=2,
        runout_days=runout_days,
        analysis={
            "data": {"analysis_lookback_bars": 500},
            "waves": {"beam_width": 20},
        },
        min_relative_confidence=0,
        min_reward_to_risk=0.5,
    )


END = START + timedelta(days=4)


@dataclasses.dataclass
class Run:
    output: ChunkOutput
    replay: ReplayOutput
    context: ReplayContext


@pytest.fixture(scope="module")
def real() -> Run:
    """One replay of the synthetic market through the real steps, with the database refused."""

    def boom(*_: object) -> None:
        raise AssertionError("the replay used the database")

    contexts: list[ReplayContext] = []
    replays: list[ReplayOutput] = []

    def factory(ctx: ReplayContext) -> list[Step]:
        contexts.append(ctx)
        return replay_steps(ctx)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(swellchart.db, "get_pool", boom)
        patch.setattr(swellchart.data.history, "history_from_env", boom)
        original = replay_module.replay_chunk

        def spy(*args: Any, **kw: Any) -> ReplayOutput:
            replays.append(original(*args, **kw))
            return replays[-1]

        patch.setattr(replay_module, "replay_chunk", spy)
        out = run_chunk(pipeline_job(END), sources(synthetic_store()), steps_factory=factory)
    return Run(out, replays[0], contexts[0])


def test_the_real_pipeline_replays_a_synthetic_impulse(real: Run) -> None:
    record = pipeline_job(END).chunk
    out = real.output
    assert out.summary["searched"] > 0
    assert out.scenarios
    assert all(record.record_start <= s.shown_at for s in out.scenarios)
    assert out.trades
    for r in out.trades:
        t = r.trade
        assert record.record_start <= t.made_at < record.record_end
        assert t.made_at.minute == 0
        assert t.window_end >= t.made_at
        if t.side is Side.LONG:
            assert t.stop < t.entry < t.target
        else:
            assert t.target < t.entry < t.stop
        assert (r.outcome in ("target", "stop", "open")) == (r.filled_at is not None)
        assert (r.outcome in ("target", "stop")) == (r.r is not None)
    # Isolation: the replay planned only for the run's user.
    assert set(real.context.plans.user_ids) <= {ALICE}
    assert {p.user_id for p in real.context.plans.plans.values()} == {ALICE}


def comparable(out: ReplayOutput) -> tuple[Any, ...]:
    stats = dataclasses.replace(out.stats, seconds=0, peak_rss_mb=0)
    return out.plans, out.scenarios, stats


def test_the_replay_is_deterministic(real: Run) -> None:
    again = replay_chunk(pipeline_job(END), sources(synthetic_store()))
    assert comparable(again) == comparable(real.replay)


def made_by(out: ReplayOutput, t: datetime) -> tuple[Any, ...]:
    plans = [(p.id, p.draft, p.status, p.status_changed_at) for p in out.plans]
    counts = [
        (s.scenario_id, s.created_at, s.shown_at, s.confidence, s.best_rank)
        for s in out.scenarios
        if s.shown_at <= t
    ]
    return plans, counts


def test_no_look_ahead() -> None:
    cut = START + timedelta(days=3)
    full = synthetic_store()
    truncated = synthetic_store()
    for key, frame in list(truncated.bars.items()):
        truncated.bars[key] = frame.filter(pl.col("ts_open") < cut)
    crashed = synthetic_store()
    for key, frame in list(crashed.bars.items()):
        # Everything after the cut mirrored around the price there: a different future.
        pivot = float(frame.filter(pl.col("ts_open") < cut)["c"][-1])
        after = pl.col("ts_open") >= cut
        crashed.bars[key] = frame.with_columns(
            o=pl.when(after).then(2 * pivot - pl.col("o")).otherwise(pl.col("o")),
            h=pl.when(after).then(2 * pivot - pl.col("l")).otherwise(pl.col("h")),
            l=pl.when(after).then(2 * pivot - pl.col("h")).otherwise(pl.col("l")),
            c=pl.when(after).then(2 * pivot - pl.col("c")).otherwise(pl.col("c")),
        )
    # The gap ledger and the funding history also hold the future in the full data.
    price = float(full.frame(BINANCE, Timeframe.H1).filter(pl.col("ts_open") < cut)["c"][-1])

    def fvg(gap_id: int, formed: datetime, filled: datetime | None) -> RawGap:
        return RawGap(
            gap_id,
            BINANCE.id,
            GapKind.FVG,
            GapTier.PRIMARY,
            Timeframe.H1,
            formed,
            filled,
            price * 0.97,
            price * 0.969,
            price * 0.971,
        )

    known = [fvg(1, cut - timedelta(days=2), None)]
    later = [fvg(1, cut - timedelta(days=2), cut + H), fvg(2, cut + H, None)]
    early = [FundingRate(cut - timedelta(hours=h), 0.0001) for h in (16, 8)]
    worlds = [
        sources(full, gaps=later, funding={BYBIT.id: [*early, FundingRate(cut + 8 * H, 0.05)]}),
        sources(truncated, gaps=known, funding={BYBIT.id: early}),
        sources(crashed, gaps=later, funding={BYBIT.id: [*early, FundingRate(cut + 8 * H, -0.05)]}),
    ]
    job_ = pipeline_job(cut, runout_days=0)
    runs = [replay_chunk(job_, world) for world in worlds]
    reference = made_by(runs[0], cut)
    assert reference[0], "the run makes plans before the cut"
    assert made_by(runs[1], cut) == reference
    assert made_by(runs[2], cut) == reference


def test_replay_covers_every_pipeline_step(monkeypatch: pytest.MonkeyPatch) -> None:
    assert [s.name for s in pipeline.STEPS] == ["data", "fvgs", "swings", "waves", "plans"]
    seen: list[list[Step]] = []

    def factory(ctx: ReplayContext) -> list[Step]:
        steps = replay_steps(ctx)
        seen.append(steps)
        monkeypatch.setattr(pipeline, "STEPS", [*pipeline.STEPS, _Alerts()])
        with pytest.raises(UnknownStepError, match="alerts"):
            replay_steps(ctx)
        monkeypatch.undo()
        return []

    replay_chunk(scripted_job(), scripted_market(), steps_factory=factory)
    assert [type(s) for s in seen[0]] == [LoadBars, DetectSwings, SearchWaves, PlanTrades]


class _Alerts:
    name = "alerts"

    def __call__(self, bar: object) -> None:
        return None


def test_another_users_settings_fail_the_chunk() -> None:
    def factory(ctx: ReplayContext) -> list[Step]:
        wrong = dataclasses.replace(
            ctx, user_settings=FixedUserSettings(uuid.uuid4(), ctx.job.user_settings)
        )
        return replay_steps(wrong)

    with pytest.raises(RuntimeError) as failed:
        replay_chunk(pipeline_job(END), sources(synthetic_store()), steps_factory=factory)
    assert isinstance(failed.value.__cause__, PlanStepError)


def test_the_memory_guard_fails_the_chunk() -> None:
    with pytest.raises(ChunkMemoryError):
        replay_chunk(
            scripted_job(),
            scripted_market(),
            guard=MemoryGuard(100, rss_mb=lambda: 101),
            steps_factory=scripted_steps({}),
        )


def test_bar_durations_are_whole_minutes() -> None:
    assert all(d.total_seconds() % 60 == 0 for d in DURATION.values())
