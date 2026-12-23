"""Which plan a member's trade belongs to (M9·2, #36). Pure: no I/O, no clock.

A proposal is worked out again on every read and nothing is stored until the member confirms it.
A confirmation names its fills, so the member stores what they saw and nothing that arrived since.
A plan has at most one trade; an entry, the fills of one order within a trade, is proposed for at
most one plan. Two plans can share one Bybit position, so entries are assigned, not whole trades.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from swellchart.account.model import StoredFill, StoredPosition
from swellchart.account.trades import OPENS, Part, Trade, opened_qty, trades, vwap
from swellchart.data.timeframes import bucket_start
from swellchart.domain import AccountStatus, PlanStatus, Side
from swellchart.planner.lifecycle import JournalEntry, PlanConflict, StoredPlan
from swellchart.planner.plans import draft_at, moving_entries, order_end

# The statuses of a plan that an unmatched entry can be proposed for.
_TAKES = (PlanStatus.PROPOSED, PlanStatus.ARMED, PlanStatus.EXPIRED, PlanStatus.TAKEN)
# How far the average price of fills read again may be from the price kept in the journal, for the
# plan to be offered them again (the member may have edited it).
RETAKE_WITHIN = 0.005
_NOT_ONE_TRADE = "These are not fills of one trade on a plan's instrument"
_ANOTHER_TRADE = "This plan is already matched with another trade"


class MatchState(StrEnum):
    PROPOSED = "proposed"  # nothing stored
    UPDATE = "update"  # confirmed, and the fills now say more: closed since, or more entry fills
    CONFIRMED = "confirmed"  # as stored
    NONE = "none"  # the member said the fills belong to none of their plans


@dataclass(frozen=True, slots=True)
class MatchData:
    plans: tuple[StoredPlan, ...]
    journal: Mapping[int, Sequence[JournalEntry]]  # by plan id
    fills: tuple[StoredFill, ...]  # the newest of the plans' instruments: trades are built of these
    positions: tuple[StoredPosition, ...]
    read_at: datetime | None  # of the positions
    fills_through: datetime | None
    status: AccountStatus
    last_sync_at: datetime | None
    # Linked to one of the plans, or named in a request: needed however old they are.
    kept: tuple[StoredFill, ...] = ()


@dataclass(frozen=True, slots=True)
class Match:
    state: MatchState
    plan: StoredPlan
    fills: tuple[Part, ...]  # the plan's opening parts, linked or not
    exit_fills: tuple[Part, ...]  # what closed them, when there is an exit price
    fill_price: float
    exit_price: float | None
    closed_at: datetime | None
    notes: str | None
    other_plans: tuple[int, ...]  # that these fills could belong to as well, best first


@dataclass(frozen=True, slots=True)
class Unplanned:
    """A trade's opening fills that the member said belong to none of their plans, and the plans
    they can still go to."""

    side: Side
    instrument_id: int
    fills: tuple[Part, ...]
    exit_fills: tuple[Part, ...]
    fill_price: float
    exit_price: float | None
    closed_at: datetime | None
    other_plans: tuple[int, ...]  # never empty, best first


UNPLANNED_SHOWN = 20  # the newest


class UnknownPlan(Exception):  # noqa: N818
    """The member has no such plan."""


@dataclass(frozen=True, slots=True)
class MatchChange:
    """With a plan, its fills become exactly `opens` and `closes`; without one, `opens` belong to
    none of the member's plans."""

    opens: tuple[str, ...]
    closes: tuple[str, ...]  # only closed, no opening part
    plan: StoredPlan | None
    left: StoredPlan | None  # loses its match


def window(plan: StoredPlan) -> tuple[datetime, datetime]:
    """When an entry can be proposed for the plan; both ends count."""
    d = plan.draft
    end = order_end(d) if plan.status is PlanStatus.PROPOSED else d.expires_at
    if plan.status is PlanStatus.EXPIRED and plan.status_changed_at is not None:
        end = min(end, plan.status_changed_at)
    return plan.created_at, end


def _order(part: Part) -> tuple[datetime, str]:
    return part.fill.ts, part.fill.exec_id


def _by_time(parts: Sequence[Part]) -> tuple[Part, ...]:
    return tuple(sorted(parts, key=_order))


def _planned(plan: StoredPlan) -> Callable[[datetime], float]:
    """The plan's perpetual entry as it stood at a time. A moving entry is worked out once a bar:
    matching asks for it for every pair of plan and entry."""
    d = plan.draft
    if d.entry.moving is None or plan.entry_bar is not None:  # fixed, or no longer moving
        price = draft_at(d, plan.entry_bar or d.as_of).entry.price.perp
        return lambda at: price
    moving = moving_entries(d)
    levels: dict[datetime, float] = {}

    def at_bar(at: datetime) -> float:
        bar = bucket_start(at, d.timeframe)
        if bar not in levels:
            levels[bar] = moving(bar)
        return levels[bar]

    return at_bar


@dataclass(frozen=True, slots=True, eq=False)
class _Entry:
    """The opening parts of one order within one trade that no one has decided about."""

    trade: int  # index into the trades
    parts: tuple[Part, ...]
    at: datetime
    price: float  # their average, worked out once


@dataclass(frozen=True, slots=True)
class _Book:
    """What is stored about the plans, beside the trades built from the fills."""

    found: list[Trade]
    linked: dict[int, list[StoredFill]]  # by plan id, oldest first
    matched: dict[int, JournalEntry]  # the entry a match wrote, by plan id
    homes: dict[int, int]  # plan id to the trade that holds its linked entry fills
    # Plans with linked entry fills that no trade holds (the history was cut, or is too old):
    # they have their trade, and nothing is added to it.
    apart: frozenset[int]

    def lost(self, plan_id: int) -> JournalEntry | None:
        """The stored entry of a plan whose fills are all gone (the account was connected again)."""
        return None if self.linked.get(plan_id) else self.matched.get(plan_id)


def _closed_by_hand(entries: Sequence[JournalEntry]) -> bool:
    """Such a plan takes no fills: confirming them is refused."""
    return any(j.taken and not j.from_fills and j.exit_price is not None for j in entries)


def _book(data: MatchData) -> _Book:
    found = trades(data.fills, data.positions, data.read_at)
    every = {f.exec_id: f for f in (*data.kept, *data.fills)}
    linked: dict[int, list[StoredFill]] = {}
    for f in sorted(every.values(), key=lambda f: (f.ts, f.exec_id)):
        if f.trade_plan_id is not None:
            linked.setdefault(f.trade_plan_id, []).append(f)
    matched = {
        plan_id: j for plan_id, entries in data.journal.items() for j in entries if j.from_fills
    }
    homes: dict[int, int] = {}
    held: dict[int, set[str]] = {}
    for i, trade in enumerate(found):
        for part in trade.opens:
            plan_id = part.fill.trade_plan_id
            if plan_id is not None and homes.setdefault(plan_id, i) == i:
                held.setdefault(plan_id, set()).add(part.fill.exec_id)
    apart = frozenset(
        plan_id
        for plan_id, fills in linked.items()
        if any(opened_qty(f) > 0 and f.exec_id not in held.get(plan_id, ()) for f in fills)
    )
    for plan_id in apart:
        homes.pop(plan_id, None)
    return _Book(found, linked, matched, homes, apart)


def _entries(found: Sequence[Trade]) -> tuple[list[_Entry], dict[int, list[tuple[int, Part]]]]:
    """The entries to assign, oldest first, and by plan id the parts that follow a decision: the
    rest of an order goes where its first linked part went. An order with a part that belongs to
    no plan is decided as well."""
    entries: list[_Entry] = []
    followers: dict[int, list[tuple[int, Part]]] = {}
    for i, trade in enumerate(found):
        owners: dict[str, int] = {}
        none: set[str] = set()
        for part in trade.opens:
            if part.fill.trade_plan_id is not None:
                owners.setdefault(part.fill.order_id, part.fill.trade_plan_id)
            elif part.fill.no_plan:
                none.add(part.fill.order_id)
        orders: dict[str, list[Part]] = {}
        for part in trade.opens:
            if part.fill.trade_plan_id is not None or part.fill.no_plan:
                continue
            owner = owners.get(part.fill.order_id)
            if owner is not None:
                followers.setdefault(owner, []).append((i, part))
            elif part.fill.order_id not in none:
                orders.setdefault(part.fill.order_id, []).append(part)
        entries += [
            _Entry(i, tuple(parts), parts[0].fill.ts, float(vwap(parts)))
            for parts in orders.values()
        ]
    entries.sort(key=lambda e: (e.at, e.parts[0].fill.exec_id))
    return entries, followers


def _retaken(
    stored: float, book: _Book, entries: Sequence[_Entry], of_window: Sequence[int]
) -> list[tuple[float, int]]:
    """(how far off, entry) for the entries a plan whose fills are gone could take back, `stored`
    being its journal's price. Each order counts as far off as the nearer of its own average and
    that of all the trade's entries in the window: the plan may have had them all, or shared the
    position with another."""
    by_trade: dict[int, list[int]] = {}
    for n in of_window:
        by_trade.setdefault(entries[n].trade, []).append(n)
    near: list[tuple[float, int]] = []
    for of_trade in by_trade.values():
        together = float(vwap([p for n in of_trade for p in entries[n].parts]))
        all_away = abs(together - stored) / stored
        for n in of_trade:
            away = min(all_away, abs(entries[n].price - stored) / stored)
            if away <= RETAKE_WITHIN:
                near.append((away, n))
    return near


def _assign(
    plans: Sequence[StoredPlan], data: MatchData, book: _Book, entries: Sequence[_Entry]
) -> tuple[dict[int, list[_Entry]], dict[int, int]]:
    """Plan id to the entries proposed for it, and to the trade it has after that. Best first: a
    plan whose fills are gone takes them back; then the entry price nearest the plan's, then the
    newer plan, then the earlier entry."""
    by_side: dict[tuple[int | None, Side], list[int]] = {}
    for n, e in enumerate(entries):  # sorted by time
        trade = book.found[e.trade]
        by_side.setdefault((trade.instrument_id, trade.side), []).append(n)
    times = {key: [entries[n].at for n in of] for key, of in by_side.items()}
    pairs: list[tuple[int, float, float, int, int, int]] = []
    for index, plan in enumerate(plans):
        lost = book.lost(plan.id)
        if plan.status is PlanStatus.DISMISSED or plan.id in book.apart:
            continue
        if _closed_by_hand(data.journal.get(plan.id, ())):
            continue
        if lost is None and plan.status not in _TAKES:
            continue
        key = (plan.draft.instrument_id, plan.draft.side)
        of_side, at = by_side.get(key, []), times.get(key, [])
        start, end = window(plan)
        planned = _planned(plan)
        home = book.homes.get(plan.id)  # only to leave out pairs that cannot be
        created = -plan.created_at.timestamp()
        of_window = of_side[bisect_left(at, start) : bisect_right(at, end)]
        if lost is not None:
            if lost.fill_price is not None:
                near = _retaken(lost.fill_price, book, entries, of_window)
                pairs += [(0, away, created, -plan.id, n, index) for away, n in near]
            continue
        for n in of_window:
            e = entries[n]
            if home is not None and home != e.trade:
                continue
            price = planned(e.at)
            pairs.append((1, abs(e.price - price) / price, created, -plan.id, n, index))
    pairs.sort()
    homes = dict(book.homes)
    assigned: dict[int, list[_Entry]] = {}
    taken: set[int] = set()
    for *_, n, index in pairs:
        plan, e = plans[index], entries[n]
        if n not in taken and homes.setdefault(plan.id, e.trade) == e.trade:
            taken.add(n)
            assigned.setdefault(plan.id, []).append(e)
    return assigned, homes


def _ranked(plans: Sequence[StoredPlan], entry: Sequence[Part]) -> tuple[int, ...]:
    """The plans whose window holds the entry's first fill, the nearest entry price first."""
    at, price = entry[0].fill.ts, float(vwap(entry))
    ranked = []
    for plan in plans:
        start, end = window(plan)
        if start <= at <= end:
            planned = _planned(plan)(at)
            distance = abs(price - planned) / planned
            ranked.append((distance, -plan.created_at.timestamp(), -plan.id))
    return tuple(-plan_id for _, _, plan_id in sorted(ranked))


def _others(
    plan: StoredPlan,
    plans: Sequence[StoredPlan],
    book: _Book,
    index: int | None,
    entry: Sequence[Part],
) -> tuple[int, ...]:
    key = (plan.draft.instrument_id, plan.draft.side)
    return _ranked(
        [
            other
            for other in plans
            if other.id != plan.id
            and other.status in _TAKES
            and (other.draft.instrument_id, other.draft.side) == key
            and other.id not in book.apart
            and book.homes.get(other.id, index) == index
        ],
        entry,
    )


def _exit(
    data: MatchData, trade: Trade, entry: Sequence[Part]
) -> tuple[tuple[Part, ...], float | None]:
    """What closed an entry, and its price once the trade is flat and the fills are complete past
    that moment."""
    closes = tuple(p for p in trade.closes if p.fill.ts >= entry[0].fill.ts)
    complete = (
        trade.flat_at is not None
        and data.fills_through is not None
        and trade.flat_at <= data.fills_through
    )
    return closes, float(vwap(closes)) if complete and closes else None


def _rebuilt(
    plan: StoredPlan, data: MatchData, book: _Book, index: int, new: Sequence[Part]
) -> Match:
    """The match of a plan whose trade the fills still show."""
    trade = book.found[index]
    linked = [p for p in trade.opens if p.fill.trade_plan_id == plan.id]
    entry = _by_time([*linked, *new])
    closes, seen = _exit(data, trade, entry)
    stored = book.matched.get(plan.id)
    average = float(vwap(entry))
    stored_fill = average if stored is None or stored.fill_price is None else stored.fill_price
    stored_exit = None if stored is None else stored.exit_price
    fill_price, exit_ = average, seen
    if not linked:
        state = MatchState.PROPOSED
    elif new:
        state = MatchState.UPDATE
        exit_ = stored_exit if seen is None else seen
    elif plan.status is PlanStatus.TAKEN and stored_exit is None and seen is not None:
        state = MatchState.UPDATE
        fill_price = stored_fill
    else:
        state = MatchState.CONFIRMED
        fill_price, exit_ = stored_fill, stored_exit
    return Match(
        state,
        plan,
        entry,
        () if exit_ is None else closes,
        fill_price,
        exit_,
        None if exit_ is None else trade.flat_at,
        None if stored is None else stored.notes,
        _others(plan, data.plans, book, index, entry),
    )


def _as_stored(plan: StoredPlan, data: MatchData, book: _Book) -> Match:
    """The match of a plan whose linked fills make no trade any more: what was stored."""
    linked = book.linked[plan.id]
    entry = tuple(Part(f, opened_qty(f)) for f in linked if opened_qty(f) > 0)
    closes = tuple(Part(f, f.qty) for f in linked if opened_qty(f) == 0)
    stored = book.matched.get(plan.id)
    exit_ = None if stored is None else stored.exit_price
    return Match(
        MatchState.CONFIRMED,
        plan,
        entry,
        () if exit_ is None else closes,
        float(vwap(entry)) if stored is None or stored.fill_price is None else stored.fill_price,
        exit_,
        closes[-1].fill.ts if exit_ is not None and closes else None,
        None if stored is None else stored.notes,
        _others(plan, data.plans, book, None, entry),
    )


def _unplanned(data: MatchData, book: _Book) -> list[Unplanned]:
    """One item per trade with opening fills marked `no_plan`, the newest first, with the plans
    that could take them: each could confirm exactly these fills (`change`)."""
    # A plan that holds opening fills could only take these along with its own.
    holding = {
        plan_id for plan_id, fills in book.linked.items() if any(opened_qty(f) > 0 for f in fills)
    }
    plans = [
        p
        for p in data.plans
        if p.id not in holding
        and p.status is not PlanStatus.DISMISSED
        and not _closed_by_hand(data.journal.get(p.id, ()))
        and (p.status in _TAKES or book.lost(p.id) is not None)
    ]
    found: list[Unplanned] = []
    for trade in book.found:
        entry = _by_time(
            [p for p in trade.opens if p.fill.no_plan and p.fill.trade_plan_id is None]
        )
        if not entry or trade.instrument_id is None:
            continue
        key = (trade.instrument_id, trade.side)
        others = _ranked([p for p in plans if (p.draft.instrument_id, p.draft.side) == key], entry)
        if not others:
            continue
        closes, exit_ = _exit(data, trade, entry)
        found.append(
            Unplanned(
                trade.side,
                trade.instrument_id,
                entry,
                () if exit_ is None else closes,
                float(vwap(entry)),
                exit_,
                None if exit_ is None else trade.flat_at,
                others,
            )
        )
    found.sort(key=lambda u: (u.fills[0].fill.ts, u.fills[0].fill.exec_id), reverse=True)
    return found[:UNPLANNED_SHOWN]


def matches(data: MatchData) -> list[Match]:
    """Every plan's match, proposed or confirmed, the newest trade first."""
    return _matches(data, _book(data))


def matches_and_unplanned(data: MatchData) -> tuple[list[Match], list[Unplanned]]:
    """Both lists from one building of the trades."""
    book = _book(data)
    return _matches(data, book), _unplanned(data, book)


def _matches(data: MatchData, book: _Book) -> list[Match]:
    entries, followers = _entries(book.found)
    assigned, homes = _assign(data.plans, data, book, entries)
    result: list[Match] = []
    for plan in data.plans:
        if plan.id in book.apart:
            result.append(_as_stored(plan, data, book))
            continue
        index = homes.get(plan.id)
        if index is None:
            continue
        new = [p for e in assigned.get(plan.id, []) for p in e.parts]
        if plan.status is not PlanStatus.DISMISSED and not _closed_by_hand(
            data.journal.get(plan.id, ())
        ):
            new += [
                p
                for i, p in followers.get(plan.id, [])
                if i == index and p.fill.ts >= plan.created_at
            ]
        result.append(_rebuilt(plan, data, book, index, new))
    return sorted(result, key=lambda m: (m.fills[0].fill.ts, m.plan.id), reverse=True)


def change(
    data: MatchData, fills: Sequence[str], exit_fills: Sequence[str], plan_id: int | None
) -> MatchChange:
    """What saying "these fills are the entry of `plan_id`'s trade, and these its exit" changes, or
    "these belong to none of my plans". Raises `UnknownPlan` and `PlanConflict`.

    Fills that are all linked to one plan are taken back or moved by that link alone; only fills
    that are not have to make a trade when rebuilt."""
    every = {f.exec_id: f for f in (*data.kept, *data.fills)}
    ids = tuple(dict.fromkeys(fills))
    exit_ids = tuple(dict.fromkeys(exit_fills))
    if any(i not in every for i in (*ids, *exit_ids)):
        raise PlanConflict(_NOT_ONE_TRADE)
    named = [every[i] for i in ids]
    if any(opened_qty(f) == 0 for f in named):
        raise PlanConflict("A fill named here opened no position: name the fills that did")
    by_id = {p.id: p for p in data.plans}
    plan = None
    if plan_id is not None:
        plan = by_id.get(plan_id)
        if plan is None:
            raise UnknownPlan

    owners = {f.trade_plan_id for f in named if f.trade_plan_id not in (None, plan_id)}
    if len(owners) > 1:
        raise PlanConflict("These fills belong to more than one match")
    was = next(iter(owners), None)
    if was is not None and any(
        f.trade_plan_id == was and opened_qty(f) > 0 and f.exec_id not in ids
        for f in every.values()
    ):
        raise PlanConflict(
            "These fills are part of another match: name all of its fills to move or undo it"
        )
    left = None if was is None else by_id.get(was)

    exits = [every[i] for i in exit_ids]
    owner = named[0].trade_plan_id
    one_match = (
        owner is not None
        and all(f.trade_plan_id == owner for f in (*named, *exits))
        and all(opened_qty(f) == 0 for f in exits)
    )
    first = min(f.ts for f in named)
    trade = None
    if one_match:
        closes = tuple(f.exec_id for f in exits)
    else:
        found = trades(data.fills, data.positions, data.read_at)
        trade = next((t for t in found if set(ids) <= {p.fill.exec_id for p in t.opens}), None)
        if trade is None:
            raise PlanConflict(_NOT_ONE_TRADE)
        closing = {p.fill.exec_id: p for p in trade.closes if p.fill.ts >= first}
        if any(i not in closing for i in exit_ids):
            raise PlanConflict("A fill named as an exit did not close this trade")
        # A fill that turns the position is linked by what it opened, never as an exit; one of
        # another plan's trade stays with it.
        closes = tuple(
            p.fill.exec_id
            for p in (closing[i] for i in exit_ids)
            if p.qty == p.fill.qty and p.fill.trade_plan_id in (None, plan_id, was)
        )
    if plan is None:
        return MatchChange(ids, (), None, left)

    d = plan.draft
    if any(f.instrument_id != d.instrument_id or OPENS[f.side] is not d.side for f in named):
        raise PlanConflict("These fills are on another instrument or side than the plan")
    if first < plan.created_at:
        raise PlanConflict("These fills are older than the plan")
    if plan.status is PlanStatus.DISMISSED:
        raise PlanConflict("You dismissed this plan: record the trade in its journal instead")
    if _closed_by_hand(data.journal.get(plan.id, ())):
        raise PlanConflict("This plan is already closed in its journal")
    theirs = {f.exec_id for f in every.values() if f.trade_plan_id == plan.id and opened_qty(f) > 0}
    if theirs and not theirs & set(ids):
        # Linking only the named fills would drop the ones the plan has.
        found = trades(data.fills, data.positions, data.read_at)
        opened = ({p.fill.exec_id for p in t.opens} for t in found)
        if any(theirs & o and set(ids) & o for o in opened):
            raise PlanConflict(
                "This plan already has a match in this trade: name its fills as well"
            )
        raise PlanConflict(_ANOTHER_TRADE)
    fewer = one_match and owner == plan.id  # the same match, with fewer of its fills
    same = set() if trade is None else {p.fill.exec_id for p in trade.opens}
    if not fewer and not theirs - set(ids) <= same:
        raise PlanConflict(_ANOTHER_TRADE)
    return MatchChange(ids, closes, plan, left)
