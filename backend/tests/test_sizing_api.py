from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.account.model import StoredConnection
from swellchart.api.sizing import get_perp_spec
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP, PerpSpec, RiskTier
from tests.account_fakes import MemoryAccountStore
from tests.account_figure_fakes import connect, synced
from tests.conftest import TRADER_ID, Headers, MemoryUserSettingsStore

LONG: dict[str, Any] = {
    "side": "long",
    "entry": 100_000,
    "stop": 98_000,
    "equity_usd": 10_000,
    "funding_rate": 0.0001,
}
TIGHT: dict[str, Any] = {**LONG, "stop": 99_800}


def _set(client: TestClient, headers: Headers, risk: dict[str, Any]) -> None:
    response = client.put("/settings", headers=headers, json={"risk": risk})
    assert response.status_code == 200, response.text


@pytest.fixture
def app(client: TestClient) -> FastAPI:
    return cast(FastAPI, client.app)


def test_needs_sign_in(client: TestClient) -> None:
    assert client.post("/sizing", json=LONG).status_code == 401


def test_sizes_a_long(client: TestClient, trader: Headers) -> None:
    response = client.post("/sizing", headers=trader, json=LONG)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["qty"] == 0.047
    assert body["leverage"] == 2.35
    assert body["liquidation_price"] == pytest.approx(57_776.8085106383)
    assert body["risk_usd"] == pytest.approx(99.5742)
    assert body["funding_estimate_usd"] == pytest.approx(4.23)
    assert body["limits"] == []
    assert body["warnings"] == []
    assert body["instrument"] == "BTCUSDT@bybit-perp"
    assert body["risk_tier"] == 1


def test_no_equity_is_refused(client: TestClient, trader: Headers) -> None:
    payload = {k: v for k, v in LONG.items() if k != "equity_usd"}
    response = client.post("/sizing", headers=trader, json=payload)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "no_equity"
    assert "equity" in response.json()["detail"]["message"]


def test_equity_comes_from_settings(
    client: TestClient, trader: Headers, user_store: MemoryUserSettingsStore
) -> None:
    user_store.overrides[TRADER_ID] = {"risk": {"account_equity_usd": 10000}}
    payload = {k: v for k, v in LONG.items() if k != "equity_usd"}
    response = client.post("/sizing", headers=trader, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["qty"] == 0.047
    assert response.json()["equity_usd"] == 10_000


def test_settings_are_applied(client: TestClient, trader: Headers) -> None:
    _set(client, trader, {"max_leverage": 5})
    body = client.post("/sizing", headers=trader, json=TIGHT).json()
    assert body["leverage"] == 5.0
    assert body["limits"] == ["max_leverage"]


def test_an_override_beats_settings(client: TestClient, trader: Headers) -> None:
    _set(client, trader, {"max_leverage": 5})
    body = client.post("/sizing", headers=trader, json={**TIGHT, "max_leverage": 10}).json()
    assert body["leverage"] == 10.0


def test_risk_above_the_cap_is_refused(
    client: TestClient, trader: Headers, user_store: MemoryUserSettingsStore
) -> None:
    assert (
        client.post("/sizing", headers=trader, json={**LONG, "risk_per_trade": 0.03}).status_code
        == 422
    )
    _set(client, trader, {"risk_per_trade_cap": 0.01, "risk_per_trade": 0.005})
    before = {k: dict(v) for k, v in user_store.overrides.items()}
    response = client.post("/sizing", headers=trader, json={**LONG, "risk_per_trade": 0.015})
    assert response.status_code == 422
    assert user_store.overrides == before


def test_nothing_is_saved(
    client: TestClient, trader: Headers, user_store: MemoryUserSettingsStore
) -> None:
    response = client.post("/sizing", headers=trader, json={**LONG, "max_leverage": 3})
    assert response.status_code == 200
    assert user_store.overrides == {}


def test_wrong_side_and_infeasible_stops_are_refused(client: TestClient, trader: Headers) -> None:
    response = client.post("/sizing", headers=trader, json={**LONG, "stop": 101_000})
    assert response.status_code == 422
    assert response.json()["detail"] == {
        "code": "stop_wrong_side",
        "message": "A long's stop must be below its entry",
    }
    response = client.post("/sizing", headers=trader, json={**LONG, "stop": 50_000})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "liquidation_infeasible"


def test_funding_rate_is_assumed_when_missing(client: TestClient, trader: Headers) -> None:
    payload = {k: v for k, v in LONG.items() if k != "funding_rate"}
    body = client.post("/sizing", headers=trader, json=payload).json()
    assert body["funding_rate"] == 0.0001
    assert [w["code"] for w in body["warnings"]] == ["funding_rate_assumed"]


def test_holding_time(client: TestClient, trader: Headers) -> None:
    assert client.post("/sizing", headers=trader, json=LONG).json()["holding_hours"] == 72
    _set(client, trader, {"default_holding_days_for_funding": 1})
    assert client.post("/sizing", headers=trader, json=LONG).json()["holding_hours"] == 24
    body = client.post("/sizing", headers=trader, json={**LONG, "holding_hours": 12}).json()
    assert body["holding_hours"] == 12


def test_each_user_has_their_own_settings(
    client: TestClient, admin: Headers, trader: Headers
) -> None:
    _set(client, admin, {"max_leverage": 3})
    assert client.post("/sizing", headers=admin, json=TIGHT).json()["leverage"] == 3.0
    assert client.post("/sizing", headers=trader, json=TIGHT).json()["leverage"] == 10.0


@pytest.mark.parametrize(
    "changes",
    [{"leverage": 5}, {"entry": 0}, {"side": "up"}],
)
def test_validation(client: TestClient, trader: Headers, changes: dict[str, Any]) -> None:
    response = client.post("/sizing", headers=trader, json={**LONG, **changes})
    assert response.status_code == 422


def test_the_spec_seam(client: TestClient, app: FastAPI, trader: Headers) -> None:
    custom: PerpSpec = replace(
        BYBIT_BTCUSDT_PERP, risk_tiers=(RiskTier(1, 1e9, 0.005, 0.01, 100.0, 0),)
    )
    app.dependency_overrides[get_perp_spec] = lambda: custom
    _set(client, trader, {"margin_budget_per_trade": 0.02})
    payload = {
        **LONG,
        "stop": 95_000,
        "risk_per_trade": 0.02,
        "fee_per_side": 0,
        "slippage": 0,
    }
    body = client.post("/sizing", headers=trader, json=payload).json()
    assert body["leverage"] == 9.5
    assert body["limits"] == ["liquidation_safety"]


def test_infinity_is_refused(client: TestClient, trader: Headers) -> None:
    body = '{"side": "long", "entry": Infinity, "stop": 98000, "equity_usd": 10000}'
    response = client.post(
        "/sizing", headers={**trader, "Content-Type": "application/json"}, content=body
    )
    assert response.status_code == 422


def test_max_leverage_has_an_upper_bound(client: TestClient, trader: Headers) -> None:
    response = client.post("/sizing", headers=trader, json={**LONG, "max_leverage": 1e308})
    assert response.status_code == 422
    response = client.put("/settings", headers=trader, json={"risk": {"max_leverage": 1e308}})
    assert response.status_code == 422


def test_funding_rate_is_bounded_by_the_contract(client: TestClient, trader: Headers) -> None:
    response = client.post("/sizing", headers=trader, json={**LONG, "funding_rate": 0.004})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_input"
    assert (
        client.post("/sizing", headers=trader, json={**LONG, "funding_rate": -0.003}).status_code
        == 200
    )


def test_override_errors_do_not_echo_the_input(client: TestClient, trader: Headers) -> None:
    response = client.post("/sizing", headers=trader, json={**LONG, "risk_per_trade": 0.03})
    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])


def test_settings_refuse_infinity(client: TestClient, trader: Headers) -> None:
    response = client.put(
        "/settings",
        headers={**trader, "Content-Type": "application/json"},
        content='{"risk": {"slippage": Infinity}}',
    )
    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])


# The member's Bybit account ----------------------------------------------------------------------


def test_equity_and_fee_come_from_the_connected_account(
    client: TestClient,
    trader: Headers,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
) -> None:
    user_store.overrides[TRADER_ID] = {
        "risk": {"account_equity_usd": 10_000, "equity_source": "bybit"}
    }
    read = datetime.now(UTC) - timedelta(days=2)
    connect(account_store, TRADER_ID, synced(read))
    payload = {k: v for k, v in LONG.items() if k != "equity_usd"}
    body = client.post("/sizing", headers=trader, json=payload).json()
    assert (body["equity_usd"], body["equity_source"]) == (20_000, "bybit")
    assert (body["fee_per_side"], body["fee_source"]) == (0.00055, "account")
    assert datetime.fromisoformat(body["equity_read_at"]) == read
    assert [w["code"] for w in body["warnings"]] == ["account_equity_old", "account_fee_old"]
    # What the body gives beats both, and says nothing about the account's age.
    body = client.post("/sizing", headers=trader, json={**LONG, "fee_per_side": 0.001}).json()
    assert (body["equity_usd"], body["equity_source"], body["equity_read_at"]) == (
        10_000,
        "request",
        None,
    )
    assert (body["fee_per_side"], body["fee_source"], body["warnings"]) == (0.001, "request", [])


@pytest.mark.parametrize(
    ("connection", "message"),
    [
        (None, "none is connected"),
        (synced(datetime(2026, 12, 23, tzinfo=UTC), equity=None), "has not been read yet"),
        (synced(datetime(2026, 12, 23, tzinfo=UTC), equity="0"), "holds nothing to size on"),
    ],
)
def test_a_bybit_figure_that_cannot_be_used_is_refused_in_words(
    client: TestClient,
    trader: Headers,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    connection: StoredConnection | None,
    message: str,
) -> None:
    user_store.overrides[TRADER_ID] = {
        "risk": {"account_equity_usd": 10_000, "equity_source": "bybit"}
    }
    if connection is not None:
        connect(account_store, TRADER_ID, connection)
    payload = {k: v for k, v in LONG.items() if k != "equity_usd"}
    response = client.post("/sizing", headers=trader, json=payload)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "no_equity"
    assert message in response.json()["detail"]["message"]


def test_equity_from_the_body_has_no_read_time(
    client: TestClient,
    trader: Headers,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
) -> None:
    user_store.overrides[TRADER_ID] = {"risk": {"equity_source": "bybit"}}
    connect(account_store, TRADER_ID, synced(datetime.now(UTC)))
    body = client.post("/sizing", headers=trader, json=LONG).json()
    assert (body["equity_source"], body["equity_read_at"]) == ("request", None)
