"""GET /matches and POST /executions/{exec_id}/match."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.account.match_store import get_match_store
from swellchart.api.gaps import get_now
from swellchart.domain import AccountStatus, PlanStatus
from swellchart.planner.store import MemoryPlanStore, get_plan_store
from tests.account_fakes import MemoryAccountStore, connection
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


def post(client: TestClient, headers: Headers, exec_id: str, **body: Any) -> Any:
    return client.post(f"/executions/{exec_id}/match", headers=headers, json=body)


def test_every_route_needs_sign_in(client: TestClient, world: World) -> None:
    assert client.get("/matches").status_code == 401
    assert client.post("/executions/e1/match", json={"plan_id": None}).status_code == 401


def test_no_account_is_an_empty_list(client: TestClient, world: World, trader: Headers) -> None:
    body = client.get("/matches", headers=trader).json()
    assert body == {"matches": [], "complete_to": None, "stale": False}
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
                "exec_id": "e1",
                "state": "proposed",
                "plan_id": 17,
                "instrument": world.plans.plans[17].draft.instrument,
                "side": "long",
                "qty": 0.1,
                "entry_fills": 2,
                "opened_at": "2026-12-23T10:00:00Z",
                "fill_price": 95006.0,
                "exit_price": None,
                "closed_at": None,
                "notes": None,
                "other_plans": [15],
            }
        ],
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


def test_confirm_close_and_edit(client: TestClient, world: World, trader: Headers) -> None:
    world.connect()
    world.plan()
    taken = post(client, trader, "e1", plan_id=17, fill_price=95006.0, notes=" as planned ")
    assert taken.status_code == 200
    plan = taken.json()["plan"]
    assert (plan["status"], taken.json()["left"]) == ("taken", None)
    assert [(j["from_fills"], j["fill_price"], j["notes"]) for j in plan["journal"]] == [
        (True, 95006.0, "as planned")
    ]
    assert client.get("/plans/17", headers=trader).json()["journal"][0]["from_fills"] is True
    found = client.get("/matches", headers=trader).json()["matches"]
    mine = next(m for m in found if m["plan_id"] == 17)
    assert (mine["state"], mine["exit_price"], mine["closed_at"]) == (
        "update",
        100000.0,
        "2026-12-23T15:00:00Z",
    )
    for _ in range(2):  # the same request twice leaves the same rows
        closed = post(client, trader, "e1", plan_id=17, fill_price=95006.0, exit_price=100000.0)
        assert closed.json()["plan"]["status"] == "closed"
    assert len(closed.json()["plan"]["journal"]) == 1
    edited = post(client, trader, "e1", plan_id=17, fill_price=95100.0, exit_price=99900.0)
    journal = edited.json()["plan"]["journal"]
    assert [(j["fill_price"], j["exit_price"]) for j in journal] == [(95100.0, 99900.0)]
    linked = {f.exec_id: f.trade_plan_id for f in world.account.fills[TRADER_ID]}
    assert linked == {"e1": 17, "e2": 17, "e3": 17, "e4": None}


def test_move_and_say_none(client: TestClient, world: World, trader: Headers) -> None:
    world.connect()
    world.plan()
    world.plan(18, created=clock(9))
    post(client, trader, "e1", plan_id=17, fill_price=95006.0, exit_price=100000.0)
    moved = post(client, trader, "e1", plan_id=18, fill_price=95006.0, exit_price=100000.0)
    assert moved.json()["plan"]["id"] == 18
    left = moved.json()["left"]
    assert (left["id"], left["status"], left["journal"]) == (17, "proposed", [])
    none = post(client, trader, "e1", plan_id=None)
    assert (none.json()["plan"], none.json()["left"]["id"]) == (None, 18)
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
    assert post(client, trader, "nothing", plan_id=None).status_code == 404


def test_refusals_are_conflicts(client: TestClient, world: World, trader: Headers) -> None:
    world.connect()
    world.plan(status=PlanStatus.DISMISSED)
    dismissed = post(client, trader, "e1", plan_id=17, fill_price=1.0)
    assert dismissed.status_code == 409
    assert "dismissed" in dismissed.json()["detail"]
    assert post(client, trader, "e3", plan_id=17, fill_price=1.0).status_code == 409


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"plan_id": 17},
        {"plan_id": None, "fill_price": 1.0},
        {"plan_id": None, "exit_price": 1.0},
        {"plan_id": None, "notes": "x"},
        {"plan_id": 17, "fill_price": 0},
        {"plan_id": 17, "fill_price": 1.0, "exit_price": -1},
        {"plan_id": 17, "fill_price": 1.0, "notes": "x" * 2001},
        {"plan_id": 17, "fill_price": 1.0, "taken": True},
    ],
)
def test_bad_bodies(
    client: TestClient, world: World, trader: Headers, body: dict[str, Any]
) -> None:
    assert client.post("/executions/e1/match", headers=trader, json=body).status_code == 422


def test_nan_is_refused(client: TestClient, world: World, trader: Headers) -> None:
    response = client.post(
        "/executions/e1/match",
        headers={**trader, "Content-Type": "application/json"},
        content='{"plan_id": 17, "fill_price": NaN}',
    )
    assert response.status_code == 422
