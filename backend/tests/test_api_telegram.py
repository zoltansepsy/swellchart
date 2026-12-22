"""/telegram, /telegram/link-code, /telegram/test and /alerts."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.alerts.links import code_digest, get_telegram_store
from swellchart.alerts.model import AlertDraft
from swellchart.alerts.store import get_alert_store
from swellchart.api.telegram import get_now
from swellchart.domain import AlertType
from tests.alert_fakes import NOW, MemoryAlertStore
from tests.conftest import ADMIN_ID, TRADER_ID, Headers


class Clock:
    now = NOW


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(client: TestClient, clock: Clock) -> MemoryAlertStore:
    memory = MemoryAlertStore()
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_telegram_store] = lambda: memory
    app.dependency_overrides[get_alert_store] = lambda: memory
    app.dependency_overrides[get_now] = lambda: clock.now
    return memory


def test_every_endpoint_needs_sign_in(client: TestClient, store: MemoryAlertStore) -> None:
    assert client.get("/telegram").status_code == 401
    assert client.post("/telegram/link-code").status_code == 401
    assert client.delete("/telegram").status_code == 401
    assert client.post("/telegram/test").status_code == 401
    assert client.get("/alerts").status_code == 401


def test_status(client: TestClient, store: MemoryAlertStore, trader: Headers) -> None:
    store.bot_username = None
    assert client.get("/telegram", headers=trader).json() == {"bot_username": None, "link": None}
    store.bot_username = "SwellBot"
    assert client.get("/telegram", headers=trader).json() == {
        "bot_username": "SwellBot",
        "link": None,
    }
    store.link(TRADER_ID, username="ann", linked_at=NOW)
    link = client.get("/telegram", headers=trader).json()["link"]
    assert link == {"chat_label": "@ann", "linked_at": "2026-12-22T13:05:00Z", "blocked": False}
    store.link(TRADER_ID, first_name="Ann", blocked_at=NOW)
    link = client.get("/telegram", headers=trader).json()["link"]
    assert (link["chat_label"], link["blocked"]) == ("Ann", True)


def test_a_link_code_is_stored_only_as_its_digest(
    client: TestClient, store: MemoryAlertStore, trader: Headers
) -> None:
    response = client.post("/telegram/link-code", headers=trader)
    assert response.status_code == 201
    body = response.json()
    code = body["code"]
    assert len(code) == 16
    assert body["command"] == f"/start {code}"
    assert body["deep_link"] == f"https://t.me/SwellBot?start={code}"
    assert datetime.fromisoformat(body["expires_at"]) == NOW + timedelta(minutes=15)
    assert list(store.codes) == [code_digest(code)]
    second = client.post("/telegram/link-code", headers=trader).json()["code"]
    assert list(store.codes) == [code_digest(second)]


def test_no_code_when_not_set_up(
    client: TestClient, store: MemoryAlertStore, trader: Headers
) -> None:
    store.bot_username = None
    response = client.post("/telegram/link-code", headers=trader)
    assert response.status_code == 503
    assert response.json() == {"detail": "Telegram is not set up on the server yet"}


def test_unlink_is_idempotent(client: TestClient, store: MemoryAlertStore, trader: Headers) -> None:
    store.link(TRADER_ID)
    assert client.delete("/telegram", headers=trader).status_code == 204
    assert client.delete("/telegram", headers=trader).status_code == 204
    assert store.links == {}
    assert [w[2]["kind"] for w in store.written] == ["telegram_unlinked"]


def test_the_test_alert(
    client: TestClient, store: MemoryAlertStore, trader: Headers, clock: Clock
) -> None:
    unlinked = client.post("/telegram/test", headers=trader)
    assert unlinked.status_code == 409
    assert unlinked.json() == {"detail": "Link a Telegram chat first"}
    store.link(TRADER_ID, blocked_at=NOW)
    assert client.post("/telegram/test", headers=trader).status_code == 409
    store.link(TRADER_ID)
    first = client.post("/telegram/test", headers=trader)
    assert first.status_code == 202
    assert first.json() == {"alert_id": 1}
    assert store.rows[0].draft.message == ("<b>Test alert</b>\nYour chat is linked to Swellchart.")
    again = client.post("/telegram/test", headers=trader)
    assert again.status_code == 429
    assert again.json() == {"detail": "One test alert a minute"}
    clock.now = NOW + timedelta(seconds=61)
    assert client.post("/telegram/test", headers=trader).status_code == 202


def add(store: MemoryAlertStore, user: object, key: str, at: datetime) -> None:
    n = len(store.done) + 1
    store.commit_events(
        [n],
        [
            AlertDraft(
                user,  # type: ignore[arg-type]
                AlertType.GAP_FILLED,
                key,
                timedelta(0),
                key,
                key,
                None,
                None,
                n,
                (9,),
                at,
                False,
            )
        ],
        at,
    )


def test_alerts_are_the_callers_newest_first(
    client: TestClient, store: MemoryAlertStore, trader: Headers
) -> None:
    add(store, TRADER_ID, "a", NOW)
    add(store, ADMIN_ID, "admins", NOW)
    add(store, TRADER_ID, "b", NOW + timedelta(seconds=1))
    store.stale = {9}
    alerts = client.get("/alerts", headers=trader).json()["alerts"]
    assert [a["summary"] for a in alerts] == ["b", "a"]
    assert alerts[0]["paused"] is True
    assert alerts[0]["status"] == "pending"
    one = client.get("/alerts?limit=1", headers=trader).json()["alerts"]
    assert [a["summary"] for a in one] == ["b"]
    assert client.get("/alerts?limit=0", headers=trader).status_code == 422
    assert client.get("/alerts?limit=101", headers=trader).status_code == 422
