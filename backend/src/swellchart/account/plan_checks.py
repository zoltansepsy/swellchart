"""What a plan card says about the member's open position (M9·2, #36). Pure.

Worked out whenever a plan is read and never stored: the position moves, the plan does not.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from swellchart.account.figures import stamp
from swellchart.account.freshness import is_old
from swellchart.account.live import LiveAccount
from swellchart.account.matching import window
from swellchart.account.model import StoredPosition
from swellchart.account.risk import loss, loss_at_stops
from swellchart.domain import MarginMode, PlanStatus, Side
from swellchart.planner.lifecycle import StoredPlan, draft_now
from swellchart.planner.plans import PlanDraft, PlanWarning, PlanWarningCode
from swellchart.settings import RiskSettings

STOP_TOLERANCE = 0.0005  # a stop this far from the plan's, as a share of it, counts as the same
RISK_TOLERANCE = 1.05  # a position may risk this much of its plans' risk before it is "more"
_LIVE = frozenset({PlanStatus.PROPOSED, PlanStatus.ARMED, PlanStatus.TAKEN})
StopDiffers = Literal["closer", "further"]


def positions_read_at(live: LiveAccount) -> str | None:
    """The time to name beside what the positions say when they are old, else None."""
    read_at = None if live.connection is None else live.connection.state_read_at
    return None if read_at is None or not is_old(read_at, live.now) else stamp(read_at)


def plan_position(plan: StoredPlan, live: LiveAccount) -> StoredPosition | None:
    """The open position of a taken plan: on its instrument and side."""
    if plan.status is not PlanStatus.TAKEN:
        return None
    d = plan.draft
    return next(
        (p for p in live.positions if p.instrument_id == d.instrument_id and p.side is d.side),
        None,
    )


@dataclass(frozen=True, slots=True)
class TakenPlans:
    """The member's taken plans, and which of their plans have fills linked."""

    plans: Sequence[StoredPlan] = ()
    filled: frozenset[int] = frozenset()


def _may_hold(plan: StoredPlan, p: StoredPosition, filled: frozenset[int]) -> bool:
    """Whether a taken plan can be part of the open position. Left out is only a plan marked taken
    before the position was opened, whose order had ended by then and which has no fills linked:
    it is of an earlier trade that was never closed in the journal."""
    if p.opened_at is None or plan.status_changed_at is None or plan.id in filled:
        return True
    # Marked taken while the order still waited: it can have filled afterwards.
    return plan.status_changed_at >= p.opened_at or window(plan)[1] >= p.opened_at


def sharing(plan: StoredPlan, live: LiveAccount, taken: TakenPlans) -> list[StoredPlan]:
    """The taken plans on the plan's position, this one included, unless the position is another
    plan's: this one is of an earlier trade (`_may_hold`) and another can be of the open one. With
    no other it stays, as `openTime` is not certain enough to hide a missing stop."""
    d = plan.draft
    position = plan_position(plan, live)
    others = [
        p
        for p in taken.plans
        if p.id != plan.id
        and p.draft.instrument_id == d.instrument_id
        and p.draft.side is d.side
        and (position is None or _may_hold(p, position, taken.filled))
    ]
    if position is not None and others and not _may_hold(plan, position, taken.filled):
        return others
    return [plan, *others]


def stop_differs(
    plan: StoredPlan, p: StoredPosition, shared: Sequence[StoredPlan]
) -> tuple[StopDiffers, float] | None:
    """How the position's stop differs from the plan's, and where it is. With several plans on the
    position, the nearest of its stops counts: each plan may have its own."""
    planned = plan.draft.stop.perp
    if len(shared) > 1:
        stops = [float(e.price) for e in p.exits if e.kind == "stop"]
    else:
        stops = [] if p.stop is None else [float(p.stop)]
    if not stops:
        return None
    stop = min(stops, key=lambda s: abs(s - planned))
    if abs(stop - planned) <= STOP_TOLERANCE * planned:
        return None
    closer = stop > planned if plan.draft.side is Side.LONG else stop < planned
    return ("closer" if closer else "further"), stop


def covers_all(p: StoredPosition) -> bool:
    return p.stop_qty is not None and p.stop_qty >= p.qty


def _price(value: float) -> str:
    return f"{value:,.8f}".rstrip("0").rstrip(".")


def _without_stops(
    p: StoredPosition, own_stop: float, drafts: Sequence[PlanDraft], risk: RiskSettings
) -> tuple[float, str]:
    """What a position without a stop would lose with the plans' stops placed, and the words for
    them: each plan's quantity at its own stop, what goes beyond their sum at `own_stop`."""
    entry = float(p.entry_price)
    rest, usd, used = float(p.qty), 0.0, set()
    # A position smaller than the plans together: those with the stops losing least are counted
    # first, so that the figure is the lowest it can be and raises no false warning.
    for d in sorted(drafts, key=lambda d: loss(p.side, 1.0, entry, d.stop.perp, risk)):
        covered = min(rest, d.sizing.qty)
        if covered > 0:
            usd += loss(p.side, covered, entry, d.stop.perp, risk)
            rest -= covered
            used.add(d.stop.perp)
    if rest > 0:
        usd += loss(p.side, rest, entry, own_stop, risk)
        used.add(own_stop)
    return usd, "the plan's stop" if used == {own_stop} else "the plans' stops"


def plan_warnings(
    plan: StoredPlan, live: LiveAccount, shared: Sequence[StoredPlan]
) -> list[PlanWarning]:
    """`shared` as `sharing` gives it."""
    connection = live.connection
    if connection is None or plan.status not in _LIVE:
        return []
    old = positions_read_at(live)
    suffix = "" if old is None else f" As of {old}."
    out: list[PlanWarning] = []

    def add(code: PlanWarningCode, text: str) -> None:
        out.append(PlanWarning(code.value, text + suffix))

    if connection.margin_mode in (MarginMode.CROSS, MarginMode.PORTFOLIO):
        add(
            PlanWarningCode.ACCOUNT_NOT_ISOLATED,
            f"Your Bybit account uses {connection.margin_mode.value} margin, not isolated: a loss "
            "on this trade could take more than its margin.",
        )
    p = plan_position(plan, live)
    if p is None or plan not in shared:
        return out
    name = f"your {p.symbol} position"
    if not covers_all(p):
        if p.stop is not None:
            text = f"The stops cover {p.stop_qty:f} of the {p.qty:f} of {name}."
        elif p.trailing_stop is not None:
            text = (
                f"The only stop on {name} is a trailing stop, which may not be active: nothing "
                "else closes it."
            )
        else:
            text = f"There is no stop on {name}."
        add(PlanWarningCode.POSITION_NO_STOP, text)
    differs = stop_differs(plan, p, shared)
    if differs is not None:
        how, stop = differs
        add(
            PlanWarningCode.POSITION_STOP_DIFFERS,
            f"The stop on {name}, {_price(stop)}, is "
            f"{'closer' if how == 'closer' else 'further away'} than the plan's, "
            f"{_price(plan.draft.stop.perp)}.",
        )
    # What each card shows: a moving entry's figures are those of the bar in question.
    drafts = [draft_now(s, live.now) for s in shared]
    stops = sum(e.kind == "stop" for e in p.exits)
    if stops:
        risks = loss_at_stops(p, plan.draft.stop.perp, live.figures.risk)
        where = "its stop" if stops == 1 else "its stops"
    else:
        risks, where = _without_stops(p, plan.draft.stop.perp, drafts, live.figures.risk)
    planned = sum(d.sizing.risk_usd for d in drafts)
    if risks > RISK_TOLERANCE * planned:
        whose = "the plan's" if len(shared) == 1 else f"the {len(shared)} plans' together"
        add(
            PlanWarningCode.POSITION_SIZE_RISKS_MORE,
            f"At its size {name} risks ${risks:,.0f} to {where}, more than {whose} "
            f"${planned:,.0f}.",
        )
    if p.auto_add_margin:
        add(
            PlanWarningCode.POSITION_AUTO_MARGIN,
            f"Auto-add margin is on for {name}: Bybit can add to its margin from your balance.",
        )
    return out
