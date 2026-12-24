"""The pipeline's `plans` step: trade plans per user, after the shared steps (spec: Trade planner;
Users and access › Engine, alerts and copilot).

Shared once per bar: setup detection, the perpetual's basis, the ATR, the parent timeframe's counts
and #22's conflicts. Then, for each user who follows the analysed series or the perpetual, that
user's own settings filter, size and store their plans in one transaction. A user who has open
plans here but no longer follows (or whose stored settings no longer validate) is given the expiry
pass only, so their plans still expire and leave the portfolio guard. The follower query and the
open-plans query are the only reads across users.

Every read finishes (and returns its connection) before the next one starts, and each user's write
is one connection: the step never holds a connection while it asks for another. A user whose stored
settings fail validation is skipped; any other per-user failure is logged and the loop goes on, then
the step fails so the dispatcher retries the bar. Every write is idempotent.

Bar times are the bar's `as_of`; the clock only says how old the figures of a member's account are.
The perpetual's contract spec and funding quote are the stored live values, and so is the account
(a backtest supplies its own readers, and no account).
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal
from uuid import UUID

import polars as pl
from pydantic import ValidationError

from swellchart.account.live import read_live
from swellchart.account.risk import positions_usd
from swellchart.account.store import AccountReader, get_account_store
from swellchart.data.perps import (
    DEFAULT_PERP_SPECS,
    PerpReader,
    get_perp_reader,
    live_funding_rate,
    live_perp_spec,
)
from swellchart.data.step import BarData
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.db import UserSettingsStore, get_user_settings_store
from swellchart.domain import Timeframe
from swellchart.gaps.read_store import GapReader, get_gap_reader
from swellchart.planner.lifecycle import Advance, advance
from swellchart.planner.plans import (
    BASIS_WINDOW,
    PlanContext,
    PlanDraft,
    PlanWarning,
    Skip,
    atr_value,
    make_plan,
    perp_basis,
)
from swellchart.planner.setups import FINER, Setup, detect_setups, eligible
from swellchart.planner.store import Guard, PlanStore, get_plan_store
from swellchart.settings import AnalysisSettings, UserSettings
from swellchart.swings.step import SwingResult
from swellchart.waves.context import build_context
from swellchart.waves.nest_store import NestReader, nest_reader_for, split_by_state
from swellchart.waves.nesting import PARENT_TIMEFRAME
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.step import WaveResult
from swellchart.waves.store import ScenarioStore, get_scenario_store
from swellchart.waves.trees import build_forest, find_conflicts

if TYPE_CHECKING:
    from swellchart.pipeline import BarClose

log = logging.getLogger(__name__)

_ALL_BARS = 2**31 - 1


@dataclass(frozen=True, slots=True)
class PlanResult:
    instrument: str
    timeframe: Timeframe
    as_of: datetime
    ran: Literal["skipped", "planned"]
    reason: str
    setups: tuple[Setup, ...]  # detected this bar (shared by every user)
    users: int
    proposed: int
    armed: int
    expired: int
    refused: tuple[Skip, ...] = ()  # this bar's refusals, of every user


@dataclass(frozen=True, slots=True)
class _Outcome:
    """What one bar did for one user."""

    proposed: int = 0
    armed: int = 0
    expired: int = 0
    refused: tuple[Skip, ...] = ()


class PlanStepError(RuntimeError):
    """A user's plans failed; the other users were planned. The dispatcher retries the bar."""


def plan_instrument_for(key: str, settings: AnalysisSettings) -> str | None:
    """The perpetual that plans from `key`'s counts target. Only the BTC wave series has one with
    a contract spec in v1."""
    data = settings.data
    return data.plan_instrument if key == data.wave_series_btc else None


def _skipped(bar: BarClose, reason: str) -> PlanResult:
    return PlanResult(bar.instrument, bar.timeframe, bar.as_of, "skipped", reason, (), 0, 0, 0, 0)


class PlanTrades:
    name: str = "plans"

    def __init__(
        self,
        plans: PlanStore | None = None,
        scenarios: ScenarioStore | None = None,
        market: MarketReader | None = None,
        perps: PerpReader | None = None,
        user_settings: UserSettingsStore | None = None,
        gaps: GapReader | None = None,
        nest: NestReader | None = None,
        account: AccountReader | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._plans = plans
        self._scenarios = scenarios
        self._market = market
        self._perps = perps
        self._user_settings = user_settings
        self._gaps = gaps
        self._nest = nest
        self._account = account
        self._clock = clock or (lambda: datetime.now(UTC))

    def __call__(self, bar: BarClose) -> PlanResult:
        waves = bar.results.get("waves")
        data = bar.results.get("data")
        swings = bar.results.get("swings")
        if (
            not isinstance(waves, WaveResult)
            or not isinstance(data, BarData)
            or not isinstance(swings, SwingResult)
        ):
            raise RuntimeError("the plans step needs the data, swings and waves steps' results")
        if waves.ran == "skipped":
            return _skipped(bar, waves.reason)
        settings = bar.settings
        perp_key = plan_instrument_for(bar.instrument, settings)
        if perp_key is None:
            return _skipped(bar, "no plan instrument")
        plans = self._plans or get_plan_store()
        market = self._market or get_market_reader()
        tf, as_of = bar.timeframe, bar.as_of
        analysis = data.instrument

        perp = next((i for i in market.instruments() if i.key == perp_key), None)
        if perp is None or not perp.watched:
            return _skipped(bar, "plan instrument not watched")
        default_spec = DEFAULT_PERP_SPECS.get(perp.key)
        if default_spec is None:
            log.warning("plans: no contract spec for %s", perp.key)
            return _skipped(bar, "no contract spec")
        followers = plans.followers([analysis.id, perp.id])
        holders = plans.users_with_open_plans(analysis.id, tf)
        if not followers and not holders:
            log.debug("plans %s %s: no followers and no open plans", bar.instrument, tf.value)
            return _skipped(bar, "no followers")
        users = sorted({*followers, *holders})
        following = set(followers)

        # Shared reads, one at a time.
        scenarios = self._scenarios or get_scenario_store()
        nest_inputs = (self._nest or nest_reader_for(scenarios)).load(analysis, tf, as_of, settings)
        # Only counts known by this bar: a timeframe whose wave state is newer (a retried or
        # revised bar) is left out of the conflicts, as the waves step leaves it out of nesting.
        others = [t for t in settings.data.timeframes if t is not tf]
        usable, _ = split_by_state(others, nest_inputs.states, as_of)
        current_all = scenarios.list_current(analysis.id, analysis.key, [tf, *usable])
        facts = (self._perps or get_perp_reader()).perp_facts(perp.key)
        start = as_of - BASIS_WINDOW
        perp_minutes = market.read_candles(perp.id, Timeframe.M1, start=start, end=as_of, limit=60)
        spot_minutes = market.read_candles(
            analysis.id, Timeframe.M1, start=start, end=as_of, limit=60
        )

        spec = live_perp_spec(default_spec, facts)
        basis = perp_basis(perp_minutes, spot_minutes)
        atr = atr_value(data.bars, settings.swings.atr_period)
        last_close = _last_close(data.bars)
        forest = build_forest(current_all)
        parent_tf = PARENT_TIMEFRAME.get(tf)
        parent = (
            tuple(s for s in forest.nodes.values() if s.timeframe is parent_tf)
            if parent_tf is not None and parent_tf in settings.data.timeframes
            else ()
        )
        conflicts = tuple(
            c
            for c in find_conflicts(forest, settings.waves, settings.data.timeframes)
            if tf in (c.higher, c.lower)
        )
        current_by_id = {s.id: s for s in waves.scenarios}
        setups = (
            self._detect(waves.scenarios, swings, data, last_close, atr, settings, as_of)
            if last_close is not None
            else []
        )
        # The open gaps as of this bar, for the warning measured from each plan's own stop level.
        gap_levels = (
            build_context(nest_inputs, analysis, tf, as_of, data.bars, settings).gaps
            if setups
            else ()
        )
        gap_ids = {g.gap.gap_id for g in gap_levels}
        open_gaps = (
            frozenset((self._gaps or get_gap_reader()).open_gap_ids(gap_ids)) if gap_ids else None
        )
        ctx = (
            PlanContext(
                analysis,
                perp,
                spec,
                tf,
                as_of,
                basis,
                atr,
                last_close,
                live_funding_rate(facts, now=as_of),
                parent,
                conflicts,
                gap_levels,
                settings.waves.invalidation_gap_warning_pct,
                open_gaps,
            )
            if basis is not None and last_close is not None
            else None
        )

        ended_cache: dict[str, Snapshot | None] = {}

        def ended(plan_scenario_id: str) -> Snapshot | None:
            if plan_scenario_id not in current_by_id and plan_scenario_id not in ended_cache:
                ended_cache[plan_scenario_id] = scenarios.get(plan_scenario_id)
            return ended_cache.get(plan_scenario_id)

        store = self._user_settings or get_user_settings_store()
        proposed = armed = expired = failed = 0
        # Reasons that are not one member's: nothing to judge a setup on, or nobody to plan for.
        why = "no_basis" if ctx is None else None if followers else "no_follower"
        refused = [Skip(s, why) for s in setups] if why else []
        for user in users:
            try:
                outcome = self._plan_user(
                    user,
                    plans,
                    store,
                    setups,
                    ctx,
                    current_by_id,
                    ended,
                    data.bars,
                    analysis.id,
                    bar,
                    user in following,
                )
            except Exception:
                log.exception("plans %s %s: user %s failed", bar.instrument, tf.value, user)
                failed += 1
                continue
            proposed += outcome.proposed
            armed += outcome.armed
            expired += outcome.expired
            refused += outcome.refused
        reasons = Counter(s.reason for s in refused)
        log.info(
            "plans %s %s as of %s: %d users (%d following), %d setups, "
            "%d proposed, %d armed, %d expired, refused: %s",
            bar.instrument,
            tf.value,
            as_of,
            len(users),
            len(followers),
            len(setups),
            proposed,
            armed,
            expired,
            ", ".join(f"{reason} {n}" for reason, n in sorted(reasons.items())) or "none",
        )
        if failed:
            raise PlanStepError(f"plans failed for {failed} of {len(users)} users")
        return PlanResult(
            bar.instrument,
            tf,
            as_of,
            "planned",
            "planned",
            tuple(setups),
            len(users),
            proposed,
            armed,
            expired,
            tuple(refused),
        )

    def _detect(
        self,
        scenarios: tuple[Snapshot, ...],
        swings: SwingResult,
        data: BarData,
        last_close: float,
        atr: float | None,
        settings: AnalysisSettings,
        as_of: datetime,
    ) -> list[Setup]:
        out: list[Setup] = []
        shown = settings.waves.shown_per_timeframe
        for s in scenarios:
            if not eligible(s, shown):
                continue
            finer_sens = FINER.get(s.sensitivity)
            level = swings.levels.get(finer_sens) if finer_sens is not None else None
            out += detect_setups(
                s,
                finer=level.pivots if level is not None else (),
                finer_provisional=level.provisional if level is not None else None,
                bars=data.bars,
                last_close=last_close,
                atr=atr,
                tick=data.instrument.tick_size,
                settings=settings.waves,
                as_of=as_of,
            )
        return out

    def _plan_user(
        self,
        user: UUID,
        plans: PlanStore,
        store: UserSettingsStore,
        setups: list[Setup],
        ctx: PlanContext | None,
        current_by_id: dict[str, Snapshot],
        ended: Callable[[str], Snapshot | None],
        bars: pl.DataFrame,
        analysis_id: int,
        bar: BarClose,
        follower: bool,
    ) -> _Outcome:
        # The expiry pass needs no settings: it runs for every user with open plans, so a stored
        # settings value that no longer validates (or an unfollow) never strands their plans.
        open_plans = plans.open_plans(user, analysis_id, bar.timeframe)
        advances: list[Advance] = []
        for p in open_plans:
            found = advance(
                p,
                current_by_id.get(p.draft.scenario.id),
                ended(p.draft.scenario.id),
                bars,
                bar.as_of,
            )
            if found is not None:
                advances.append(found)
        overrides = store.load_overrides(user)
        settings: UserSettings | None = None
        try:
            settings = UserSettings.from_overrides(overrides)
        except ValidationError:
            log.warning("plans: user %s has invalid stored settings: no new plans", user)
        wanted = settings is not None and follower and ctx is not None and bool(setups)
        if not advances and not wanted:
            if settings is None and follower and ctx is not None:
                return _Outcome(refused=tuple(Skip(st, "invalid_settings") for st in setups))
            return _Outcome()
        live = None
        if settings is not None:
            account = self._account or get_account_store()
            live = read_live(account, user, settings.risk, overrides, self._clock())
        drafts: list[PlanDraft] = []
        drafted: list[Setup] = []  # the setup of each draft
        skips: list[Skip] = []
        usable = None if live is None else live.figures.equity.usd
        if wanted and live is not None and ctx is not None and usable is not None:
            warnings = tuple(PlanWarning(w.code.value, w.message) for w in live.figures.warnings)
            for st in setups:
                made = make_plan(st, live.figures.risk, usable, ctx)
                if isinstance(made, Skip):
                    skips.append(made)
                else:
                    drafts.append(replace(made, warnings=(*made.warnings, *warnings)))
                    drafted.append(st)
        elif follower and ctx is not None:
            why = "invalid_settings" if settings is None else "no_equity"
            skips = [Skip(st, why) for st in setups]
        if not advances and not drafts:
            return _Outcome(refused=tuple(skips))
        guard = None
        if live is not None:
            guard = Guard(
                live.figures.equity.usd,
                live.figures.risk.portfolio_risk_warning,
                positions_usd(live),
            )
        applied = plans.apply(user, advances, drafts, bar.as_of, guard)
        skips += [Skip(drafted[i], "same_trade") for i in applied.blocked]
        return _Outcome(len(applied.inserted), applied.armed, applied.expired, tuple(skips))


def _last_close(bars: pl.DataFrame) -> float | None:
    rows = bars
    if "is_spike" in rows.columns:
        rows = rows.filter(~pl.col("is_spike").fill_null(False))
    return float(rows["c"][-1]) if rows.height else None
