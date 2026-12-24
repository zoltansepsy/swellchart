"""The plan alerts of a triangle thrust, whose entry moves: the brief read from the store and the
two texts."""

from __future__ import annotations

from dataclasses import replace
from zoneinfo import ZoneInfo

from swellchart.alerts.messages import new_plan, plan_entry_zone
from swellchart.alerts.sources import plan_brief
from swellchart.domain import PlanStatus
from swellchart.planner.plans import PlanWarning
from swellchart.planner.store import MemoryPlanStore
from tests.conftest import TRADER_ID
from tests.data_fakes import BYBIT
from tests.plan_fakes import HOUR, THRUST_AS_OF, draft, thrust_draft

UTC_TZ = ZoneInfo("UTC")


def store_with_thrust() -> tuple[MemoryPlanStore, int]:
    plans = MemoryPlanStore()
    (plan_id,) = plans.apply(TRADER_ID, [], [thrust_draft()], THRUST_AS_OF, None).inserted
    return plans, plan_id


def test_the_new_plan_text_says_the_entry_moves() -> None:
    plans, plan_id = store_with_thrust()
    brief = plan_brief(plans, TRADER_ID, plan_id, THRUST_AS_OF + HOUR)
    assert brief is not None
    assert brief.moving
    assert brief.entry == 103.0
    body = new_plan(BYBIT, brief, UTC_TZ, THRUST_AS_OF + HOUR).body
    # The end of the bar the level is for, as a time: the alert may be read much later.
    assert "Entry 103.0 until 14:00 UTC" in body
    assert (
        "The entry follows the triangle&#x27;s B–D line, so the level moves with every bar: "
        "move the order at each bar close. Size and stop stay the same." in body
    )


def test_the_end_time_is_the_members_and_dated_when_it_is_another_day() -> None:
    plans, plan_id = store_with_thrust()
    brief = plan_brief(plans, TRADER_ID, plan_id, THRUST_AS_OF + HOUR)
    assert brief is not None
    belgrade = ZoneInfo("Europe/Belgrade")
    body = new_plan(BYBIT, brief, belgrade, THRUST_AS_OF + HOUR).body
    assert "until 15:00 CET" in body
    later = new_plan(BYBIT, brief, belgrade, THRUST_AS_OF + 30 * HOUR).body
    assert "until 3 Dec 15:00 CET" in later


def test_the_armed_text_has_the_level_of_the_bar_that_reached_it() -> None:
    plans, plan_id = store_with_thrust()
    armed_at = THRUST_AS_OF + 2 * HOUR
    plans.plans[plan_id] = replace(
        plans.plans[plan_id],
        status=PlanStatus.ARMED,
        armed_at=armed_at,
        entry_bar=armed_at - HOUR,
    )
    brief = plan_brief(plans, TRADER_ID, plan_id, armed_at + 30 * HOUR)
    assert brief is not None
    text = plan_entry_zone(BYBIT, brief, UTC_TZ, armed_at)
    assert text.body.splitlines()[1].startswith(
        "Entry 103.0 (the B–D line at that bar) reached at 14:00 UTC. Stop "
    )


def test_another_plans_texts_are_unchanged() -> None:
    plans = MemoryPlanStore()
    (plan_id,) = plans.apply(TRADER_ID, [], [draft()], THRUST_AS_OF, None).inserted
    brief = plan_brief(plans, TRADER_ID, plan_id)
    assert brief is not None
    assert not brief.moving
    assert "B–D" not in new_plan(BYBIT, brief, UTC_TZ, THRUST_AS_OF + HOUR).body
    assert "B–D" not in plan_entry_zone(BYBIT, brief, UTC_TZ, THRUST_AS_OF).body


def test_a_plan_sized_on_an_old_bybit_figure_says_so() -> None:
    plans = MemoryPlanStore()
    d = draft()
    line = "Sized on your Bybit equity as read on 2026-12-20 09:55 UTC: the sync was not working."
    old = replace(d, warnings=(PlanWarning("account_equity_old", line),))
    for made, said in ((d, False), (old, True)):
        plans.plans.clear()
        (plan_id,) = plans.apply(TRADER_ID, [], [made], THRUST_AS_OF, None).inserted
        brief = plan_brief(plans, TRADER_ID, plan_id, THRUST_AS_OF)
        assert brief is not None
        assert (line in new_plan(BYBIT, brief, UTC_TZ, THRUST_AS_OF).body) is said
