"""Journal matching (spec: Bybit account sync › How the app uses it): GET /matches and
POST /executions/{exec_id}/match.

A proposal changes nothing: it is worked out on every read, and only what the member confirms is
stored. All of it is personal: every store call passes the caller's user id, and another member's
fill or plan answers 404 exactly as an unknown id does.
"""

from __future__ import annotations

from typing import Annotated, Self

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from swellchart.account.freshness import sync_is_stale
from swellchart.account.match_store import MatchStore, get_match_store
from swellchart.account.matching import Match, MatchState, UnknownPlan, matches
from swellchart.api.auth import UserDep
from swellchart.api.calibrated import CalibratorDep
from swellchart.api.gaps import NowDep
from swellchart.api.plans import (
    PlanOut,
    PlanStoreDep,
    UserStoreDep,
    member_guard,
    member_settings,
    one_plan,
)
from swellchart.domain import Side
from swellchart.planner.lifecycle import PlanConflict

router = APIRouter(tags=["matches"])

MatchStoreDep = Annotated[MatchStore, Depends(get_match_store)]
ExecId = Annotated[str, Path(min_length=1, max_length=100)]


class MatchOut(BaseModel):
    exec_id: str  # what POST /executions/{exec_id}/match takes
    state: MatchState
    plan_id: int
    instrument: str
    side: Side
    qty: float  # what the entry's fills opened
    entry_fills: int
    opened_at: AwareDatetime
    fill_price: float
    exit_price: float | None  # null: still open, or its fills are not complete yet
    closed_at: AwareDatetime | None
    notes: str | None
    other_plans: list[int]  # that these fills could belong to as well, best first

    @classmethod
    def of(cls, m: Match) -> MatchOut:
        return cls(
            exec_id=m.exec_id,
            state=m.state,
            plan_id=m.plan.id,
            instrument=m.plan.draft.instrument,
            side=m.plan.draft.side,
            qty=float(sum(p.qty for p in m.entry)),
            entry_fills=len(m.entry),
            opened_at=m.entry[0].fill.ts,
            fill_price=m.fill_price,
            exit_price=m.exit_price,
            closed_at=None if m.exit_price is None else m.trade.flat_at,
            notes=m.notes,
            other_plans=list(m.other_plans),
        )


class MatchesOut(BaseModel):
    matches: list[MatchOut]  # newest first
    complete_to: AwareDatetime | None  # fills are complete up to here; null: none read
    stale: bool  # the sync is not working; false without an account


class MatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    plan_id: int | None  # required; null: none of my plans
    fill_price: float | None = Field(default=None, gt=0)
    exit_price: float | None = Field(default=None, gt=0)
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None

    @model_validator(mode="after")
    def _prices_go_with_a_plan(self) -> Self:
        if self.plan_id is None:
            if any(v is not None for v in (self.fill_price, self.exit_price, self.notes)):
                raise ValueError("A fill that belongs to no plan takes no prices or notes")
        elif self.fill_price is None:
            raise ValueError("Say the fill price")
        return self


class MatchChangedOut(BaseModel):
    plan: PlanOut | None
    left: PlanOut | None  # the plan that lost its match


@router.get("/matches")
def list_matches(member: UserDep, store: MatchStoreDep, now: NowDep) -> MatchesOut:
    """The caller's trades that belong to their plans, proposed and confirmed. Reads only."""
    data = store.read(member.user_id)
    if data is None:
        return MatchesOut(matches=[], complete_to=None, stale=False)
    return MatchesOut(
        matches=[MatchOut.of(m) for m in matches(data)],
        complete_to=data.fills_through,
        stale=sync_is_stale(data.status, data.last_sync_at, now),
    )


@router.post("/executions/{exec_id}/match")
def match_execution(
    member: UserDep,
    store: MatchStoreDep,
    plans: PlanStoreDep,
    users: UserStoreDep,
    now: NowDep,
    calibrator: CalibratorDep,
    exec_id: ExecId,
    body: MatchIn,
) -> MatchChangedOut:
    """Says which plan the trade that `exec_id` opened belongs to, with the prices to keep, or that
    it belongs to none. Sending the same again changes nothing."""
    user_id = member.user_id
    guard = member_guard(member_settings(users, user_id))
    try:
        changed = store.set_match(
            user_id,
            exec_id,
            plan_id=body.plan_id,
            fill_price=body.fill_price,
            exit_price=body.exit_price,
            notes=body.notes or None,
            now=now,
            guard=guard,
        )
    except UnknownPlan as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Plan not found") from exc
    except PlanConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, exc.message) from exc
    if changed is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fill not found")
    plan, left = changed
    return MatchChangedOut(
        plan=None if plan is None else one_plan(plans, user_id, plan, now, calibrator),
        left=None if left is None else one_plan(plans, user_id, left, now, calibrator),
    )
