"""What a plan card says about the open position."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from swellchart.account.live import LiveAccount, read_live
from swellchart.account.model import StoredConnection, StoredPosition
from swellchart.account.plan_checks import (
    TakenPlans,
    plan_position,
    plan_warnings,
    sharing,
    stop_differs,
)
from swellchart.account.risk import risk_of
from swellchart.domain import MarginMode, PlanStatus, Side
from swellchart.planner.lifecycle import StoredPlan, draft_now
from swellchart.settings import UserSettings
from tests.account_fakes import MemoryAccountStore
from tests.account_figure_fakes import connect, held, stops, synced
from tests.conftest import TRADER_ID
from tests.match_fakes import clock, planned
from tests.plan_fakes import HOUR, THRUST_AS_OF, thrust_draft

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


def shared(p: StoredPlan, found: LiveAccount, *others: StoredPlan) -> list[StoredPlan]:
    return sharing(p, found, TakenPlans(others))


def codes(p: StoredPlan, found: LiveAccount, *others: StoredPlan) -> list[str]:
    return [w.code for w in plan_warnings(p, found, shared(p, found, *others))]


def texts(p: StoredPlan, found: LiveAccount, *others: StoredPlan) -> str:
    return " | ".join(w.message for w in plan_warnings(p, found, shared(p, found, *others)))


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
    # 0.1 to 93,000 and 0.05 to 91,000 is about 418: more than 1.05 x 200, less than 1.05 x 700.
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


# Plans of 0.094 to 93,000 and 0.039 to 90,000, and a position with exactly those two stops.
FIRST, SECOND = 199.47, 199.67


def two_stops(first: tuple[str, str], second: tuple[str, str], qty: str) -> StoredPosition:
    """`first` is reached first; `stop` is where the last one closes the rest."""
    return replace(
        held(qty, at=NOW, **stops(first, second)),
        stop=Decimal(second[0]),
        stop_qty=Decimal(qty),
    )


def test_each_stop_counts_for_what_it_closes() -> None:
    found = live(two_stops(("93000", "0.094"), ("90000", "0.039"), "0.133"))
    assert risk_of(found.positions[0], found).usd == pytest.approx(399.14, abs=0.01)
    one, two = plan(risk=FIRST), plan(18, risk=SECOND)
    two = replace(two, draft=replace(two.draft, stop=replace(two.draft.stop, perp=90_000.0)))
    assert codes(one, found, two) == []
    assert codes(two, found, one) == []


def test_one_plan_with_its_stop_split_is_no_larger() -> None:
    found = live(two_stops(("94000", "0.05"), ("92000", "0.05"), "0.1"))
    assert risk_of(found.positions[0], found).usd == pytest.approx(212.2, abs=0.05)
    assert "position_size_risks_more" not in codes(plan(risk=212.2), found)
    assert "risks $212 to its stops" in texts(plan(risk=150.0), found)


def test_what_the_stops_leave_open_counts_to_the_last_of_them() -> None:
    position = replace(
        held("0.1", at=NOW, **stops(("93000", "0.03"), ("91000", "0.03"))),
        stop=Decimal(91_000),
        stop_qty=Decimal("0.06"),
    )
    # The rest at the last stop makes about 354; at the first it would be about 273.
    assert "position_size_risks_more" in codes(plan(risk=300.0), live(position))


def test_a_moving_entry_is_compared_with_the_risk_its_card_shows() -> None:
    d = thrust_draft()
    created = THRUST_AS_OF
    moving = StoredPlan(17, TRADER_ID, d, PlanStatus.TAKEN, created, None, None, None)
    moving = replace(moving, entry_bar=THRUST_AS_OF + 9 * HOUR)
    shown = draft_now(moving, NOW).sizing.risk_usd
    assert shown < d.sizing.risk_usd / 2
    entry, stop = d.entry.price.perp, d.stop.perp
    per_unit = abs(entry - stop) + entry * 0.00075 + stop * 0.00075
    qty = Decimal(str(round(shown * 2 / per_unit, 6)))
    position = held(
        str(qty), d.side, at=NOW, entry=str(entry), stop=str(stop), instrument_id=d.instrument_id
    )
    assert "position_size_risks_more" in codes(moving, live(position))


@pytest.mark.parametrize(("stop", "how"), [("96950", "closer"), ("97050", "further")])
def test_a_short_stop_that_differs(stop: str, how: str) -> None:
    short = plan()
    short = replace(
        short,
        draft=replace(short.draft, side=Side.SHORT, stop=replace(short.draft.stop, perp=97_000.0)),
    )
    found = live(held("0.01", Side.SHORT, at=NOW, stop=stop))
    differs = stop_differs(short, found.positions[0], [short])
    assert differs is not None
    assert differs[0] == how


def test_only_plans_on_the_same_instrument_and_side_share() -> None:
    mine, other = plan(), plan(18)
    found = live(held("1", at=NOW))
    assert len(shared(mine, found, other)) == 2
    short = replace(other, draft=replace(other.draft, side=Side.SHORT))
    elsewhere = replace(other, draft=replace(other.draft, instrument_id=2))
    assert shared(mine, found, short) == [mine]
    assert shared(mine, found, elsewhere) == [mine]


OPENED = clock(10)


def older(plan_id: int = 18, *, changed: int = 9, expires: int = 9) -> StoredPlan:
    """A taken plan marked so before the position was opened, its order ended by then."""
    made = plan(plan_id)
    return replace(
        made,
        status_changed_at=clock(changed),
        draft=replace(made.draft, expires_at=clock(expires)),
    )


def test_a_plan_of_an_earlier_position_does_not_hide_a_size() -> None:
    found = live(held("0.2", at=NOW, stop="93000", opened_at=OPENED))
    assert codes(plan(), found, older()) == ["position_size_risks_more"]
    assert shared(plan(), found, older()) == [plan()]


@pytest.mark.parametrize(
    ("other", "opened", "filled"),
    [
        (older(changed=11), OPENED, False),  # marked taken since the position opened
        (older(expires=11), OPENED, False),  # marked while its order still waited
        (older(), OPENED, True),  # its fills are linked
        (older(), None, False),  # Bybit gave no time
        (replace(older(), status_changed_at=None), OPENED, False),
    ],
)
def test_a_plan_that_can_be_of_the_open_position_counts(
    other: StoredPlan, opened: datetime | None, filled: bool
) -> None:
    found = live(held("0.2", at=NOW, stop="93000", opened_at=opened))
    taken = TakenPlans([other], frozenset({other.id}) if filled else frozenset())
    assert sharing(plan(), found, taken) == [plan(), other]


def sized(plan_id: int, qty: float, risk: float, stop: float) -> StoredPlan:
    made = plan(plan_id, risk=risk)
    d = made.draft
    d = replace(d, stop=replace(d.stop, perp=stop), sizing=replace(d.sizing, qty=qty))
    return replace(made, draft=d)


@pytest.mark.parametrize("qty", ["0.133", "0.1"])
def test_without_a_stop_each_plans_size_counts_at_its_own_stop(qty: str) -> None:
    one = sized(17, 0.094, FIRST, 93_000.0)
    two = sized(18, 0.039, SECOND, 90_000.0)
    found = live(held(qty, at=NOW))
    assert "position_size_risks_more" not in codes(one, found, two)
    assert "position_size_risks_more" not in codes(two, found, one)


def test_without_a_stop_a_larger_position_is_still_named() -> None:
    one = sized(17, 0.094, FIRST, 93_000.0)
    two = sized(18, 0.039, SECOND, 90_000.0)
    found = live(held("0.2", at=NOW))
    assert "to the plans' stops" in texts(one, found, two)
    assert "to the plans' stops" in texts(two, found, one)
    assert "to the plan's stop," in texts(one, found)


def test_a_smaller_position_counts_the_stops_losing_least_first() -> None:
    one = sized(17, 0.094, FIRST, 93_000.0)
    two = sized(18, 0.039, SECOND, 90_000.0)
    # Entered above the plans: the further stop first would make it about 431, over 1.05 x 399.
    found = live(held("0.1", at=NOW, entry="96000"))
    assert "position_size_risks_more" not in codes(one, found, two)
