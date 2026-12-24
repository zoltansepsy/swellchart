"""Journal matching (spec: Bybit account sync › How the app uses it): GET /matches and
POST /matches.

A proposal changes nothing: it is worked out on every read, and only what the member confirms is
stored: the fills they name, and no others.

All of it is personal: every store call passes the caller's user id, and another member's fill or
plan answers 404 exactly as an unknown id does.
"""

from __future__ import annotations

from typing import Annotated, Self

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from swellchart.account.freshness import sync_is_stale
from swellchart.account.match_store import MatchStore, get_match_store
from swellchart.account.matching import (
    Match,
    MatchState,
    UnknownPlan,
    Unplanned,
    matches_and_unplanned,
)
from swellchart.account.trades import Part
from swellchart.api.auth import UserDep
from swellchart.api.calibrated import CalibratorDep
from swellchart.api.gaps import NowDep
from swellchart.api.plans import (
    NO_NUL,
    AccountReaderDep,
    Notes,
    PlanOut,
    PlanStoreDep,
    UserStoreDep,
    member_guard,
    member_live,
    one_plan,
)
from swellchart.domain import Side
from swellchart.planner.lifecycle import PlanConflict

router = APIRouter(tags=["matches"])

MatchStoreDep = Annotated[MatchStore, Depends(get_match_store)]
ExecId = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=NO_NUL)]
MAX_FILLS = 10_000  # as many as are read


class FillOut(BaseModel):
    exec_id: str
    order_id: str
    qty: float  # how much of the fill opened, or closed, this trade
    price: float
    ts: AwareDatetime
    linked: bool = Field(
        description="Already stored as part of this match: the fill is linked to its plan. "
        "False for every fill of a match without a plan."
    )

    @classmethod
    def of(cls, p: Part, plan_id: int | None) -> FillOut:
        f = p.fill
        return cls(
            exec_id=f.exec_id,
            order_id=f.order_id,
            qty=float(p.qty),
            price=float(f.price),
            ts=f.ts,
            linked=plan_id is not None and f.trade_plan_id == plan_id,
        )


class MatchOut(BaseModel):
    plan_id: int | None  # null: a `none` entry
    state: MatchState
    instrument: str
    side: Side
    qty: float  # what the entry's fills opened
    fills: list[FillOut]  # the entry, oldest first: what a confirmation names
    exit_fills: list[FillOut]  # what closed it; empty without an exit price
    opened_at: AwareDatetime
    fill_price: float
    exit_price: float | None  # null: still open, or its fills are not complete yet
    closed_at: AwareDatetime | None
    notes: str | None
    # The plans these fills could belong to as well, best first; in `none`, those they can go to.
    other_plans: list[int]

    @classmethod
    def of(cls, m: Match) -> MatchOut:
        return cls(
            plan_id=m.plan.id,
            state=m.state,
            instrument=m.plan.draft.instrument,
            side=m.plan.draft.side,
            qty=float(sum(p.qty for p in m.fills)),
            fills=[FillOut.of(p, m.plan.id) for p in m.fills],
            exit_fills=[FillOut.of(p, m.plan.id) for p in m.exit_fills],
            opened_at=m.fills[0].fill.ts,
            fill_price=m.fill_price,
            exit_price=m.exit_price,
            closed_at=m.closed_at,
            notes=m.notes,
            other_plans=list(m.other_plans),
        )

    @classmethod
    def unplanned(cls, u: Unplanned, instrument: str) -> MatchOut:
        return cls(
            plan_id=None,
            state=MatchState.NONE,
            instrument=instrument,
            side=u.side,
            qty=float(sum(p.qty for p in u.fills)),
            fills=[FillOut.of(p, None) for p in u.fills],
            exit_fills=[FillOut.of(p, None) for p in u.exit_fills],
            opened_at=u.fills[0].fill.ts,
            fill_price=u.fill_price,
            exit_price=u.exit_price,
            closed_at=u.closed_at,
            notes=None,
            other_plans=list(u.other_plans),
        )


class MatchesOut(BaseModel):
    matches: list[MatchOut]  # newest first
    none: list[MatchOut] = Field(
        description="Fills the member said belong to none of their plans, one entry per trade "
        "(plan_id null, state none), newest first, at most 20, only those a plan in other_plans "
        "can still take: confirm them with POST /matches to correct it."
    )
    # Fills are read up to here; one Bybit lists up to an hour late can still be added before it.
    complete_to: AwareDatetime | None
    stale: bool  # the sync is not working; false without an account


class MatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    fills: list[ExecId] = Field(min_length=1, max_length=MAX_FILLS)  # of the entry
    exit_fills: list[ExecId] = Field(default_factory=list, max_length=MAX_FILLS)
    plan_id: int | None = Field(ge=-(2**63), lt=2**63)  # required; null: none of my plans
    fill_price: float | None = Field(default=None, gt=0)
    exit_price: float | None = Field(default=None, gt=0)
    notes: Notes | None = None

    @model_validator(mode="after")
    def _prices_go_with_a_plan(self) -> Self:
        if self.plan_id is None:
            sent = (self.fill_price, self.exit_price, self.notes)
            if self.exit_fills or any(v is not None for v in sent):
                raise ValueError("Fills that belong to no plan take no exit, prices or notes")
        elif self.fill_price is None:
            raise ValueError("Say the fill price")
        elif self.exit_fills and self.exit_price is None:
            raise ValueError("Say the exit price")
        return self


class MatchChangedOut(BaseModel):
    plan: PlanOut | None
    left: PlanOut | None  # the plan that lost its match


@router.get("/matches")
def list_matches(member: UserDep, store: MatchStoreDep, now: NowDep) -> MatchesOut:
    """The caller's trades that belong to their plans, proposed and confirmed. Reads only."""
    data = store.read(member.user_id)
    if data is None:
        return MatchesOut(matches=[], none=[], complete_to=None, stale=False)
    found, unplanned = matches_and_unplanned(data)
    instruments = {p.draft.instrument_id: p.draft.instrument for p in data.plans}
    return MatchesOut(
        matches=[MatchOut.of(m) for m in found],
        none=[MatchOut.unplanned(u, instruments[u.instrument_id]) for u in unplanned],
        complete_to=data.fills_through,
        stale=sync_is_stale(data.status, data.last_sync_at, now),
    )


@router.post("/matches")
def set_match(
    member: UserDep,
    store: MatchStoreDep,
    plans: PlanStoreDep,
    users: UserStoreDep,
    accounts: AccountReaderDep,
    now: NowDep,
    calibrator: CalibratorDep,
    body: MatchIn,
) -> MatchChangedOut:
    """Says what the named fills are: the trade of a plan, with the prices to keep, or none of the
    member's plans. The plan's fills become exactly those named; sending the same again changes
    nothing."""
    user_id = member.user_id
    live = member_live(users, accounts, user_id, now)
    try:
        changed = store.set_match(
            user_id,
            body.fills,
            exit_fills=body.exit_fills,
            plan_id=body.plan_id,
            fill_price=body.fill_price,
            exit_price=body.exit_price,
            notes=body.notes or None,
            now=now,
            guard=member_guard(live),
        )
    except UnknownPlan as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Plan not found") from exc
    except PlanConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, exc.message) from exc
    if changed is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fill not found")
    plan, left = changed
    return MatchChangedOut(
        plan=None if plan is None else one_plan(plans, user_id, plan, live, calibrator),
        left=None if left is None else one_plan(plans, user_id, left, live, calibrator),
    )
