"""Arming, expiry and the API's status rules."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import polars as pl
import pytest

from swellchart.domain import (
    Direction,
    EntryKind,
    Pattern,
    PlanStatus,
    ScenarioStatus,
    SetupType,
    Side,
    Timeframe,
)
from swellchart.planner.lifecycle import (
    BAR_LIMIT,
    LINE_REACHED_STOP,
    NOTE,
    OPEN,
    Advance,
    JournalEntry,
    PlanConflict,
    Standing,
    StoredPlan,
    advance,
    dismiss_status,
    draft_now,
    event_payload,
    frozen_bar,
    journal_status,
    level_bar,
    management_hints,
    recorded_exit,
    same_trade,
    without_match,
)
from swellchart.planner.plans import PlanDraft, PlanTarget, Price2, order_end
from swellchart.waves.position import Zone
from swellchart.waves.snapshot import Snapshot
from tests.plan_fakes import (
    HOUR,
    T0,
    THRUST_AS_OF,
    bars,
    draft,
    long_setup,
    snapshot,
    thrust_draft,
    triangle,
)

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


# A moving entry: the long triangle thrust, made at THRUST_AS_OF ----------------------------------

# Entry 103.1 in the first bar and 103.0 in the second; target 113.0 and 112.9.


def thrust(status: PlanStatus = PlanStatus.PROPOSED, **changes: datetime | None) -> StoredPlan:
    plan = StoredPlan(1, USER, thrust_draft(), status, THRUST_AS_OF, None, None, None)
    return replace(plan, **changes)  # type: ignore[arg-type]


def walk(
    plan: StoredPlan, *rows: tuple[float, float, float, float], as_of: datetime | None = None
) -> Advance | None:
    frame = bars(list(rows), t0=THRUST_AS_OF)
    return advance(plan, triangle(), None, frame, as_of or THRUST_AS_OF + len(rows) * HOUR)


def test_each_bar_has_to_reach_its_own_level() -> None:
    quiet = (102.5, 103.05, 102.2, 102.5)
    assert walk(thrust(), quiet) is None
    armed = walk(thrust(), quiet, quiet)
    assert armed is not None
    assert (armed.to_status, armed.armed_at) == (PlanStatus.ARMED, THRUST_AS_OF + 2 * HOUR)


def test_the_target_before_entry_is_the_bars_own() -> None:
    # 112.95 is short of the first bar's target and past the second's; the low keeps the entry out.
    plan = thrust()
    stretched = replace(plan.draft, entry=replace(plan.draft.entry, kind=EntryKind.LIMIT))
    limit = replace(plan, draft=stretched)
    high = (110.0, 112.95, 104.0, 111.0)
    assert walk(limit, high) is None
    result = walk(limit, high, high)
    assert result is not None
    assert result.reason == "first target reached before entry"


def test_a_waiting_thrust_expires_when_the_line_gets_to_wave_e_or_at_the_bar_limit() -> None:
    quiet = (102.0, 102.0, 102.0, 102.0)
    plan = thrust()
    end = order_end(plan.draft)
    assert (end, plan.draft.expires_at) == (THRUST_AS_OF + 11 * HOUR, THRUST_AS_OF + 20 * HOUR)
    assert walk(thrust(), quiet, as_of=end - HOUR) is None
    result = walk(thrust(), quiet, as_of=end)
    assert result is not None
    assert result.reason == "the B–D line reached the end of wave E"
    # A bar after the line's end cannot reach the entry.
    late = walk(thrust(), *[quiet] * 11, (102.0, 104.0, 102.0, 103.0))
    assert late is not None
    assert (late.armed_at, late.reason) == (None, "the B–D line reached the end of wave E")
    short_life = replace(plan, draft=replace(plan.draft, expires_at=THRUST_AS_OF + 2 * HOUR))
    limited = walk(short_life, quiet, as_of=THRUST_AS_OF + 2 * HOUR)
    assert limited is not None
    assert limited.reason == "bar limit reached"


def test_an_armed_thrust_keeps_the_bar_limit_when_the_line_gets_to_wave_e() -> None:
    quiet = (102.0, 102.0, 102.0, 102.0)
    armed = thrust(PlanStatus.ARMED, armed_at=THRUST_AS_OF + HOUR)
    assert walk(armed, quiet, as_of=order_end(armed.draft)) is None
    assert walk(armed, quiet, as_of=armed.draft.expires_at - HOUR) is None
    result = walk(armed, quiet, as_of=armed.draft.expires_at)
    assert result is not None
    assert result.reason == "bar limit reached"


def test_an_entry_reached_in_the_lines_last_bar_arms_the_thrust() -> None:
    quiet = (102.0, 102.0, 102.0, 102.0)
    reaching = (102.0, 102.15, 102.0, 102.1)  # the eleventh bar's level is 102.1
    result = walk(thrust(), *[quiet] * 10, reaching)
    assert result is not None
    assert (result.to_status, result.armed_at, result.reason) == (
        PlanStatus.ARMED,
        THRUST_AS_OF + 11 * HOUR,
        None,
    )


def test_the_bar_whose_level_a_plan_shows() -> None:
    at = THRUST_AS_OF
    mid = at + 3 * HOUR + HOUR / 2
    d = thrust().draft
    assert level_bar(thrust(), mid) == at + 3 * HOUR
    assert level_bar(thrust(), at + 3 * HOUR) == at + 3 * HOUR
    assert frozen_bar(d, at + 2 * HOUR) == at + HOUR  # a bar close: the bar that closed then
    assert frozen_bar(d, mid) == at + 3 * HOUR
    assert frozen_bar(d, at + 50 * HOUR) == at + 10 * HOUR  # the line's last bar
    # Whatever the plan does later, the kept bar stays.
    for status in (PlanStatus.ARMED, PlanStatus.TAKEN, PlanStatus.CLOSED, PlanStatus.EXPIRED):
        kept = thrust(status, entry_bar=at + HOUR, status_changed_at=at + 7 * HOUR)
        assert level_bar(kept, at + 9 * HOUR) == at + HOUR
        assert draft_now(kept, at + 9 * HOUR).entry.price.perp == 103.0
    fixed = stored()
    assert draft_now(fixed, at) is fixed.draft


def test_a_moving_entry_has_a_hint_to_move_the_order() -> None:
    hints = management_hints(Side.LONG, moving=True)
    assert hints[0].startswith(
        "Until it fills, move the order to the new entry at every bar close."
    )
    assert hints[1:] == management_hints(Side.LONG)


EXPIRED = Standing(PlanStatus.EXPIRED, "scenario invalidated", MADE - HOUR)


def entry(
    *, taken: bool = True, exit_: float | None = None, before: Standing | None = None
) -> JournalEntry:
    price = 100.0 if taken else None
    return JournalEntry(1, taken, price, exit_, None, MADE, before is not None, before)


@pytest.mark.parametrize(
    "before",
    [
        EXPIRED,
        Standing(PlanStatus.ARMED, None, MADE),
        Standing(PlanStatus.PROPOSED, None, None),
        Standing(PlanStatus.TAKEN, "journal", MADE),
    ],
)
def test_without_its_match_a_plan_stands_where_it_stood(before: Standing) -> None:
    entries = [entry(before=before), entry(taken=False)]
    if before.status is PlanStatus.TAKEN:
        entries.append(entry())
    plan = stored(PlanStatus.CLOSED)
    end = plan.draft.expires_at
    assert without_match(plan, entries, end - timedelta(microseconds=1)) == before
    over = Standing(PlanStatus.EXPIRED, BAR_LIMIT, end)
    assert without_match(plan, entries, end) == (over if before.status in OPEN else before)


def test_a_waiting_thrusts_time_ends_with_its_order() -> None:
    plan = StoredPlan(1, USER, thrust_draft(), PlanStatus.TAKEN, THRUST_AS_OF, None, None, None)
    end = order_end(plan.draft)
    assert end < plan.draft.expires_at
    waiting = Standing(PlanStatus.PROPOSED, None, None)
    entries = [entry(before=waiting)]
    assert without_match(plan, entries, end - timedelta(microseconds=1)) == waiting
    over = Standing(PlanStatus.EXPIRED, LINE_REACHED_STOP, end)
    assert without_match(plan, entries, end) == over
    # One whose entry was reached keeps the bar limit.
    armed = Standing(PlanStatus.ARMED, None, THRUST_AS_OF)
    assert without_match(plan, [entry(before=armed)], end) == armed


@pytest.mark.parametrize(
    ("exit_", "status"), [(None, PlanStatus.TAKEN), (110.0, PlanStatus.CLOSED)]
)
def test_an_entry_made_by_hand_since_the_match_counts(
    exit_: float | None, status: PlanStatus
) -> None:
    entries = [entry(before=EXPIRED), entry(exit_=exit_)]
    assert without_match(stored(PlanStatus.TAKEN), entries, MADE) == Standing(
        status, "journal", MADE
    )


def test_the_same_trade_is_within_a_quarter_of_the_smaller_stop_distance() -> None:
    plan = stored()  # entry 103.8, stop 99.9: a stop distance of 3.9
    d = plan.draft

    def moved(entry: float = 0.0, stop: float = 0.0) -> bool:
        return same_trade(plan, repriced(d, entry, stop))

    assert moved()
    assert moved(0.9, 0.9)
    assert not moved(entry=1.1)
    assert not moved(stop=-1.1)
    assert not moved(stop=0.9, entry=-0.9)  # the smaller stop distance is now 2.1
    moving = thrust_draft()
    assert not same_trade(replace(plan, draft=moving), moving)  # triangles have their own rule


def repriced(d: PlanDraft, entry: float = 0.0, stop: float = 0.0) -> PlanDraft:
    return replace(
        d,
        entry=replace(d.entry, price=Price2(d.entry.price.perp + entry, 0)),
        stop=Price2(d.stop.perp + stop, 0),
    )


@pytest.mark.parametrize(
    ("field", "value", "same"),
    [
        ("analysis_instrument_id", -1, False),
        ("timeframe", Timeframe.H4, False),
        ("side", Side.SHORT, False),
        ("kind", EntryKind.STOP, False),
        ("setup_type", SetupType.END_OF_CORRECTION, True),
        ("instrument_id", -1, True),
        ("counter_trend", True, True),
    ],
)
def test_the_same_trade_one_field_at_a_time(field: str, value: Any, same: bool) -> None:
    plan = stored()
    d = plan.draft
    if field == "kind":
        other = replace(d, entry=replace(d.entry, kind=value))
    else:
        other = replace(d, **{field: value})
    assert same_trade(plan, other) is same


@pytest.mark.parametrize("side", list(Side))
def test_a_taken_or_closed_plan_blocks_by_how_it_ended(side: Side) -> None:
    long = side is Side.LONG
    d = replace(stored().draft, side=side, stop=Price2(99.9 if long else 107.7, 0))
    toward = 1 if long else -1
    entry, stop = d.entry.price.perp, d.stop.perp
    free = d.expires_at + (d.expires_at - d.as_of)

    def blocks(status: PlanStatus, exit_price: float | None, *, late: bool = False) -> bool:
        new = replace(d, as_of=free) if late else d
        return same_trade(replace(stored(), draft=d, status=status), new, exit_price)

    assert blocks(PlanStatus.TAKEN, None)
    assert blocks(PlanStatus.TAKEN, None, late=True)  # for as long as it is taken
    assert not blocks(PlanStatus.CLOSED, stop)
    assert not blocks(PlanStatus.CLOSED, stop - toward)  # beyond it
    # Within the tolerance of the stop is stopped out too, a little further is another way out.
    assert not blocks(PlanStatus.CLOSED, stop * (1 + toward * 0.0004))
    assert blocks(PlanStatus.CLOSED, stop * (1 + toward * 0.0006))
    for exit_price in (entry + 10 * toward, entry + toward, entry - toward, None):
        assert blocks(PlanStatus.CLOSED, exit_price)
        assert not blocks(PlanStatus.CLOSED, exit_price, late=True)


def test_the_recorded_exit_is_the_matchs_before_a_typed_one() -> None:
    def entry(n: int, exit_price: float | None, *, from_fills: bool = False) -> JournalEntry:
        return JournalEntry(n, True, 100.0, exit_price, None, MADE + n * HOUR, from_fills)

    assert recorded_exit([]) is None
    assert recorded_exit([entry(1, None)]) is None
    assert recorded_exit([entry(1, 90.0), entry(2, 95.0), entry(3, None)]) == 95.0
    assert recorded_exit([entry(1, 90.0, from_fills=True), entry(2, 95.0)]) == 90.0
