"""The life of a plan after it is made (spec: Trade planner › Plan card, Management hints,
Portfolio guard).

proposed → armed (the entry was reached) → taken → closed, plus expired and dismissed. The worker
moves plans only between proposed, armed and expired (`advance`); dismissed, taken and closed come
from the API (`dismiss_status`, `journal_status`). Pure functions: no I/O, no clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

import polars as pl

from swellchart.data.timeframes import DURATION
from swellchart.domain import PlanStatus, ScenarioStatus, Side
from swellchart.planner.plans import PlanDraft
from swellchart.waves.model import PATTERN_WAVES
from swellchart.waves.snapshot import Snapshot

OPEN = (PlanStatus.PROPOSED, PlanStatus.ARMED)
GUARDED = (PlanStatus.ARMED, PlanStatus.TAKEN)  # summed by the portfolio guard
NOTE = "Analysis, not advice: Swellchart suggests and never places orders."
PlanEventKind = Literal["proposed", "armed", "expired", "dismissed", "taken", "closed"]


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


def _walk(plan: StoredPlan, bars: pl.DataFrame) -> tuple[datetime | None, str | None]:
    """Walk the bars after the plan was made (spot terms): the entry reached arms it, at that bar's
    close; the first target reached before it expires the plan. Entry and target in one bar: the
    entry is assumed first."""
    d = plan.draft
    long = d.side is Side.LONG
    entry = d.entry.price.spot
    target = d.targets[0].low.spot if long else d.targets[0].high.spot
    rows = bars.filter(pl.col("ts_open") >= d.as_of).sort("ts_open")
    if "is_spike" in rows.columns:
        rows = rows.filter(~pl.col("is_spike").fill_null(False))
    limit = d.entry.kind.value == "limit"
    for ts, high, low in rows.select("ts_open", "h", "l").iter_rows():
        if long:
            reached = low <= entry if limit else high >= entry
            hit = high >= target
        else:
            reached = high >= entry if limit else low <= entry
            hit = low <= target
        if reached:
            return ts + DURATION[d.timeframe], None
        if hit:
            return None, "first target reached before entry"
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
        reason = "bar limit reached"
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


def management_hints(side: Side) -> list[str]:
    extreme = "lows" if side is Side.LONG else "highs"
    return [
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
