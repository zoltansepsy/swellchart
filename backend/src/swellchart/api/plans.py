"""Trade plans of the signed-in user (spec: UI, alerts and API › API): /plans, /plans/{id},
/plans/{id}/dismiss and /plans/{id}/journal.

Plans are personal. Every store call passes the caller's user id, and another user's plan id
answers 404 exactly as an unknown id does. Analysis, not advice: nothing here places an order.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pydantic import ValidationError as PydanticValidationError

from swellchart.api.auth import UserDep
from swellchart.api.calibrated import CalibratorDep
from swellchart.api.gaps import NowDep
from swellchart.calibration.serve import Calibrator
from swellchart.contract import CalibratedLikelihood
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.data.timeframes import DURATION
from swellchart.db import UserSettingsStore, get_user_settings_store
from swellchart.domain import (
    Degree,
    Direction,
    EntryKind,
    Pattern,
    PlanStatus,
    SetupType,
    Side,
    Timeframe,
)
from swellchart.planner.lifecycle import (
    NOTE,
    JournalEntry,
    PlanConflict,
    StoredPlan,
    draft_now,
    level_bar,
    management_hints,
)
from swellchart.planner.plans import Price2, draft_at, order_end
from swellchart.planner.sizing import SizingLimit, portfolio_guard
from swellchart.planner.store import Guard, PlanStore, get_plan_store
from swellchart.settings import UserSettings

router = APIRouter(tags=["plans"])

DEFAULT_LIMIT, MAX_LIMIT = 50, 200

PlanStoreDep = Annotated[PlanStore, Depends(get_plan_store)]
UserStoreDep = Annotated[UserSettingsStore, Depends(get_user_settings_store)]
MarketReaderDep = Annotated[MarketReader, Depends(get_market_reader)]


class PricePairOut(BaseModel):
    perp: float
    spot: float  # the analysed series' equivalent, approximate


class LinePointOut(BaseModel):
    at: datetime  # ts_open of a bar (the pivot's bar for B and D)
    price: PricePairOut


class EntryLineOut(BaseModel):
    """A moving entry: the B-D line it follows."""

    b: LinePointOut
    d: LinePointOut
    at: datetime  # ts_open of the bar `entry.price` is for
    levels: list[LinePointOut]  # the entry per bar, from the plan's first to its last


class PlanEntryOut(BaseModel):
    kind: EntryKind
    price: PricePairOut
    zone: tuple[PricePairOut, PricePairOut] | None
    rule: str
    line: EntryLineOut | None = None  # None for a fixed entry


class PlanStopOut(BaseModel):
    price: PricePairOut
    invalidation: PricePairOut
    rule: str  # why the invalidation is where it is


class PlanTargetOut(BaseModel):
    zone: tuple[float, float]
    zone_spot: tuple[float, float]
    basis: list[str]
    strength: float
    confluence: list[str]
    reward_to_risk: float


class PlanSizingOut(BaseModel):
    qty: float
    notional_usd: float
    leverage: float
    margin_usd: float
    margin_budget_usd: float
    liquidation_price: float
    maintenance_margin_rate: float
    risk_tier: int
    risk_usd: float
    risk_pct: float
    requested_risk_pct: float
    equity_usd: float
    fees_usd: float
    funding_rate: float
    funding_interval_hours: float
    holding_hours: float
    funding_estimate_usd: float
    limits: list[SizingLimit]


class PlanWarningOut(BaseModel):
    code: str
    message: str


class PlanScenarioOut(BaseModel):
    scenario_id: str
    as_of: datetime
    timeframe: Timeframe
    degree: Degree
    pattern: Pattern
    direction: Direction
    position: str
    rank: int | None
    relative_confidence: float
    calibrated: CalibratedLikelihood | None = None  # measured on closed plans


class JournalOut(BaseModel):
    id: int
    taken: bool
    fill_price: float | None
    exit_price: float | None
    notes: str | None
    created_at: datetime
    from_fills: bool = False  # written by confirming a match, see /matches


def _pair_out(p: Price2) -> PricePairOut:
    return PricePairOut(perp=p.perp, spot=p.spot)


def _line(plan: StoredPlan, now: datetime) -> EntryLineOut | None:
    d = plan.draft
    moving = d.entry.moving
    if moving is None:
        return None
    line, basis = moving.line, d.basis.value
    step = DURATION[d.timeframe]
    levels = []
    bar = d.as_of
    while bar < order_end(d):
        levels.append(LinePointOut(at=bar, price=_pair_out(draft_at(d, bar).entry.price)))
        bar += step

    def pivot(at: datetime, price: float) -> LinePointOut:
        return LinePointOut(at=at, price=PricePairOut(perp=price + basis, spot=price))

    return EntryLineOut(
        b=pivot(line.b_ts, line.b_price),
        d=pivot(line.d_ts, line.d_price),
        at=level_bar(plan, now),
        levels=levels,
    )


class PlanOut(BaseModel):
    id: int
    status: PlanStatus
    instrument: str  # the perpetual
    analysis_instrument: str  # the wave series
    timeframe: Timeframe
    scenario: PlanScenarioOut
    setup_type: SetupType
    side: Side
    counter_trend: bool
    entry: PlanEntryOut
    stop: PlanStopOut
    targets: list[PlanTargetOut]
    reward_to_risk: float
    basis: float  # perpetual minus spot when the plan was made
    basis_at: datetime
    sizing: PlanSizingOut
    warnings: list[PlanWarningOut]
    hints: list[str]
    note: str = NOTE
    as_of: datetime
    created_at: datetime
    expires_at: datetime
    armed_at: datetime | None
    status_changed_at: datetime | None
    status_reason: str | None
    journal: list[JournalOut]

    @classmethod
    def of(
        cls,
        plan: StoredPlan,
        journal: list[JournalEntry],
        calibrated: CalibratedLikelihood | None = None,
        *,
        now: datetime,
    ) -> PlanOut:
        d = draft_now(plan, now)  # a moving entry's figures are those of the bar in question
        ref = d.scenario
        zone = d.entry.zone
        return cls(
            id=plan.id,
            status=plan.status,
            instrument=d.instrument,
            analysis_instrument=d.analysis_instrument,
            timeframe=d.timeframe,
            scenario=PlanScenarioOut(
                scenario_id=ref.id,
                as_of=ref.as_of,
                timeframe=ref.timeframe,
                degree=ref.degree,
                pattern=ref.pattern,
                direction=ref.direction,
                position=ref.position,
                rank=ref.rank,
                relative_confidence=ref.relative_confidence,
                calibrated=calibrated,
            ),
            setup_type=d.setup_type,
            side=d.side,
            counter_trend=d.counter_trend,
            entry=PlanEntryOut(
                kind=d.entry.kind,
                price=_pair_out(d.entry.price),
                zone=(_pair_out(zone[0]), _pair_out(zone[1])) if zone is not None else None,
                rule=d.entry.rule,
                line=_line(plan, now),
            ),
            stop=PlanStopOut(
                price=_pair_out(d.stop),
                invalidation=_pair_out(d.invalidation),
                rule=d.invalidation_rule,
            ),
            targets=[
                PlanTargetOut(
                    zone=(t.low.perp, t.high.perp),
                    zone_spot=(t.low.spot, t.high.spot),
                    basis=list(t.basis),
                    strength=t.strength,
                    confluence=list(t.confluence),
                    reward_to_risk=t.rr,
                )
                for t in d.targets
            ],
            reward_to_risk=d.rr_tp1,
            basis=d.basis.value,
            basis_at=d.basis.at,
            sizing=PlanSizingOut(
                **{
                    **{
                        k: getattr(d.sizing, k) for k in PlanSizingOut.model_fields if k != "limits"
                    },
                    "limits": [SizingLimit(x) for x in d.sizing.limits],
                }
            ),
            warnings=[PlanWarningOut(code=w.code, message=w.message) for w in d.warnings],
            hints=management_hints(
                d.side,
                moving=d.entry.moving is not None and plan.status is PlanStatus.PROPOSED,
            ),
            as_of=d.as_of,
            created_at=plan.created_at,
            # A moving entry's waiting order can end before the plan's bar limit.
            expires_at=order_end(d) if plan.status is PlanStatus.PROPOSED else d.expires_at,
            armed_at=plan.armed_at,
            status_changed_at=plan.status_changed_at,
            status_reason=plan.status_reason,
            journal=[
                JournalOut(
                    id=j.id,
                    taken=j.taken,
                    fill_price=j.fill_price,
                    exit_price=j.exit_price,
                    notes=j.notes,
                    created_at=j.created_at,
                    from_fills=j.from_fills,
                )
                for j in journal
            ],
        )


class PortfolioOut(BaseModel):
    equity_usd: float | None
    risk_usd: float  # armed and taken plans
    risk_pct: float | None
    limit: float
    warning: str | None


class PlanListOut(BaseModel):
    plans: list[PlanOut]
    portfolio: PortfolioOut


# Postgres stores no NUL character: refused here, not by the database.
NO_NUL = r"^[^\x00]*$"
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=NO_NUL)]


class JournalIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    taken: bool
    fill_price: float | None = Field(default=None, gt=0)
    exit_price: float | None = Field(default=None, gt=0)
    notes: Notes | None = None

    @model_validator(mode="after")
    def _a_plan_not_taken_has_notes_only(self) -> Self:
        if not self.taken:
            if self.fill_price is not None or self.exit_price is not None:
                raise ValueError("A plan that was not taken has no fill or exit price")
            if not self.notes:
                raise ValueError("Say why in the notes")
        return self


def member_settings(store: UserSettingsStore, user_id: UUID) -> UserSettings:
    try:
        return UserSettings.from_overrides(store.load_overrides(user_id))
    except PydanticValidationError:
        return UserSettings()


def member_guard(settings: UserSettings) -> Guard | None:
    equity = settings.risk.account_equity_usd
    return Guard(equity, settings.risk.portfolio_risk_warning) if equity is not None else None


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Plan not found")


def one_plan(
    plans: PlanStore,
    user_id: UUID,
    plan: StoredPlan | None,
    now: datetime,
    calibrator: Calibrator,
) -> PlanOut:
    if plan is None:
        raise _not_found()
    journal = plans.journal(user_id, [plan.id])[plan.id]
    # The figure is that of the plan as it was made, also when its entry has moved since.
    return PlanOut.of(plan, journal, calibrator.for_plan(plan.draft), now=now)


@router.get("/plans")
def list_plans(
    member: UserDep,
    plans: PlanStoreDep,
    users: UserStoreDep,
    market: MarketReaderDep,
    now: NowDep,
    calibrator: CalibratorDep,
    status_: Annotated[list[PlanStatus] | None, Query(alias="status")] = None,
    instrument: str | None = None,
    tf: Timeframe | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
) -> PlanListOut:
    """The caller's plans, newest first, and their portfolio guard: the summed risk of armed and
    taken plans against `risk.portfolio_risk_warning` of their equity."""
    if tf is Timeframe.M1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Plans run on 15m and above")
    instrument_id: int | None = None
    if instrument is not None:
        found = next((i for i in market.instruments() if i.key == instrument), None)
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown instrument")
        instrument_id = found.id
    user_id = member.user_id
    stored = plans.list_plans(
        user_id, statuses=status_, instrument_id=instrument_id, tf=tf, limit=limit
    )
    journals = plans.journal(user_id, [p.id for p in stored])
    settings = member_settings(users, user_id)
    equity = settings.risk.account_equity_usd
    risk_usd = plans.portfolio_risk(user_id)
    limit_ = settings.risk.portfolio_risk_warning
    warning = portfolio_guard([risk_usd], equity, limit=limit_) if equity is not None else None
    return PlanListOut(
        plans=[
            PlanOut.of(p, journals.get(p.id, []), calibrator.for_plan(p.draft), now=now)
            for p in stored
        ],
        portfolio=PortfolioOut(
            equity_usd=equity,
            risk_usd=risk_usd,
            risk_pct=risk_usd / equity if equity is not None else None,
            limit=limit_,
            warning=warning.message if warning is not None else None,
        ),
    )


@router.get("/plans/{plan_id}")
def get_plan(
    member: UserDep, plans: PlanStoreDep, now: NowDep, calibrator: CalibratorDep, plan_id: int
) -> PlanOut:
    return one_plan(plans, member.user_id, plans.get(member.user_id, plan_id), now, calibrator)


@router.post("/plans/{plan_id}/dismiss")
def dismiss_plan(
    member: UserDep,
    plans: PlanStoreDep,
    users: UserStoreDep,
    now: NowDep,
    calibrator: CalibratorDep,
    plan_id: int,
) -> PlanOut:
    """Dismiss a proposed or armed plan; it is never proposed again."""
    guard = member_guard(member_settings(users, member.user_id))
    try:
        plan = plans.dismiss(member.user_id, plan_id, guard)
    except PlanConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, exc.message) from exc
    return one_plan(plans, member.user_id, plan, now, calibrator)


@router.post("/plans/{plan_id}/journal")
def journal_plan(
    member: UserDep,
    plans: PlanStoreDep,
    users: UserStoreDep,
    now: NowDep,
    calibrator: CalibratorDep,
    plan_id: int,
    body: JournalIn,
    key: UUID | None = None,
) -> PlanOut:
    """Record a journal entry: `taken` marks the plan taken (with `fill_price`), an `exit_price`
    closes it; `taken: false` is a note on a plan not taken. Prices are the perpetual's.

    `key` is made by the browser, one per entry: a repeat stores nothing and returns the plan. It is
    a query parameter because `JournalIn` forbids unknown fields: a key in the body would make the
    previous API, which still runs for minutes beside a newer web app, refuse every entry."""
    guard = member_guard(member_settings(users, member.user_id))
    try:
        plan = plans.add_journal(
            member.user_id,
            plan_id,
            taken=body.taken,
            fill_price=body.fill_price,
            exit_price=body.exit_price,
            notes=body.notes or None,
            guard=guard,
            key=key,
        )
    except PlanConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, exc.message) from exc
    return one_plan(plans, member.user_id, plan, now, calibrator)
