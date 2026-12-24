"""Integration tests for PostgresPlanStore. They need a database with the migrations applied: set
SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped. The pool holds one connection,
so a method that took a second one while holding the first would time out here."""

from __future__ import annotations

import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime
from threading import Barrier
from typing import Any, Literal
from uuid import UUID, uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.domain import EntryKind, PlanStatus, SetupType, Side, Timeframe
from swellchart.planner.lifecycle import Advance, PlanConflict, StoredPlan
from swellchart.planner.plans import PlanDraft
from swellchart.planner.store import Guard, PostgresPlanStore
from tests.plan_fakes import HOUR, T0, THRUST_AS_OF, draft, shifted_plan, thrust_draft

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

MADE = T0 + 40 * HOUR
SCENARIO_AS_OF = T0 + 3 * HOUR


@dataclass
class Rig:
    pool: ConnectionPool
    store: PostgresPlanStore
    alice: UUID
    bob: UUID
    spot: int
    perp: int
    unwatched: int
    scenarios: tuple[str, str]

    def make(
        self,
        scenario: int = 0,
        *,
        setup: SetupType = SetupType.WAVE_3,
        kind: EntryKind = EntryKind.LIMIT,
        armed: bool = False,
        risk: float | None = None,
    ) -> PlanDraft:
        d = draft()
        sizing = replace(d.sizing, risk_usd=risk) if risk is not None else d.sizing
        # Each scenario and setup is its own trade: equal prices would give one plan.
        away = 10.0 * scenario + (20.0 if setup is SetupType.WAVE_5 else 0.0)
        d = shifted_plan(d, away)
        return replace(
            d,
            instrument_id=self.perp,
            analysis_instrument_id=self.spot,
            scenario=replace(d.scenario, id=self.scenarios[scenario], as_of=SCENARIO_AS_OF),
            setup_type=setup,
            entry=replace(d.entry, kind=kind),
            armed_on_creation=armed,
            sizing=sizing,
        )

    def events(self, user: UUID) -> list[tuple[str, str, dict[str, object]]]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "select type, ref_id, payload from event where user_id = %s order by id", [user]
            ).fetchall()
        return [(r[0], r[1], r[2]) for r in rows]

    def count(self, table: Literal["trade_plan", "journal"], user: UUID) -> int:
        sql = {
            "trade_plan": "select count(*) from trade_plan where user_id = %s",
            "journal": "select count(*) from journal where user_id = %s",
        }[table]
        with self.pool.connection() as conn:
            row = conn.execute(sql, [user]).fetchone()
        assert row is not None
        return int(row[0])


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=5, open=True) as pool:
        yield pool


@pytest.fixture
def rig(pool: ConnectionPool) -> Iterator[Rig]:
    tag = uuid4().hex[:8]
    users = (uuid4(), uuid4())
    instruments: list[int] = []
    scenarios = (f"T-{tag}-1", f"T-{tag}-2")
    with pool.connection() as conn:
        for user_id in users:
            conn.execute(
                "insert into auth.users (id, instance_id, aud, role, email) "
                "values (%s, '00000000-0000-0000-0000-000000000000', 'authenticated', "
                "'authenticated', %s)",
                [user_id, f"{user_id}@example.test"],
            )
            conn.execute(
                "insert into private.app_user (user_id, role, must_change_password) "
                "values (%s, 'trader', false)",
                [user_id],
            )
        for suffix, kind, watched in (
            ("spot", "spot", True),
            ("perp", "perp", True),
            ("off", "spot", False),
        ):
            row = conn.execute(
                "insert into instrument (symbol, venue, kind, tick_size, watched) "
                "values (%s, %s, %s, 0.1, %s) returning id",
                [f"PLAN{tag}{suffix}", "test", kind, watched],
            ).fetchone()
            assert row is not None
            instruments.append(row[0])
        for scenario_id in scenarios:
            conn.execute(
                "insert into scenario (id, as_of, instrument_id, tf, degree, pattern, direction, "
                "position, labels, status, rank, score, relative_confidence, invalidation, "
                "engine_version, settings_hash) values (%s, %s, %s, '1h', 'Minor', 'impulse', "
                "'up', 'in wave 3', '{}', 'active', 1, 1, 0.5, '{}', 'test', 'test')",
                [scenario_id, SCENARIO_AS_OF, instruments[0]],
            )
    yield Rig(
        pool,
        PostgresPlanStore(pool),
        users[0],
        users[1],
        instruments[0],
        instruments[1],
        instruments[2],
        scenarios,
    )
    with pool.connection() as conn:
        conn.execute("delete from auth.users where id = any(%s)", [list(users)])
        conn.execute("delete from scenario where id = any(%s)", [list(scenarios)])
        conn.execute("delete from instrument where id = any(%s)", [instruments])


def apply(rig: Rig, user: UUID, *drafts: PlanDraft, guard: Guard | None = None) -> list[int]:
    return list(rig.store.apply(user, [], drafts, MADE, guard).inserted)


def test_followers_are_distinct_members_of_watched_instruments(rig: Rig) -> None:
    with rig.pool.connection() as conn:
        for user, instrument in (
            (rig.alice, rig.spot),
            (rig.bob, rig.spot),
            (rig.bob, rig.perp),
            (rig.alice, rig.unwatched),
        ):
            conn.execute(
                "insert into user_watchlist (user_id, instrument_id) values (%s, %s)",
                [user, instrument],
            )
    mine = {rig.alice, rig.bob}
    both = [u for u in rig.store.followers([rig.spot, rig.perp]) if u in mine]
    assert sorted(both) == sorted(mine)
    assert len(both) == 2  # one row each, although Bob follows both
    assert [u for u in rig.store.followers([rig.perp]) if u in mine] == [rig.bob]
    assert [u for u in rig.store.followers([rig.unwatched]) if u in mine] == []


def test_users_with_open_plans_need_no_follow_and_only_open_plans(rig: Rig) -> None:
    ids = apply(rig, rig.alice, rig.make(0), rig.make(1))
    (bobs,) = apply(rig, rig.bob, rig.make(0))
    mine = {rig.alice, rig.bob}
    assert {u for u in rig.store.users_with_open_plans(rig.spot, Timeframe.H1)} & mine == mine
    assert rig.store.users_with_open_plans(rig.spot, Timeframe.H4) == []
    assert rig.store.users_with_open_plans(rig.perp, Timeframe.H1) == []
    rig.store.dismiss(rig.bob, bobs, None)
    rig.store.dismiss(rig.alice, ids[0], None)
    still = rig.store.users_with_open_plans(rig.spot, Timeframe.H1)
    assert rig.alice in still  # one plan of Alice's is still open
    assert rig.bob not in still


def test_a_plan_round_trips(rig: Rig) -> None:
    d = rig.make()
    (plan_id,) = apply(rig, rig.alice, d)
    stored = rig.store.get(rig.alice, plan_id)
    assert stored is not None
    assert stored.draft == d
    assert (stored.status, stored.user_id, stored.created_at) == (
        PlanStatus.PROPOSED,
        rig.alice,
        MADE,
    )
    open_plans = rig.store.open_plans(rig.alice, rig.spot, Timeframe.H1)
    assert [p.id for p in open_plans] == [plan_id]
    assert rig.store.open_plans(rig.alice, rig.spot, Timeframe.H4) == []
    assert rig.store.open_plans(rig.alice, rig.perp, Timeframe.H1) == []


def test_another_users_rows_are_invisible(rig: Rig) -> None:
    (plan_id,) = apply(rig, rig.alice, rig.make())
    assert rig.store.get(rig.bob, plan_id) is None
    assert rig.store.list_plans(rig.bob, statuses=None, instrument_id=None, tf=None, limit=50) == []
    assert rig.store.open_plans(rig.bob, rig.spot, Timeframe.H1) == []
    assert rig.store.journal(rig.bob, [plan_id]) == {plan_id: []}
    assert rig.store.dismiss(rig.bob, plan_id, None) is None
    assert (
        rig.store.add_journal(
            rig.bob, plan_id, taken=True, fill_price=1.0, exit_price=None, notes=None, guard=None
        )
        is None
    )
    assert rig.store.portfolio_risk(rig.bob) == 0
    assert rig.store.get(rig.alice, plan_id) is not None


def test_list_filters(rig: Rig) -> None:
    first, second = apply(rig, rig.alice, rig.make(0), rig.make(1))
    rig.store.dismiss(rig.alice, first, None)

    def ids(**kw: object) -> list[int]:
        args: dict[str, object] = {"statuses": None, "instrument_id": None, "tf": None, "limit": 50}
        args.update(kw)
        return [p.id for p in rig.store.list_plans(rig.alice, **args)]  # type: ignore[arg-type]

    assert ids() == [second, first]  # newest first
    assert ids(statuses=[PlanStatus.DISMISSED]) == [first]
    assert ids(statuses=[PlanStatus.PROPOSED, PlanStatus.DISMISSED]) == [second, first]
    assert ids(instrument_id=rig.spot) == ids(instrument_id=rig.perp) == [second, first]
    assert ids(instrument_id=rig.unwatched) == []
    assert ids(tf=Timeframe.H1) == [second, first]
    assert ids(tf=Timeframe.D1) == []
    assert ids(limit=1) == [second]


def test_one_plan_per_scenario_setup_and_entry_kind(rig: Rig) -> None:
    assert len(apply(rig, rig.alice, rig.make())) == 1
    assert apply(rig, rig.alice, rig.make()) == []  # the same draft again
    assert apply(rig, rig.alice, rig.make(kind=EntryKind.STOP)) == []  # blocked while one is open
    assert len(apply(rig, rig.alice, rig.make(setup=SetupType.WAVE_5))) == 1  # another setup
    assert len(apply(rig, rig.alice, rig.make(1))) == 1  # another scenario
    assert len(apply(rig, rig.bob, rig.make())) == 1  # another user
    # after the limit expires, the stop variant is allowed, the limit is not
    (limit,) = [
        p
        for p in rig.store.open_plans(rig.alice, rig.spot, Timeframe.H1)
        if p.draft.setup_type is SetupType.WAVE_3 and p.draft.scenario.id == rig.scenarios[0]
    ]
    rig.store.apply(
        rig.alice, [Advance(limit, PlanStatus.EXPIRED, None, "bar limit reached")], [], MADE, None
    )
    assert apply(rig, rig.alice, rig.make()) == []
    assert len(apply(rig, rig.alice, rig.make(kind=EntryKind.STOP))) == 1
    # a dismissed plan blocks its setup
    (stop,) = [
        p
        for p in rig.store.open_plans(rig.alice, rig.spot, Timeframe.H1)
        if p.draft.entry.kind is EntryKind.STOP
    ]
    rig.store.dismiss(rig.alice, stop.id, None)
    assert apply(rig, rig.alice, rig.make(kind=EntryKind.STOP)) == []


def test_status_updates_are_compare_and_set(rig: Rig) -> None:
    (plan_id,) = apply(rig, rig.alice, rig.make())
    plan = rig.store.get(rig.alice, plan_id)
    assert plan is not None
    arm = Advance(plan, PlanStatus.ARMED, MADE + HOUR, None)
    assert rig.store.apply(rig.alice, [arm], [], MADE + HOUR, None).changed == (plan_id,)
    # the same advance again starts from a status the plan no longer has
    again = rig.store.apply(rig.alice, [arm], [], MADE + 2 * HOUR, None)
    assert again.changed == ()
    assert again.armed == 0
    armed = rig.store.get(rig.alice, plan_id)
    assert armed is not None
    assert (armed.status, armed.armed_at, armed.status_changed_at) == (
        PlanStatus.ARMED,
        MADE + HOUR,
        MADE + HOUR,
    )
    assert [e[2]["kind"] for e in rig.events(rig.alice)] == ["proposed", "armed"]
    # another user's advance does not touch it
    rig.store.apply(rig.bob, [Advance(armed, PlanStatus.EXPIRED, None, "x")], [], MADE, None)
    assert rig.store.get(rig.alice, plan_id) == armed
    # armed and expired in one run keeps the arming time
    expire = Advance(armed, PlanStatus.EXPIRED, MADE + 3 * HOUR, "bar limit reached")
    rig.store.apply(rig.alice, [expire], [], MADE + 3 * HOUR, None)
    done = rig.store.get(rig.alice, plan_id)
    assert done is not None
    assert (done.status, done.armed_at, done.status_reason) == (
        PlanStatus.EXPIRED,
        MADE + HOUR,
        "bar limit reached",
    )


def test_events_carry_the_user_and_the_plan(rig: Rig) -> None:
    (plan_id,) = apply(
        rig, rig.alice, rig.make(armed=True), guard=Guard(equity_usd=10.0, limit=0.05)
    )
    events = rig.events(rig.alice)
    assert [(t, ref, p["kind"]) for t, ref, p in events] == [
        ("plan", str(plan_id), "proposed"),
        ("plan", str(plan_id), "armed"),
    ]
    assert all(p["portfolio_warning"] is True for _, _, p in events)
    assert rig.events(rig.bob) == []
    assert rig.store.get(rig.alice, plan_id) is not None


def test_portfolio_risk_sums_armed_and_taken_plans_only(rig: Rig) -> None:
    ids = apply(
        rig,
        rig.alice,
        rig.make(0, risk=100.0),
        rig.make(1, risk=200.0),
        rig.make(0, setup=SetupType.WAVE_5, risk=400.0),
        rig.make(1, setup=SetupType.WAVE_5, risk=800.0),
    )
    assert rig.store.portfolio_risk(rig.alice) == 0
    rig.store.dismiss(rig.alice, ids[3], None)
    plans = {p.id: p for p in rig.store.open_plans(rig.alice, rig.spot, Timeframe.H1)}
    rig.store.apply(
        rig.alice, [Advance(plans[ids[0]], PlanStatus.ARMED, MADE, None)], [], MADE, None
    )
    assert rig.store.portfolio_risk(rig.alice) == 100.0
    rig.store.add_journal(
        rig.alice, ids[1], taken=True, fill_price=100.0, exit_price=None, notes=None, guard=None
    )
    assert rig.store.portfolio_risk(rig.alice) == 300.0
    assert rig.store.portfolio_risk(rig.bob) == 0


def test_dismiss_and_journal(rig: Rig) -> None:
    plan_id, other = apply(rig, rig.alice, rig.make(0), rig.make(1))
    dismissed = rig.store.dismiss(rig.alice, plan_id, None)
    assert dismissed is not None
    assert (dismissed.status, dismissed.status_reason) == (PlanStatus.DISMISSED, "dismissed")
    assert dismissed.status_changed_at is not None
    with pytest.raises(PlanConflict):
        rig.store.dismiss(rig.alice, plan_id, None)
    taken = rig.store.add_journal(
        rig.alice, other, taken=True, fill_price=103.8, exit_price=None, notes="in", guard=None
    )
    assert taken is not None
    assert taken.status is PlanStatus.TAKEN
    closed = rig.store.add_journal(
        rig.alice, other, taken=True, fill_price=None, exit_price=110.0, notes=None, guard=None
    )
    assert closed is not None
    assert closed.status is PlanStatus.CLOSED
    entries = rig.store.journal(rig.alice, [plan_id, other])
    assert entries[plan_id] == []
    assert [(e.taken, e.fill_price, e.exit_price, e.notes) for e in entries[other]] == [
        (True, 103.8, None, "in"),
        (True, None, 110.0, None),
    ]
    assert [e[2]["kind"] for e in rig.events(rig.alice) if e[1] == str(other)] == [
        "proposed",
        "taken",
        "closed",
    ]


def test_a_refused_journal_entry_leaves_no_row(rig: Rig) -> None:
    (plan_id,) = apply(rig, rig.alice, rig.make())
    rig.store.add_journal(
        rig.alice, plan_id, taken=True, fill_price=1.0, exit_price=2.0, notes=None, guard=None
    )
    before = rig.count("journal", rig.alice)
    events = len(rig.events(rig.alice))
    with pytest.raises(PlanConflict):
        rig.store.add_journal(
            rig.alice, plan_id, taken=True, fill_price=None, exit_price=3.0, notes=None, guard=None
        )
    with pytest.raises(PlanConflict):
        rig.store.add_journal(
            rig.alice, plan_id, taken=False, fill_price=None, exit_price=None, notes="n", guard=None
        )
    assert rig.count("journal", rig.alice) == before
    assert len(rig.events(rig.alice)) == events


def save(
    rig: Rig, plan_id: int, key: UUID, *, exit_price: float | None = None, user: UUID | None = None
) -> StoredPlan | None:
    return rig.store.add_journal(
        user or rig.alice,
        plan_id,
        taken=True,
        fill_price=None,
        exit_price=exit_price,
        notes=None,
        guard=None,
        key=key,
    )


def test_a_repeated_entry_is_stored_once(rig: Rig) -> None:
    first, second = apply(rig, rig.alice, rig.make(0), rig.make(1))
    take, leave = uuid4(), uuid4()
    taken = save(rig, first, take)
    events = len(rig.events(rig.alice))
    again = save(rig, first, take)
    assert again == taken
    assert rig.count("journal", rig.alice) == 1
    assert len(rig.events(rig.alice)) == events
    closed = save(rig, first, leave, exit_price=110.0)
    repeat = save(rig, first, leave, exit_price=110.0)  # no "already closed"
    assert repeat == closed
    assert repeat is not None
    assert repeat.status is PlanStatus.CLOSED
    assert rig.count("journal", rig.alice) == 2
    with pytest.raises(PlanConflict, match="another plan"):
        save(rig, second, take)
    assert rig.count("journal", rig.alice) == 2
    # a key is its member's own
    (theirs,) = apply(rig, rig.bob, rig.make())
    assert save(rig, theirs, take, user=rig.bob) is not None
    assert rig.count("journal", rig.bob) == 1


@pytest.mark.parametrize("plans", [1, 2], ids=["one-plan", "two-plans"])
def test_two_requests_with_one_key_store_one_row(rig: Rig, plans: int) -> None:
    ids = apply(rig, rig.alice, *[rig.make(i) for i in range(plans)])
    key = uuid4()
    assert URL is not None
    with ConnectionPool(URL, min_size=2, max_size=2, timeout=5, open=True) as pool:
        store = PostgresPlanStore(pool)
        start = Barrier(2)

        def send(plan_id: int) -> str:
            start.wait()
            try:
                store.add_journal(
                    rig.alice,
                    plan_id,
                    taken=True,
                    fill_price=None,
                    exit_price=None,
                    notes=None,
                    guard=None,
                    key=key,
                )
            except PlanConflict:
                return "conflict"
            return "saved"

        with ThreadPoolExecutor(2) as threads:
            answers = sorted(threads.map(send, [ids[0], ids[-1]]))
    assert answers == (["saved", "saved"] if plans == 1 else ["conflict", "saved"])
    assert rig.count("journal", rig.alice) == 1


def test_deleting_the_user_removes_their_plans_and_journal(rig: Rig) -> None:
    (plan_id,) = apply(rig, rig.alice, rig.make())
    rig.store.add_journal(
        rig.alice, plan_id, taken=True, fill_price=1.0, exit_price=None, notes=None, guard=None
    )
    with rig.pool.connection() as conn:
        conn.execute("delete from auth.users where id = %s", [rig.alice])
    assert rig.count("trade_plan", rig.alice) == 0
    assert rig.count("journal", rig.alice) == 0
    assert rig.events(rig.alice) == []


# The triangle thrust: a moving entry ------------------------------------------------------------


def thrust(rig: Rig, scenario: int = 0, **changes: object) -> PlanDraft:
    d = thrust_draft()
    return replace(
        d,
        instrument_id=rig.perp,
        analysis_instrument_id=rig.spot,
        scenario=replace(d.scenario, id=rig.scenarios[scenario], as_of=SCENARIO_AS_OF),
        **changes,  # type: ignore[arg-type]
    )


def test_a_thrust_plan_round_trips_and_a_row_without_a_line_reads_as_fixed(rig: Rig) -> None:
    d = thrust(rig)
    (plan_id,) = apply(rig, rig.alice, d)
    stored = rig.store.get(rig.alice, plan_id)
    assert stored is not None
    assert stored.draft == replace(d, armed_on_creation=False)
    with rig.pool.connection() as conn:
        conn.execute("update trade_plan set entry = entry - 'moving' where id = %s", [plan_id])
    again = rig.store.get(rig.alice, plan_id)
    assert again is not None
    assert again.draft.entry.moving is None


def test_one_plan_per_triangle(rig: Rig) -> None:
    (plan_id,) = apply(rig, rig.alice, thrust(rig), thrust(rig, 1))
    assert apply(rig, rig.alice, thrust(rig, 1)) == []
    assert len(apply(rig, rig.bob, thrust(rig, 1))) == 1
    rig.store.dismiss(rig.alice, plan_id, None)
    assert apply(rig, rig.alice, thrust(rig, 1)) == []


@pytest.mark.parametrize(
    ("reason", "again"),
    [("scenario superseded", True), ("bar limit reached", False)],
)
def test_an_expired_thrust_blocks_the_triangle_unless_its_count_went_away(
    rig: Rig, reason: str, again: bool
) -> None:
    (plan_id,) = apply(rig, rig.alice, thrust(rig))
    with rig.pool.connection() as conn:
        conn.execute(
            "update trade_plan set status = 'expired', status_reason = %s where id = %s",
            [reason, plan_id],
        )
    assert bool(apply(rig, rig.alice, thrust(rig, 1))) is again


def test_another_line_or_timeframe_is_another_triangle(rig: Rig) -> None:
    apply(rig, rig.alice, thrust(rig))
    moved = thrust(rig, 1)
    assert moved.entry.moving is not None
    line = replace(moved.entry.moving.line, b_ts=T0 - HOUR)
    other = replace(moved.entry, moving=replace(moved.entry.moving, line=line))
    assert len(apply(rig, rig.alice, replace(moved, entry=other))) == 1
    # Another user for the timeframe: a scenario gives one live plan per setup.
    apply(rig, rig.bob, thrust(rig))
    assert len(apply(rig, rig.bob, thrust(rig, 1, timeframe=Timeframe.H4))) == 1


def kept_bar(rig: Rig, plan_id: int) -> datetime | None:
    stored = rig.store.get(rig.alice, plan_id)
    assert stored is not None
    return stored.entry_bar


@pytest.mark.parametrize("first", ["armed", "expired", "taken", "dismissed"])
def test_the_bar_is_kept_when_a_thrust_first_stops_being_proposed(rig: Rig, first: str) -> None:
    (plan_id,) = apply(rig, rig.alice, thrust(rig))
    stored = rig.store.get(rig.alice, plan_id)
    assert stored is not None
    assert stored.entry_bar is None
    at = THRUST_AS_OF + 2 * HOUR
    if first in ("armed", "expired"):
        armed_at = at if first == "armed" else None
        status = PlanStatus.ARMED if first == "armed" else PlanStatus.EXPIRED
        rig.store.apply(rig.alice, [Advance(stored, status, armed_at, None)], [], at, None)
        assert kept_bar(rig, plan_id) == THRUST_AS_OF + HOUR
    elif first == "dismissed":
        rig.store.dismiss(rig.alice, plan_id, None)
    else:
        journal(rig, plan_id)
    kept = kept_bar(rig, plan_id)
    assert kept is not None
    if first != "dismissed":
        journal(rig, plan_id)
        journal(rig, plan_id, exit_price=110.0)
        assert kept_bar(rig, plan_id) == kept


def journal(rig: Rig, plan_id: int, exit_price: float | None = None) -> None:
    rig.store.add_journal(
        rig.alice,
        plan_id,
        taken=True,
        fill_price=None,
        exit_price=exit_price,
        notes=None,
        guard=None,
    )


def test_a_fixed_entry_keeps_no_bar(rig: Rig) -> None:
    fixed = replace(thrust(rig), entry=replace(thrust(rig).entry, moving=None))
    (plan_id,) = apply(rig, rig.alice, fixed)
    rig.store.dismiss(rig.alice, plan_id, None)
    assert kept_bar(rig, plan_id) is None


def test_a_taken_plan_with_confirmed_fills_is_matched_risk(rig: Rig) -> None:
    taken, other, armed = apply(
        rig,
        rig.alice,
        rig.make(0, risk=200.0),
        rig.make(1, risk=300.0),
        rig.make(0, setup=SetupType.WAVE_5, risk=50.0, armed=True),
    )
    for plan_id in (taken, other):
        rig.store.add_journal(
            rig.alice,
            plan_id,
            taken=True,
            fill_price=100.0,
            exit_price=None,
            notes=None,
            guard=None,
        )
    assert rig.store.matched_risk(rig.alice) == 0
    with rig.pool.connection() as conn:
        account = conn.execute(
            "insert into exchange_account (user_id, sealed_key, seal_key_id, key_saved_at) "
            "values (%s, %s, 'k', %s) returning id",
            [rig.alice, bytes(60), MADE],
        ).fetchone()
        assert account is not None
        for exec_id, plan_id in (("m1", taken), ("m2", armed)):
            conn.execute(
                "insert into execution (account_id, user_id, exec_id, order_id, symbol, "
                "trade_plan_id, ts, side, kind, qty, price, closed_qty, fee, fee_coin, maker) "
                "values (%s, %s, %s, 'o', 'X', %s, %s, 'buy', 'trade', 1, 1, 0, 0, 'USDT', false)",
                [account[0], rig.alice, exec_id, plan_id, MADE],
            )
    # An armed plan counts by its own risk, whatever is linked to it.
    assert rig.store.matched_risk(rig.alice) == 200.0
    assert rig.store.portfolio_risk(rig.alice) == 550.0
    assert rig.store.matched_risk(rig.bob) == 0
    assert rig.store.plans_with_fills(rig.alice) == {taken, armed}
    assert rig.store.plans_with_fills(rig.bob) == frozenset()
    guard = Guard(10_000.0, 0.05, positions_usd=100.0)
    rig.store.dismiss(rig.alice, armed, guard)
    [(_, _, payload)] = [e for e in rig.events(rig.alice) if e[2]["kind"] == "dismissed"]
    # 500 of plans - 200 matched + 100 of positions = 400, under the limit of 500.
    assert (payload["portfolio_risk_usd"], payload["portfolio_warning"]) == (500.0, False)


# One plan per trade ------------------------------------------------------------------------------


def repeat(rig: Rig, entry: float = 0.0, stop: float = 0.0, **changes: object) -> PlanDraft:
    """Another count's draft of the trade `rig.make()` offers."""
    d = rig.make()
    d = replace(d, scenario=replace(d.scenario, id=rig.scenarios[1]))
    return replace(shifted_plan(d, entry, stop), **changes)  # type: ignore[arg-type]


def test_two_counts_with_one_trade_give_one_plan(rig: Rig) -> None:
    (plan_id,) = apply(rig, rig.alice, rig.make(), repeat(rig))
    assert apply(rig, rig.alice, repeat(rig, 0.1, -0.1)) == []
    assert len(apply(rig, rig.bob, repeat(rig))) == 1  # another member
    rig.store.dismiss(rig.alice, plan_id, None)
    assert apply(rig, rig.alice, repeat(rig)) == []


def test_another_trade_gets_its_own_plan(rig: Rig) -> None:
    first = rig.make()
    apply(rig, rig.alice, first)
    risk = first.entry.price.perp - first.stop.perp
    assert apply(rig, rig.alice, repeat(rig, 0.24 * risk)) == []
    assert len(apply(rig, rig.alice, repeat(rig, 0.3 * risk))) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"timeframe": Timeframe.H4},
        {"side": Side.SHORT},
        {"kind": EntryKind.STOP},
    ],
    ids=["timeframe", "side", "entry-kind"],
)
def test_another_timeframe_side_or_entry_kind_is_another_trade(
    rig: Rig, changes: dict[str, Any]
) -> None:
    apply(rig, rig.alice, rig.make())
    d = repeat(rig)
    changes = dict(changes)
    if kind := changes.pop("kind", None):
        d = replace(d, entry=replace(d.entry, kind=kind))
    if changes.get("side") is Side.SHORT:  # its stop is above its entry
        d = replace(d, stop=shifted_plan(d, 0, 2 * (d.entry.price.perp - d.stop.perp)).stop)
    assert len(apply(rig, rig.alice, replace(d, **changes))) == 1


@pytest.mark.parametrize(
    ("reason", "again"),
    [
        ("scenario superseded", True),
        ("scenario left the stored set", True),
        ("bar limit reached", False),
        ("first target reached before entry", False),
    ],
)
def test_an_expired_plan_blocks_its_trade_unless_its_count_went_away(
    rig: Rig, reason: str, again: bool
) -> None:
    (plan_id,) = apply(rig, rig.alice, rig.make())
    with rig.pool.connection() as conn:
        conn.execute(
            "update trade_plan set status = 'expired', status_reason = %s where id = %s",
            [reason, plan_id],
        )
    assert bool(apply(rig, rig.alice, repeat(rig))) is again


def test_a_trade_is_planned_again_after_twice_the_waiting_time(rig: Rig) -> None:
    first = rig.make()
    apply(rig, rig.alice, first)
    free = first.expires_at + (first.expires_at - first.as_of)
    assert apply(rig, rig.alice, repeat(rig, as_of=free - HOUR, expires_at=free + HOUR)) == []
    later = repeat(rig, as_of=free, expires_at=free + HOUR)
    assert len(apply(rig, rig.alice, later)) == 1


def test_another_setup_name_is_the_same_trade(rig: Rig) -> None:
    (plan_id,) = apply(rig, rig.alice, rig.make())
    again = rig.store.apply(
        rig.alice, [], [repeat(rig, setup_type=SetupType.END_OF_CORRECTION)], MADE, None
    )
    assert (again.inserted, again.blocked) == ((), (0,))
    assert rig.store.get(rig.alice, plan_id) is not None


def test_a_moving_plan_is_not_the_trade_of_a_fixed_entry(rig: Rig) -> None:
    moving = thrust(rig)
    fixed = replace(
        moving,
        scenario=replace(moving.scenario, id=rig.scenarios[1]),
        setup_type=SetupType.WAVE_C,
        entry=replace(moving.entry, moving=None),
    )
    assert len(apply(rig, rig.alice, moving, fixed)) == 2
    assert len(apply(rig, rig.bob, replace(fixed, scenario=moving.scenario))) == 1
    assert len(apply(rig, rig.bob, replace(moving, scenario=fixed.scenario))) == 1


@pytest.mark.parametrize("side", list(Side))
@pytest.mark.parametrize(
    ("end", "again"),
    [
        ("taken", False),
        ("stop", True),
        ("beyond the stop", True),
        ("just inside the tolerance", True),
        ("just outside the tolerance", False),
        ("target", False),
        ("by hand in profit", False),
        ("by hand in loss", False),
        ("without a price", False),
    ],
)
def test_a_taken_or_closed_plan_blocks_by_how_it_ended(
    rig: Rig, side: Side, end: str, again: bool
) -> None:
    def sided(d: PlanDraft) -> PlanDraft:
        if side is Side.LONG:
            return d
        return replace(
            d, side=side, stop=shifted_plan(d, 0, 2 * (d.entry.price.perp - d.stop.perp)).stop
        )

    first = sided(rig.make())
    (plan_id,) = apply(rig, rig.alice, first)
    entry, stop = first.entry.price.perp, first.stop.perp
    to_target = 1 if side is Side.LONG else -1
    exit_price = {
        "taken": None,
        "without a price": None,
        "stop": stop,
        "beyond the stop": stop - to_target,
        "just inside the tolerance": stop * (1 + to_target * 0.0004),
        "just outside the tolerance": stop * (1 + to_target * 0.0006),
        "target": first.targets[0].low.perp if side is Side.LONG else entry - 10,
        "by hand in profit": entry + to_target,
        "by hand in loss": entry - to_target,
    }[end]
    rig.store.add_journal(
        rig.alice,
        plan_id,
        taken=True,
        fill_price=entry,
        exit_price=exit_price,
        notes=None,
        guard=None,
    )
    if end == "without a price":  # no API gives this; the rule keeps its time limit
        with rig.pool.connection() as conn:
            conn.execute("update trade_plan set status = 'closed' where id = %s", [plan_id])
    second = sided(repeat(rig))
    assert bool(apply(rig, rig.alice, second)) is again
    free = first.expires_at + (first.expires_at - first.as_of)
    later = replace(second, as_of=free, expires_at=free + HOUR)
    if not again:  # by age: only a taken plan still blocks
        assert bool(apply(rig, rig.alice, later)) is (end != "taken")


def test_an_exit_typed_after_a_match_without_one_counts(rig: Rig) -> None:
    first = rig.make()
    (plan_id,) = apply(rig, rig.alice, first)
    # A match confirmed while the trade was open, then the exit typed by hand.
    with rig.pool.connection() as conn:
        conn.execute(
            "insert into journal (user_id, trade_plan_id, taken, fill_price, exit_price, "
            "from_fills, before_status, created_at) "
            "values (%s, %s, true, 104, null, true, 'armed', '2000-01-01')",
            [rig.alice, plan_id],
        )
    journal(rig, plan_id, exit_price=first.stop.perp)
    assert len(apply(rig, rig.alice, repeat(rig))) == 1


def test_the_exit_of_the_accounts_fills_comes_before_a_typed_one(rig: Rig) -> None:
    first = rig.make()
    (plan_id,) = apply(rig, rig.alice, first)
    rig.store.add_journal(
        rig.alice, plan_id, taken=True, fill_price=104.0, exit_price=110.0, notes=None, guard=None
    )
    with rig.pool.connection() as conn:
        conn.execute(
            "insert into journal (user_id, trade_plan_id, taken, fill_price, exit_price, "
            "from_fills, before_status, created_at) "
            "values (%s, %s, true, 104, %s, true, 'armed', '2000-01-01')",
            [rig.alice, plan_id, first.stop.perp],
        )
    assert len(apply(rig, rig.alice, repeat(rig))) == 1
