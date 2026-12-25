"""One yearly chunk: history replayed through the live pipeline's own steps (spec: Walk-forward
replay), then every plan it made simulated on later 1m bars.

The steps run in `pipeline.STEPS` order on every closed bar, oldest first, with in-memory stores
and a market reader that shows only what had closed by then. The FVG step is left out: it writes
the shared ledger; the waves step still sees its gaps, filtered as of each bar. Nothing is written
to a live table.
"""

from __future__ import annotations

import dataclasses
import logging
import resource
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl

from swellchart import pipeline
from swellchart.account.store import NoAccount
from swellchart.backtest.adapters import (
    FixedUserSettings,
    GapTimeline,
    ReplayGaps,
    ReplayNestReader,
    ReplayPerps,
    ReplayPivotStore,
    ReplayScenarioStore,
    frozen_clock,
)
from swellchart.backtest.chunks import bar_closes
from swellchart.backtest.coverage import (
    HOLE_MARGIN,
    MinuteCount,
    SeriesMinutes,
    count_minutes,
    long_holes,
    months_in,
)
from swellchart.backtest.market import ReplayMarket
from swellchart.backtest.model import (
    ChunkJob,
    ChunkOutput,
    ReplayOutput,
    ReplayStats,
    ScenarioOutcome,
)
from swellchart.backtest.simulate import Costs, FundingModel, planned_trades, simulate
from swellchart.backtest.sources import ReplaySources
from swellchart.calibration.features import FeatureRecorder
from swellchart.data.frame import Instrument
from swellchart.data.perps import DEFAULT_PERP_SPECS
from swellchart.data.step import BarData, LoadBars
from swellchart.data.timeframes import DURATION, ORDER
from swellchart.domain import (
    CountResolution,
    Direction,
    InstrumentKind,
    InvalidationTrigger,
    ScenarioEnd,
    ScenarioEventType,
    Timeframe,
)
from swellchart.gaps.session_gaps import spot_key_for
from swellchart.pipeline import BarClose, Step, run_bar_close
from swellchart.planner.plans import BASIS_WINDOW, perp_basis
from swellchart.planner.setups import SetupKey, setup_key
from swellchart.planner.step import PlanResult, PlanTrades
from swellchart.planner.store import MemoryPlanStore
from swellchart.settings import AnalysisSettings, UserSettings
from swellchart.swings.step import DetectSwings
from swellchart.waves.lifecycle import final_state, target_reached
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.step import SearchWaves, WaveResult
from swellchart.waves.store import ScenarioStore

log = logging.getLogger(__name__)

# (fraction of this chunk done, 0 to 1; the bar it is at)
ProgressFn = Callable[[float, datetime], None]


@dataclass(frozen=True, slots=True)
class ReplayContext:
    job: ChunkJob
    settings: AnalysisSettings
    user: UserSettings
    wave: Instrument
    perp: Instrument
    cme: tuple[Instrument, ...]
    market: ReplayMarket
    pivots: ReplayPivotStore
    scenarios: ReplayScenarioStore
    plans: MemoryPlanStore
    timeline: GapTimeline
    nest: ReplayNestReader
    gaps: ReplayGaps
    perps: ReplayPerps
    user_settings: FixedUserSettings


class UnknownStepError(RuntimeError):
    """The pipeline has a step the replay has not decided about."""


class ChunkMemoryError(RuntimeError):
    """A chunk's process grew past its budget: it fails cleanly instead of being OOM-killed."""


def replay_steps(ctx: ReplayContext) -> list[Step]:
    """The pipeline's steps, with in-memory stores and readers, in `pipeline.STEPS` order."""
    out: list[Step] = []
    for step in pipeline.STEPS:
        match step.name:
            case "data":
                out.append(LoadBars(ctx.market))
            case "fvgs":
                continue  # writes the shared ledger; the replay reads the ledger instead
            case "swings":
                out.append(DetectSwings(ctx.pivots, ctx.market))
            case "waves":
                out.append(SearchWaves(ctx.scenarios, clock=frozen_clock, nest=ctx.nest))
            case "plans":
                out.append(
                    PlanTrades(
                        ctx.plans,
                        ctx.scenarios,
                        ctx.market,
                        ctx.perps,
                        ctx.user_settings,
                        ctx.gaps,
                        ctx.nest,
                        account=NoAccount(),
                    )
                )
            case name:
                raise UnknownStepError(f"the backtester does not know the pipeline step {name!r}")
    return out


def peak_rss_mb() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024  # Linux reports KB


class MemoryGuard:
    def __init__(self, max_mb: int, rss_mb: Callable[[], int] = peak_rss_mb) -> None:
        self._max = max_mb
        self._rss = rss_mb

    def check(self) -> int:
        used = self._rss()
        if used > self._max:
            raise ChunkMemoryError(f"used more than {self._max} MB ({used} MB)")
        return used


@dataclass
class _Tracked:
    snapshot: Snapshot  # as created
    created_at: datetime
    confidence: float
    best_rank: int
    shown_at: datetime | None = None
    target_hit_at: datetime | None = None
    invalidated_at: datetime | None = None
    completed_at: datetime | None = None
    ended: ScenarioEnd | None = None
    ended_at: datetime | None = None
    open_target: bool = False  # set with `shown_at`
    left_at: datetime | None = None  # first bar it was missing from the stored set, if still
    last: Snapshot | None = None  # the latest one while it was stored
    resolution: CountResolution | None = None  # set from `shown_at` on, with an open target
    resolved_at: datetime | None = None
    resolved_away: bool | None = None
    # Stored as finished, or in a later wave, while its open target was undecided (#104): `last`
    # stays the latest snapshot of the wave it was shown in, and price is judged against it.
    moved_on: bool = False

    def resolve(self, how: CountResolution, at: datetime, *, away: bool) -> None:
        """The first decision stands."""
        if self.resolution is CountResolution.UNRESOLVED:
            self.resolution, self.resolved_at, self.resolved_away = how, at, away


def _within_reach(s: Snapshot, high: float, low: float) -> bool:
    """A bar that stays short of the level and of the first target can decide nothing, so the
    engine's own rules need not be asked."""
    level = s.invalidation
    broke = low <= level.price if level.side == "below" else high >= level.price
    if broke:
        return True
    if not (s.in_progress and s.targets):
        return False
    count = s.count()
    zone = s.targets[min(s.targets_hit, len(s.targets) - 1)]
    up = count.wave_direction(count.waves) is Direction.UP
    return high >= zone.low if up else low <= zone.high


def _follow(
    s: Snapshot, bar: pl.DataFrame, trigger: InvalidationTrigger, as_of: datetime
) -> CountResolution | None:
    """What one bar decides about a count that left the stored set, against the levels and
    targets it last had, by the engine's own rules. Both at once: broken."""
    if final_state(s, bar, trigger, as_of) is not None:
        return CountResolution.BROKEN
    # A correction's zones are not the open target the count was shown with (#104).
    return CountResolution.TARGET if s.in_progress and target_reached(s, bar) else None


class ScenarioTracker:
    """Follows the counts created in the record range through the waves step's results, and past
    them: a count that left the stored set is checked against price until something decides it."""

    def __init__(
        self, record_start: datetime, record_end: datetime, shown: int, *, move_on: bool = False
    ) -> None:
        self._move_on = move_on  # counts move on when their wave has ended (#104)
        self._start = record_start
        self._end = record_end
        self._shown = shown
        self.records: dict[str, _Tracked] = {}
        self._seen: dict[Timeframe, datetime] = {}  # the last close observed

    def observe(
        self,
        waves: WaveResult | None,
        store: ScenarioStore,
        bars: pl.DataFrame,
        trigger: InvalidationTrigger,
    ) -> list[str]:
        """`bars`: the timeframe's closed bars up to now. Returns the counts first shown on this
        bar that could still reach a target."""
        if waves is None or waves.ran == "skipped":
            return []
        first_shown: list[str] = []
        tf = waves.timeframe
        since = self._seen.get(tf)
        self._seen[tf] = waves.as_of
        present = {s.id: s for s in waves.scenarios}
        if self._move_on:
            for sid, r in self.records.items():
                found = present.get(sid)
                if found is None or r.resolution is not CountResolution.UNRESOLVED:
                    continue
                # Finished, or on to a later wave: either way no longer the wave it was shown in.
                if not found.in_progress or (
                    r.last is not None and len(found.points) > len(r.last.points)
                ):
                    r.moved_on = True
        # A count already away is judged by the bars before by anything the engine says of it now:
        # it says it at a search, which may be later than the bar that decided it.
        self._follow_departed(
            waves, bars, trigger, since, lambda sid, r: r.left_at is not None or r.moved_on
        )
        # Breaks before targets: a count with both on one bar is broken.
        for e in sorted(waves.events, key=lambda e: e.type is ScenarioEventType.TARGET_HIT):
            record = self.records.get(e.scenario_id)
            match e.type:
                case ScenarioEventType.CREATED if self._start <= e.ts < self._end:
                    snap = store.get(e.scenario_id)
                    if snap is not None:
                        self.records[snap.id] = _Tracked(
                            snap, e.ts, snap.relative_confidence, snap.rank or 1 << 30, last=snap
                        )
                case ScenarioEventType.TARGET_HIT if record is not None and not e.payload.get(
                    "correction"
                ):
                    record.target_hit_at = record.target_hit_at or e.ts
                    self._decide(record, CountResolution.TARGET, e.ts)
                case ScenarioEventType.INVALIDATED if record is not None:
                    record.ended, record.ended_at = ScenarioEnd.INVALIDATED, e.ts
                    record.invalidated_at = e.ts
                    self._decide(record, CountResolution.BROKEN, e.ts)
                case ScenarioEventType.SUPERSEDED if record is not None:
                    record.ended, record.ended_at = ScenarioEnd.SUPERSEDED, e.ts
                    self._decide(record, CountResolution.BROKEN, e.ts)
                case ScenarioEventType.COMPLETED if record is not None:
                    record.completed_at = record.completed_at or e.ts
        # The counts that left just now, after the events: one that ended while stored is resolved.
        self._follow_departed(
            waves,
            bars,
            trigger,
            since,
            lambda sid, r: r.left_at is None and not r.moved_on and sid not in present,
        )
        for sid, record in self.records.items():
            if record.snapshot.timeframe is not waves.timeframe:
                continue
            found = present.get(sid)
            if found is None:
                record.left_at = record.left_at or waves.as_of
                continue
            record.left_at = None
            if not record.moved_on:
                record.last = found
            if found.rank is not None:
                record.best_rank = min(record.best_rank, found.rank)
                if found.rank <= self._shown and record.shown_at is None:
                    record.shown_at = waves.as_of
                    record.confidence = found.relative_confidence
                    record.open_target = (
                        found.in_progress and bool(found.targets) and found.targets_hit == 0
                    )
                    if record.open_target:
                        record.resolution = CountResolution.UNRESOLVED
                        first_shown.append(sid)
        return first_shown

    @staticmethod
    def _decide(record: _Tracked, how: CountResolution, at: datetime) -> None:
        """What an event says of the count. Once it has moved on, the event speaks of later
        levels, so only price against those of the wave it was shown in decides."""
        if not record.moved_on:
            record.resolve(how, at, away=record.left_at is not None)

    def _follow_departed(
        self,
        waves: WaveResult,
        bars: pl.DataFrame,
        trigger: InvalidationTrigger,
        since: datetime | None,
        departed: Callable[[str, _Tracked], bool],
    ) -> None:
        """Checks each undecided count that is away from the stored set, or has moved on, against
        the bars that closed since the last look, one at a time: it resolves at the close of the
        bar that decided it. A count coming back now was away until now, so its newest bar is
        looked at too: its answer must not depend on whether it came back."""
        tf = waves.timeframe
        away = [
            r
            for sid, r in self.records.items()
            if r.resolution is CountResolution.UNRESOLVED
            and r.snapshot.timeframe is tf
            and departed(sid, r)
        ]
        if not away or since is None:
            return
        present = {s.id for s in waves.scenarios}
        new = bars.filter(pl.col("ts_open") + DURATION[tf] > since)
        for i, (ts, high, low) in enumerate(new.select("ts_open", "h", "l").iter_rows()):
            for record in away:
                last = record.last
                if record.resolution is not CountResolution.UNRESOLVED or last is None:
                    continue
                if _within_reach(last, high, low):
                    how = _follow(last, new.slice(i, 1), trigger, waves.as_of)
                    if how is not None:
                        gone = record.left_at is not None or last.id not in present
                        record.resolve(how, ts + DURATION[tf], away=gone)

    def outcomes(self, final_current_ids: set[str]) -> tuple[ScenarioOutcome, ...]:
        """The counts that were ever in the shown set, by (created_at, id)."""
        out = []
        for sid, r in sorted(self.records.items(), key=lambda kv: (kv[1].created_at, kv[0])):
            if r.shown_at is None:
                continue
            open_ = sid in final_current_ids and r.ended is None
            ended, ended_at = r.ended, r.ended_at
            if not open_ and ended is None and r.left_at is not None:
                ended, ended_at = ScenarioEnd.DROPPED, r.left_at
            s = r.snapshot
            out.append(
                ScenarioOutcome(
                    sid,
                    s.timeframe,
                    s.degree,
                    s.pattern,
                    s.direction,
                    r.created_at,
                    r.shown_at,
                    r.confidence,
                    r.best_rank,
                    r.target_hit_at,
                    r.invalidated_at,
                    r.completed_at,
                    ended,
                    ended_at,
                    open_,
                    r.open_target,
                    r.resolution,
                    r.resolved_at,
                    r.resolved_away,
                )
            )
        return tuple(out)


class SetupTracker:
    """What became of each setup first detected in the record range, one per count, setup type and
    entry kind. It sees every bar: one already detected in the warm-up belongs to the chunk before,
    and one first detected in the run-out to the chunk after."""

    def __init__(self, record_start: datetime, record_end: datetime) -> None:
        self._start = record_start
        self._end = record_end
        self._seen: set[SetupKey] = set()
        self._latest: dict[SetupKey, str | None] = {}  # why it was last refused, if it was

    def observe(self, result: PlanResult) -> None:
        refused = {setup_key(s.setup): s.reason for s in result.refused}
        for setup in result.setups:
            key = setup_key(setup)
            if key not in self._seen:
                self._seen.add(key)
                if self._start <= result.as_of < self._end:
                    self._latest[key] = None
            if key in self._latest:
                self._latest[key] = refused.get(key)

    def counts(self, planned: set[SetupKey]) -> dict[str, int]:
        """By outcome: `planned`, else the latest refusal, else `same_trade`."""
        found = Counter(
            "planned" if key in planned else reason or "same_trade"
            for key, reason in self._latest.items()
        )
        return dict(sorted(found.items()))


def _context(job: ChunkJob, sources: ReplaySources) -> tuple[ReplayContext, datetime]:
    """The chunk's stores and readers, and where its replay ends."""
    # Merging over the defaults tolerates settings added since the run was queued.
    settings = AnalysisSettings.from_overrides(job.analysis_settings)
    user = UserSettings.from_overrides(job.user_settings)
    by_key = {i.key: i for i in sources.instruments()}
    wave = by_key.get(job.instrument)
    perp = by_key.get(job.plan_instrument)
    if wave is None or perp is None:
        raise LookupError(f"unknown instrument {job.instrument!r} or {job.plan_instrument!r}")
    cme = tuple(
        i
        for i in by_key.values()
        if i.kind is InstrumentKind.CONTINUOUS and spot_key_for(i, settings) == wave.key
    )
    chunk = job.chunk
    end_guess = chunk.record_end + timedelta(days=settings.backtest.runout_days)
    market = ReplayMarket.load(
        sources, settings, wave, perp, cme, minute_start=chunk.warmup_start, end=end_guess
    )
    smallest: Timeframe = min(settings.data.timeframes, key=ORDER.index)
    frame = market.frame(wave.id, smallest)
    data_end = chunk.warmup_start if frame.is_empty() else frame["ts_open"][-1] + DURATION[smallest]
    replay_end = min(end_guess, data_end)

    timeline = GapTimeline(
        sources.gaps.raw_gaps(
            wave.id,
            [c.id for c in cme],
            settings.gaps.fvg_timeframes,
            chunk.warmup_start,
            replay_end,
        )
    )
    spec = DEFAULT_PERP_SPECS[perp.key]
    funding = sources.funding(
        perp,
        chunk.warmup_start - timedelta(days=1),
        replay_end + timedelta(days=settings.backtest.max_holding_days),
    )
    scenarios = ReplayScenarioStore()
    ctx = ReplayContext(
        job=job,
        settings=settings,
        user=user,
        wave=wave,
        perp=perp,
        cme=cme,
        market=market,
        pivots=ReplayPivotStore(),
        scenarios=scenarios,
        plans=MemoryPlanStore(follows={(job.user_id, wave.id)}),
        timeline=timeline,
        nest=ReplayNestReader(scenarios, market, timeline, cme),
        gaps=ReplayGaps(timeline),
        perps=ReplayPerps(
            perp.key, sources.risk_tiers(perp), funding, spec.funding_interval_hours, market
        ),
        user_settings=FixedUserSettings(job.user_id, job.user_settings),
    )
    return ctx, replay_end


_HISTORY_START = datetime(2000, 1, 1, tzinfo=UTC)


def _has_basis(ctx: ReplayContext, as_of: datetime) -> bool:
    """Whether the planner found a perpetual-to-spot basis at this close (its own rule)."""
    perp, spot = (
        ctx.market.read_candles(i, Timeframe.M1, start=as_of - BASIS_WINDOW, end=as_of, limit=60)
        for i in (ctx.perp.id, ctx.wave.id)
    )
    return perp_basis(perp, spot) is not None


def _count_minutes(ctx: ReplayContext, sources: ReplaySources) -> MinuteCount:
    """The 1m data of the chunk's record range, from the months the replay loaded."""
    lo, hi = ctx.job.chunk.record_start, ctx.job.chunk.record_end
    lasts = [sources.last_minute(i) for i in (ctx.wave, ctx.perp)]
    until = max((t for t in lasts if t is not None), default=None)
    months = months_in(lo, hi if until is None else max(lo, min(hi, until)))
    wave, perp = (
        SeriesMinutes(
            sources.hours(i), sources.first_minute(i), ctx.market.stored_opens(i.id, months)
        )
        for i in (ctx.wave, ctx.perp)
    )
    return count_minutes(wave, perp, lo, hi, until)


def replay_chunk(
    job: ChunkJob,
    sources: ReplaySources,
    *,
    progress: ProgressFn | None = None,
    guard: MemoryGuard | None = None,
    steps_factory: Callable[[ReplayContext], list[Step]] = replay_steps,
    checkpoint: Callable[[], None] | None = None,
) -> ReplayOutput:
    started = time.perf_counter()
    guard = guard or MemoryGuard(job.max_rss_mb)
    ctx, replay_end = _context(job, sources)
    settings, chunk = ctx.settings, job.chunk
    steps = steps_factory(ctx)
    tracker = ScenarioTracker(
        chunk.record_start,
        chunk.record_end,
        settings.waves.shown_per_timeframe,
        move_on=settings.waves.move_on_retrace > 0,
    )
    closes = bar_closes(
        ctx.market, ctx.wave.id, settings.data.timeframes, chunk.warmup_start, replay_end
    )
    recorder = FeatureRecorder() if job.features else None
    setups = SetupTracker(chunk.record_start, chunk.record_end)
    ran = {"searched": 0, "tracked": 0, "skipped": 0}
    month = (closes[0][0].year, closes[0][0].month) if closes else None
    recorded = without_basis = 0
    for as_of, tf in closes:
        if checkpoint is not None:
            checkpoint()  # raises when the run was cancelled
        ctx.market.advance(as_of)
        planned = len(ctx.plans.plans)
        try:
            bar = run_bar_close(BarClose(ctx.wave.key, tf, as_of, settings), steps)
        except Exception as exc:
            raise RuntimeError(f"replay {ctx.wave.key} {tf.value} as of {as_of}: {exc}") from exc
        if chunk.record_start <= as_of < chunk.record_end:
            recorded += 1
            without_basis += not _has_basis(ctx, as_of)
        if isinstance(made_now := bar.results.get("plans"), PlanResult):
            setups.observe(made_now)
        waves = bar.results.get("waves")
        if isinstance(waves, WaveResult):
            ran[waves.ran] += 1
            data = bar.results["data"]
            assert isinstance(data, BarData)  # noqa: S101
            first_shown = tracker.observe(
                waves, ctx.scenarios, data.bars, settings.waves.invalidation_trigger
            )
            if recorder is not None and waves.ran != "skipped":
                made = list(ctx.plans.plans.values())[planned:]
                recorder.observe(
                    waves,
                    first_shown,
                    [p for p in made if chunk.record_start <= p.draft.as_of < chunk.record_end],
                )
        if (as_of.year, as_of.month) != month:
            month = (as_of.year, as_of.month)
            ctx.scenarios.compact(as_of)
            ctx.pivots.prune(as_of, settings.data.analysis_lookback_bars)
            ctx.plans.user_ids.clear()
            ctx.plans.events.clear()
            guard.check()
            if progress is not None:
                done = (as_of - chunk.warmup_start) / (replay_end - chunk.warmup_start)
                progress(0.9 * min(max(done, 0.0), 1.0), as_of)
    peak = guard.check()

    plans = tuple(
        p
        for _, p in sorted(ctx.plans.plans.items())
        if chunk.record_start <= p.draft.as_of < chunk.record_end
    )
    current = ctx.scenarios.list_current(ctx.wave.id, ctx.wave.key, settings.data.timeframes)
    minutes = _count_minutes(ctx, sources)
    stats = ReplayStats(
        bar_closes=len(closes),
        searched=ran["searched"],
        tracked=ran["tracked"],
        skipped=ran["skipped"],
        plans_made=len(ctx.plans.plans),
        scenarios_created=len(tracker.records),
        seconds=round(time.perf_counter() - started, 2),
        peak_rss_mb=peak,
        replay_end=replay_end,
        perp_first_minute=sources.first_minute(ctx.perp),
        closes_recorded=recorded,
        closes_without_basis=without_basis,
        covered_days=minutes.covered_days,
        missing_minutes={
            ctx.wave.key: minutes.missing_wave,
            ctx.perp.key: minutes.missing_perp,
        },
        setups=setups.counts(
            {
                (p.draft.scenario.id, p.draft.setup_type, p.draft.entry.kind)
                for p in ctx.plans.plans.values()
            }
        ),
    )
    log.info("replayed %s %d: %s", ctx.wave.key, chunk.year, stats)
    features = None if recorder is None else recorder.finish()
    return ReplayOutput(plans, tracker.outcomes({s.id for s in current}), stats, features)


def _plan_minutes(
    sources: ReplaySources, wave: Instrument, perp: Instrument, proxy_until: datetime | None
) -> Callable[[datetime, datetime], Iterator[pl.DataFrame]]:
    """The perpetual's 1m bars, the wave series' standing in before its history (as the replay's
    market does)."""

    def months(start: datetime, end: datetime) -> Iterator[pl.DataFrame]:
        if proxy_until is None:
            yield from sources.minute_months(wave, start, end)
            return
        if start < proxy_until:
            yield from sources.minute_months(wave, start, min(end, proxy_until))
        if end > proxy_until:
            yield from sources.minute_months(perp, max(start, proxy_until), end)

    return months


def _summary(stats: ReplayStats) -> dict[str, Any]:
    out = dataclasses.asdict(stats)
    out["replay_end"] = stats.replay_end.isoformat()
    first = stats.perp_first_minute
    out["perp_first_minute"] = first.isoformat() if first is not None else None
    return out


def run_chunk(
    job: ChunkJob,
    sources: ReplaySources,
    *,
    progress: ProgressFn | None = None,
    guard: MemoryGuard | None = None,
    steps_factory: Callable[[ReplayContext], list[Step]] = replay_steps,
    checkpoint: Callable[[], None] | None = None,
) -> ChunkOutput:
    """`replay_chunk`, then every recorded plan simulated."""
    output = replay_chunk(
        job,
        sources,
        progress=progress,
        guard=guard,
        steps_factory=steps_factory,
        checkpoint=checkpoint,
    )
    if checkpoint is not None:
        checkpoint()
    settings = AnalysisSettings.from_overrides(job.analysis_settings)
    user = UserSettings.from_overrides(job.user_settings)
    by_key = {i.key: i for i in sources.instruments()}
    wave, perp = by_key[job.instrument], by_key[job.plan_instrument]
    proxy_until = output.stats.perp_first_minute
    trades = planned_trades(output.plans, proxy_until)
    spec = DEFAULT_PERP_SPECS[perp.key]
    funding = FundingModel((), spec.baseline_funding_rate, spec.funding_interval_hours)
    results = []
    if trades:
        hours = sources.hours(wave if proxy_until is None else perp)
        first = min(t.made_at for t in trades)
        last = sources.last_minute(perp if proxy_until is not None else wave) or first
        end = last + timedelta(days=settings.backtest.max_holding_days)
        # The whole history, so a settlement missing from it is told from one before it began.
        rates = sources.funding(perp, _HISTORY_START, end)
        funding = dataclasses.replace(funding, rates=tuple(rates))
        # While an order waits, the analysed series has to be seen too: it cancels orders. Its
        # holes are looked for past both ends, and after its last bar.
        blind_start = first - HOLE_MARGIN
        blind_end = max(t.window_end for t in trades) + HOLE_MARGIN
        blind = long_holes(
            sources.minute_months(wave, blind_start, blind_end),
            blind_start,
            blind_end,
            sources.hours(wave),
        )
        results = simulate(
            trades,
            _plan_minutes(sources, wave, perp, proxy_until),
            Costs.of(user.risk),
            funding,
            max_holding=timedelta(days=settings.backtest.max_holding_days),
            data_end=last,
            hours=hours,
            blind=blind,
        )
    if progress is not None:
        progress(1.0, output.stats.replay_end)
    summary = {
        **_summary(output.stats),
        "trades": len(results),
        "proxy_trades": sum(1 for r in results if r.trade.proxy),
        "scenarios_recorded": len(output.scenarios),
        "feature_sets": 0 if output.features is None else output.features["set_id"].n_unique(),
        "feature_rows": 0 if output.features is None else output.features.height,
    }
    return ChunkOutput(tuple(results), output.scenarios, summary, output.features)
