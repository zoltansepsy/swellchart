from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from tests.conftest import MemorySettingsStore


@pytest.fixture
def auth_headers(make_token: Callable[..., str]) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token()}"}


def test_health_needs_no_sign_in(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_settings_start_from_the_spec_defaults(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    body = client.get("/settings", headers=auth_headers).json()
    assert body["risk"]["risk_per_trade"] == 0.01
    assert body["risk"]["max_leverage"] == 10


def test_settings_update_stores_only_overrides(
    client: TestClient, auth_headers: dict[str, str], store: MemorySettingsStore
) -> None:
    response = client.put("/settings", headers=auth_headers, json={"risk": {"max_leverage": 5}})
    assert response.status_code == 200
    assert response.json()["risk"]["max_leverage"] == 5
    assert response.json()["risk"]["risk_per_trade"] == 0.01
    assert store.overrides == {"risk": {"max_leverage": 5.0}}

    client.put("/settings", headers=auth_headers, json={"risk": {"fee_per_side": 0.0004}})
    assert store.overrides == {"risk": {"max_leverage": 5.0, "fee_per_side": 0.0004}}


def test_settings_update_rejects_risk_above_the_cap(
    client: TestClient, auth_headers: dict[str, str], store: MemorySettingsStore
) -> None:
    response = client.put(
        "/settings", headers=auth_headers, json={"risk": {"risk_per_trade": 0.05}}
    )
    assert response.status_code == 422
    assert store.overrides == {}


def test_settings_update_rejects_unknown_keys(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.put("/settings", headers=auth_headers, json={"risk": {"leverage": 50}})
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/instruments"),
        ("GET", "/candles"),
        ("GET", "/gaps"),
        ("GET", "/gaps/stats"),
        ("GET", "/gaps/reconciliation"),
        ("GET", "/scenarios"),
        ("GET", "/scenarios/abc"),
        ("GET", "/analysis/summary"),
        ("GET", "/plans"),
        ("POST", "/plans/abc/dismiss"),
        ("POST", "/plans/abc/journal"),
        ("POST", "/sizing"),
        ("POST", "/copilot/chat"),
        ("POST", "/backtests"),
        ("GET", "/backtests/abc"),
    ],
)
def test_spec_endpoints_exist_and_need_sign_in(
    client: TestClient, auth_headers: dict[str, str], method: str, path: str
) -> None:
    assert client.request(method, path).status_code == 401
    assert client.request(method, path, headers=auth_headers).status_code == 501
