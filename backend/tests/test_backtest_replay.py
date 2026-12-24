"""The replay through the real pipeline: known outcomes, no look-ahead, determinism, isolation."""

from __future__ import annotations

import dataclasses
import uuid
from collections import Counter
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
from swellchart.backtest.coverage import SeriesCoverage
from swellchart.backtest.metrics import build_report
from swellchart.backtest.model import ChunkJob, ChunkOutput, ReplayOutput, RunRow
from swellchart.backtest.replay import (
    ChunkMemoryError,
    MemoryGuard,
    ReplayContext,
    SetupTracker,
    UnknownStepError,
    replay_chunk,
    replay_steps,
    run_chunk,
)
from swellchart.backtest.sources import ReplaySources
from swellchart.calibration.observations import count_observations
from swellchart.calibration.rescore import ScoreRows, check_reproduces
from swellchart.data.step import LoadBars
from swellchart.data.timeframes import DURATION
from swellchart.domain import (
    BacktestStatus,
    EntryKind,
    GapKind,
    GapTier,
    Pattern,
    ScenarioEnd,
    SetupType,
    Side,
    Timeframe,
    TradeOutcome,
)
from swellchart.pipeline import BarClose, Step
from swellchart.planner.line import BreakLine, MovingEntry
from swellchart.planner.plans import Skip, net_reward_to_risk
from swellchart.planner.setups import Setup, setup_key
from swellchart.planner.step import PlanResult, PlanStepError, PlanTrades
from swellchart.settings import AnalysisSettings, UserSettings
from swellchart.swings.step import DetectSwings, SwingResult
from swellchart.waves.refs import RawGap
from swellchart.waves.step import SearchWaves, WaveResult
from swellchart.waves.synthetic import SyntheticSpec, TriangleShape, generate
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
from tests.plan_fakes import long_setup

T0 = datetime(2024, 3, 4, 9, 0, tzinfo=UTC)
H = timedelta(hours=1)
FLAT = (1050.0, 1050.0, 1050.0, 1050.0)


NO_DATA = (SeriesCoverage("wave", []), SeriesCoverage("perp", []))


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
        at(5): [one(5, "e", entry=880, stop=830, target=1100)],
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
    report = build_report(
        run=run, trades=out.trades, scenarios=[], chunks=[], settings=analysis, series=NO_DATA
    )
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


def test_the_replay_counts_what_became_of_each_setup(real: Run) -> None:
    setups = real.replay.stats.setups
    assert setups["planned"] > 0
    assert real.output.summary["setups"] == setups


def test_a_setup_counts_once_by_how_it_ended() -> None:
    setups = SetupTracker(T0, T0 + H)
    one, two, three = (long_setup(entry=e) for e in (103.0, 104.0, 105.0))
    two = dataclasses.replace(two, setup_type=SetupType.WAVE_5)
    three = dataclasses.replace(three, entry_kind=EntryKind.STOP)

    def bar(*refused: Skip) -> PlanResult:
        found = (one, two, three)
        return PlanResult(
            BINANCE.key, Timeframe.H1, T0, "planned", "planned", found, 1, 0, 0, 0, refused
        )

    setups.observe(bar(Skip(one, "confidence"), Skip(two, "opposing"), Skip(three, "no_basis")))
    setups.observe(bar(Skip(one, "reward_to_risk"), Skip(two, "reward_to_risk")))
    assert setups.counts(set()) == {"reward_to_risk": 2, "same_trade": 1}
    assert setups.counts({setup_key(one)}) == {
        "planned": 1,
        "reward_to_risk": 1,
        "same_trade": 1,
    }


def test_a_setup_belongs_to_the_range_it_was_first_detected_in() -> None:
    early, inside, after = (long_setup(entry=e) for e in (103.0, 104.0, 105.0))
    inside = dataclasses.replace(inside, setup_type=SetupType.WAVE_5)
    after = dataclasses.replace(after, entry_kind=EntryKind.STOP)
    setups = SetupTracker(T0, T0 + H)

    def bar(at: datetime, *refused: Skip, found: tuple[Setup, ...]) -> PlanResult:
        return PlanResult(
            BINANCE.key, Timeframe.H1, at, "planned", "planned", found, 1, 0, 0, 0, refused
        )

    setups.observe(bar(T0 - H, found=(early,)))  # the warm-up's: the chunk before counts it
    setups.observe(bar(T0, Skip(inside, "confidence"), found=(early, inside)))
    # Past the range it is still followed, and a new one is the next chunk's.
    setups.observe(bar(T0 + H, Skip(inside, "opposing"), found=(inside, after)))
    assert setups.counts(set()) == {"opposing": 1}


def test_a_split_range_counts_the_same_setups_as_the_whole() -> None:
    def counted(start: datetime, end: datetime, runout_days: int) -> dict[str, int]:
        # Every replay starts at the same warm-up, so both halves see what the whole run sees.
        chunk = job(
            record_start=start,
            record_end=end,
            warmup_days=(start - (START - timedelta(days=1))).days,
            runout_days=runout_days,
            analysis={"data": {"analysis_lookback_bars": 500}, "waves": {"beam_width": 20}},
            min_reward_to_risk=0.5,
        )
        return replay_chunk(chunk, sources(synthetic_store())).stats.setups

    first, mid = START + timedelta(days=1), START + timedelta(days=2)
    whole = counted(first, END, 2)
    halves = Counter(counted(first, mid, (END - mid).days + 2))
    halves.update(counted(mid, END, 2))
    assert sum(whole.values()) > 1
    assert dict(halves) == whole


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
    """All five timeframes with nesting and FVGs: everything after one moment is replaced, and
    nothing the steps produced up to it may change."""
    cut = LOOK_CUT
    worlds = [look_ahead_world(cut, crashed=False), look_ahead_world(cut, crashed=True)]
    assert worlds[0].gaps != worlds[1].gaps
    job_ = job(
        record_start=cut - timedelta(days=1),
        record_end=cut,
        warmup_days=1,
        timeframes=ALL_TIMEFRAMES,
        analysis={"data": {"analysis_lookback_bars": 200}, "waves": {"beam_width": 5}},
        min_relative_confidence=0,  # about look-ahead, not the limit: any count may plan
        min_reward_to_risk=0.5,
    )
    runs = []
    for world in worlds:
        seen: list[tuple[Any, ...]] = []
        out = replay_chunk(
            job_,
            sources(world.candles, gaps=world.gaps),
            steps_factory=recording(seen),
        )
        runs.append((seen, out))
    (seen, out), (seen_crashed, out_crashed) = runs
    assert {entry[0] for entry in seen} == {Timeframe(t) for t in ALL_TIMEFRAMES}
    searched = {e[0] for e in seen if e[2] == "searched" and e[4]}  # with counts
    assert {Timeframe.M15, Timeframe.H1, Timeframe.H4, Timeframe.D1} <= searched
    assert seen_crashed == seen
    assert made_by(out_crashed, cut) == made_by(out, cut)
    assert out.plans, "the run makes plans before the cut"


ALL_TIMEFRAMES = ("15m", "1h", "4h", "1d", "1w")
# A Monday, one hour in: the daily and the weekly bar both closed just before it.
LOOK_CUT = datetime(2025, 3, 3, 1, 0, tzinfo=UTC)


@dataclasses.dataclass
class World:
    candles: MemoryCandleStore
    gaps: list[RawGap]


def look_ahead_world(cut: datetime, *, crashed: bool) -> World:
    """Eight weeks of history and a day after `cut`, every timeframe built from the same minutes,
    and the FVGs of those bars. `crashed` mirrors every price after `cut` around the price there."""
    wave = generate(
        SyntheticSpec(
            timeframe=Timeframe.H1,
            bars=1500,
            depth=3,
            start_price=20_000,
            size=0.3,
            seed=3,
            path_noise=1.0,
            start=START,
        )
    )
    minutes = minutes_of_bars(wave.bars, Timeframe.H1)
    assert minutes["ts_open"][-1] > cut + timedelta(days=1)
    minutes = minutes.filter(pl.col("ts_open") < cut + timedelta(days=1))
    if crashed:
        pivot = float(minutes.filter(pl.col("ts_open") < cut)["c"][-1])
        after = pl.col("ts_open") >= cut

        def mirror(column: str, source: str) -> pl.Expr:
            flipped = 2 * pivot - pl.col(source)
            return pl.when(after).then(flipped).otherwise(pl.col(column)).alias(column)

        minutes = minutes.with_columns(
            mirror("o", "o"), mirror("h", "l"), mirror("l", "h"), mirror("c", "c")
        )
    candles = MemoryCandleStore()
    candles.upsert(BINANCE.id, Timeframe.M1, minutes)
    candles.upsert(BYBIT.id, Timeframe.M1, shifted(minutes, 10))
    gaps: list[RawGap] = []
    for name in ALL_TIMEFRAMES:
        tf = Timeframe(name)
        bars = bars_from_minutes(minutes, tf)
        candles.upsert(BINANCE.id, tf, bars)
        if tf is not Timeframe.W1:
            gaps += fvgs(bars, tf, first_id=ALL_TIMEFRAMES.index(name) * 100_000)
    return World(candles, gaps)


def fvgs(bars: pl.DataFrame, tf: Timeframe, *, first_id: int) -> list[RawGap]:
    """The bullish three-bar gaps of `bars`, with when price came back to each."""
    rows = bars.select("ts_open", "h", "l").rows()
    out: list[RawGap] = []
    for i in range(2, len(rows)):
        low, high = rows[i - 2][1], rows[i][2]
        if high <= low:
            continue
        back = next((t for t, _, lo in rows[i + 1 :] if lo <= low), None)
        out.append(
            RawGap(
                first_id + i,  # by the bar, so a different future cannot renumber the past
                BINANCE.id,
                GapKind.FVG,
                GapTier.PRIMARY,
                tf,
                rows[i][0] + DURATION[tf],
                None if back is None else back + DURATION[tf],
                low,
                low,
                high,
            )
        )
    return out


def recording(seen: list[tuple[Any, ...]]) -> Callable[[ReplayContext], list[Step]]:
    """The real steps, noting what the swings and waves steps gave at every close."""

    class Recorded:
        def __init__(self, step: Step) -> None:
            self.step, self.name = step, step.name

        def __call__(self, bar: BarClose) -> Any:
            out = self.step(bar)
            if isinstance(out, SwingResult):
                seen.append((bar.timeframe, bar.as_of, "swings", out.levels))
            elif isinstance(out, WaveResult):
                seen.append(
                    (bar.timeframe, bar.as_of, out.ran, out.reason, out.scenarios, out.events)
                )
            return out

    return lambda ctx: [Recorded(s) for s in replay_steps(ctx)]


def test_a_replay_never_reads_the_live_account(monkeypatch: pytest.MonkeyPatch) -> None:
    def never() -> Any:
        raise AssertionError("a backtest read the account")

    monkeypatch.setattr("swellchart.planner.step.get_account_store", never)
    out = run_chunk(pipeline_job(END), sources(synthetic_store()))
    assert out.trades  # the plans step ran and made plans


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


def without_minutes(market: ReplaySources, start: datetime, end: datetime, *ids: int) -> None:
    store = market.market
    assert isinstance(store, MemoryCandleStore)
    for instrument_id in ids:
        key = (instrument_id, Timeframe.M1)
        store.bars[key] = store.bars[key].filter(~pl.col("ts_open").is_between(start, end, "left"))


class Cancelled(Exception):  # noqa: N818
    pass


def test_the_replay_looks_for_a_cancellation_before_every_close() -> None:
    steps = scripted_steps(scripted_drafts())
    looks: list[int] = []
    out = replay_chunk(
        scripted_job(), scripted_market(), steps_factory=steps, checkpoint=lambda: looks.append(1)
    )
    assert len(looks) == out.stats.bar_closes

    def cancelled() -> None:
        looks.append(1)
        if len(looks) == 2:
            raise Cancelled

    looks.clear()
    with pytest.raises(Cancelled):
        replay_chunk(scripted_job(), scripted_market(), steps_factory=steps, checkpoint=cancelled)
    assert len(looks) == 2


def test_closes_without_a_price_basis_are_counted() -> None:
    steps = scripted_steps({})
    whole = replay_chunk(scripted_job(), scripted_market(), steps_factory=steps)
    assert (whole.stats.closes_recorded > 0, whole.stats.closes_without_basis) == (True, 0)
    market = scripted_market()
    without_minutes(market, T0 + 3 * H, T0 + 5 * H, BYBIT.id)
    holed = replay_chunk(scripted_job(), market, steps_factory=steps)
    assert holed.stats.closes_without_basis == 2  # the closes at 12:00 and 13:00 after T0 = 09:00


@pytest.mark.parametrize("missing", [(BINANCE.id, BYBIT.id), (BYBIT.id,), (BINANCE.id,)])
def test_a_long_hole_leaves_the_orders_it_hides_unknown(missing: tuple[int, ...]) -> None:
    market = scripted_market()
    without_minutes(market, T0 + 4 * H, T0 + 5 * H + timedelta(minutes=10), *missing)
    out = run_chunk(scripted_job(), market, steps_factory=scripted_steps(scripted_drafts()))
    # a, b and c were resolved before the hole; d and e waited through it.
    assert [r.outcome for r in out.trades] == [
        TradeOutcome.TARGET,
        TradeOutcome.STOP,
        TradeOutcome.STOP,
        TradeOutcome.UNKNOWN,
        TradeOutcome.UNKNOWN,
    ]


def test_a_chunk_counts_the_minutes_of_its_own_range() -> None:
    market = scripted_market()
    # Before the record range (T0+1h to T0+6h), then an hour of the perpetual inside it.
    without_minutes(market, T0 + timedelta(minutes=10), T0 + timedelta(minutes=50), BINANCE.id)
    without_minutes(market, T0 + 2 * H, T0 + 3 * H, BYBIT.id)
    out = run_chunk(scripted_job(), market, steps_factory=scripted_steps({}))
    assert out.summary["missing_minutes"] == {BINANCE.key: 0, BYBIT.key: 60}
    assert out.summary["covered_days"] == pytest.approx(4 / 24)


def only(made: int) -> dict[datetime, list[Any]]:
    """One order that is never touched, standing for an hour from T0 + `made` hours."""
    at = T0 + made * H
    return {at: [draft(at, entry=900, stop=850, target=1120, expires_at=at + H)]}


M = timedelta(minutes=1)


@pytest.mark.parametrize(
    ("made", "hole"),
    [
        (4, (T0 + 4 * H + 30 * M, T0 + 8 * H)),  # begins 30 minutes before the window ends
        (4, (T0 + 3 * H + 15 * M, T0 + 4 * H + 45 * M)),  # the plan is made 45 minutes into it
        (5, (T0 + 3 * H + 30 * M, T0 + 24 * H)),  # the analysed series stops for good
    ],
    ids=["past-the-last-window", "before-the-first-plan", "after-the-last-bar"],
)
def test_a_hole_that_crosses_an_end_of_the_years_plans_is_seen(
    made: int, hole: tuple[datetime, datetime]
) -> None:
    steps = scripted_steps(only(made))
    whole = run_chunk(scripted_job(), scripted_market(), steps_factory=steps)
    assert [r.outcome for r in whole.trades] == [TradeOutcome.EXPIRED]
    market = scripted_market()
    without_minutes(market, *hole, BINANCE.id)
    out = run_chunk(scripted_job(), market, steps_factory=steps)
    assert [r.outcome for r in out.trades] == [TradeOutcome.UNKNOWN]


def test_a_triangle_thrust_is_filled_at_the_level_of_its_bar() -> None:
    at = T0 + 4 * H
    # The B-D line falls 10 an hour: the order is at 1060 in the first bar and 1050 in the second,
    # where the flat perpetual reaches it (the spot series is 10 below).
    line = BreakLine("linear", True, at - 2 * H, 1069.9, at - H, 1059.9, 0.1, 100.0)
    d = draft(at, entry=1060, stop=950, target=1160, kind=EntryKind.STOP, expires_at=at + 3 * H)
    moving = MovingEntry(line, 0.1, 0.0005, 0.0002)
    d = dataclasses.replace(
        d,
        setup_type=SetupType.TRIANGLE_THRUST,
        entry=dataclasses.replace(d.entry, moving=moving),
    )
    out = run_chunk(scripted_job(), scripted_market(), steps_factory=scripted_steps({at: [d]}))
    (result,) = out.trades
    assert result.filled_at == at + H
    assert result.fill_price == pytest.approx(1050)
    assert result.trade.entry == 1060


def assert_reproduces(out: ReplayOutput, job_: ChunkJob) -> pl.DataFrame:
    """The scoring data holds every shown count with an open target and every recorded plan, and
    scoring it with the run's own weights gives the run's likelihoods."""
    frame = out.features
    assert frame is not None
    assert frame.height
    waves = AnalysisSettings.from_overrides(job_.analysis_settings).waves
    check_reproduces(ScoreRows.of(frame), waves)
    marked = frame.filter(pl.col("first_shown"))
    assert sorted(marked["scenario_id"]) == sorted(
        s.scenario_id for s in out.scenarios if s.open_target
    )
    by_id = {s.scenario_id: s for s in out.scenarios}
    for sid, confidence in marked.select("scenario_id", "confidence").iter_rows():
        assert confidence == pytest.approx(by_id[sid].confidence, abs=5e-4)
    planned = frame.explode("plan_ids").drop_nulls("plan_ids")
    assert sorted(planned["plan_ids"]) == [p.id for p in out.plans]
    return frame


def test_the_scoring_data_reproduces_the_replay(real: Run) -> None:
    job_ = dataclasses.replace(pipeline_job(END), features=True)
    out = replay_chunk(job_, sources(synthetic_store()))
    assert_reproduces(out, job_)
    # Recording changes nothing else.
    assert (out.plans, out.scenarios) == (real.replay.plans, real.replay.scenarios)
    assert real.replay.features is None
    assert {s.open_target for s in out.scenarios} >= {True}
    assert all(s.open_target is not None for s in out.scenarios)


def test_the_scoring_data_reproduces_nested_counts() -> None:
    """All five timeframes: parents' ranking and gap confluence are part of the stored scores."""
    world = look_ahead_world(LOOK_CUT, crashed=False)
    job_ = dataclasses.replace(
        job(
            record_start=LOOK_CUT - timedelta(days=7),
            record_end=LOOK_CUT,
            warmup_days=1,
            timeframes=ALL_TIMEFRAMES,
            analysis={"data": {"analysis_lookback_bars": 200}, "waves": {"beam_width": 5}},
            min_reward_to_risk=0.5,
        ),
        features=True,
    )
    out = replay_chunk(job_, sources(world.candles, gaps=world.gaps))
    frame = assert_reproduces(out, job_)
    assert frame["fit_with_parent"].drop_nulls().len() > 0


def test_the_scoring_data_reproduces_a_finished_triangle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Triangles are searched by default, and a finished one is scored on guidelines of its own."""
    wave = generate(
        SyntheticSpec(
            shape=TriangleShape(),
            timeframe=Timeframe.H1,
            bars=150,
            depth=1,
            start_price=20_000,
            size=0.1,
            seed=1,
            start=START,
        )
    )
    minutes = minutes_of_bars(wave.bars, Timeframe.H1)
    store = MemoryCandleStore()
    store.upsert(BINANCE.id, Timeframe.M1, minutes)
    store.upsert(BYBIT.id, Timeframe.M1, shifted(minutes, 10))
    store.upsert(BINANCE.id, Timeframe.H1, wave.bars)
    finished: set[str] = set()
    observe = replay_module.ScenarioTracker.observe

    def spy(self: Any, waves: WaveResult, *rest: Any) -> Any:
        finished.update(
            s.id
            for s in waves.scenarios
            if s.pattern is Pattern.CONTRACTING_TRIANGLE and len(s.points) == 6  # all of A to E
        )
        return observe(self, waves, *rest)

    monkeypatch.setattr(replay_module.ScenarioTracker, "observe", spy)
    job_ = dataclasses.replace(
        job(
            record_start=START + timedelta(days=1),
            record_end=wave.bars["ts_open"][-1] - timedelta(days=1),
            warmup_days=1,
            runout_days=1,
            analysis={"data": {"analysis_lookback_bars": 500}, "waves": {"beam_width": 20}},
            min_reward_to_risk=0.5,
        ),
        features=True,
    )
    out = replay_chunk(job_, sources(store))
    frame = assert_reproduces(out, job_)
    assert finished & set(frame["scenario_id"])


def test_a_replay_cut_off_at_any_time_gives_the_same_observations_up_to_it() -> None:
    """What a calibration counts as resolved by a time may not depend on what came after it, or a
    fit for 2018 to 2022 would see later years. The cuts fall just after counts leave the stored set
    that the longer replay sees come back."""
    world = look_ahead_world(LOOK_CUT, crashed=False)

    def replayed(end: datetime) -> ReplayOutput:
        job_ = job(
            record_start=LOOK_CUT - timedelta(days=7),
            record_end=end,
            warmup_days=1,
            runout_days=0,
            timeframes=("1h", "4h"),
            analysis={"data": {"analysis_lookback_bars": 200}, "waves": {"beam_width": 5}},
            min_reward_to_risk=0.5,
        )
        return replay_chunk(job_, sources(world.candles, gaps=world.gaps))

    def resolved_by(out: ReplayOutput, t: datetime) -> set[tuple[Any, ...]]:
        found, _ = count_observations(out.scenarios)
        return {
            (o.key, o.confidence, o.made_at, o.resolved_at, o.hit)
            for o in found
            if o.resolved_at <= t
        }

    full = replayed(LOOK_CUT)
    for cut in (datetime(2025, 2, 26, 23, tzinfo=UTC), datetime(2025, 2, 27, 16, tzinfo=UTC)):
        short = replayed(cut)
        just_left = [
            s
            for s in short.scenarios
            if s.ended is ScenarioEnd.DROPPED
            and s.ended_at is not None
            and s.ended_at >= cut - timedelta(hours=3)
        ]
        assert just_left, cut
        assert resolved_by(full, cut), cut
        assert resolved_by(short, cut) == resolved_by(full, cut), cut
