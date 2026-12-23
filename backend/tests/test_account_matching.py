"""Which plan a trade belongs to, and what confirming a match changes."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.account import matching
from swellchart.account.matching import (
    Match,
    MatchData,
    MatchState,
    UnknownPlan,
    Unplanned,
    change,
    matches,
    window,
)
from swellchart.account.model import StoredFill
from swellchart.account.trades import Part, trades, vwap
from swellchart.domain import AccountStatus, FillKind, FillSide, PlanStatus, Side
from swellchart.planner.lifecycle import JournalEntry, PlanConflict, Standing, StoredPlan
from swellchart.planner.plans import draft_at, moving_entries, order_end
from tests.match_fakes import clock, planned, stored_fill, worked_example
from tests.plan_fakes import HOUR, THRUST_AS_OF, thrust_draft

BUY, SELL = FillSide.BUY, FillSide.SELL
TICK = timedelta(microseconds=1)


def data(
    plans: list[StoredPlan],
    fills: list[StoredFill],
    *,
    journal: dict[int, list[JournalEntry]] | None = None,
    through: datetime | None = None,
    kept: list[StoredFill] | None = None,
) -> MatchData:
    return MatchData(
        tuple(plans),
        journal or {},
        tuple(fills),
        (),
        None,
        clock(23) if through is None else through,
        AccountStatus.OK,
        clock(23),
        tuple(kept or ()),
    )


def entry(
    fill: float, exit_: float | None = None, *, matched: bool = True, notes: str | None = None
) -> JournalEntry:
    before = Standing(PlanStatus.ARMED, None, clock(9)) if matched else None
    return JournalEntry(1, True, fill, exit_, notes, clock(12), matched, before)


def only(found: list[Match]) -> Match:
    assert len(found) == 1
    return found[0]


def ids(parts: Sequence[Part]) -> list[str]:
    return [p.fill.exec_id for p in parts]


def by_plan(found: list[Match]) -> dict[int, list[str]]:
    return {m.plan.id: ids(m.fills) for m in found}


def linked(fills: list[StoredFill], plan_id: int, *ids: str) -> list[StoredFill]:
    return [replace(f, trade_plan_id=plan_id) if f.exec_id in ids else f for f in fills]


def test_the_worked_example_step_by_step() -> None:
    fills = worked_example()
    plan = planned(17)

    first = only(matches(data([plan], fills[:2])))
    assert (first.state, ids(first.fills), first.exit_fills) == (
        MatchState.PROPOSED,
        ["e1", "e2"],
        (),
    )
    assert first.fill_price == 95006.0
    assert first.exit_price is None
    assert sum(p.qty for p in first.fills) == Decimal("0.10")

    taken = change(data([plan], fills[:2]), ["e1", "e2"], [], 17)
    assert (taken.opens, taken.closes, taken.left) == (("e1", "e2"), (), None)

    plan = replace(plan, status=PlanStatus.TAKEN)
    fills = linked(fills, 17, "e1", "e2")
    journal = {17: [entry(95006.0, notes="as planned")]}
    after = only(matches(data([plan], fills, journal=journal)))
    assert (after.state, ids(after.fills)) == (MatchState.UPDATE, ["e1", "e2"])
    assert ids(after.exit_fills) == ["e3", "e4"]
    assert [p.qty for p in after.exit_fills] == [Decimal("0.05"), Decimal("0.05")]
    assert after.fill_price == 95006.0
    assert after.exit_price == 100_000.0
    assert after.closed_at == clock(15)
    assert after.notes == "as planned"

    # e4 turns the position: it counts in the exit and is not linked as part of it.
    closing = change(data([plan], fills, journal=journal), ["e1", "e2"], ["e3", "e4"], 17)
    assert (closing.opens, closing.closes) == (("e1", "e2"), ("e3",))


def test_the_turned_rest_is_another_trade() -> None:
    plans = [planned(17), planned(18, side=Side.SHORT, entry=101_000.0)]
    found = matches(data(plans, worked_example()))
    assert [m.plan.id for m in found] == [18, 17]  # newest first
    assert ids(found[0].fills) == ["e4"]
    assert sum(p.qty for p in found[0].fills) == Decimal("0.02")
    assert found[0].exit_price is None


@pytest.mark.parametrize(
    ("at", "found"),
    [
        (clock(8) - TICK, False),
        (clock(8), True),
        (clock(8) + timedelta(hours=20), True),
        (clock(8) + timedelta(hours=20) + TICK, False),
    ],
)
def test_both_ends_of_the_window_count(at: datetime, found: bool) -> None:
    assert bool(matches(data([planned(1)], [stored_fill("a", at, BUY, "1")]))) is found


def test_a_plan_expired_early_takes_nothing_later() -> None:
    plan = planned(1, status=PlanStatus.EXPIRED, changed=clock(10))
    assert window(plan) == (clock(8), clock(10))
    assert matches(data([plan], [stored_fill("a", clock(10), BUY, "1")]))
    assert not matches(data([plan], [stored_fill("a", clock(10) + TICK, BUY, "1")]))


def moving_plan(plan_id: int = 1) -> StoredPlan:
    d = replace(thrust_draft(), instrument_id=1)
    assert d.entry.moving is not None
    return replace(planned(plan_id), draft=d, created_at=THRUST_AS_OF)


def test_a_waiting_moving_entry_ends_with_its_line() -> None:
    moving = moving_plan()
    assert window(moving) == (THRUST_AS_OF, order_end(moving.draft))
    armed = replace(moving, status=PlanStatus.ARMED)
    assert window(armed) == (THRUST_AS_OF, moving.draft.expires_at)


def test_a_moving_entry_is_compared_as_it_stood_at_the_fill() -> None:
    moving = moving_plan()
    d = moving.draft
    at = THRUST_AS_OF + 3 * HOUR
    then, made = draft_at(d, at).entry.price.perp, d.entry.price.perp
    assert then != made
    fixed = planned(
        2,
        entry=then + (made - then) / 4,
        side=d.side,
        created=THRUST_AS_OF,
        expires=d.expires_at,
    )
    fills = [stored_fill("a", at, BUY if d.side is Side.LONG else SELL, "1", str(then))]
    assert by_plan(matches(data([moving, fixed], fills))) == {1: ["a"]}


def test_the_quick_moving_entry_is_the_drafts() -> None:
    d = thrust_draft()
    at = moving_entries(d)
    for k in range(-1, 80):
        bar = d.as_of + k * HOUR
        assert at(bar) == draft_at(d, bar).entry.price.perp


@pytest.mark.parametrize(
    "plan",
    [
        planned(1, side=Side.SHORT),
        planned(1, instrument_id=2),
        planned(1, status=PlanStatus.DISMISSED),
        planned(1, status=PlanStatus.CLOSED),
    ],
)
def test_what_is_not_proposed(plan: StoredPlan) -> None:
    assert matches(data([plan], worked_example()[:2])) == []


def two_orders() -> list[StoredFill]:
    return [
        stored_fill("a", clock(10), BUY, "1", "95000", order_id="o1"),
        stored_fill("b", clock(11), BUY, "1", "97000", order_id="o2"),
    ]


def test_two_plans_share_a_position_by_nearest_price() -> None:
    near, far = planned(1, entry=97_100.0), planned(2, entry=94_900.0)
    found = matches(data([near, far], two_orders()))
    assert by_plan(found) == {1: ["b"], 2: ["a"]}
    for m in found:
        assert m.other_plans == tuple({1, 2} - {m.plan.id})


def test_the_fills_of_one_order_stay_together() -> None:
    fills = [
        stored_fill("a", clock(10), BUY, "1", "95010", order_id="o1"),
        stored_fill("b", clock(10, 1), BUY, "1", "94955", order_id="o1"),
    ]
    plans = [planned(1, entry=95_000.0), planned(2, entry=94_950.0)]
    assert [ids(m.fills) for m in matches(data(plans, fills))] == [["a", "b"]]


def test_a_tie_goes_to_the_newer_plan() -> None:
    older, newer = planned(1, created=clock(7)), planned(2, created=clock(9))
    best = only(matches(data([older, newer], worked_example()[:1])))
    assert best.plan.id == 2
    assert best.other_plans == (1,)


def test_a_plan_is_offered_one_trade() -> None:
    fills = [
        stored_fill("a", clock(9), BUY, "1", "95000"),
        stored_fill("b", clock(10), SELL, "1", "96000", closed="1"),
        stored_fill("c", clock(11), BUY, "1", "95100"),
    ]
    assert by_plan(matches(data([planned(1)], fills))) == {1: ["a"]}


def test_no_plan_is_not_proposed_again_and_the_next_trade_is() -> None:
    fills = [
        replace(stored_fill("a", clock(9), BUY, "1"), no_plan=True),
        stored_fill("b", clock(10), SELL, "1", closed="1"),
        stored_fill("c", clock(11), BUY, "1"),
    ]
    assert by_plan(matches(data([planned(1)], fills))) == {1: ["c"]}


def test_more_entry_fills_are_an_update() -> None:
    fills = linked(worked_example()[:2], 17, "e1")
    plan = planned(17, status=PlanStatus.TAKEN)
    found = only(matches(data([plan], fills, journal={17: [entry(95010.0)]})))
    assert (found.state, ids(found.fills), found.fill_price) == (
        MatchState.UPDATE,
        ["e1", "e2"],
        95006.0,
    )


# The member confirms what they saw -------------------------------------------------------------


def test_fills_that_arrive_after_the_read_are_not_linked() -> None:
    """The review's scenario a: 0.06 is shown, then more of the order and a second order come."""
    seen = [stored_fill("a", clock(10), BUY, "0.06", "95010", order_id="o1")]
    since = [
        stored_fill("b", clock(10, 1), BUY, "0.04", "94000", order_id="o1"),
        stored_fill("c", clock(10, 2), BUY, "0.10", "93000", order_id="o2"),
    ]
    plan = planned(1)
    assert change(data([plan], seen + since), ["a"], [], 1).opens == ("a",)
    after = only(
        matches(
            data(
                [replace(plan, status=PlanStatus.TAKEN)],
                linked(seen + since, 1, "a"),
                journal={1: [entry(95010.0)]},
            )
        )
    )
    assert (after.state, ids(after.fills)) == (MatchState.UPDATE, ["a", "b", "c"])
    assert after.fill_price == pytest.approx(93_800.0, abs=10)


def test_two_orders_can_go_to_two_plans() -> None:
    """Scenario b."""
    fills = [
        stored_fill("a", clock(10), BUY, "1", "95010", order_id="o1"),
        stored_fill("b", clock(10, 1), BUY, "1", "95005", order_id="o2"),
    ]
    plans = [planned(1, entry=95_000.0), planned(2, entry=94_950.0)]
    assert by_plan(matches(data(plans, fills))) == {1: ["a", "b"]}
    assert change(data(plans, fills), ["a"], [], 1).opens == ("a",)
    one = linked(fills, 1, "a")
    assert change(data(plans, one), ["b"], [], 2).left is None
    both = linked(one, 2, "b")
    taken = [replace(p, status=PlanStatus.TAKEN) for p in plans]
    journal = {1: [entry(95010.0)], 2: [entry(95005.0)]}
    found = matches(data(taken, both, journal=journal))
    assert by_plan(found) == {1: ["a"], 2: ["b"]}
    assert {m.state for m in found} == {MatchState.CONFIRMED}


def test_both_orders_can_be_taken_back_and_confirmed_again() -> None:
    """Scenario c."""
    fills = two_orders()
    plan = planned(1)
    both = linked(fills, 1, "a", "b")
    none = change(data([plan], both), ["a", "b"], [], None)
    assert (none.opens, none.plan) == (("a", "b"), None)
    assert none.left == plan
    nobody = [replace(f, no_plan=True) for f in fills]
    assert matches(data([plan], nobody)) == []
    assert change(data([plan], nobody), ["a", "b"], [], 1).opens == ("a", "b")


def test_a_match_is_moved_or_undone_as_a_whole() -> None:
    fills = linked(two_orders(), 1, "a", "b")
    plans = [planned(1), planned(2)]
    for to in (2, None):
        with pytest.raises(PlanConflict, match="part of another match"):
            change(data(plans, fills), ["a"], [], to)
    with pytest.raises(PlanConflict, match="more than one match"):
        change(
            data(plans, linked(two_orders(), 1, "a")[:1] + linked(two_orders(), 2, "b")[1:]),
            ["a", "b"],
            [],
            None,
        )
    # The same match with fewer fills.
    assert change(data(plans, fills), ["a"], [], 1).opens == ("a",)


def test_a_plan_with_a_match_in_the_trade_keeps_it() -> None:
    plans = [planned(1, entry=95_000.0), planned(2, entry=97_000.0)]
    one = linked(two_orders(), 1, "a")
    text = "already has a match in this trade"
    for fills in (one, linked(one, 2, "b")):
        with pytest.raises(PlanConflict, match=text):
            change(data(plans, fills), ["b"], [], 1)
        both = change(data(plans, fills), ["a", "b"], [], 1)
        assert both.opens == ("a", "b")
    assert change(data(plans, linked(one, 2, "b")), ["a", "b"], [], 1).left == plans[1]


# The rest of an order --------------------------------------------------------------------------


def parts_of_one_order(second_at: datetime) -> list[StoredFill]:
    return [
        stored_fill("a", clock(9, 59), BUY, "1", "95000", order_id="o1"),
        stored_fill("b", second_at, BUY, "1", "95000", order_id="o1"),
    ]


def test_the_rest_of_an_order_follows_its_plan_whatever_its_window_or_price() -> None:
    plans = [
        planned(1, entry=95_000.0),
        planned(2, entry=90_000.0, status=PlanStatus.TAKEN, expires=clock(10)),
    ]
    fills = linked(parts_of_one_order(clock(10, 1)), 2, "a")
    found = only(matches(data(plans, fills, journal={2: [entry(95000.0)]})))
    assert (found.plan.id, found.state, ids(found.fills)) == (2, MatchState.UPDATE, ["a", "b"])


def test_the_rest_of_an_order_that_belongs_to_no_plan_is_not_proposed() -> None:
    a, b = parts_of_one_order(clock(10, 1))
    assert matches(data([planned(1)], [replace(a, no_plan=True), b])) == []


# The exit --------------------------------------------------------------------------------------


def test_no_exit_until_the_fills_are_complete() -> None:
    plan = planned(17)
    fills = worked_example()
    assert only(matches(data([plan], fills, through=clock(14, 59)))).exit_price is None
    assert only(matches(data([plan], fills, through=clock(15)))).exit_price == 100_000.0


def shared_position() -> list[StoredFill]:
    """One long: an entry, a closing, a second entry, then the rest closed."""
    return [
        stored_fill("a", clock(9), BUY, "2", "95000"),
        stored_fill("x", clock(10), SELL, "1", "96000", closed="1"),
        stored_fill("b", clock(11), BUY, "1", "97000"),
        stored_fill("y", clock(12), SELL, "2", "98000", closed="2"),
    ]


def test_only_closings_after_the_entry_count() -> None:
    plans = [planned(1, entry=95_000.0), planned(2, entry=97_000.0, created=clock(10, 30))]
    second = next(m for m in matches(data(plans, shared_position())) if m.plan.id == 2)
    assert (ids(second.exit_fills), second.exit_price) == (["y"], 98_000.0)
    with pytest.raises(PlanConflict, match="did not close"):
        change(data(plans, shared_position()), ["b"], ["x", "y"], 2)


def test_a_closing_of_another_plan_stays_with_it() -> None:
    fills = linked(shared_position(), 1, "a", "x", "y")
    plans = [planned(1, status=PlanStatus.CLOSED), planned(2)]
    assert change(data(plans, fills), ["b"], ["y"], 2).closes == ()


def test_a_fill_that_turns_a_position_is_never_a_closing_one() -> None:
    fills = [
        stored_fill("a", clock(9), BUY, "1"),
        stored_fill("b", clock(10), SELL, "2", closed="1"),
    ]
    assert change(data([planned(1)], fills), ["a"], ["b"], 1).closes == ()


def test_edited_prices_survive_an_exit_update() -> None:
    plan = planned(17, status=PlanStatus.TAKEN)
    fills = linked(worked_example(), 17, "e1", "e2")
    found = only(matches(data([plan], fills, journal={17: [entry(95_100.0)]})))
    assert (found.state, found.fill_price, found.exit_price) == (
        MatchState.UPDATE,
        95_100.0,
        100_000.0,
    )
    closed = planned(17, status=PlanStatus.CLOSED)
    found = only(matches(data([closed], fills, journal={17: [entry(95_100.0, 99_000.0)]})))
    assert (found.state, found.fill_price, found.exit_price) == (
        MatchState.CONFIRMED,
        95_100.0,
        99_000.0,
    )


def test_refusals() -> None:
    fills = worked_example()

    def refused(plan: StoredPlan, fill_ids: list[str], text: str, **kw: object) -> None:
        with pytest.raises(PlanConflict, match=text):
            change(data([plan], fills, **kw), fill_ids, [], plan.id)  # type: ignore[arg-type]

    refused(planned(1), ["e3"], "opened no position")
    refused(planned(1), ["nothing"], "not fills of one trade")
    refused(planned(1), ["e1", "e4"], "not fills of one trade")
    refused(planned(1, side=Side.SHORT), ["e1"], "another instrument or side")
    refused(planned(1, instrument_id=2), ["e1"], "another instrument or side")
    refused(planned(1, created=clock(10, 1)), ["e1", "e2"], "older than the plan")
    refused(planned(1, status=PlanStatus.DISMISSED), ["e1"], "You dismissed")
    refused(
        planned(1, status=PlanStatus.CLOSED),
        ["e1"],
        "already closed",
        journal={1: [entry(1.0, 2.0, matched=False)]},
    )
    with pytest.raises(PlanConflict, match="did not close"):
        change(data([planned(1)], fills), ["e1"], ["e2"], 1)
    with pytest.raises(UnknownPlan):
        change(data([planned(1)], fills), ["e1"], [], 2)


def test_a_plan_has_one_trade() -> None:
    fills = [
        replace(stored_fill("a", clock(9), BUY, "1"), trade_plan_id=1),
        stored_fill("b", clock(10), SELL, "1", closed="1"),
        stored_fill("c", clock(11), BUY, "1"),
    ]
    plan = planned(1, status=PlanStatus.TAKEN)
    assert by_plan(matches(data([plan], fills))) == {1: ["a"]}
    with pytest.raises(PlanConflict, match="another trade"):
        change(data([plan], fills), ["c"], [], 1)


def test_a_fill_after_the_expiry_is_the_members_call() -> None:
    plan = planned(1, status=PlanStatus.EXPIRED, expires=clock(9))
    fills = [stored_fill("a", clock(10), BUY, "1")]
    assert matches(data([plan], fills)) == []
    assert change(data([plan], fills), ["a"], [], 1).opens == ("a",)


def test_moving_to_another_plan_takes_the_exits_along() -> None:
    fills = linked(worked_example(), 17, "e1", "e2", "e3")
    plans = [planned(17, status=PlanStatus.CLOSED), planned(18)]
    moved = change(data(plans, fills), ["e1", "e2"], ["e3", "e4"], 18)
    assert (moved.opens, moved.closes) == (("e1", "e2"), ("e3",))
    assert moved.left == plans[0]


# Fills the history no longer shows --------------------------------------------------------------


def cut() -> list[StoredFill]:
    """A matched trade, then a change nobody explains, then a new entry."""
    return [
        *linked(worked_example()[:3], 17, "e1", "e2", "e3"),
        stored_fill("move", clock(16), BUY, "1", kind=FillKind.OTHER),
        stored_fill("later", clock(17), BUY, "1", "95000"),
    ]


def test_a_match_behind_the_cut_is_still_there_and_takes_nothing_new() -> None:
    plans = [planned(17, status=PlanStatus.CLOSED)]
    journal = {17: [entry(95_006.0, 99_000.0, notes="n")]}
    found = only(matches(data(plans, cut(), journal=journal)))
    assert (found.state, ids(found.fills), ids(found.exit_fills)) == (
        MatchState.CONFIRMED,
        ["e1", "e2"],
        ["e3"],
    )
    assert (found.fill_price, found.exit_price, found.notes) == (95_006.0, 99_000.0, "n")
    taken = [planned(17, status=PlanStatus.TAKEN)]
    assert by_plan(matches(data(taken, cut()))) == {17: ["e1", "e2"]}
    with pytest.raises(PlanConflict, match="another trade"):
        change(data(taken, cut()), ["later"], [], 17)


def test_a_linked_match_is_taken_back_or_moved_by_its_link_alone() -> None:
    plans = [planned(17, status=PlanStatus.CLOSED), planned(18)]
    # Too old to be among the fills trades are built of.
    old = data(plans, [], kept=cut()[:3])
    none = change(old, ["e1", "e2"], [], None)
    assert none.left == plans[0]
    moved = change(old, ["e1", "e2"], ["e3"], 18)
    assert (moved.opens, moved.closes, moved.left) == (("e1", "e2"), ("e3",), plans[0])
    assert only(matches(replace(old, plans=tuple(plans[:1])))).state is MatchState.CONFIRMED


def test_a_plan_whose_fills_are_gone_takes_them_back_first() -> None:
    """Disconnect and connect again: the fills come back unlinked, the journal entry stayed."""
    plans = [planned(17, status=PlanStatus.CLOSED), planned(18, entry=95_006.0)]
    journal = {17: [entry(95_006.0, 100_000.0, notes="n")]}
    found = only(matches(data(plans, worked_example(), journal=journal)))
    assert (found.plan.id, found.state, found.notes) == (17, MatchState.PROPOSED, "n")
    # And nothing at another price.
    other = [stored_fill("z", clock(10), BUY, "1", "90000")]
    assert matches(data(plans[:1], other, journal=journal)) == []


def test_after_a_reconnect_the_trade_as_a_whole_is_compared() -> None:
    """Two orders, each 1% from the journal's price; their average is on it."""
    plans = [planned(17, status=PlanStatus.CLOSED), planned(18, entry=90_000.0)]
    journal = {17: [entry(96_000.0, 100_000.0)]}
    found = matches(data(plans, two_orders(), journal=journal))
    assert by_plan(found) == {17: ["a", "b"]}


def test_after_a_reconnect_two_plans_of_one_position_take_their_own_back() -> None:
    plans = [planned(n, status=PlanStatus.CLOSED) for n in (17, 18)]
    journal = {17: [entry(95_000.0, 99_000.0)], 18: [entry(97_000.0, 99_000.0)]}
    found = matches(data(plans, two_orders(), journal=journal))
    assert by_plan(found) == {17: ["a"], 18: ["b"]}


def test_after_a_reconnect_plans_at_near_prices_take_their_own_back() -> None:
    """The average of both orders is within 0.5% of either plan's price too."""
    fills = [
        stored_fill("a", clock(10), BUY, "0.06", "95010", order_id="o1"),
        stored_fill("b", clock(10, 1), BUY, "0.04", "95005", order_id="o2"),
    ]
    plans = [
        planned(17, entry=95_000.0, status=PlanStatus.CLOSED),
        planned(18, entry=94_950.0, status=PlanStatus.CLOSED),
    ]
    journal = {17: [entry(95_010.0, 99_000.0)], 18: [entry(95_005.0, 99_000.0)]}
    assert by_plan(matches(data(plans, fills, journal=journal))) == {17: ["a"], 18: ["b"]}


def test_a_plan_closed_by_hand_is_offered_nothing() -> None:
    by_hand = entry(95_000.0, 99_000.0, matched=False)
    plans = [planned(17, status=PlanStatus.CLOSED), planned(18, entry=90_000.0)]
    # Matched, disconnected, closed by hand, connected again.
    journal = {17: [entry(95_006.0), by_hand]}
    found = matches(data(plans, worked_example()[:2], journal=journal))
    assert by_plan(found) == {18: ["e1", "e2"]}
    # The rest of a matched order that arrives after the close by hand.
    fills = linked(parts_of_one_order(clock(10, 1)), 17, "a")
    match = only(matches(data(plans[:1], fills, journal={17: [entry(95_000.0), by_hand]})))
    assert (match.state, ids(match.fills)) == (MatchState.CONFIRMED, ["a"])


def test_a_part_of_an_order_older_than_the_plan_does_not_follow() -> None:
    """It could not be confirmed: the plan's own fills are the later ones."""
    a, b = parts_of_one_order(clock(10, 1))
    plan = planned(1, created=clock(10), status=PlanStatus.TAKEN)
    fills = [a, replace(b, trade_plan_id=1)]
    match = only(matches(data([plan], fills, journal={1: [entry(95_000.0)]})))
    assert (match.state, ids(match.fills)) == (MatchState.CONFIRMED, ["b"])


def test_an_exit_that_is_not_linked_has_to_close_the_trade() -> None:
    fills = linked(shared_position(), 2, "b")
    with pytest.raises(PlanConflict, match="did not close"):
        change(data([planned(2)], fills), ["b"], ["x"], 2)


def test_an_update_keeps_the_stored_exit_while_the_trade_is_not_complete() -> None:
    plan = planned(17, status=PlanStatus.CLOSED)
    fills = linked(worked_example()[:3], 17, "e1", "e3")
    journal = {17: [entry(95_010.0, 99_000.0)]}
    found = only(matches(data([plan], fills, journal=journal)))
    assert (found.state, ids(found.fills)) == (MatchState.UPDATE, ["e1", "e2"])
    assert found.exit_price == 99_000.0


def test_a_match_behind_the_cut_takes_nothing_from_other_plans() -> None:
    nearest = planned(17, status=PlanStatus.TAKEN, entry=95_000.0)
    other = planned(18, entry=90_000.0)
    found = matches(data([nearest, other], cut()))
    assert by_plan(found) == {17: ["e1", "e2"], 18: ["later"]}


def test_each_entry_is_averaged_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def counted(parts: Sequence[Part]) -> Decimal:
        calls.append(len(parts))
        return vwap(parts)

    monkeypatch.setattr(matching, "vwap", counted)
    plans = [planned(n) for n in range(1, 21)]
    fills = [stored_fill(f"f{n}", clock(9, n), BUY, "1", "95000") for n in range(50)]
    matches(data(plans, fills))
    assert len(calls) < len(fills) + 3 * len(plans)


# Any mix --------------------------------------------------------------------------------------

_FILLS = st.lists(
    st.tuples(
        st.booleans(), st.integers(1, 3), st.integers(0, 2), st.integers(0, 40), st.booleans()
    ),
    max_size=14,
)
_PLANS = st.lists(
    st.tuples(st.booleans(), st.integers(0, 20), st.integers(90, 110)), min_size=1, max_size=4
)


@settings(max_examples=150, deadline=None)
@given(_FILLS, _PLANS, st.integers(0, 2**16))
def test_any_mix_keeps_the_rules(
    rows: list[tuple[bool, int, int, int, bool]],
    plan_rows: list[tuple[bool, int, int]],
    seed: int,
) -> None:
    fills = [
        stored_fill(
            f"f{n}",
            clock(8) + timedelta(minutes=20 * minute),
            BUY if buy else SELL,
            str(qty),
            str(100 + minute),
            str(min(closed, qty)),
            order_id=f"o{int(shared)}{minute}",
        )
        for n, (buy, qty, closed, minute, shared) in enumerate(rows)
    ]
    plans = [
        planned(
            n + 1, side=Side.LONG if long else Side.SHORT, created=clock(8 + hour % 12), entry=price
        )
        for n, (long, hour, price) in enumerate(plan_rows)
    ]
    found = matches(data(plans, fills))
    rebuilt = trades(fills, (), None)
    used = []
    for m in found:
        holding = [t for t in rebuilt if set(ids(m.fills)) <= set(ids(t.opens))]
        assert holding  # a plan has one trade
        used += [(p.fill.exec_id, m.plan.draft.side) for p in m.fills]
        assert m.exit_price is None or any(t.flat_at is not None for t in holding)
    assert len(set(used)) == len(used)  # an entry goes to one plan
    rng = random.Random(seed)  # noqa: S311
    shuffled_plans, shuffled_fills = list(plans), list(fills)
    rng.shuffle(shuffled_plans)
    rng.shuffle(shuffled_fills)
    assert matches(data(shuffled_plans, shuffled_fills)) == found


_STEPS = st.lists(st.tuples(st.integers(0, 3), st.integers(0, 3)), max_size=8)


def _history(
    rows: list[tuple[bool, int, int, int, bool]],
    plan_rows: list[tuple[bool, int, int]],
    seen: int,
    steps: list[tuple[int, int]],
    reconnect: bool,
) -> tuple[dict[int, StoredPlan], dict[int, list[JournalEntry]], list[StoredFill]]:
    """A history: some fills arrive, the member confirms part of what is offered, says "none" or
    closes a plan by hand, perhaps connects again, and the rest of the fills arrive."""
    every = sorted(
        (
            stored_fill(
                f"f{n}",
                clock(8) + timedelta(minutes=20 * minute),
                BUY if buy else SELL,
                str(qty),
                str(100 + minute),
                str(min(closed, qty)),
                order_id=f"o{int(shared)}{minute // 3}",
            )
            for n, (buy, qty, closed, minute, shared) in enumerate(rows)
        ),
        key=lambda f: f.ts,
    )
    plans = {
        n + 1: planned(
            n + 1, side=Side.LONG if long else Side.SHORT, created=clock(8 + hour % 6), entry=price
        )
        for n, (long, hour, price) in enumerate(plan_rows)
    }
    journal: dict[int, list[JournalEntry]] = {}
    fills = every[:seen]

    def now() -> MatchData:
        return data(list(plans.values()), fills, journal=journal)

    for action, pick in steps:
        offered = [m for m in matches(now()) if m.state is not MatchState.CONFIRMED]
        if not offered:
            break
        m = offered[pick % len(offered)]
        named = ids(m.fills)
        if action == 1:  # part of what was offered
            named = named[: pick % len(named) + 1]
        if action == 2:  # none of my plans
            fills = [replace(f, no_plan=True) if f.exec_id in named else f for f in fills]
            continue
        if action == 3:  # closed by hand instead
            plans[m.plan.id] = replace(m.plan, status=PlanStatus.CLOSED)
            journal.setdefault(m.plan.id, []).append(entry(100.0, 101.0, matched=False))
            continue
        try:
            done = change(now(), named, ids(m.exit_fills), m.plan.id)
        except PlanConflict:
            continue  # part of an offer need not be accepted; a whole one is checked below
        keep = {*done.opens, *done.closes}
        fills = [
            replace(f, trade_plan_id=m.plan.id, no_plan=False)
            if f.exec_id in keep
            else replace(f, trade_plan_id=None)
            if f.trade_plan_id == m.plan.id
            else f
            for f in fills
        ]
        status = PlanStatus.TAKEN if m.exit_price is None else PlanStatus.CLOSED
        plans[m.plan.id] = replace(m.plan, status=status)
        by_hand = [j for j in journal.get(m.plan.id, []) if not j.from_fills]
        journal[m.plan.id] = [*by_hand, entry(m.fill_price, m.exit_price)]
    if reconnect:
        fills = [replace(f, trade_plan_id=None, no_plan=False) for f in fills]
    fills = [*fills, *every[seen:]]
    return plans, journal, fills


@settings(max_examples=300, deadline=None)
@given(_FILLS, _PLANS, st.integers(0, 14), _STEPS, st.booleans())
def test_every_offered_match_can_be_confirmed(
    rows: list[tuple[bool, int, int, int, bool]],
    plan_rows: list[tuple[bool, int, int]],
    seen: int,
    steps: list[tuple[int, int]],
    reconnect: bool,
) -> None:
    plans, journal, fills = _history(rows, plan_rows, seen, steps, reconnect)

    def now() -> MatchData:
        return data(list(plans.values()), fills, journal=journal)

    for m in matches(now()):
        if m.state is not MatchState.CONFIRMED:
            change(now(), ids(m.fills), ids(m.exit_fills), m.plan.id)


# "None of my plans" can be corrected ------------------------------------------------------------


def unplanned(found: MatchData) -> list[Unplanned]:
    return matching.matches_and_unplanned(found)[1]


def marked(fills: list[StoredFill], *ids: str) -> list[StoredFill]:
    return [replace(f, no_plan=True) if f.exec_id in ids else f for f in fills]


def test_fills_said_to_be_nobodys_are_listed_with_the_plans_that_can_take_them() -> None:
    plans = [planned(17), planned(18, entry=90_000.0)]
    fills = marked(worked_example(), "e1", "e2")
    (item,) = unplanned(data(plans, fills))
    assert (ids(item.fills), ids(item.exit_fills)) == (["e1", "e2"], ["e3", "e4"])
    assert (item.fill_price, item.exit_price, item.closed_at) == (95_006.0, 100_000.0, clock(15))
    assert item.other_plans == (17, 18)
    for plan_id in item.other_plans:
        assert change(data(plans, fills), ids(item.fills), ids(item.exit_fills), plan_id).plan
    # Nothing to correct without a plan that can take them.
    assert unplanned(data([planned(17, status=PlanStatus.DISMISSED)], fills)) == []
    assert unplanned(data([planned(17, created=clock(11))], fills)) == []


def test_a_plan_with_a_match_of_its_own_is_offered_no_unplanned_fills() -> None:
    fills = linked(two_orders(), 1, "a")
    fills = marked(fills, "b")
    plans = [planned(1, status=PlanStatus.TAKEN), planned(2)]
    (item,) = unplanned(data(plans, fills, journal={1: [entry(95_000.0)]}))
    assert item.other_plans == (2,)


def test_a_plan_whose_fills_are_gone_can_take_unplanned_ones() -> None:
    plans = [planned(17, status=PlanStatus.CLOSED)]
    fills = marked(worked_example()[:2], "e1", "e2")
    journal = {17: [entry(95_006.0, 100_000.0)]}
    (item,) = unplanned(data(plans, fills, journal=journal))
    assert item.other_plans == (17,)
    assert change(data(plans, fills, journal=journal), ids(item.fills), [], 17).opens
    # Not when it was closed by hand since: confirming would be refused.
    journal = {17: [entry(95_006.0), entry(95_000.0, 99_000.0, matched=False)]}
    assert unplanned(data(plans, fills, journal=journal)) == []


def test_only_the_newest_unplanned_trades_are_listed() -> None:
    fills = []
    for n in range(25):
        at = clock(9) + timedelta(minutes=2 * n)
        fills.append(replace(stored_fill(f"o{n:02}", at, BUY, "1", "95000"), no_plan=True))
        fills.append(
            stored_fill(f"c{n:02}", at + timedelta(minutes=1), SELL, "1", "96000", closed="1")
        )
    found = unplanned(data([planned(1)], fills))
    assert len(found) == 20
    assert ids(found[0].fills) == ["o24"]


@settings(max_examples=300, deadline=None)
@given(_FILLS, _PLANS, st.integers(0, 14), _STEPS, st.booleans(), st.sets(st.integers(0, 13)))
def test_every_unplanned_item_can_be_confirmed_for_each_of_its_plans(
    rows: list[tuple[bool, int, int, int, bool]],
    plan_rows: list[tuple[bool, int, int]],
    seen: int,
    steps: list[tuple[int, int]],
    reconnect: bool,
    said: set[int],
) -> None:
    plans, journal, fills = _history(rows, plan_rows, seen, steps, reconnect)
    # And "none of my plans" on any unlinked fills, as earlier histories may have left them.
    fills = [
        replace(f, no_plan=True) if n in said and f.trade_plan_id is None else f
        for n, f in enumerate(fills)
    ]
    found = data(list(plans.values()), fills, journal=journal)
    for item in unplanned(found):
        assert item.other_plans
        for plan_id in item.other_plans:
            done = change(found, ids(item.fills), ids(item.exit_fills), plan_id)
            assert set(done.opens) == set(ids(item.fills))
