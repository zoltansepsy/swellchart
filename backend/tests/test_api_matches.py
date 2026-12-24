"""GET and POST /matches."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.account.match_store import get_match_store
from swellchart.account.store import get_account_store
from swellchart.api.gaps import get_now
from swellchart.domain import AccountStatus, PlanStatus
from swellchart.planner.store import MemoryPlanStore, get_plan_store
from tests.account_fakes import MemoryAccountStore, connection
from tests.account_figure_fakes import held
from tests.conftest import ADMIN_ID, TRADER_ID, Headers
from tests.match_fakes import MemoryMatchStore, clock, planned, worked_example

NOW = clock(16)


class World:
    def __init__(self, client: TestClient) -> None:
        self.plans = MemoryPlanStore(clock=lambda: NOW)
        self.account = MemoryAccountStore()
        self.store = MemoryMatchStore(self.plans, self.account, clock(15, 5))
        app = cast(FastAPI, client.app)
        app.dependency_overrides[get_plan_store] = lambda: self.plans
        app.dependency_overrides[get_match_store] = lambda: self.store
        app.dependency_overrides[get_now] = lambda: NOW

    def connect(self, status: AccountStatus = AccountStatus.OK, last: datetime = NOW) -> None:
        self.account.connections[TRADER_ID] = replace(
            connection(None, clock(7)), status=status, last_sync_at=last
        )
        self.account.fills[TRADER_ID] = worked_example(instrument_id=2)

    def plan(self, plan_id: int = 17, user: Any = TRADER_ID, **kw: Any) -> None:
        self.plans.plans[plan_id] = planned(plan_id, instrument_id=2, user_id=user, **kw)


@pytest.fixture
def world(client: TestClient) -> World:
    return World(client)


def post(client: TestClient, headers: Headers, *fills: str, **body: Any) -> Any:
    return client.post("/matches", headers=headers, json={"fills": list(fills), **body})


ENTRY = ("e1", "e2")


def fill_out(
    exec_id: str, order: str, qty: float, price: float, at: str, *, linked: bool = False
) -> dict[str, Any]:
    ts = f"2026-12-23T{at}:00Z"
    return {
        "exec_id": exec_id,
        "order_id": order,
        "qty": qty,
        "price": price,
        "ts": ts,
        "linked": linked,
    }


def test_every_route_needs_sign_in(client: TestClient, world: World) -> None:
    assert client.get("/matches").status_code == 401
    body = {"fills": ["e1"], "plan_id": None}
    assert client.post("/matches", json=body).status_code == 401


def test_no_account_is_an_empty_list(client: TestClient, world: World, trader: Headers) -> None:
    body = client.get("/matches", headers=trader).json()
    assert body == {"matches": [], "none": [], "complete_to": None, "stale": False}
    assert post(client, trader, "e1", plan_id=None).status_code == 404


def test_a_proposal_and_what_it_leaves_alone(
    client: TestClient, world: World, trader: Headers
) -> None:
    world.connect()
    world.plan()
    world.plan(15, entry=94_000.0, created=clock(7))
    world.account.fills[TRADER_ID] = world.account.fills[TRADER_ID][:2]
    before = (dict(world.plans.plans), dict(world.plans.journals), world.account.fills[TRADER_ID])
    body = client.get("/matches", headers=trader).json()
    assert body == {
        "matches": [
            {
                "state": "proposed",
                "plan_id": 17,
                "instrument": world.plans.plans[17].draft.instrument,
                "side": "long",
                "qty": 0.1,
                "fills": [
                    fill_out("e1", "o1", 0.06, 95010.0, "10:00"),
                    fill_out("e2", "o1", 0.04, 95000.0, "10:02"),
                ],
                "exit_fills": [],
                "opened_at": "2026-12-23T10:00:00Z",
                "fill_price": 95006.0,
                "exit_price": None,
                "closed_at": None,
                "notes": None,
                "other_plans": [15],
            }
        ],
        "none": [],
        "complete_to": "2026-12-23T15:05:00Z",
        "stale": False,
    }
    assert (
        dict(world.plans.plans),
        dict(world.plans.journals),
        world.account.fills[TRADER_ID],
    ) == before


def test_old_fills_say_so(client: TestClient, world: World, trader: Headers) -> None:
    world.connect(AccountStatus.FAILING)
    assert client.get("/matches", headers=trader).json()["stale"] is True


def linked(world: World) -> dict[str, int | None]:
    return {f.exec_id: f.trade_plan_id for f in world.account.fills[TRADER_ID]}


def mine(client: TestClient, headers: Headers, plan_id: int) -> dict[str, Any]:
    found = client.get("/matches", headers=headers).json()["matches"]
    [match] = [m for m in found if m["plan_id"] == plan_id]
    assert isinstance(match, dict)
    return match


def test_confirm_close_and_edit(client: TestClient, world: World, trader: Headers) -> None:
    world.connect()
    world.plan()
    taken = post(client, trader, *ENTRY, plan_id=17, fill_price=95006.0, notes=" as planned ")
    assert taken.status_code == 200
    plan = taken.json()["plan"]
    assert (plan["status"], taken.json()["left"]) == ("taken", None)
    assert [(j["from_fills"], j["fill_price"], j["notes"]) for j in plan["journal"]] == [
        (True, 95006.0, "as planned")
    ]
    assert client.get("/plans/17", headers=trader).json()["journal"][0]["from_fills"] is True
    shown = mine(client, trader, 17)
    assert (shown["state"], shown["exit_price"], shown["closed_at"]) == (
        "update",
        100000.0,
        "2026-12-23T15:00:00Z",
    )
    exits = [f["exec_id"] for f in shown["exit_fills"]]
    assert exits == ["e3", "e4"]
    for _ in range(2):  # the same request twice leaves the same rows
        closed = post(
            client,
            trader,
            *ENTRY,
            exit_fills=exits,
            plan_id=17,
            fill_price=95006.0,
            exit_price=100000.0,
        )
        assert closed.json()["plan"]["status"] == "closed"
    assert len(closed.json()["plan"]["journal"]) == 1
    edited = post(
        client,
        trader,
        *ENTRY,
        exit_fills=exits,
        plan_id=17,
        fill_price=95100.0,
        exit_price=99900.0,
    )
    journal = edited.json()["plan"]["journal"]
    assert [(j["fill_price"], j["exit_price"]) for j in journal] == [(95100.0, 99900.0)]
    assert linked(world) == {"e1": 17, "e2": 17, "e3": 17, "e4": None}
    # Sent again without an exit: taken again, and the closing fill is let go.
    again = post(client, trader, *ENTRY, plan_id=17, fill_price=95100.0)
    assert again.json()["plan"]["status"] == "taken"
    assert linked(world)["e3"] is None


@pytest.mark.parametrize(
    ("status", "armed", "changed"),
    [
        (PlanStatus.EXPIRED, True, True),  # expired early
        (PlanStatus.EXPIRED, False, True),
        (PlanStatus.ARMED, True, True),
        (PlanStatus.PROPOSED, False, False),
    ],
)
@pytest.mark.parametrize("closed", [False, True])
def test_taking_a_match_back_restores_the_plan(
    client: TestClient,
    world: World,
    trader: Headers,
    status: PlanStatus,
    armed: bool,
    changed: bool,
    closed: bool,
) -> None:
    world.connect()
    world.plan(
        status=status,
        armed=clock(9) if armed else None,
        changed=clock(12) if changed else None,
    )
    world.plans.plans[17] = replace(
        world.plans.plans[17],
        status_reason="scenario invalidated" if status is PlanStatus.EXPIRED else None,
    )
    world.plan(18, created=clock(9))
    before = world.plans.plans[17]
    exit_ = {"exit_price": 100000.0, "exit_fills": ["e3", "e4"]} if closed else {}
    post(client, trader, *ENTRY, plan_id=17, fill_price=95006.0, **exit_)
    # Moved twice: there, back, and there again.
    for to, back in ((18, 17), (17, 18), (18, 17)):
        moved = post(client, trader, *ENTRY, plan_id=to, fill_price=95006.0, **exit_)
        assert moved.json()["plan"]["id"] == to
        assert moved.json()["left"]["id"] == back
    assert world.plans.plans[17] == before
    none = post(client, trader, *ENTRY, plan_id=None)
    assert (none.json()["plan"], none.json()["left"]["id"]) == (None, 18)
    assert world.plans.journals[18] == []
    fills = {f.exec_id: (f.trade_plan_id, f.no_plan) for f in world.account.fills[TRADER_ID]}
    assert fills["e1"] == fills["e2"] == (None, True)
    assert fills["e3"] == (None, False)
    assert client.get("/matches", headers=trader).json()["matches"] == []


def test_another_members_fill_and_plan_are_not_found(
    client: TestClient, world: World, trader: Headers, admin: Headers
) -> None:
    world.connect()
    world.plan()
    world.plan(20, user=ADMIN_ID)
    assert post(client, admin, "e1", plan_id=None).status_code == 404
    response = post(client, trader, "e1", plan_id=20, fill_price=1.0)
    assert (response.status_code, response.json()["detail"]) == (404, "Plan not found")
    assert post(client, trader, "e1", "nothing", plan_id=None).status_code == 404


def test_refusals_are_conflicts(client: TestClient, world: World, trader: Headers) -> None:
    world.connect()
    world.plan(status=PlanStatus.DISMISSED)
    dismissed = post(client, trader, "e1", plan_id=17, fill_price=1.0)
    assert dismissed.status_code == 409
    assert "dismissed" in dismissed.json()["detail"]
    assert post(client, trader, "e3", plan_id=17, fill_price=1.0).status_code == 409
    post(client, trader, *ENTRY, plan_id=None)
    world.plan(18)
    world.plan(19)
    post(client, trader, *ENTRY, plan_id=18, fill_price=95006.0)
    part = post(client, trader, "e2", plan_id=19, fill_price=95000.0)
    assert part.status_code == 409
    assert "part of another match" in part.json()["detail"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"plan_id": 17},
        {"plan_id": None, "fill_price": 1.0},
        {"plan_id": None, "exit_price": 1.0},
        {"plan_id": None, "exit_fills": ["e3"]},
        {"plan_id": None, "notes": "x"},
        {"plan_id": 17, "fill_price": 0},
        {"plan_id": 17, "fill_price": 1.0, "exit_price": -1},
        {"plan_id": 17, "fill_price": 1.0, "exit_fills": ["e3"]},
        {"plan_id": 17, "fill_price": 1.0, "notes": "x" * 2001},
        {"plan_id": 17, "fill_price": 1.0, "taken": True},
        {"plan_id": 17, "fill_price": 1.0, "fills": []},
        {"plan_id": 17, "fill_price": 1.0, "fills": [""]},
        {"plan_id": 17, "fill_price": 1.0, "fills": ["x" * 101]},
        {"plan_id": 17, "fill_price": 1.0, "fills": ["e\x001"]},
        {"plan_id": 17, "fill_price": 1.0, "exit_price": 2.0, "exit_fills": ["\x00"]},
        {"plan_id": 17, "fill_price": 1.0, "notes": "a\x00b"},
        {"plan_id": 2**63, "fill_price": 1.0},
        {"plan_id": -(2**63) - 1, "fill_price": 1.0},
    ],
)
def test_bad_bodies(
    client: TestClient, world: World, trader: Headers, body: dict[str, Any]
) -> None:
    body = {"fills": ["e1"], **body}
    assert client.post("/matches", headers=trader, json=body).status_code == 422


def test_no_fills_named_is_refused(client: TestClient, world: World, trader: Headers) -> None:
    body = {"plan_id": None}
    assert client.post("/matches", headers=trader, json=body).status_code == 422


def test_nan_is_refused(client: TestClient, world: World, trader: Headers) -> None:
    response = client.post(
        "/matches",
        headers={**trader, "Content-Type": "application/json"},
        content='{"fills": ["e1"], "plan_id": 17, "fill_price": NaN}',
    )
    assert response.status_code == 422


def test_linked_says_which_fills_the_match_already_holds(
    client: TestClient, world: World, trader: Headers
) -> None:
    world.connect()
    world.plan()
    world.account.fills[TRADER_ID] = world.account.fills[TRADER_ID][:2]
    assert post(client, trader, "e1", plan_id=17, fill_price=95010.0).status_code == 200
    shown = mine(client, trader, 17)
    assert shown["state"] == "update"
    assert [(f["exec_id"], f["linked"]) for f in shown["fills"]] == [("e1", True), ("e2", False)]


def test_none_of_my_plans_can_be_corrected(
    client: TestClient, world: World, trader: Headers
) -> None:
    world.connect()
    world.plan()
    assert post(client, trader, *ENTRY, plan_id=None).status_code == 200
    body = client.get("/matches", headers=trader).json()
    assert [m["plan_id"] for m in body["matches"]] == []
    (item,) = body["none"]
    assert (item["plan_id"], item["state"], item["other_plans"]) == (None, "none", [17])
    assert [(f["exec_id"], f["linked"]) for f in item["fills"]] == [("e1", False), ("e2", False)]
    assert [f["exec_id"] for f in item["exit_fills"]] == ["e3", "e4"]
    assert (item["fill_price"], item["exit_price"]) == (95006.0, 100000.0)
    done = post(
        client,
        trader,
        *[f["exec_id"] for f in item["fills"]],
        exit_fills=[f["exec_id"] for f in item["exit_fills"]],
        plan_id=17,
        fill_price=item["fill_price"],
        exit_price=item["exit_price"],
    )
    assert done.status_code == 200, done.text
    assert done.json()["plan"]["status"] == "closed"
    assert client.get("/matches", headers=trader).json()["none"] == []


def test_a_fill_linked_to_another_plan_is_not_linked_in_this_match(
    client: TestClient, world: World, trader: Headers
) -> None:
    world.connect()
    world.plan()
    assert post(client, trader, *ENTRY, plan_id=17, fill_price=95006.0).status_code == 200
    fills = world.account.fills[TRADER_ID]
    world.account.fills[TRADER_ID] = [
        replace(f, trade_plan_id=99) if f.exec_id == "e3" else f for f in fills
    ]
    shown = mine(client, trader, 17)
    assert [(f["exec_id"], f["linked"]) for f in shown["exit_fills"]] == [
        ("e3", False),
        ("e4", False),
    ]


def test_confirming_a_match_guards_with_the_positions(
    client: TestClient, world: World, trader: Headers
) -> None:
    world.connect()
    world.plan()
    world.plan(18, status=PlanStatus.ARMED)
    world.account.open_positions[TRADER_ID] = [
        held("1", at=NOW, symbol="ETHUSDT", instrument_id=None, auto_add_margin=True)
    ]
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_account_store] = lambda: world.account
    world.plans.events.clear()
    assert post(client, trader, *ENTRY, plan_id=17, fill_price=95006.0).status_code == 200
    assert [payload["portfolio_warning"] for _, payload in world.plans.events] == [True]
