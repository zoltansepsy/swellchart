"""Which plan a trade belongs to, and what confirming a match changes."""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.account.matching import (
    Match,
    MatchData,
    MatchState,
    UnknownPlan,
    change,
    matches,
    window,
)
from swellchart.account.model import StoredFill
from swellchart.domain import AccountStatus, FillSide, PlanStatus, Side
from swellchart.planner.lifecycle import JournalEntry, PlanConflict, StoredPlan
from swellchart.planner.plans import order_end
from tests.match_fakes import clock, planned, stored_fill, worked_example
from tests.plan_fakes import THRUST_AS_OF, thrust_draft

BUY, SELL = FillSide.BUY, FillSide.SELL
TICK = timedelta(microseconds=1)


def data(
    plans: list[StoredPlan],
    fills: list[StoredFill],
    *,
    journal: dict[int, list[JournalEntry]] | None = None,
    through: datetime | None = None,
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
    )


def entry(
    fill: float, exit_: float | None = None, *, matched: bool = True, notes: str | None = None
) -> JournalEntry:
    return JournalEntry(1, True, fill, exit_, notes, clock(12), matched)


def only(found: list[Match]) -> Match:
    assert len(found) == 1
    return found[0]


def linked(fills: list[StoredFill], plan_id: int, *ids: str) -> list[StoredFill]:
    return [replace(f, trade_plan_id=plan_id) if f.exec_id in ids else f for f in fills]


def test_the_worked_example_step_by_step() -> None:
    fills = worked_example()
    plan = planned(17)

    first = only(matches(data([plan], fills[:2])))
    assert (first.state, first.exec_id) == (MatchState.PROPOSED, "e1")
    assert first.fill_price == 95006.0
    assert first.exit_price is None
    assert first.plan.status is PlanStatus.PROPOSED
    assert sum(p.qty for p in first.entry) == Decimal("0.10")

    taken = change(data([plan], fills[:2]), "e1", 17, closing=False)
    assert (taken.opens, taken.closes, taken.left) == (("e1", "e2"), (), None)

    plan = replace(plan, status=PlanStatus.TAKEN)
    fills = linked(fills, 17, "e1", "e2")
    journal = {17: [entry(95006.0, notes="as planned")]}
    after = only(matches(data([plan], fills, journal=journal)))
    assert (after.state, after.exec_id) == (MatchState.UPDATE, "e1")
    assert after.fill_price == 95006.0
    assert after.exit_price == 100_000.0
    assert after.notes == "as planned"

    closing = change(data([plan], fills, journal=journal), "e1", 17, closing=True)
    assert (closing.opens, closing.closes) == (("e1", "e2"), ("e3",))


def test_the_turned_rest_is_another_trade() -> None:
    plans = [planned(17), planned(18, side=Side.SHORT, entry=101_000.0)]
    found = {m.plan.id: m for m in matches(data(plans, worked_example()))}
    assert found[18].exec_id == "e4"
    assert sum(p.qty for p in found[18].entry) == Decimal("0.02")
    assert found[18].exit_price is None
    assert [m.plan.id for m in matches(data(plans, worked_example()))] == [18, 17]  # newest first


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


def test_a_waiting_moving_entry_ends_with_its_line() -> None:
    plan = planned(1)
    d = thrust_draft()
    moving = replace(plan, draft=replace(d, instrument_id=1), created_at=THRUST_AS_OF)
    assert moving.draft.entry.moving is not None
    assert window(moving) == (THRUST_AS_OF, order_end(moving.draft))
    armed = replace(moving, status=PlanStatus.ARMED)
    assert window(armed) == (THRUST_AS_OF, moving.draft.expires_at)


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


def test_two_plans_share_a_position_by_nearest_price() -> None:
    fills = [
        stored_fill("a", clock(10), BUY, "1", "95000", order_id="o1"),
        stored_fill("b", clock(11), BUY, "1", "97000", order_id="o2"),
    ]
    near, far = planned(1, entry=97_100.0), planned(2, entry=94_900.0)
    found = {m.plan.id: m.exec_id for m in matches(data([near, far], fills))}
    assert found == {1: "b", 2: "a"}
    for m in matches(data([near, far], fills)):
        assert m.other_plans == tuple({1, 2} - {m.plan.id})


def test_a_tie_goes_to_the_newer_plan() -> None:
    older, newer = planned(1, created=clock(7)), planned(2, created=clock(9))
    best = only(matches(data([older, newer], worked_example()[:1])))
    assert best.plan.id == 2
    assert best.other_plans == (1,)


def test_no_plan_is_not_proposed_again_and_the_next_trade_is() -> None:
    fills = [
        replace(stored_fill("a", clock(9), BUY, "1"), no_plan=True),
        stored_fill("b", clock(10), SELL, "1", closed="1"),
        stored_fill("c", clock(11), BUY, "1"),
    ]
    assert only(matches(data([planned(1)], fills))).exec_id == "c"


def test_more_entry_fills_are_an_update() -> None:
    fills = linked(worked_example()[:1], 17, "e1") + worked_example()[1:2]
    plan = planned(17, status=PlanStatus.TAKEN)
    found = only(matches(data([plan], fills, journal={17: [entry(95010.0)]})))
    assert (found.state, found.exec_id, found.fill_price) == (MatchState.UPDATE, "e2", 95006.0)


def test_no_exit_until_the_fills_are_complete() -> None:
    plan = planned(17)
    fills = worked_example()
    early = data([plan], fills, through=clock(14, 59))
    assert only(matches(early)).exit_price is None
    assert only(matches(data([plan], fills, through=clock(15)))).exit_price == 100_000.0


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

    def refused(plan: StoredPlan, exec_id: str, text: str, **kw: object) -> None:
        with pytest.raises(PlanConflict, match=text):
            change(data([plan], fills, **kw), exec_id, plan.id, closing=False)  # type: ignore[arg-type]

    refused(planned(1), "e3", "opened no position")
    refused(planned(1), "nothing", "opened no position")
    refused(planned(1, side=Side.SHORT), "e1", "another instrument or side")
    refused(planned(1, instrument_id=2), "e1", "another instrument or side")
    refused(planned(1, created=clock(10, 1)), "e1", "older than the plan")
    refused(planned(1, status=PlanStatus.DISMISSED), "e1", "You dismissed")
    refused(
        planned(1, status=PlanStatus.CLOSED),
        "e1",
        "already closed",
        journal={1: [entry(1.0, 2.0, matched=False)]},
    )
    with pytest.raises(UnknownPlan):
        change(data([planned(1)], fills), "e1", 2, closing=False)


def test_a_plan_has_one_trade() -> None:
    fills = [
        replace(stored_fill("a", clock(9), BUY, "1"), trade_plan_id=1),
        stored_fill("b", clock(10), SELL, "1", closed="1"),
        stored_fill("c", clock(11), BUY, "1"),
    ]
    plan = planned(1, status=PlanStatus.TAKEN)
    assert only(matches(data([plan], fills))).entry[0].fill.exec_id == "a"
    with pytest.raises(PlanConflict, match="another trade"):
        change(data([plan], fills), "c", 1, closing=False)


def test_a_fill_after_the_expiry_is_the_members_call() -> None:
    plan = planned(1, status=PlanStatus.EXPIRED, expires=clock(9))
    fills = [stored_fill("a", clock(10), BUY, "1")]
    assert matches(data([plan], fills)) == []
    assert change(data([plan], fills), "a", 1, closing=False).opens == ("a",)


def test_moving_to_another_plan_takes_the_exits_along() -> None:
    fills = linked(worked_example(), 17, "e1", "e2", "e3")
    plans = [planned(17, status=PlanStatus.CLOSED), planned(18)]
    moved = change(data(plans, fills), "e1", 18, closing=True)
    assert (moved.opens, moved.closes) == (("e1", "e2"), ("e3",))
    assert moved.left is not None
    assert moved.left.id == 17
    none = change(data(plans, fills), "e2", None, closing=False)
    assert (none.opens, none.plan, none.closes) == (("e1", "e2"), None, ())
    assert none.left is not None
    assert none.left.id == 17


def test_a_fill_that_turns_a_position_is_never_a_closing_one() -> None:
    fills = [
        stored_fill("a", clock(9), BUY, "1"),
        stored_fill("b", clock(10), SELL, "2", closed="1"),
    ]
    assert change(data([planned(1)], fills), "a", 1, closing=True).closes == ()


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
    assert len({m.plan.id for m in found}) == len(found)  # a plan has one trade
    used = [(p.fill.exec_id, m.trade.side) for m in found for p in m.entry]
    assert len(set(used)) == len(used)  # an entry goes to one plan
    for m in found:
        assert m.exit_price is None or m.trade.flat_at is not None
    rng = random.Random(seed)  # noqa: S311
    shuffled_plans, shuffled_fills = list(plans), list(fills)
    rng.shuffle(shuffled_plans)
    rng.shuffle(shuffled_fills)
    assert matches(data(shuffled_plans, shuffled_fills)) == found
