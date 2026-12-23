"""PostgresMatchStore. Needs SWELLCHART_TEST_DATABASE_URL (see the README) or it is skipped.

The pool holds one connection, so a method that opened a second inside a transaction would hang.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.account.match_store import PostgresMatchStore
from swellchart.account.matching import MatchState, UnknownPlan, matches
from swellchart.account.model import AccountRef, Fill, SealedKey, StoredFill
from swellchart.account.store import PostgresAccountStore
from swellchart.account.sync_store import PostgresAccountSyncStore
from swellchart.domain import FillSide, PlanStatus, Side
from swellchart.planner.lifecycle import PlanConflict
from swellchart.planner.plans import PlanDraft, Price2
from swellchart.planner.store import Guard, PostgresPlanStore
from tests.match_fakes import clock, stored_fill, worked_example
from tests.plan_fakes import HOUR, THRUST_AS_OF, draft, thrust_draft

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

MADE = clock(8)
NOW = clock(16)
GUARD = Guard(100_000.0, 0.05)
SCENARIO_AS_OF = clock(7)


@dataclass
class Member:
    id: UUID
    ref: AccountRef


@dataclass
class Rig:
    pool: ConnectionPool
    matching: PostgresMatchStore
    plans: PostgresPlanStore
    sync: PostgresAccountSyncStore
    alice: Member
    bob: Member
    perp: int
    spot: int
    symbol: str
    scenarios: tuple[str, str]

    def plan(
        self,
        member: Member,
        *,
        scenario: int = 0,
        made: datetime = MADE,
        d: PlanDraft | None = None,
    ) -> int:
        if d is None:
            base = draft()
            d = replace(
                base,
                entry=replace(base.entry, price=Price2(95_000, 95_000)),
                stop=Price2(90_000, 90_000),
                as_of=made,
                expires_at=made + 20 * HOUR,
            )
        d = replace(
            d,
            instrument_id=self.perp,
            analysis_instrument_id=self.spot,
            scenario=replace(d.scenario, id=self.scenarios[scenario], as_of=SCENARIO_AS_OF),
            armed_on_creation=False,
        )
        return self.plans.apply(member.id, [], [d], made, None).inserted[0]

    def fills(self, member: Member, fills: list[StoredFill], through: datetime = NOW) -> None:
        self.sync.save_fills(
            member.ref,
            [
                Fill(
                    f.exec_id,
                    f.order_id,
                    self.symbol,
                    f.ts,
                    f.side,
                    f.kind,
                    f.qty,
                    f.price,
                    f.closed_qty,
                    f.fee,
                    f.fee_coin,
                    f.maker,
                )
                for f in fills
            ],
            through,
            NOW,
        )

    def rows(self, sql: str, *params: Any) -> list[tuple[Any, ...]]:
        with self.pool.connection() as conn:
            return [tuple(r) for r in conn.execute(sql, list(params)).fetchall()]

    def links(self, member: Member) -> dict[str, tuple[int | None, bool]]:
        rows = self.rows(
            "select exec_id, trade_plan_id, no_plan from execution where user_id = %s", member.id
        )
        return {r[0]: (r[1], r[2]) for r in rows}

    def journal(self, member: Member) -> list[tuple[Any, ...]]:
        return self.rows(
            "select trade_plan_id, fill_price, exit_price, from_fills from journal "
            "where user_id = %s order by id",
            member.id,
        )

    def state(self, plan_id: int) -> tuple[Any, ...]:
        return self.rows(
            "select status, status_reason, entry_bar from trade_plan where id = %s", plan_id
        )[0]

    def confirm(
        self,
        member: Member,
        exec_id: str,
        plan_id: int | None,
        exit_price: float | None = None,
        *,
        fill_price: float = 95_006.0,
        now: datetime = NOW,
    ) -> Any:
        return self.matching.set_match(
            member.id,
            exec_id,
            plan_id=plan_id,
            fill_price=None if plan_id is None else fill_price,
            exit_price=exit_price,
            notes=None,
            now=now,
            guard=GUARD,
        )


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=10, open=True) as pool:
        yield pool


@pytest.fixture
def rig(pool: ConnectionPool) -> Iterator[Rig]:
    tag = uuid4().hex[:8].upper()
    users = (uuid4(), uuid4())
    symbol = f"M{tag}USDT"
    scenarios = (f"M-{tag}-1", f"M-{tag}-2")
    with pool.connection() as conn:
        for user_id in users:
            conn.execute(
                "insert into auth.users (id, instance_id, aud, role, email) values (%s, "
                "'00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', %s)",
                [user_id, f"{user_id}@example.test"],
            )
            conn.execute(
                "insert into private.app_user (user_id, role, must_change_password) "
                "values (%s, 'trader', false)",
                [user_id],
            )
        instruments = []
        for name, kind in ((symbol, "perp"), (f"S{tag}USDT", "spot")):
            row = conn.execute(
                "insert into instrument (symbol, venue, kind, tick_size) "
                "values (%s, 'bybit', %s, 0.1) returning id",
                [name, kind],
            ).fetchone()
            assert row is not None
            instruments.append(row[0])
        for scenario_id in scenarios:
            conn.execute(
                "insert into scenario (id, as_of, instrument_id, tf, degree, pattern, direction, "
                "position, labels, status, rank, score, relative_confidence, invalidation, "
                "engine_version, settings_hash) values (%s, %s, %s, '1h', 'Minor', 'impulse', "
                "'up', 'in wave 3', '{}', 'active', 1, 1, 0.5, '{}', 'test', 'test')",
                [scenario_id, SCENARIO_AS_OF, instruments[1]],
            )
    sync = PostgresAccountSyncStore(pool)
    members = []
    for user_id in users:
        PostgresAccountStore(pool).save_key(user_id, SealedKey(b"x" * 60, "key"), None, MADE)
        [ref] = [r for r in sync.active() if r.user_id == user_id]
        members.append(Member(user_id, ref))
    yield Rig(
        pool,
        PostgresMatchStore(pool),
        PostgresPlanStore(pool),
        sync,
        members[0],
        members[1],
        instruments[0],
        instruments[1],
        symbol,
        scenarios,
    )
    with pool.connection() as conn:
        conn.execute("delete from auth.users where id = any(%s)", [list(users)])
        conn.execute("delete from scenario where id = any(%s)", [list(scenarios)])
        conn.execute("delete from instrument where id = any(%s)", [instruments])


def test_the_worked_example_end_to_end(rig: Rig) -> None:
    plan_id = rig.plan(rig.alice)
    rig.fills(rig.alice, worked_example()[:2], clock(10, 5))
    data = rig.matching.read(rig.alice.id)
    assert data is not None
    [found] = matches(data)
    assert (found.state, found.exec_id, found.fill_price) == (MatchState.PROPOSED, "e1", 95006.0)
    assert rig.state(plan_id)[0] == "proposed"
    assert rig.journal(rig.alice) == []

    plan, left = rig.confirm(rig.alice, "e1", plan_id)
    assert (plan.status, left) == (PlanStatus.TAKEN, None)
    assert rig.links(rig.alice) == {"e1": (plan_id, False), "e2": (plan_id, False)}
    assert rig.journal(rig.alice) == [(plan_id, 95006.0, None, True)]

    rig.fills(rig.alice, worked_example()[2:], clock(15, 5))
    data = rig.matching.read(rig.alice.id)
    assert data is not None
    [found] = matches(data)
    assert (found.state, found.exit_price) == (MatchState.UPDATE, 100_000.0)
    for _ in range(2):
        plan, _ = rig.confirm(rig.alice, "e1", plan_id, 100_000.0)
        assert plan.status is PlanStatus.CLOSED
    assert rig.links(rig.alice)["e3"] == (plan_id, False)
    assert rig.links(rig.alice)["e4"] == (None, False)
    assert rig.journal(rig.alice) == [(plan_id, 95006.0, 100_000.0, True)]
    events = [
        r[0]["kind"]
        for r in rig.rows("select payload from event where user_id = %s order by id", rig.alice.id)
    ]
    assert [k for k in events if k in ("taken", "closed", "match")] == [
        "taken",
        "match",
        "closed",
        "match",
        "match",
    ]
    stored = rig.plans.journal(rig.alice.id, [plan_id])[plan_id]
    assert [e.from_fills for e in stored] == [True]


def test_moving_and_saying_none(rig: Rig) -> None:
    first = rig.plan(rig.alice)
    second = rig.plan(rig.alice, scenario=1, made=clock(9))
    rig.fills(rig.alice, worked_example())
    rig.confirm(rig.alice, "e1", first, 100_000.0)
    plan, left = rig.confirm(rig.alice, "e1", second, 100_000.0)
    assert (plan.id, plan.status) == (second, PlanStatus.CLOSED)
    assert (left.id, left.status) == (first, PlanStatus.PROPOSED)
    assert rig.links(rig.alice)["e3"] == (second, False)
    assert rig.journal(rig.alice) == [(second, 95006.0, 100_000.0, True)]

    plan, left = rig.confirm(rig.alice, "e1", None, now=clock(23, 59) + timedelta(days=1))
    assert plan is None
    assert (left.id, left.status, left.status_reason) == (
        second,
        PlanStatus.EXPIRED,
        "bar limit reached",
    )
    links = rig.links(rig.alice)
    assert links["e1"] == links["e2"] == (None, True)
    assert links["e3"] == (None, False)
    assert rig.journal(rig.alice) == []
    kinds = rig.rows(
        "select payload->>'kind' from event where user_id = %s and type = 'plan' "
        "and ref_id = %s order by id desc limit 1",
        rig.alice.id,
        str(second),
    )
    assert kinds == [("reopened",)]


def test_a_moving_plan_set_back_to_proposed_follows_its_line_again(rig: Rig) -> None:
    d = replace(thrust_draft(), expires_at=THRUST_AS_OF + 30 * HOUR)
    plan_id = rig.plan(rig.alice, d=d, made=THRUST_AS_OF)
    side = FillSide.BUY if d.side is Side.LONG else FillSide.SELL
    at = THRUST_AS_OF + HOUR
    rig.fills(rig.alice, [stored_fill("m1", at, side, "1", str(d.entry.price.perp))])
    rig.confirm(rig.alice, "m1", plan_id, fill_price=d.entry.price.perp, now=at)
    assert rig.state(plan_id)[2] is not None
    _, left = rig.confirm(rig.alice, "m1", None, now=at)
    assert left.status is PlanStatus.PROPOSED
    assert rig.state(plan_id) == ("proposed", None, None)


def test_what_is_read(rig: Rig) -> None:
    old = rig.plan(rig.alice, made=clock(7))
    new = rig.plan(rig.alice, scenario=1, made=clock(9))
    rig.fills(rig.alice, worked_example()[:2])
    rig.confirm(rig.alice, "e1", old)
    store = PostgresMatchStore(rig.pool, plans_read=1, fills_read=1)
    data = store.read(rig.alice.id)
    assert data is not None
    assert [p.id for p in data.plans] == [old, new]  # the newest, and the linked taken one
    assert [f.exec_id for f in data.fills] == ["e2"]  # the newest fills
    with rig.pool.connection() as conn:
        conn.execute(
            "insert into execution (account_id, user_id, exec_id, order_id, symbol, ts, side, "
            "kind, qty, price, fee, fee_coin, maker) values (%s, %s, 'other', 'o', 'NOTOURS', %s, "
            "'buy', 'trade', 1, 1, 0, 'USDT', false)",
            [rig.alice.ref.account_id, rig.alice.id, NOW],
        )
    data = rig.matching.read(rig.alice.id)
    assert data is not None
    assert [f.exec_id for f in data.fills] == ["e2", "e1"]
    assert rig.matching.read(uuid4()) is None


def test_another_members_rows_change_nothing(rig: Rig) -> None:
    plan_id = rig.plan(rig.alice)
    bobs = rig.plan(rig.bob)
    rig.fills(rig.alice, worked_example()[:2])
    assert rig.confirm(rig.bob, "e1", bobs) is None
    with pytest.raises(UnknownPlan):
        rig.confirm(rig.alice, "e1", bobs)
    later = rig.plan(rig.alice, scenario=1, made=clock(11))
    with pytest.raises(PlanConflict, match="older than the plan"):
        rig.confirm(rig.alice, "e1", later)
    assert rig.state(plan_id)[0] == "proposed"
    assert rig.links(rig.alice) == {"e1": (None, False), "e2": (None, False)}
    assert rig.journal(rig.alice) == []
    assert rig.state(bobs)[0] == "proposed"


def test_two_confirmations_at_once_leave_one_match(rig: Rig) -> None:
    assert URL is not None
    plans = [rig.plan(rig.alice), rig.plan(rig.alice, scenario=1, made=clock(9))]
    rig.fills(rig.alice, worked_example()[:2])
    barrier = Barrier(2)
    with ConnectionPool(URL, min_size=2, max_size=2, timeout=10, open=True) as pool:
        store = PostgresMatchStore(pool)

        def confirm(plan_id: int) -> None:
            barrier.wait()
            store.set_match(
                rig.alice.id,
                "e1",
                plan_id=plan_id,
                fill_price=95_006.0,
                exit_price=None,
                notes=None,
                now=NOW,
                guard=None,
            )

        with ThreadPoolExecutor(2) as threads:
            list(threads.map(confirm, plans))
    [(linked,)] = rig.rows(
        "select distinct trade_plan_id from execution where user_id = %s", rig.alice.id
    )
    assert linked in plans
    assert [r[0] for r in rig.journal(rig.alice)] == [linked]
    other = next(p for p in plans if p != linked)
    assert rig.state(other)[0] == "proposed"


def test_the_journal_outlives_the_account(rig: Rig) -> None:
    plan_id = rig.plan(rig.alice)
    rig.fills(rig.alice, worked_example()[:2])
    rig.confirm(rig.alice, "e1", plan_id)
    PostgresAccountStore(rig.pool).disconnect(rig.alice.id, NOW)
    assert rig.journal(rig.alice) == [(plan_id, 95006.0, None, True)]
    assert rig.matching.read(rig.alice.id) is None
