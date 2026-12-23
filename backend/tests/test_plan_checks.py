"""What a plan card says about the open position."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from swellchart.account.live import LiveAccount, read_live
from swellchart.account.model import StoredConnection, StoredPosition
from swellchart.account.plan_checks import plan_position, plan_warnings, sharing, stop_differs
from swellchart.domain import MarginMode, PlanStatus, Side
from swellchart.planner.lifecycle import StoredPlan
from swellchart.settings import UserSettings
from tests.account_fakes import MemoryAccountStore
from tests.account_figure_fakes import connect, held, stops, synced
from tests.conftest import TRADER_ID
from tests.match_fakes import clock, planned

NOW = clock(12)


def live(*positions: StoredPosition, connection: StoredConnection | None = None) -> LiveAccount:
    store = MemoryAccountStore()
    connect(store, TRADER_ID, connection or synced(NOW), positions)
    return read_live(store, TRADER_ID, UserSettings().risk, {}, NOW)


def plan(
    plan_id: int = 17, *, status: PlanStatus = PlanStatus.TAKEN, risk: float = 200.0
) -> StoredPlan:
    """Long from 95,000 with its stop at 93,000."""
    made = planned(plan_id, status=status)
    d = made.draft
    d = replace(
        d,
        stop=replace(d.stop, perp=93_000.0),
        sizing=replace(d.sizing, risk_usd=risk),
    )
    return replace(made, draft=d)


def codes(p: StoredPlan, found: LiveAccount, *others: StoredPlan) -> list[str]:
    return [w.code for w in plan_warnings(p, found, sharing(p, others))]


def texts(p: StoredPlan, found: LiveAccount, *others: StoredPlan) -> str:
    return " | ".join(w.message for w in plan_warnings(p, found, sharing(p, others)))


def test_a_position_as_planned_says_nothing() -> None:
    assert codes(plan(), live(held("0.09", at=NOW, stop="93000"))) == []


def test_margin_that_is_not_isolated_is_named_on_live_plans() -> None:
    cross = live(connection=synced(NOW, mode=MarginMode.CROSS))
    for status in (PlanStatus.PROPOSED, PlanStatus.ARMED, PlanStatus.TAKEN):
        assert codes(plan(status=status), cross) == ["account_not_isolated"]
    for status in (PlanStatus.EXPIRED, PlanStatus.CLOSED, PlanStatus.DISMISSED):
        assert codes(plan(status=status), cross) == []
    assert "cross margin" in texts(plan(), cross)


def test_a_position_is_that_of_a_taken_plan_on_its_instrument_and_side() -> None:
    found = live(held("1", Side.SHORT, at=NOW), held("1", at=NOW, instrument_id=2))
    assert plan_position(plan(), found) is None
    found = live(held("1", at=NOW))
    assert plan_position(plan(), found) is not None
    assert plan_position(plan(status=PlanStatus.ARMED), found) is None


@pytest.mark.parametrize(
    ("position", "text"),
    [
        (held("0.1", at=NOW), "There is no stop on your BTCUSDT position."),
        (
            held("0.1", at=NOW, trailing_stop=Decimal(500)),
            "The only stop on your BTCUSDT position is a trailing stop",
        ),
        (
            replace(
                held("0.1", at=NOW, **stops(("93000", "0.05"))),
                stop=Decimal(93_000),
                stop_qty=Decimal("0.05"),
            ),
            "The stops cover 0.05 of the 0.1 of your BTCUSDT position.",
        ),
    ],
)
def test_no_full_stop(position: StoredPosition, text: str) -> None:
    found = live(position)
    assert "position_no_stop" in codes(plan(), found)
    assert text in texts(plan(), found)


@pytest.mark.parametrize(
    ("stop", "how"),
    [
        ("93000", None),
        ("93046", None),  # within 0.05% of the plan's
        ("93047", "closer"),
        ("92953", "further"),
    ],
)
def test_a_stop_that_differs(stop: str, how: str | None) -> None:
    found = live(held("0.01", at=NOW, stop=stop))
    differs = stop_differs(plan(), found.positions[0], [plan()])
    assert (None if differs is None else differs[0]) == how
    assert ("position_stop_differs" in codes(plan(), found)) is (how is not None)
    if how == "further":
        assert (
            "The stop on your BTCUSDT position, 92,953, is further away than the plan's, 93,000."
            in texts(plan(), found)
        )


def test_plans_sharing_a_position_compare_with_the_nearest_stop_and_their_summed_risk() -> None:
    position = replace(
        held("0.15", at=NOW, **stops(("93000", "0.1"), ("91000", "0.05"))),
        stop=Decimal(91_000),
        stop_qty=Decimal("0.15"),
    )
    found = live(position)
    other = plan(18, risk=500.0)
    assert "position_stop_differs" not in codes(plan(), found, other)
    assert "position_stop_differs" in codes(plan(), found)
    # 0.15 to 91,000 is about 616: more than 200, less than 1.05 x 700.
    assert "position_size_risks_more" in codes(plan(), found)
    assert "position_size_risks_more" not in codes(plan(), found, other)


def test_a_size_that_risks_more() -> None:
    # 0.1 to 93,000 is about 212, over 1.05 x 200; 0.09 is about 191.
    assert codes(plan(), live(held("0.1", at=NOW, stop="93000"))) == ["position_size_risks_more"]
    assert "risks $212 to its stop, more than the plan's $200" in texts(
        plan(), live(held("0.1", at=NOW, stop="93000"))
    )
    # Without a stop, to the plan's.
    assert "to the plan's stop" in texts(plan(), live(held("0.1", at=NOW)))


def test_auto_add_margin_and_missing_figures() -> None:
    found = live(held("0.05", at=NOW, stop="93000", auto_add_margin=True, liq_price=None))
    assert codes(plan(), found) == ["position_auto_margin"]


def test_old_positions_carry_their_time() -> None:
    then = NOW - timedelta(minutes=20)
    found = live(held("0.1", at=then), connection=synced(then, mode=MarginMode.CROSS))
    warnings = plan_warnings(plan(), found, [plan()])
    assert warnings
    assert all(w.message.endswith(" As of 2026-12-23 11:40 UTC.") for w in warnings)


def test_without_an_account_nothing_is_said() -> None:
    store = MemoryAccountStore()
    nobody = read_live(store, TRADER_ID, UserSettings().risk, {}, NOW)
    assert plan_warnings(plan(), nobody, [plan()]) == []
