"""The life of a plan after it is made (spec: Trade planner › Plan card, Management hints,
Portfolio guard).

proposed → armed (the entry was reached) → taken → closed, plus expired and dismissed. The worker
moves plans only between proposed, armed and expired (`advance`); dismissed, taken and closed come
from the API (`dismiss_status`, `journal_status`). Pure functions: no I/O, no clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import polars as pl

from swellchart.data.timeframes import DURATION, bucket_start
from swellchart.domain import PlanStatus, ScenarioStatus, Side
from swellchart.planner.plans import PlanDraft, clamp_bar, draft_at
from swellchart.waves.model import PATTERN_WAVES
from swellchart.waves.snapshot import Snapshot

OPEN = (PlanStatus.PROPOSED, PlanStatus.ARMED)
GUARDED = (PlanStatus.ARMED, PlanStatus.TAKEN)  # summed by the portfolio guard
NOTE = "Analysis, not advice: Swellchart suggests and never places orders."
PlanEventKind = Literal["proposed", "armed", "expired", "dismissed", "taken", "closed"]
# Expiry reasons that are about the trade itself, not about the count that offered it: a
# triangle thrust that ended for one of them is not planned again from another count.
BAR_LIMIT = "bar limit reached"
LINE_REACHED_STOP = "the B–D line reached the end of wave E"
TARGET_FIRST = "first target reached before entry"
SPENT = (BAR_LIMIT, LINE_REACHED_STOP, TARGET_FIRST)


@dataclass(frozen=True, slots=True)
class StoredPlan:
    id: int
    user_id: UUID
    draft: PlanDraft
    status: PlanStatus
    created_at: datetime
    armed_at: datetime | None
    status_changed_at: datetime | None
    status_reason: str | None


@dataclass(frozen=True, slots=True)
class JournalEntry:
    id: int
    taken: bool
    fill_price: float | None
    exit_price: float | None
    notes: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Advance:
    plan: StoredPlan
    to_status: PlanStatus  # ARMED or EXPIRED
    armed_at: datetime | None  # set when the plan was armed during this run
    reason: str | None  # the expiry reason


class PlanConflict(Exception):  # noqa: N818
    """An action the plan's status does not allow: the API answers 409."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _wave_label(draft: PlanDraft, wave: int) -> str:
    return PATTERN_WAVES[draft.scenario.pattern][wave - 1][0]


def level_bar(plan: StoredPlan, now: datetime) -> datetime:
    """ts_open of the bar whose level a moving plan shows: the bar that reached the entry; for a
    plan that ended or was taken without that, the bar of the change; otherwise the current bar."""
    d = plan.draft
    end = plan.armed_at
    if end is None and plan.status not in OPEN:
        end = plan.status_changed_at
    # A microsecond back, so a bar's close (the worker's `armed_at` and status changes) means the
    # bar that closed then; a change made mid-bar stays in its own bar.
    at = now if end is None else end - timedelta(microseconds=1)
    return clamp_bar(d, bucket_start(at, d.timeframe))


def draft_now(plan: StoredPlan, now: datetime) -> PlanDraft:
    """The plan's draft as it stands at `now`: only a moving entry differs from the stored one."""
    if plan.draft.entry.moving is None:
        return plan.draft
    return draft_at(plan.draft, level_bar(plan, now))


def _walk(plan: StoredPlan, bars: pl.DataFrame) -> tuple[datetime | None, str | None]:
    """Walk the bars after the plan was made (spot terms): the entry reached arms it, at that bar's
    close; the first target reached before it expires the plan. Entry and target in one bar: the
    entry is assumed first."""
    d = plan.draft
    long = d.side is Side.LONG
    rows = bars.filter(pl.col("ts_open") >= d.as_of).sort("ts_open")
    if "is_spike" in rows.columns:
        rows = rows.filter(~pl.col("is_spike").fill_null(False))
    limit = d.entry.kind.value == "limit"
    for ts, high, low in rows.select("ts_open", "h", "l").iter_rows():
        m = draft_at(d, ts)  # this bar's levels: `d` itself unless the entry moves
        entry = m.entry.price.spot
        target = m.targets[0].low.spot if long else m.targets[0].high.spot
        if long:
            reached = low <= entry if limit else high >= entry
            hit = high >= target
        else:
            reached = high >= entry if limit else low <= entry
            hit = low <= target
        if reached:
            return ts + DURATION[d.timeframe], None
        if hit:
            return None, TARGET_FIRST
    return None, None


def _scenario_reason(
    plan: StoredPlan, scenario: Snapshot | None, ended: Snapshot | None
) -> str | None:
    d = plan.draft
    if scenario is None:
        if ended is not None and ended.status is ScenarioStatus.INVALIDATED:
            return "scenario invalidated"
        if ended is not None and ended.status is ScenarioStatus.SUPERSEDED:
            return "scenario superseded"
        return "scenario left the stored set"
    wave = scenario.wave
    if d.traded_wave is not None and (wave is None or wave > d.traded_wave):
        return f"wave {_wave_label(d, d.traded_wave)} is over"
    if (
        plan.status is PlanStatus.PROPOSED
        and d.entry.kind.value == "limit"
        and d.entry_wave is not None
        and (wave is None or wave > d.entry_wave)
    ):
        return f"wave {_wave_label(d, d.entry_wave)} ended before the entry was reached"
    return None


def _end_reason(d: PlanDraft) -> str:
    """Why the plan's last bar was its last: the line got to wave E's extreme, or the limit."""
    moving = d.entry.moving
    if moving is not None:
        level, stop = moving.line.level(d.expires_at), d.invalidation.spot
        if not (level > stop if moving.line.up else level < stop):
            return LINE_REACHED_STOP
    return BAR_LIMIT


def advance(
    plan: StoredPlan,
    scenario: Snapshot | None,
    ended: Snapshot | None,
    bars: pl.DataFrame,
    as_of: datetime,
) -> Advance | None:
    """What this bar close does to an open plan: armed, expired, both, or nothing. `scenario` is
    the plan's scenario in the current stored set (None when it is not in it); `ended` is the
    store's latest snapshot of it, to say why."""
    if plan.status not in OPEN:
        return None
    armed_at: datetime | None = None
    reason: str | None = None
    if plan.status is PlanStatus.PROPOSED:
        armed_at, reason = _walk(plan, bars)
    if reason is None:
        reason = _scenario_reason(plan, scenario, ended)
    if reason is None and as_of >= plan.draft.expires_at:
        reason = _end_reason(plan.draft)
    if reason is not None:
        return Advance(plan, PlanStatus.EXPIRED, armed_at, reason)
    if armed_at is not None:
        return Advance(plan, PlanStatus.ARMED, armed_at, None)
    return None


def dismiss_status(status: PlanStatus) -> PlanStatus:
    if status not in OPEN:
        raise PlanConflict("Only a proposed or armed plan can be dismissed")
    return PlanStatus.DISMISSED


def journal_status(status: PlanStatus, *, taken: bool, exit_price: float | None) -> PlanStatus:
    """The status after a journal entry (unchanged for a note)."""
    if taken:
        if status is PlanStatus.CLOSED:
            if exit_price is not None:
                raise PlanConflict("This plan is already closed")
            return status
        return PlanStatus.CLOSED if exit_price is not None else PlanStatus.TAKEN
    if status in (PlanStatus.TAKEN, PlanStatus.CLOSED):
        raise PlanConflict("This plan is marked taken")
    return status


def management_hints(side: Side, *, moving: bool = False) -> list[str]:
    """`moving`: the entry still moves (a proposed triangle thrust), so the order has to."""
    extreme = "lows" if side is Side.LONG else "highs"
    before = (
        [
            "Until it fills, move the order to the new entry at every bar close. "
            "Size, stop and leverage stay the same."
        ]
        if moving
        else []
    )
    return [
        *before,
        "Take 30–50% at the first target and move the stop to break-even.",
        f"Trail the stop behind the lower-degree wave 4 {extreme}.",
    ]


def event_payload(
    kind: PlanEventKind,
    plan_id: int,
    d: PlanDraft,
    status: PlanStatus,
    reason: str | None,
    portfolio_risk_usd: float,
    portfolio_warning: bool | None,
) -> dict[str, Any]:
    """The `plan` event's payload: no prices, alerts read the plan itself."""
    return {
        "kind": kind,
        "plan_id": plan_id,
        "status": status.value,
        "instrument": d.instrument,
        "analysis_instrument": d.analysis_instrument,
        "timeframe": d.timeframe.value,
        "setup_type": d.setup_type.value,
        "side": d.side.value,
        "scenario_id": d.scenario.id,
        "reason": reason,
        "portfolio_risk_usd": portfolio_risk_usd,
        "portfolio_warning": portfolio_warning,
    }
