"""The plan alerts of a triangle thrust, whose entry moves: the brief read from the store and the
two texts."""

from __future__ import annotations

from dataclasses import replace
from zoneinfo import ZoneInfo

from swellchart.alerts.messages import new_plan, plan_entry_zone
from swellchart.alerts.sources import plan_brief
from swellchart.domain import PlanStatus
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
    body = new_plan(BYBIT, brief).body
    assert "Entry 103.0 until the next 1h bar close" in body
    assert (
        "The entry follows the triangle&#x27;s B–D line: move the order at every bar close. "
        "Size and stop stay the same." in body
    )


def test_the_armed_text_has_the_level_of_the_bar_that_reached_it() -> None:
    plans, plan_id = store_with_thrust()
    armed_at = THRUST_AS_OF + 2 * HOUR
    plans.plans[plan_id] = replace(plans.plans[plan_id], status=PlanStatus.ARMED, armed_at=armed_at)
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
    assert "B–D" not in new_plan(BYBIT, brief).body
    assert "B–D" not in plan_entry_zone(BYBIT, brief, UTC_TZ, THRUST_AS_OF).body
