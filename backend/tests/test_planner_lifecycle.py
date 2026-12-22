"""Arming, expiry and the API's status rules."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime

import polars as pl
import pytest

from swellchart.domain import Direction, EntryKind, Pattern, PlanStatus, ScenarioStatus, Side
from swellchart.planner.lifecycle import (
    NOTE,
    Advance,
    PlanConflict,
    StoredPlan,
    advance,
    dismiss_status,
    event_payload,
    journal_status,
    management_hints,
)
from swellchart.planner.plans import PlanTarget, Price2
from swellchart.waves.position import Zone
from swellchart.waves.snapshot import Snapshot
from tests.plan_fakes import HOUR, T0, bars, draft, long_setup, snapshot

MADE = T0 + 40 * HOUR  # the bar close the plan was made at
USER = uuid.UUID("22222222-2222-4222-8222-222222222222")


def stored(
    status: PlanStatus = PlanStatus.PROPOSED,
    *,
    kind: EntryKind = EntryKind.LIMIT,
    side: Side = Side.LONG,
) -> StoredPlan:
    setup = long_setup(kind=kind, zones=(Zone(113.82, 114.5, ("x",), 1.0),))
    d = draft(setup)  # limit: entry 103.8, first target from 113.8, stop 99.9
    return StoredPlan(1, USER, d, status, MADE, None, None, None)


def after(*rows: tuple[float, float, float, float]) -> pl.DataFrame:
    """Bars from the plan's bar close on, one hour apart."""
    return bars(list(rows), t0=MADE)


def live(wave_end: float = 104.0) -> Snapshot:
    return snapshot(Pattern.IMPULSE, Direction.UP, [100, 110, wave_end])


def run(
    plan: StoredPlan,
    scenario: Snapshot | None,
    rows: tuple[tuple[float, float, float, float], ...] = ((105, 106, 104.5, 105),),
    *,
    ended: Snapshot | None = None,
    as_of: datetime | None = None,
) -> Advance | None:
    return advance(plan, scenario, ended, after(*rows), as_of or MADE + len(rows) * HOUR)


def test_a_limit_is_armed_when_the_low_touches_the_entry() -> None:
    result = run(stored(), live(), ((105, 106, 104.5, 105), (105, 105, 103.7, 104)))
    assert result is not None
    assert (result.to_status, result.reason) == (PlanStatus.ARMED, None)
    assert result.armed_at == MADE + 2 * HOUR  # the touching bar's close


def test_a_plan_untouched_stays_proposed() -> None:
    assert run(stored(), live()) is None


def test_the_first_target_before_the_entry_expires_the_plan() -> None:
    result = run(stored(), live(), ((105, 114, 104.5, 113),))
    assert result is not None
    assert (result.to_status, result.reason) == (
        PlanStatus.EXPIRED,
        "first target reached before entry",
    )
    assert result.armed_at is None


def test_entry_and_target_in_one_bar_arm_the_plan() -> None:
    result = run(stored(), live(), ((105, 115, 103.0, 113),))
    assert result is not None
    assert result.to_status is PlanStatus.ARMED


def test_a_long_stop_order_is_armed_when_the_high_reaches_it() -> None:
    plan = stored(kind=EntryKind.STOP)
    assert plan.draft.entry.kind is EntryKind.STOP
    entry = plan.draft.entry.price.spot
    scenario = snapshot(Pattern.IMPULSE, Direction.UP, [100, 110, 104, 106.5])
    result = run(plan, scenario, ((entry - 2, entry - 1, entry - 3, entry - 2),))
    assert result is None
    result = run(plan, scenario, ((entry - 2, entry + 0.1, entry - 3, entry - 2),))
    assert result is not None
    assert result.to_status is PlanStatus.ARMED


def test_a_short_walks_the_mirror_image() -> None:
    plan = stored()
    d = plan.draft
    mirror = replace(
        d,
        side=Side.SHORT,
        entry=replace(d.entry, price=Price2(100.0, 100.0)),
        targets=(PlanTarget(Price2(90, 90), Price2(92, 92), (), 1.0, (), 2.5),),
    )
    short = replace(plan, draft=mirror)
    scenario = snapshot(Pattern.IMPULSE, Direction.DOWN, [100, 90, 96])
    assert run(short, scenario, ((95, 99.9, 94, 95),)) is None
    armed = run(short, scenario, ((95, 100.0, 94, 95),))
    assert armed is not None
    assert armed.to_status is PlanStatus.ARMED
    expired = run(short, scenario, ((95, 96, 91.9, 92),))
    assert expired is not None
    assert expired.reason == "first target reached before entry"


def test_spike_bars_are_ignored() -> None:
    frame = bars([(105, 106, 50.0, 105)], t0=MADE, spikes=[0])
    assert advance(stored(), live(), None, frame, MADE + HOUR) is None


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (ScenarioStatus.INVALIDATED, "scenario invalidated"),
        (ScenarioStatus.SUPERSEDED, "scenario superseded"),
        (ScenarioStatus.ACTIVE, "scenario left the stored set"),
    ],
)
def test_a_missing_scenario_expires_the_plan(status: ScenarioStatus, reason: str) -> None:
    ended = snapshot(Pattern.IMPULSE, Direction.UP, [100, 110, 99], status=status)
    result = run(stored(), None, ended=ended)
    assert result is not None
    assert (result.to_status, result.reason) == (PlanStatus.EXPIRED, reason)
    assert run(stored(), None, ended=None) is not None


def test_a_missing_scenario_with_nothing_known_left_the_set() -> None:
    result = run(stored(), None)
    assert result is not None
    assert result.reason == "scenario left the stored set"


def test_the_traded_wave_being_over_expires_the_plan() -> None:
    wave_4 = snapshot(Pattern.IMPULSE, Direction.UP, [100, 110, 104, 125, 120])
    result = run(stored(PlanStatus.ARMED), wave_4)
    assert result is not None
    assert result.reason == "wave 3 is over"
    done = snapshot(
        Pattern.IMPULSE, Direction.UP, [100, 110, 104, 125, 118, 130], in_progress=False
    )
    result = run(stored(PlanStatus.ARMED), done)
    assert result is not None
    assert result.reason == "wave 3 is over"


def test_a_limit_whose_wave_ended_before_the_entry_expires_while_proposed_only() -> None:
    wave_3 = snapshot(Pattern.IMPULSE, Direction.UP, [100, 110, 104, 112])
    proposed = run(stored(), wave_3)
    assert proposed is not None
    assert proposed.reason == "wave 2 ended before the entry was reached"
    assert run(stored(PlanStatus.ARMED), wave_3) is None


@pytest.mark.parametrize(
    "status", [ScenarioStatus.ACTIVE, ScenarioStatus.CANDIDATE, ScenarioStatus.TARGET_HIT]
)
def test_other_scenario_status_changes_do_not_expire_a_plan(status: ScenarioStatus) -> None:
    scenario = snapshot(Pattern.IMPULSE, Direction.UP, [100, 110, 104], status=status)
    assert run(stored(), scenario) is None


def test_the_bar_limit_expires_the_plan() -> None:
    plan = stored()
    assert run(plan, live(), as_of=plan.draft.expires_at - HOUR) is None
    result = run(plan, live(), as_of=plan.draft.expires_at)
    assert result is not None
    assert result.reason == "bar limit reached"


def test_armed_and_past_the_bar_limit_in_one_run_is_one_advance() -> None:
    plan = stored()
    result = run(plan, live(), ((105, 106, 103.0, 104),), as_of=plan.draft.expires_at)
    assert result is not None
    assert result.to_status is PlanStatus.EXPIRED
    assert result.armed_at == MADE + HOUR
    assert result.reason == "bar limit reached"


@pytest.mark.parametrize(
    "status",
    [PlanStatus.TAKEN, PlanStatus.DISMISSED, PlanStatus.EXPIRED, PlanStatus.CLOSED],
)
def test_plans_that_are_not_open_never_advance(status: PlanStatus) -> None:
    assert run(stored(status), None, as_of=MADE + 1000 * HOUR) is None


def test_a_plan_armed_earlier_is_not_walked_again() -> None:
    plan = stored(PlanStatus.ARMED)
    assert run(plan, live(), ((105, 120, 90, 105),)) is None


def test_dismiss_rules() -> None:
    for status in (PlanStatus.PROPOSED, PlanStatus.ARMED):
        assert dismiss_status(status) is PlanStatus.DISMISSED
    for status in (
        PlanStatus.TAKEN,
        PlanStatus.CLOSED,
        PlanStatus.EXPIRED,
        PlanStatus.DISMISSED,
    ):
        with pytest.raises(PlanConflict, match="Only a proposed or armed plan can be dismissed"):
            dismiss_status(status)


@pytest.mark.parametrize(
    "status", [PlanStatus.PROPOSED, PlanStatus.ARMED, PlanStatus.EXPIRED, PlanStatus.DISMISSED]
)
def test_journal_taken_from_any_status_but_closed(status: PlanStatus) -> None:
    assert journal_status(status, taken=True, exit_price=None) is PlanStatus.TAKEN
    assert journal_status(status, taken=True, exit_price=110.0) is PlanStatus.CLOSED
    assert journal_status(status, taken=False, exit_price=None) is status


def test_journal_on_taken_and_closed_plans() -> None:
    assert journal_status(PlanStatus.TAKEN, taken=True, exit_price=None) is PlanStatus.TAKEN
    assert journal_status(PlanStatus.TAKEN, taken=True, exit_price=1.0) is PlanStatus.CLOSED
    assert journal_status(PlanStatus.CLOSED, taken=True, exit_price=None) is PlanStatus.CLOSED
    with pytest.raises(PlanConflict, match="already closed"):
        journal_status(PlanStatus.CLOSED, taken=True, exit_price=1.0)
    for status in (PlanStatus.TAKEN, PlanStatus.CLOSED):
        with pytest.raises(PlanConflict, match="marked taken"):
            journal_status(status, taken=False, exit_price=None)


def test_management_hints() -> None:
    long_hints = management_hints(Side.LONG)
    assert long_hints[0].startswith("Take 30–50%")
    assert long_hints[1].endswith("wave 4 lows.")
    assert management_hints(Side.SHORT)[1].endswith("wave 4 highs.")
    assert "never places orders" in NOTE


def test_event_payload_has_no_prices() -> None:
    d = stored().draft
    payload = event_payload("armed", 7, d, PlanStatus.ARMED, None, 120.0, True)
    assert payload == {
        "kind": "armed",
        "plan_id": 7,
        "status": "armed",
        "instrument": "BTCUSDT@bybit-perp",
        "analysis_instrument": "BTCUSDT@binance-spot",
        "timeframe": "1h",
        "setup_type": "wave_3",
        "side": "long",
        "scenario_id": d.scenario.id,
        "reason": None,
        "portfolio_risk_usd": 120.0,
        "portfolio_warning": True,
    }
