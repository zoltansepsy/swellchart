"""Which plan a member's trade belongs to (M9·2, #36). Pure: no I/O, no clock.

A proposal is worked out again on every read and nothing is stored until the member confirms it.
A plan has at most one trade; an entry, the fills of one order within a trade, belongs to at most
one plan. Two plans can share one Bybit position, so entries are assigned, not whole trades.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from swellchart.account.model import StoredFill, StoredPosition
from swellchart.account.trades import Part, Trade, trades, vwap
from swellchart.domain import AccountStatus, PlanStatus, Side
from swellchart.planner.lifecycle import JournalEntry, PlanConflict, StoredPlan, draft_now
from swellchart.planner.plans import order_end

# The statuses of a plan that an unmatched entry can be proposed for.
_TAKES = (PlanStatus.PROPOSED, PlanStatus.ARMED, PlanStatus.EXPIRED, PlanStatus.TAKEN)


class MatchState(StrEnum):
    PROPOSED = "proposed"  # nothing stored
    UPDATE = "update"  # confirmed, and the fills now say more: closed since, or more entry fills
    CONFIRMED = "confirmed"  # as stored


@dataclass(frozen=True, slots=True)
class MatchData:
    plans: tuple[StoredPlan, ...]
    journal: Mapping[int, Sequence[JournalEntry]]  # by plan id
    fills: tuple[StoredFill, ...]
    positions: tuple[StoredPosition, ...]
    read_at: datetime | None  # of the positions
    fills_through: datetime | None
    status: AccountStatus
    last_sync_at: datetime | None


@dataclass(frozen=True, slots=True)
class Match:
    exec_id: str  # what POST /executions/{exec_id}/match takes
    state: MatchState
    plan: StoredPlan
    trade: Trade
    entry: tuple[Part, ...]  # the plan's opening parts, linked or not
    fill_price: float
    exit_price: float | None
    notes: str | None
    other_plans: tuple[int, ...]  # that these fills could belong to as well, best first


class UnknownPlan(Exception):  # noqa: N818
    """The member has no such plan."""


@dataclass(frozen=True, slots=True)
class MatchChange:
    opens: tuple[str, ...]  # exec ids to link to `plan`, or to mark no_plan when it is None
    closes: tuple[str, ...]  # exec ids to link as well: only closed, no opening part
    plan: StoredPlan | None
    left: StoredPlan | None  # loses its match


def window(plan: StoredPlan) -> tuple[datetime, datetime]:
    """When an entry can be proposed for the plan; both ends count."""
    d = plan.draft
    end = order_end(d) if plan.status is PlanStatus.PROPOSED else d.expires_at
    if plan.status is PlanStatus.EXPIRED and plan.status_changed_at is not None:
        end = min(end, plan.status_changed_at)
    return plan.created_at, end


def _fits(plan: StoredPlan, trade: Trade) -> bool:
    return trade.instrument_id == plan.draft.instrument_id and trade.side is plan.draft.side


def _homes(found: Sequence[Trade]) -> dict[int, int]:
    """Plan id to the index of the first trade with a fill linked to it by what it opened."""
    homes: dict[int, int] = {}
    for i, trade in enumerate(found):
        for part in trade.opens:
            if part.fill.trade_plan_id is not None:
                homes.setdefault(part.fill.trade_plan_id, i)
    return homes


@dataclass(frozen=True, slots=True)
class _Entry:
    """The opening parts of one order within one trade that no one has decided about."""

    trade: int  # index into the trades
    parts: tuple[Part, ...]

    @property
    def at(self) -> datetime:
        return self.parts[0].fill.ts


def _entries(found: Sequence[Trade]) -> list[_Entry]:
    entries: list[_Entry] = []
    for i, trade in enumerate(found):
        orders: dict[str, list[Part]] = {}
        for part in trade.opens:
            if part.fill.trade_plan_id is None and not part.fill.no_plan:
                orders.setdefault(part.fill.order_id, []).append(part)
        entries += [_Entry(i, tuple(parts)) for parts in orders.values()]
    return sorted(entries, key=lambda e: (e.at, e.parts[0].fill.exec_id))


def _rank(plan: StoredPlan, parts: Sequence[Part]) -> tuple[float, float, int, datetime]:
    """Best first: the entry price nearest the plan's (as it stood then), then the newer plan."""
    at = parts[0].fill.ts
    planned = draft_now(plan, at).entry.price.perp
    distance = abs(float(vwap(parts)) - planned) / planned
    return (distance, -plan.created_at.timestamp(), -plan.id, at)


def _assign(
    plans: Sequence[StoredPlan], found: Sequence[Trade], entries: Sequence[_Entry]
) -> dict[int, list[_Entry]]:
    """Plan id to the entries proposed for it."""
    homes = _homes(found)
    by_book: dict[tuple[int | None, Side], list[_Entry]] = {}
    for e in entries:  # sorted by time
        trade = found[e.trade]
        by_book.setdefault((trade.instrument_id, trade.side), []).append(e)
    times = {book: [e.at for e in of] for book, of in by_book.items()}
    pairs: list[tuple[tuple[float, float, int, datetime], StoredPlan, _Entry]] = []
    for plan in plans:
        if plan.status not in _TAKES:
            continue
        book = (plan.draft.instrument_id, plan.draft.side)
        of_book = by_book.get(book, [])
        start, end = window(plan)
        lo, hi = bisect_left(times.get(book, []), start), bisect_right(times.get(book, []), end)
        for e in of_book[lo:hi]:
            if homes.get(plan.id, e.trade) == e.trade:
                pairs.append((_rank(plan, e.parts), plan, e))
    assigned: dict[int, list[_Entry]] = {}
    taken: set[_Entry] = set()
    for _, plan, e in sorted(pairs, key=lambda p: (p[0], p[2].parts[0].fill.exec_id)):
        if e not in taken and homes.get(plan.id, e.trade) == e.trade:
            homes[plan.id] = e.trade
            taken.add(e)
            assigned.setdefault(plan.id, []).append(e)
    return assigned


def _others(
    plan: StoredPlan,
    plans: Sequence[StoredPlan],
    found: Sequence[Trade],
    index: int,
    entry: Sequence[Part],
) -> tuple[int, ...]:
    homes = _homes(found)
    ranked = []
    for other in plans:
        if other.id == plan.id or other.status not in _TAKES or not _fits(other, found[index]):
            continue
        start, end = window(other)
        if start <= entry[0].fill.ts <= end and homes.get(other.id, index) == index:
            ranked.append((_rank(other, entry), other.id))
    return tuple(plan_id for _, plan_id in sorted(ranked))


def _by_time(parts: Sequence[Part]) -> tuple[Part, ...]:
    return tuple(sorted(parts, key=lambda p: (p.fill.ts, p.fill.exec_id)))


def _exit(trade: Trade, entry: Sequence[Part], fills_through: datetime | None) -> float | None:
    """The average price that closed it, once it is flat and the fills are complete past that."""
    if trade.flat_at is None or fills_through is None or trade.flat_at > fills_through:
        return None
    closes = [p for p in trade.closes if p.fill.ts >= entry[0].fill.ts]
    return float(vwap(closes)) if closes else None


def _match(
    plan: StoredPlan,
    data: MatchData,
    found: Sequence[Trade],
    index: int,
    new: Sequence[Part],
) -> Match:
    trade = found[index]
    linked = [p for p in trade.opens if p.fill.trade_plan_id == plan.id]
    entry = _by_time([*linked, *new])
    exit_price = _exit(trade, entry, data.fills_through)
    stored = next((j for j in data.journal.get(plan.id, ()) if j.from_fills), None)
    average = float(vwap(entry))
    stored_fill = average if stored is None or stored.fill_price is None else stored.fill_price
    stored_exit = None if stored is None else stored.exit_price
    notes = None if stored is None else stored.notes
    fill_price, exit_, first = average, exit_price, entry[0]
    if not linked:
        state = MatchState.PROPOSED
    elif new:
        state = MatchState.UPDATE
        exit_ = stored_exit if exit_price is None else exit_price
        first = _by_time(new)[0]
    elif plan.status is PlanStatus.TAKEN and stored_exit is None and exit_price is not None:
        state = MatchState.UPDATE
        fill_price = stored_fill
    else:
        state = MatchState.CONFIRMED
        fill_price, exit_ = stored_fill, stored_exit
    return Match(
        first.fill.exec_id,
        state,
        plan,
        trade,
        entry,
        fill_price,
        exit_,
        notes,
        _others(plan, data.plans, found, index, entry),
    )


def matches(data: MatchData) -> list[Match]:
    """Every plan's match, proposed or confirmed, the newest trade first."""
    return _matches(data, trades(data.fills, data.positions, data.read_at))


def _matches(data: MatchData, found: Sequence[Trade]) -> list[Match]:
    homes = _homes(found)
    assigned = _assign(data.plans, found, _entries(found))
    result: list[Match] = []
    for plan in data.plans:
        entries = assigned.get(plan.id, [])
        index = entries[0].trade if entries else homes.get(plan.id)
        if index is None:
            continue
        new = _by_time([p for e in entries for p in e.parts])
        result.append(_match(plan, data, found, index, new))
    return sorted(result, key=lambda m: (m.trade.opens[0].fill.ts, m.plan.id), reverse=True)


def _group(data: MatchData, found: Sequence[Trade], trade: Trade, opened: Part) -> tuple[Part, ...]:
    """The fills that go where the fill `opened` belongs to goes."""
    linked = opened.fill.trade_plan_id
    if linked is not None:
        return tuple(p for p in trade.opens if p.fill.trade_plan_id == linked)
    for m in _matches(data, found):
        unlinked = tuple(p for p in m.entry if p.fill.trade_plan_id is None)
        if any(p.fill.exec_id == opened.fill.exec_id for p in unlinked):
            return unlinked
    return tuple(
        p
        for p in trade.opens
        if p.fill.trade_plan_id is None and p.fill.order_id == opened.fill.order_id
    )


def change(data: MatchData, exec_id: str, plan_id: int | None, *, closing: bool) -> MatchChange:
    """What saying "the fill `exec_id` belongs to `plan_id`" (or to none) changes. `closing`: the
    member sent an exit price, so the fills that closed the trade are linked too."""
    found = trades(data.fills, data.positions, data.read_at)
    hit = next(
        ((i, t, p) for i, t in enumerate(found) for p in t.opens if p.fill.exec_id == exec_id),
        None,
    )
    if hit is None:
        raise PlanConflict(
            "This fill opened no position on a plan's instrument: choose the fill that did"
        )
    index, trade, opened = hit
    group = _group(data, found, trade, opened)
    opens = tuple(p.fill.exec_id for p in group)
    by_id = {p.id: p for p in data.plans}
    was = opened.fill.trade_plan_id
    left = by_id.get(was) if was is not None and was != plan_id else None
    if plan_id is None:
        return MatchChange(opens, (), None, left)

    plan = by_id.get(plan_id)
    if plan is None:
        raise UnknownPlan
    if not _fits(plan, trade):
        raise PlanConflict("This fill is on another instrument or side than the plan")
    if group[0].fill.ts < plan.created_at:
        raise PlanConflict("This fill is older than the plan")
    if plan.status is PlanStatus.DISMISSED:
        raise PlanConflict("You dismissed this plan: record the trade in its journal instead")
    if any(
        j.taken and not j.from_fills and j.exit_price is not None
        for j in data.journal.get(plan.id, ())
    ):
        raise PlanConflict("This plan is already closed in its journal")
    if _homes(found).get(plan.id, index) != index:
        raise PlanConflict("This plan is already matched with another trade")

    closes: tuple[str, ...] = ()
    if closing and trade.flat_at is not None:
        mine = [p for p in trade.opens if p.fill.trade_plan_id == plan.id]
        start = _by_time([*mine, *group])[0].fill.ts
        # `left` loses its fills first, so those are free as well.
        free = {None, plan.id, was}
        closes = tuple(
            p.fill.exec_id
            for p in trade.closes
            # A fill that turns the position is linked by what it opened, never as an exit.
            if p.fill.ts >= start and p.qty == p.fill.qty and p.fill.trade_plan_id in free
        )
    return MatchChange(opens, closes, plan, left)
