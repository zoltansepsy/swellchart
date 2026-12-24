"""What the alert engine reads from the planner and the wave engine, in the shape it needs, so a
renamed field there is a change here."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from swellchart.data.timeframes import DURATION
from swellchart.domain import Direction, EntryKind, Pattern, PlanStatus, SetupType, Side, Timeframe
from swellchart.planner.lifecycle import StoredPlan, draft_now, level_bar
from swellchart.planner.sizing import SizingWarningCode
from swellchart.planner.store import PlanStore
from swellchart.waves.lifecycle import EventRow
from swellchart.waves.snapshot import Snapshot


@dataclass(frozen=True, slots=True)
class PlanBrief:
    status: PlanStatus
    instrument_id: int  # the perpetual traded
    analysis_instrument_id: int
    timeframe: Timeframe
    side: Side
    setup_type: SetupType
    counter_trend: bool
    entry_kind: EntryKind
    entry: float  # perpetual prices throughout
    stop: float
    target: float | None  # the first target's near edge
    rr: float
    risk_usd: float
    risk_pct: float  # a fraction
    leverage: float
    armed_on_creation: bool  # the entry was already reached when the plan was made
    armed_at: datetime | None
    moving: bool = False  # the entry follows a triangle's B-D line: the prices are one bar's
    until: datetime | None = None  # a moving entry only: the close of the bar the prices are for
    old_equity: str | None = None  # the warning of a plan sized on an old Bybit equity figure


def plan_brief(
    plans: PlanStore, user_id: UUID, plan_id: int, now: datetime | None = None
) -> PlanBrief | None:
    stored = plans.get(user_id, plan_id)
    return None if stored is None else brief_of(stored, now)


def brief_of(stored: StoredPlan, now: datetime | None = None) -> PlanBrief:
    """`now` (default: the wall clock) picks the bar of a moving entry."""
    now = now or datetime.now(UTC)
    d = draft_now(stored, now)
    moving = d.entry.moving is not None
    long = d.side is Side.LONG
    first = d.targets[0] if d.targets else None
    return PlanBrief(
        status=stored.status,
        instrument_id=d.instrument_id,
        analysis_instrument_id=d.analysis_instrument_id,
        timeframe=d.timeframe,
        side=d.side,
        setup_type=d.setup_type,
        counter_trend=d.counter_trend,
        entry_kind=d.entry.kind,
        entry=d.entry.price.perp,
        stop=d.stop.perp,
        target=None if first is None else (first.low.perp if long else first.high.perp),
        rr=d.rr_tp1,
        risk_usd=d.sizing.risk_usd,
        risk_pct=d.sizing.risk_pct,
        leverage=d.sizing.leverage,
        # A stored draft does not say: a plan armed when it was made has armed_at = created_at,
        # one armed later has a later bar's close.
        armed_on_creation=stored.armed_at is not None and stored.armed_at == stored.created_at,
        armed_at=stored.armed_at,
        moving=moving,
        until=level_bar(stored, now) + DURATION[d.timeframe] if moving else None,
        old_equity=next(
            (w.message for w in d.warnings if w.code == SizingWarningCode.ACCOUNT_EQUITY_OLD.value),
            None,
        ),
    )


@dataclass(frozen=True, slots=True)
class ScenarioBrief:
    id: str
    instrument: str
    timeframe: Timeframe
    pattern: Pattern
    direction: Direction
    position: str
    rank: int | None
    relative_confidence: float


class ScenarioReads(Protocol):
    def get(self, scenario_id: str) -> Snapshot | None: ...

    def events(self, scenario_id: str, limit: int) -> list[EventRow]: ...


def scenario_brief(reads: ScenarioReads, scenario_id: str) -> ScenarioBrief | None:
    s = reads.get(scenario_id)
    if s is None:
        return None
    return ScenarioBrief(
        s.id,
        s.instrument,
        s.timeframe,
        s.pattern,
        s.direction,
        s.position,
        s.rank,
        s.relative_confidence,
    )


PlanLookup = Callable[[UUID, int], PlanBrief | None]
