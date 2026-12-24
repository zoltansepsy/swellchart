"""The life of a plan after it is made (spec: Trade planner › Plan card, Management hints,
Portfolio guard).

proposed → armed (the entry was reached) → taken → closed, plus expired and dismissed. The worker
moves plans only between proposed, armed and expired (`advance`); dismissed, taken and closed come
from the API (`dismiss_status`, `journal_status`). Pure functions: no I/O, no clock.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import polars as pl

from swellchart.data.timeframes import DURATION, bucket_start
from swellchart.domain import PlanStatus, ScenarioStatus, Side
from swellchart.planner.plans import PlanDraft, clamp_bar, draft_at, order_end
from swellchart.waves.model import PATTERN_WAVES
from swellchart.waves.snapshot import Snapshot

OPEN = (PlanStatus.PROPOSED, PlanStatus.ARMED)
GUARDED = (PlanStatus.ARMED, PlanStatus.TAKEN)  # summed by the portfolio guard
NOTE = "Analysis, not advice: Swellchart suggests and never places orders."
PlanEventKind = Literal["proposed", "armed", "expired", "dismissed", "taken", "closed", "reopened"]
# Expiry reasons that are about the trade itself, not about the count that offered it: a
# triangle thrust that ended for one of them is not planned again from another count.
BAR_LIMIT = "bar limit reached"
LINE_REACHED_STOP = "the B–D line reached the end of wave E"
TARGET_FIRST = "first target reached before entry"
SPENT = (BAR_LIMIT, LINE_REACHED_STOP, TARGET_FIRST)
# Two plans whose entries and stops both differ by at most this share of the smaller stop distance
# are one trade: neighbouring counts often differ by a pivot.
SAME_TRADE = 0.25
# A stop price this far from a plan's, as a share of it, counts as the same stop: a stop-out filled
# a little better than the plan's, and the plan card's check of a position (`account.plan_checks`).
STOP_TOLERANCE = 0.0005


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
    # A moving entry only: ts_open of the bar whose level the plan keeps. Set once, when it first
    # stops being proposed (`frozen_bar`), and never moved.
    entry_bar: datetime | None = None


@dataclass(frozen=True, slots=True)
class Standing:
    """Where a plan stands: its status, why, and since when."""

    status: PlanStatus
    reason: str | None
    changed_at: datetime | None


@dataclass(frozen=True, slots=True)
class JournalEntry:
    id: int
    taken: bool
    fill_price: float | None
    exit_price: float | None
    notes: str | None
    created_at: datetime
    from_fills: bool = False  # written by confirming a match with the account's fills
    before: Standing | None = None  # of the plan before that match; only with `from_fills`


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


def recorded_exit(entries: Sequence[JournalEntry]) -> float | None:
    """The exit price the journal holds: a match's (the account's own fills) before one typed by
    hand, the newest of either. None when no entry has one."""
    found = [e for e in entries if e.exit_price is not None]
    if not found:
        return None
    return max(found, key=lambda e: (e.from_fills, e.created_at, e.id)).exit_price


def _stopped_out(p: StoredPlan, exit_price: float | None) -> bool:
    """Closed at or beyond its stop, or within `STOP_TOLERANCE` of it, going by the recorded exit
    price."""
    if p.status is not PlanStatus.CLOSED or exit_price is None:
        return False
    stop = p.draft.stop.perp
    if p.draft.side is Side.LONG:
        return exit_price <= stop * (1 + STOP_TOLERANCE)
    return exit_price >= stop * (1 - STOP_TOLERANCE)


def same_trade(p: StoredPlan, d: PlanDraft, exit_price: float | None = None) -> bool:
    """`d` repeats the trade of `p`: same series, timeframe, side and entry kind, entry and stop
    close together, whatever either setup is called (one count's end of a correction can be another
    count's wave 3, the same order). `p` blocks while it is taken; otherwise until twice its waiting
    time has passed, unless its count went away (as for a triangle) or it was closed at or beyond
    its stop (`exit_price`, its `recorded_exit`)."""
    old = p.draft
    if old.entry.moving is not None or d.entry.moving is not None:
        return False  # triangles have their own rule, by the B-D line
    if (
        old.analysis_instrument_id != d.analysis_instrument_id
        or old.timeframe is not d.timeframe
        or old.side is not d.side
        or old.entry.kind is not d.entry.kind
    ):
        return False
    if p.status is not PlanStatus.TAKEN:
        if p.status is PlanStatus.EXPIRED and p.status_reason not in SPENT:
            return False
        if _stopped_out(p, exit_price):
            return False
        if old.expires_at + (old.expires_at - old.as_of) <= d.as_of:
            return False
    apart = max(abs(old.entry.price.perp - d.entry.price.perp), abs(old.stop.perp - d.stop.perp))
    return apart <= SAME_TRADE * min(
        abs(old.entry.price.perp - old.stop.perp), abs(d.entry.price.perp - d.stop.perp)
    )


def _wave_label(draft: PlanDraft, wave: int) -> str:
    return PATTERN_WAVES[draft.scenario.pattern][wave - 1][0]


def frozen_bar(d: PlanDraft, at: datetime) -> datetime:
    """ts_open of the bar a moving plan keeps when it stops being proposed at `at`: the bar that
    reached the entry, or the bar of the change."""
    # A microsecond back, so a bar's close (the worker's `armed_at` and status changes) means the
    # bar that closed then; a change made mid-bar stays in its own bar.
    return clamp_bar(d, bucket_start(at - timedelta(microseconds=1), d.timeframe))


def level_bar(plan: StoredPlan, now: datetime) -> datetime:
    """ts_open of the bar whose level a moving plan shows: the kept one, else the current bar."""
    if plan.entry_bar is not None:
        return plan.entry_bar
    return clamp_bar(plan.draft, bucket_start(now, plan.draft.timeframe))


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
    # A moving entry's order ends with its line: a later bar cannot reach it.
    rows = bars.filter((pl.col("ts_open") >= d.as_of) & (pl.col("ts_open") < order_end(d))).sort(
        "ts_open"
    )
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


def _line_reason(d: PlanDraft, as_of: datetime) -> str | None:
    """The reason a still-waiting moving order ends before the plan's bar limit, or at it."""
    moving = d.entry.moving
    if moving is None or as_of < order_end(d):
        return None
    level, stop = moving.line.level(order_end(d)), d.invalidation.spot
    beyond = level > stop if moving.line.up else level < stop
    return None if beyond else LINE_REACHED_STOP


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
    # The line's end is about the waiting order only, not one whose entry was reached.
    if reason is None and plan.status is PlanStatus.PROPOSED and armed_at is None:
        reason = _line_reason(plan.draft, as_of)
    if reason is None and as_of >= plan.draft.expires_at:
        reason = BAR_LIMIT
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


def without_match(plan: StoredPlan, entries: Sequence[JournalEntry], now: datetime) -> Standing:
    """Where a plan stands when its match is taken back: as it stood before the match, unless an
    entry made by hand says it was taken or closed. A plan that was open and whose time is over by
    now has expired (a proposed one's time ends with its order, an armed one's at `expires_at`);
    one still in time is judged again by the worker at the next bar close."""
    before = next((j.before for j in entries if j.from_fills and j.before is not None), None)
    if before is None:  # a match always keeps it
        before = Standing(plan.status, plan.status_reason, plan.status_changed_at)
    by_hand = [e for e in entries if e.taken and not e.from_fills]
    if any(e.exit_price is not None for e in by_hand):
        status = PlanStatus.CLOSED
    elif by_hand:
        status = PlanStatus.TAKEN
    else:
        status = before.status
    if status in OPEN:
        d = plan.draft
        end = order_end(d) if status is PlanStatus.PROPOSED else d.expires_at
        if now >= end:
            line = _line_reason(d, now) if status is PlanStatus.PROPOSED else None
            return Standing(PlanStatus.EXPIRED, line or BAR_LIMIT, end)
    return before if status is before.status else Standing(status, "journal", now)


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
