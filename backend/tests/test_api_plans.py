"""/plans, /plans/{id}, /plans/{id}/dismiss and /plans/{id}/journal."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.alerts.sources import plan_brief
from swellchart.api.gaps import get_now
from swellchart.data.store import get_market_reader
from swellchart.db import get_user_settings_store
from swellchart.domain import PlanStatus, SetupType
from swellchart.planner.lifecycle import Advance
from swellchart.planner.store import MemoryPlanStore, get_plan_store
from tests.account_fakes import MemoryAccountStore
from tests.account_figure_fakes import connect, held, synced, worked_positions
from tests.conftest import ADMIN_ID, TRADER_ID, Headers, MemoryUserSettingsStore
from tests.data_fakes import BINANCE, BYBIT, MemoryCandleStore
from tests.plan_fakes import HOUR, T0, THRUST_AS_OF, draft, thrust_draft

MADE = T0 + 40 * HOUR


@pytest.fixture
def store(client: TestClient, user_store: MemoryUserSettingsStore) -> MemoryPlanStore:
    plans = MemoryPlanStore(clock=lambda: MADE + HOUR)
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_plan_store] = lambda: plans
    app.dependency_overrides[get_market_reader] = lambda: MemoryCandleStore()
    app.dependency_overrides[get_user_settings_store] = lambda: user_store
    return plans


def seed(
    plans: MemoryPlanStore,
    user: Any,
    *,
    status: PlanStatus = PlanStatus.PROPOSED,
    risk: float | None = None,
) -> int:
    d = draft()
    d = replace(d, scenario=replace(d.scenario, id=f"s{len(plans.plans) + 1}"))
    if risk is not None:
        d = replace(d, sizing=replace(d.sizing, risk_usd=risk))
    # Saved as another setup: a member's second plan with the same prices would be the same trade.
    applied = plans.apply(user, [], [replace(d, setup_type=SetupType.WAVE_C)], MADE, None)
    plan_id = applied.inserted[0]
    plans.plans[plan_id] = replace(plans.plans[plan_id], draft=d, status=status)
    plans.events.clear()
    plans.user_ids.clear()
    return plan_id


def test_every_endpoint_needs_sign_in(client: TestClient, store: MemoryPlanStore) -> None:
    assert client.get("/plans").status_code == 401
    assert client.get("/plans/1").status_code == 401
    assert client.post("/plans/1/dismiss").status_code == 401
    assert client.post("/plans/1/journal", json={"taken": True}).status_code == 401


def test_an_empty_list(client: TestClient, store: MemoryPlanStore, trader: Headers) -> None:
    response = client.get("/plans", headers=trader)
    assert response.status_code == 200
    assert response.json() == {
        "plans": [],
        "portfolio": {
            "equity_usd": None,
            "risk_usd": 0.0,
            "risk_pct": None,
            "limit": 0.05,
            "warning": None,
            "equity_source": "manual",
            "equity_read_at": None,
            "equity_old": False,
            "matched_risk_usd": 0.0,
            "positions_risk_usd": 0.0,
            "total_risk_usd": 0.0,
            "total_risk_pct": None,
            "unlimited": False,
            "positions": [],
            "positions_read_at": None,
            "positions_old": False,
        },
    }


def test_the_list_holds_only_the_callers_plans_and_filters(
    client: TestClient, store: MemoryPlanStore, trader: Headers
) -> None:
    mine = seed(store, TRADER_ID)
    armed = seed(store, TRADER_ID, status=PlanStatus.ARMED)
    theirs = seed(store, ADMIN_ID)
    body = client.get("/plans", headers=trader).json()
    assert {p["id"] for p in body["plans"]} == {mine, armed}
    assert theirs not in {p["id"] for p in body["plans"]}
    only_armed = client.get("/plans?status=armed", headers=trader).json()["plans"]
    assert [p["id"] for p in only_armed] == [armed]
    both = client.get("/plans?status=armed&status=proposed", headers=trader).json()["plans"]
    assert len(both) == 2
    assert len(client.get("/plans?tf=1h", headers=trader).json()["plans"]) == 2
    assert client.get("/plans?tf=4h", headers=trader).json()["plans"] == []
    assert len(client.get(f"/plans?instrument={BYBIT.key}", headers=trader).json()["plans"]) == 2
    assert len(client.get(f"/plans?instrument={BINANCE.key}", headers=trader).json()["plans"]) == 2
    assert client.get("/plans?limit=1", headers=trader).json()["plans"][0]["id"] == armed


def test_bad_list_requests(client: TestClient, store: MemoryPlanStore, trader: Headers) -> None:
    assert client.get("/plans?instrument=NOPE@x-spot", headers=trader).status_code == 404
    assert client.get("/plans?limit=0", headers=trader).status_code == 422
    assert client.get("/plans?limit=201", headers=trader).status_code == 422
    assert client.get("/plans?status=nonsense", headers=trader).status_code == 422
    assert client.get("/plans?tf=1m", headers=trader).status_code == 422


def test_a_plan_has_every_field(
    client: TestClient, store: MemoryPlanStore, trader: Headers
) -> None:
    plan_id = seed(store, TRADER_ID)
    response = client.get(f"/plans/{plan_id}", headers=trader)
    assert response.status_code == 200
    plan = response.json()
    assert plan["id"] == plan_id
    assert plan["status"] == "proposed"
    assert plan["instrument"] == BYBIT.key
    assert plan["analysis_instrument"] == BINANCE.key
    assert plan["side"] == "long"
    assert plan["setup_type"] == "wave_3"
    assert set(plan["entry"]["price"]) == {"perp", "spot"}
    assert plan["entry"]["kind"] == "limit"
    assert len(plan["entry"]["zone"]) == 2
    assert set(plan["stop"]) == {"price", "invalidation", "rule"}
    assert plan["targets"][0]["reward_to_risk"] > 2
    assert plan["sizing"]["qty"] > 0
    assert plan["sizing"]["liquidation_price"] > 0
    assert plan["scenario"]["scenario_id"]
    assert plan["hints"]
    assert plan["note"].startswith("Analysis, not advice")
    assert plan["journal"] == []
    assert isinstance(plan["warnings"], list)
    assert datetime.fromisoformat(plan["expires_at"]) > datetime.fromisoformat(plan["as_of"])


def test_another_users_plan_is_a_404_everywhere(
    client: TestClient, store: MemoryPlanStore, trader: Headers
) -> None:
    theirs = seed(store, ADMIN_ID)
    before = dict(store.plans)
    assert client.get(f"/plans/{theirs}", headers=trader).status_code == 404
    assert client.post(f"/plans/{theirs}/dismiss", headers=trader).status_code == 404
    journal = client.post(f"/plans/{theirs}/journal", json={"taken": True}, headers=trader)
    assert journal.status_code == 404
    assert client.get("/plans/999999", headers=trader).status_code == 404
    assert store.plans == before
    assert store.journals == {}
    assert set(store.user_ids) == {TRADER_ID}
    assert client.get("/plans/abc", headers=trader).status_code == 422
    # the message is the same as for an unknown id
    unknown = client.get("/plans/999999", headers=trader).json()
    assert client.get(f"/plans/{theirs}", headers=trader).json() == unknown


def test_dismiss(client: TestClient, store: MemoryPlanStore, trader: Headers) -> None:
    plan_id = seed(store, TRADER_ID)
    response = client.post(f"/plans/{plan_id}/dismiss", headers=trader)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "dismissed"
    assert body["status_reason"] == "dismissed"
    assert [(u, p["kind"]) for u, p in store.events] == [(TRADER_ID, "dismissed")]
    again = client.post(f"/plans/{plan_id}/dismiss", headers=trader)
    assert again.status_code == 409
    assert again.json()["detail"] == "Only a proposed or armed plan can be dismissed"


def test_journal_taken_then_closed(
    client: TestClient, store: MemoryPlanStore, trader: Headers
) -> None:
    plan_id = seed(store, TRADER_ID, status=PlanStatus.ARMED)
    url = f"/plans/{plan_id}/journal"
    taken = client.post(url, json={"taken": True, "fill_price": 113.8}, headers=trader)
    assert taken.status_code == 200
    assert taken.json()["status"] == "taken"
    assert taken.json()["journal"][0]["fill_price"] == 113.8
    assert taken.json()["journal"][0]["from_fills"] is False
    closed = client.post(
        url, json={"taken": True, "exit_price": 125.0, "notes": "tp1"}, headers=trader
    )
    assert closed.json()["status"] == "closed"
    assert len(closed.json()["journal"]) == 2
    again = client.post(url, json={"taken": True, "exit_price": 126.0}, headers=trader)
    assert again.status_code == 409
    assert again.json()["detail"] == "This plan is already closed"
    note = client.post(url, json={"taken": True, "notes": "late note"}, headers=trader)
    assert note.status_code == 200
    assert note.json()["status"] == "closed"
    assert [p["kind"] for _, p in store.events] == ["taken", "closed"]


def test_a_repeated_entry_is_stored_once(
    client: TestClient, store: MemoryPlanStore, trader: Headers
) -> None:
    plan_id = seed(store, TRADER_ID, status=PlanStatus.ARMED)
    url = f"/plans/{plan_id}/journal"
    take, leave = uuid4(), uuid4()
    taken = {"taken": True, "fill_price": 113.8}
    first = client.post(url, params={"key": str(take)}, json=taken, headers=trader)
    again = client.post(url, params={"key": str(take)}, json=taken, headers=trader)
    assert again.status_code == 200
    assert again.json() == first.json()
    assert len(again.json()["journal"]) == 1
    exit_ = {"taken": True, "exit_price": 125.0}
    client.post(url, params={"key": str(leave)}, json=exit_, headers=trader)
    closed = client.post(url, params={"key": str(leave)}, json=exit_, headers=trader)
    assert closed.status_code == 200  # not "already closed"
    assert closed.json()["status"] == "closed"
    assert len(closed.json()["journal"]) == 2
    assert [p["kind"] for _, p in store.events] == ["taken", "closed"]

    other = seed(store, TRADER_ID)
    elsewhere = client.post(
        f"/plans/{other}/journal", params={"key": str(take)}, json=taken, headers=trader
    )
    assert elsewhere.status_code == 409
    assert elsewhere.json()["detail"] == "This entry was already saved for another plan"
    assert store.journals.get(other, []) == []


def test_keys_belong_to_their_member(
    client: TestClient, store: MemoryPlanStore, trader: Headers, admin: Headers
) -> None:
    mine = seed(store, TRADER_ID)
    theirs = seed(store, ADMIN_ID)
    params = {"key": str(uuid4())}
    body = {"taken": True}
    for url, headers in ((f"/plans/{mine}/journal", trader), (f"/plans/{theirs}/journal", admin)):
        response = client.post(url, params=params, json=body, headers=headers)
        assert response.status_code == 200
        assert len(response.json()["journal"]) == 1
    # another member's plan is a 404, also with a key they have used
    url = f"/plans/{theirs}/journal"
    assert client.post(url, params=params, json=body, headers=trader).status_code == 404


def test_entries_without_a_key_are_each_stored(
    client: TestClient, store: MemoryPlanStore, trader: Headers
) -> None:
    url = f"/plans/{seed(store, TRADER_ID)}/journal"
    for _ in range(2):
        response = client.post(url, json={"taken": True}, headers=trader)
    assert len(response.json()["journal"]) == 2
    bad = client.post(url, params={"key": "not-a-uuid"}, json={"taken": True}, headers=trader)
    assert bad.status_code == 422


def test_journal_not_taken(client: TestClient, store: MemoryPlanStore, trader: Headers) -> None:
    plan_id = seed(store, TRADER_ID)
    url = f"/plans/{plan_id}/journal"
    note = client.post(url, json={"taken": False, "notes": "  skipped it  "}, headers=trader)
    assert note.status_code == 200
    assert note.json()["status"] == "proposed"
    assert note.json()["journal"][0]["notes"] == "skipped it"
    assert client.post(url, json={"taken": False}, headers=trader).status_code == 422
    priced = {"taken": False, "notes": "x", "fill_price": 1.0}
    assert client.post(url, json=priced, headers=trader).status_code == 422
    client.post(url, json={"taken": True, "fill_price": 113.8}, headers=trader)
    marked = client.post(url, json={"taken": False, "notes": "no"}, headers=trader)
    assert marked.status_code == 409
    assert marked.json()["detail"] == "This plan is marked taken"


def test_journal_bodies_are_validated(
    client: TestClient, store: MemoryPlanStore, trader: Headers
) -> None:
    url = f"/plans/{seed(store, TRADER_ID)}/journal"
    for body in (
        {"taken": True, "fill_price": 0},
        {"taken": True, "fill_price": -1},
        {"taken": True, "notes": "x" * 2001},
        {"taken": True, "notes": "a\x00b"},
        {"taken": True, "extra": 1},
        {},
    ):
        assert client.post(url, json=body, headers=trader).status_code == 422, body
    nan = client.post(
        url,
        content='{"taken": true, "fill_price": NaN}',
        headers={**trader, "Content-Type": "application/json"},
    )
    assert nan.status_code == 422
    assert (
        client.post(url, json={"taken": True, "notes": "x" * 2000}, headers=trader).status_code
        == 200
    )


def test_the_portfolio_guard(
    client: TestClient,
    store: MemoryPlanStore,
    user_store: MemoryUserSettingsStore,
    trader: Headers,
) -> None:
    seed(store, TRADER_ID, status=PlanStatus.ARMED, risk=400.0)
    seed(store, TRADER_ID, status=PlanStatus.TAKEN, risk=200.0)
    seed(store, TRADER_ID, status=PlanStatus.PROPOSED, risk=900.0)  # not guarded
    seed(store, ADMIN_ID, status=PlanStatus.ARMED, risk=5000.0)
    user_store.overrides[TRADER_ID] = {"risk": {"account_equity_usd": 10_000}}
    portfolio = client.get("/plans", headers=trader).json()["portfolio"]
    assert portfolio["risk_usd"] == 600.0
    assert portfolio["risk_pct"] == pytest.approx(0.06)
    assert portfolio["warning"] is not None
    assert portfolio["warning"].startswith("Armed and taken plans risk 6% of equity")
    user_store.overrides[TRADER_ID] = {"risk": {"account_equity_usd": 20_000}}
    assert client.get("/plans", headers=trader).json()["portfolio"]["warning"] is None
    user_store.overrides.pop(TRADER_ID)
    assert client.get("/plans", headers=trader).json()["portfolio"]["risk_pct"] is None


# The triangle thrust: a moving entry ------------------------------------------------------------


def at_time(client: TestClient, now: datetime) -> None:
    cast(FastAPI, client.app).dependency_overrides[get_now] = lambda: now


def seed_thrust(plans: MemoryPlanStore, status: PlanStatus = PlanStatus.PROPOSED) -> int:
    (plan_id,) = plans.apply(TRADER_ID, [], [thrust_draft()], THRUST_AS_OF, None).inserted
    if status is PlanStatus.ARMED:  # reached in the second bar
        plans.plans[plan_id] = replace(
            plans.plans[plan_id],
            status=status,
            armed_at=THRUST_AS_OF + 2 * HOUR,
            entry_bar=THRUST_AS_OF + HOUR,
        )
    return plan_id


def test_a_moving_entry_shows_the_current_bars_figures(
    client: TestClient, store: MemoryPlanStore, trader: Headers
) -> None:
    url = f"/plans/{seed_thrust(store)}"
    at_time(client, THRUST_AS_OF + HOUR / 2)
    first = client.get(url, headers=trader).json()
    assert first["entry"]["price"] == {"perp": 103.1, "spot": 103.1}
    assert first["targets"][0]["zone"] == [113.0, 113.0]
    line = first["entry"]["line"]
    assert datetime.fromisoformat(line["at"]) == THRUST_AS_OF
    assert (line["b"]["price"]["perp"], line["d"]["price"]["perp"]) == (107, 105)
    assert len(line["levels"]) == 11  # a level for every bar the order can wait in
    assert [p["price"]["perp"] for p in line["levels"][:2]] == [103.1, 103.0]
    assert first["hints"][0].startswith("Until it fills, move the order")

    at_time(client, THRUST_AS_OF + HOUR)
    second = client.get(url, headers=trader).json()
    assert second["entry"]["price"]["perp"] == 103.0
    assert second["targets"][0]["zone"] == [112.9, 112.9]
    assert second["reward_to_risk"] > first["reward_to_risk"]
    assert second["sizing"]["risk_usd"] < first["sizing"]["risk_usd"]
    assert second["sizing"]["liquidation_price"] < first["sizing"]["liquidation_price"]
    assert second["sizing"]["qty"] == first["sizing"]["qty"]
    listed = client.get("/plans", headers=trader).json()["plans"]
    assert listed[0]["entry"]["price"]["perp"] == 103.0


def test_an_armed_moving_entry_stays_at_the_bar_that_reached_it(
    client: TestClient, store: MemoryPlanStore, trader: Headers
) -> None:
    url = f"/plans/{seed_thrust(store, PlanStatus.ARMED)}"
    at_time(client, THRUST_AS_OF + 50 * HOUR)
    plan = client.get(url, headers=trader).json()
    assert plan["entry"]["price"]["perp"] == 103.0  # the second bar's
    assert datetime.fromisoformat(plan["entry"]["line"]["at"]) == THRUST_AS_OF + HOUR
    assert not plan["hints"][0].startswith("Until it fills")


def test_a_fixed_entry_has_no_line_and_the_same_figures_whenever_it_is_read(
    client: TestClient, store: MemoryPlanStore, trader: Headers
) -> None:
    url = f"/plans/{seed(store, TRADER_ID)}"
    at_time(client, MADE)
    first = client.get(url, headers=trader).json()
    at_time(client, MADE + 100 * HOUR)
    assert client.get(url, headers=trader).json() == first
    assert first["entry"]["line"] is None


def _figures(plan: dict[str, Any]) -> tuple[Any, ...]:
    """What the card, the table and the chart path are drawn from."""
    return (
        plan["entry"]["price"],
        plan["entry"]["line"]["at"],
        plan["entry"]["line"]["levels"],
        plan["targets"],
        plan["reward_to_risk"],
        plan["sizing"],
    )


@pytest.mark.parametrize("before", ["proposed", "armed", "expired"])
def test_a_taken_and_closed_thrust_keeps_the_bar_it_left_proposed_at(
    client: TestClient, store: MemoryPlanStore, trader: Headers, before: str
) -> None:
    plan_id = seed_thrust(store)
    url = f"/plans/{plan_id}"
    mid = THRUST_AS_OF + HOUR + HOUR / 2  # inside the second bar
    if before != "proposed":
        stored = store.plans[plan_id]
        armed_at = THRUST_AS_OF + 2 * HOUR if before == "armed" else None
        status = PlanStatus.ARMED if before == "armed" else PlanStatus.EXPIRED
        reason = None if before == "armed" else "scenario superseded"
        step = Advance(stored, status, armed_at, reason)
        store.apply(TRADER_ID, [step], [], THRUST_AS_OF + 2 * HOUR, None)
    seen: list[tuple[Any, ...]] = []

    def read(now: datetime) -> dict[str, Any]:
        at_time(client, now)
        plan: dict[str, Any] = client.get(url, headers=trader).json()
        brief = plan_brief(store, TRADER_ID, plan_id, now)
        assert brief is not None
        assert brief.entry == plan["entry"]["price"]["perp"]  # the texts' level
        assert brief.risk_usd == plan["sizing"]["risk_usd"]
        seen.append(_figures(plan))
        return plan

    if before != "proposed":
        read(mid)
    store.clock = lambda: mid
    client.post(f"{url}/journal", headers=trader, json={"taken": True})
    assert read(mid)["status"] == "taken"
    read(THRUST_AS_OF + 5 * HOUR)
    store.clock = lambda: THRUST_AS_OF + 8 * HOUR
    client.post(f"{url}/journal", headers=trader, json={"taken": True, "exit_price": 110})
    assert read(THRUST_AS_OF + 30 * HOUR)["status"] == "closed"
    assert all(f == seen[0] for f in seen)
    assert seen[0][0] == {"perp": 103.0, "spot": 103.0}
    assert datetime.fromisoformat(seen[0][1]) == THRUST_AS_OF + HOUR


def test_a_waiting_thrust_expires_with_its_line_and_an_armed_one_at_the_bar_limit(
    client: TestClient, store: MemoryPlanStore, trader: Headers
) -> None:
    url = f"/plans/{seed_thrust(store)}"
    at_time(client, THRUST_AS_OF)
    waiting = client.get(url, headers=trader).json()
    assert datetime.fromisoformat(waiting["expires_at"]) == THRUST_AS_OF + 11 * HOUR
    store.plans.clear()
    url = f"/plans/{seed_thrust(store, PlanStatus.ARMED)}"
    armed = client.get(url, headers=trader).json()
    assert datetime.fromisoformat(armed["expires_at"]) == THRUST_AS_OF + 20 * HOUR


# The member's Bybit account ----------------------------------------------------------------------


def _portfolio_world(
    client: TestClient,
    store: MemoryPlanStore,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    *,
    eth_auto_add: bool = False,
    matched: bool = True,
) -> tuple[int, int]:
    """The plan's worked example: an armed plan, a taken one, and three positions."""
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_now] = lambda: MADE
    user_store.overrides[TRADER_ID] = {"risk": {"account_equity_usd": 20_000}}
    armed = seed(store, TRADER_ID, status=PlanStatus.ARMED, risk=200.0)
    taken = seed(store, TRADER_ID, status=PlanStatus.TAKEN, risk=200.0)
    found = store.plans[taken]
    d = replace(found.draft, instrument_id=1, stop=replace(found.draft.stop, perp=93_000.0))
    store.plans[taken] = replace(found, draft=d)
    if matched:
        store.matched = {taken}
    connect(
        account_store,
        TRADER_ID,
        synced(MADE),
        worked_positions(MADE, eth_auto_add=eth_auto_add),
    )
    return armed, taken


def test_positions_count_in_place_of_the_plans_matched_with_them(
    client: TestClient,
    store: MemoryPlanStore,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    trader: Headers,
) -> None:
    _portfolio_world(client, store, user_store, account_store)
    found = client.get("/plans", headers=trader).json()["portfolio"]
    assert (found["risk_usd"], found["matched_risk_usd"]) == (400.0, 200.0)
    assert found["positions_risk_usd"] == pytest.approx(1_071.825)
    assert found["total_risk_usd"] == pytest.approx(1_271.825)
    assert found["total_risk_pct"] == pytest.approx(0.06359125)
    assert found["risk_pct"] == 0.02  # plans only, as before
    assert found["warning"].startswith("Open positions and plans risk at least 6.36%")
    assert (found["unlimited"], found["positions_old"]) == (False, False)
    assert [(p["symbol"], p["basis"]) for p in found["positions"]] == [
        ("BTCUSDT", "stop"),
        ("ETHUSDT", "liquidation"),
        ("SOLUSDT", "margin"),
    ]
    store.matched = set()
    found = client.get("/plans", headers=trader).json()["portfolio"]
    assert found["total_risk_usd"] == pytest.approx(1_471.825)


@pytest.mark.parametrize("equity", [20_000, None])
def test_a_position_without_a_limit_warns_also_without_equity(
    client: TestClient,
    store: MemoryPlanStore,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    trader: Headers,
    equity: int | None,
) -> None:
    _portfolio_world(client, store, user_store, account_store, eth_auto_add=True)
    if equity is None:
        user_store.overrides[TRADER_ID] = {}
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_now] = lambda: MADE + timedelta(hours=1)
    found = client.get("/plans", headers=trader).json()["portfolio"]
    assert (found["unlimited"], found["total_risk_usd"], found["positions_risk_usd"]) == (
        True,
        None,
        None,
    )
    assert found["warning"].startswith(
        "The loss on ETHUSDT has no fixed limit: no stop closes the whole position. "
        "Positions as read on "
    )
    assert found["warning"].endswith(" UTC")  # the web adds the full stop
    assert found["positions_old"] is True


def test_plans_over_the_limit_by_themselves_are_said_beside_a_position_without_one(
    client: TestClient,
    store: MemoryPlanStore,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    trader: Headers,
) -> None:
    _portfolio_world(client, store, user_store, account_store, eth_auto_add=True)
    user_store.overrides[TRADER_ID] = {"risk": {"account_equity_usd": 5_000}}
    found = client.get("/plans", headers=trader).json()["portfolio"]
    assert found["warning"] == (
        "The loss on ETHUSDT has no fixed limit: no stop closes the whole position. "
        "Armed and taken plans risk 8% of equity, above your 5% limit"
    )


def test_a_total_with_a_position_measured_by_its_margin_is_a_lower_bound(
    client: TestClient,
    store: MemoryPlanStore,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    trader: Headers,
) -> None:
    _portfolio_world(client, store, user_store, account_store)
    found = client.get("/plans", headers=trader).json()["portfolio"]
    assert found["warning"] == (
        "Open positions and plans risk at least 6.36% of equity, above your 5% limit"
    )


def test_an_account_never_read_has_old_positions_and_a_position_read_long_ago_is_old(
    client: TestClient,
    store: MemoryPlanStore,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    trader: Headers,
) -> None:
    _, taken = _portfolio_world(client, store, user_store, account_store)
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_now] = lambda: MADE + timedelta(hours=1)
    assert client.get(f"/plans/{taken}", headers=trader).json()["position"]["old"] is True
    connect(account_store, TRADER_ID, synced(MADE, state_read_at=None, equity=None), [])
    assert client.get("/plans", headers=trader).json()["portfolio"]["positions_old"] is True


@pytest.mark.parametrize("action", ["dismiss", "journal"])
def test_dismissing_and_journalling_guard_with_the_positions(
    client: TestClient,
    store: MemoryPlanStore,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    trader: Headers,
    action: str,
) -> None:
    armed, _ = _portfolio_world(client, store, user_store, account_store)
    store.events.clear()
    body = None if action == "dismiss" else {"taken": True, "fill_price": 100.0}
    assert client.post(f"/plans/{armed}/{action}", headers=trader, json=body).status_code == 200
    # Plans alone are at 1-2% of equity: only the positions put them over.
    assert [payload["portfolio_warning"] for _, payload in store.events] == [True]


def test_a_taken_plan_shows_its_position_and_warnings(
    client: TestClient,
    store: MemoryPlanStore,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    trader: Headers,
) -> None:
    armed, taken = _portfolio_world(client, store, user_store, account_store)
    found = store.plans[taken]
    other = seed(store, TRADER_ID, status=PlanStatus.TAKEN, risk=1.0)
    small = replace(found.draft, sizing=replace(found.draft.sizing, risk_usd=1.0))
    store.plans[other] = replace(store.plans[other], draft=small)
    plan = client.get(f"/plans/{taken}", headers=trader).json()
    assert plan["position"]["symbol"] == "BTCUSDT"
    assert plan["position"]["shared_with"] == [other]
    assert plan["position"]["risk_usd"] == pytest.approx(212.2)
    assert plan["position"]["risk_basis"] == "stop"
    assert [w["code"] for w in plan["warnings"]][-1] == "position_size_risks_more"
    listed = {p["id"]: p for p in client.get("/plans", headers=trader).json()["plans"]}
    assert listed[taken] == plan
    assert listed[armed]["position"] is None
    closed = client.post(
        f"/plans/{taken}/journal",
        headers=trader,
        json={"taken": True, "exit_price": 96_000.0},
    ).json()
    assert (closed["status"], closed["position"]) == ("closed", None)


@pytest.mark.parametrize("filled", [False, True])
def test_a_plan_of_an_earlier_position_is_not_shared_unless_its_fills_are_linked(
    client: TestClient,
    store: MemoryPlanStore,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    trader: Headers,
    filled: bool,
) -> None:
    _, taken = _portfolio_world(client, store, user_store, account_store)
    other = seed(store, TRADER_ID, status=PlanStatus.TAKEN, risk=200.0)
    d = replace(store.plans[taken].draft, expires_at=MADE - 2 * HOUR)
    store.plans[other] = replace(store.plans[other], draft=d, status_changed_at=MADE - 2 * HOUR)
    store.matched = {taken, other} if filled else {taken}
    account_store.open_positions[TRADER_ID] = [
        held("0.19", at=MADE, stop="93000", opened_at=MADE - HOUR)
    ]
    plan = client.get(f"/plans/{taken}", headers=trader).json()
    assert plan["position"]["shared_with"] == ([other] if filled else [])
    codes = [w["code"] for w in plan["warnings"]]
    assert ("position_size_risks_more" in codes) is not filled


@pytest.mark.parametrize("another", [True, False])
def test_the_card_of_an_earlier_trades_plan_leaves_the_position_to_another(
    client: TestClient,
    store: MemoryPlanStore,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    trader: Headers,
    another: bool,
) -> None:
    _, new = _portfolio_world(client, store, user_store, account_store)
    old = seed(store, TRADER_ID, status=PlanStatus.TAKEN, risk=200.0)
    d = store.plans[new].draft
    stop = replace(d.stop, perp=97_000.0)
    store.plans[old] = replace(
        store.plans[old],
        draft=replace(d, stop=stop, expires_at=MADE - 2 * HOUR),
        status_changed_at=MADE - 2 * HOUR,
    )
    if not another:
        del store.plans[new]
    store.matched = set()
    account_store.open_positions[TRADER_ID] = [
        held("0.1", at=MADE, stop="93000", opened_at=MADE - HOUR)
    ]
    card = client.get(f"/plans/{old}", headers=trader).json()
    codes = [w["code"] for w in card["warnings"] if w["code"].startswith("position_")]
    if another:
        assert (card["position"], codes) == (None, [])
        kept = client.get(f"/plans/{new}", headers=trader).json()
        assert kept["position"]["shared_with"] == []
    else:
        assert card["position"]["shared_with"] == []
        assert "position_stop_differs" in codes
