from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import get_args
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.settings import AnalysisSettings, SeenKey, UserSettings
from swellchart.users import Member
from tests.conftest import (
    ADMIN_ID,
    TRADER_ID,
    Account,
    Accounts,
    FakeAuthAdmin,
    Headers,
    MemoryAnalysisSettingsStore,
    MemoryMemberStore,
    MemoryUserSettingsStore,
)


def test_health_needs_no_sign_in(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_me_describes_the_signed_in_member(
    client: TestClient, admin: Headers, trader: Headers
) -> None:
    assert client.get("/me", headers=admin).json() == {
        "user_id": str(ADMIN_ID),
        "email": "owner@example.com",
        "display_name": "Owner",
        "role": "admin",
        "must_change_password": False,
        "member_since": None,
    }
    assert client.get("/me", headers=trader).json()["role"] == "trader"


def test_me_says_since_when_the_member_is_one(
    client: TestClient, members: MemoryMemberStore, admin: Headers, trader: Headers
) -> None:
    since = datetime(2026, 12, 20, 8, 30, tzinfo=UTC)
    members.members[TRADER_ID] = replace(members.members[TRADER_ID], member_since=since)

    assert client.get("/me", headers=trader).json()["member_since"] == "2026-12-20T08:30:00Z"
    # An admin sees their own date on /me and nobody's in the list of members.
    assert client.get("/me", headers=admin).json()["member_since"] is None
    listed = client.get("/admin/users", headers=admin).json()
    assert listed
    assert not [m for m in listed if "member_since" in m]


# The view and what was seen ----------------------------------------------------------------------


def test_view_and_seen_are_stored_beside_the_other_settings(
    client: TestClient, trader: Headers, user_store: MemoryUserSettingsStore
) -> None:
    client.put("/settings", headers=trader, json={"display": {"show_minor_gaps": True}})
    response = client.put(
        "/settings", headers=trader, json={"display": {"view": "simple", "seen": ["tour"]}}
    )
    assert response.status_code == 200
    assert response.json()["display"] == {
        "show_minor_gaps": True,
        "view": "simple",
        "seen": ["tour"],
    }
    # A save of an older web app sends its own fields only, and these two stay.
    client.put("/settings", headers=trader, json={"risk": {"max_leverage": 5}})
    client.put("/settings", headers=trader, json={"display": {"show_minor_gaps": False}})
    assert user_store.overrides[TRADER_ID] == {
        "risk": {"max_leverage": 5.0},
        "display": {"view": "simple", "seen": ["tour"]},
    }
    # Back to nothing chosen and nothing seen.
    client.put("/settings", headers=trader, json={"display": {"view": None, "seen": []}})
    assert user_store.overrides[TRADER_ID] == {"risk": {"max_leverage": 5.0}}


def test_settings_stored_without_view_and_seen_still_load(
    client: TestClient, trader: Headers, user_store: MemoryUserSettingsStore
) -> None:
    user_store.overrides[TRADER_ID] = {"display": {"show_minor_gaps": True}}
    assert client.get("/settings", headers=trader).json()["display"] == {
        "show_minor_gaps": True,
        "view": None,
        "seen": [],
    }


def test_every_key_can_be_seen_once(client: TestClient, trader: Headers) -> None:
    every = list(get_args(SeenKey))
    response = client.put("/settings", headers=trader, json={"display": {"seen": every}})
    assert response.json()["display"]["seen"] == every


@pytest.mark.parametrize(
    "display",
    [
        {"view": "expert"},
        {"seen": ["no-such-hint"]},
        {"seen": ["tour", "tour"]},
        {"seen": [*get_args(SeenKey), "tour"]},
        {"seen": "tour"},
    ],
)
def test_view_and_seen_refuse_anything_else(
    client: TestClient,
    trader: Headers,
    user_store: MemoryUserSettingsStore,
    display: dict[str, object],
) -> None:
    response = client.put("/settings", headers=trader, json={"display": display})
    assert response.status_code == 422
    assert user_store.overrides == {}


# Personal settings ------------------------------------------------------------------------------


def test_settings_start_from_the_spec_defaults(client: TestClient, trader: Headers) -> None:
    body = client.get("/settings", headers=trader).json()
    assert body["risk"]["risk_per_trade"] == 0.01
    assert body["risk"]["max_leverage"] == 10
    assert set(body) == {"risk", "alerts", "display"}


def test_settings_update_stores_only_overrides(
    client: TestClient, admin: Headers, user_store: MemoryUserSettingsStore
) -> None:
    response = client.put("/settings", headers=admin, json={"risk": {"max_leverage": 5}})
    assert response.status_code == 200
    assert response.json()["risk"]["max_leverage"] == 5
    assert response.json()["risk"]["risk_per_trade"] == 0.01
    assert user_store.overrides[ADMIN_ID] == {"risk": {"max_leverage": 5.0}}

    client.put("/settings", headers=admin, json={"risk": {"fee_per_side": 0.0004}})
    assert user_store.overrides[ADMIN_ID] == {"risk": {"max_leverage": 5.0, "fee_per_side": 0.0004}}


def test_each_user_has_their_own_settings(
    client: TestClient, admin: Headers, trader: Headers, user_store: MemoryUserSettingsStore
) -> None:
    client.put("/settings", headers=admin, json={"risk": {"max_leverage": 3}})
    client.put("/settings", headers=trader, json={"alerts": {"timezone": "America/New_York"}})

    mine = client.get("/settings", headers=admin).json()
    theirs = client.get("/settings", headers=trader).json()
    assert mine["risk"]["max_leverage"] == 3
    assert mine["alerts"]["timezone"] == "UTC"
    assert theirs["risk"]["max_leverage"] == 10
    assert theirs["alerts"]["timezone"] == "America/New_York"
    assert set(user_store.overrides) == {ADMIN_ID, TRADER_ID}


def test_settings_update_rejects_risk_above_the_cap(
    client: TestClient, trader: Headers, user_store: MemoryUserSettingsStore
) -> None:
    response = client.put("/settings", headers=trader, json={"risk": {"risk_per_trade": 0.05}})
    assert response.status_code == 422
    assert user_store.overrides == {}


@pytest.mark.parametrize(
    "change",
    [
        {"risk": {"leverage": 50}},
        # Analysis settings are shared: they cannot be changed through personal settings.
        {"waves": {"beam_width": 10}},
    ],
)
def test_settings_update_rejects_unknown_keys(
    client: TestClient, trader: Headers, change: dict[str, object]
) -> None:
    assert client.put("/settings", headers=trader, json=change).status_code == 422


def test_settings_defaults_are_the_code_defaults(
    client: TestClient, admin: Headers, trader: Headers
) -> None:
    client.put("/settings", headers=trader, json={"risk": {"max_leverage": 3}})
    for headers in (admin, trader):
        response = client.get("/settings/defaults", headers=headers)
        assert response.status_code == 200
        assert response.json() == UserSettings().model_dump(mode="json")


def test_putting_the_default_back_removes_the_override(
    client: TestClient, admin: Headers, user_store: MemoryUserSettingsStore
) -> None:
    client.put("/settings", headers=admin, json={"risk": {"max_leverage": 5}})
    assert user_store.overrides[ADMIN_ID] == {"risk": {"max_leverage": 5.0}}
    client.put("/settings", headers=admin, json={"risk": {"max_leverage": 10}})
    assert user_store.overrides[ADMIN_ID] == {}


@pytest.mark.parametrize("path", ["/settings/defaults", "/analysis-settings/defaults"])
def test_defaults_need_sign_in(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401


# Shared analysis settings -----------------------------------------------------------------------


def test_every_member_reads_the_shared_analysis_settings(
    client: TestClient, admin: Headers, trader: Headers
) -> None:
    client.put("/analysis-settings", headers=admin, json={"waves": {"beam_width": 150}})
    for headers in (admin, trader):
        body = client.get("/analysis-settings", headers=headers).json()
        assert body["waves"]["beam_width"] == 150
        assert set(body) == {
            "swings",
            "waves",
            "gaps",
            "data",
            "copilot",
            "backtest",
            "trend_filter",
            "context",
        }


def test_analysis_settings_defaults_are_the_code_defaults(
    client: TestClient, admin: Headers, trader: Headers
) -> None:
    client.put("/analysis-settings", headers=admin, json={"waves": {"beam_width": 150}})
    for headers in (admin, trader):
        response = client.get("/analysis-settings/defaults", headers=headers)
        assert response.status_code == 200
        assert response.json() == AnalysisSettings().model_dump(mode="json")


def test_only_an_admin_changes_analysis_settings(
    client: TestClient, trader: Headers, analysis_store: MemoryAnalysisSettingsStore
) -> None:
    response = client.put("/analysis-settings", headers=trader, json={"waves": {"beam_width": 10}})
    assert response.status_code == 403
    assert response.json()["detail"] == "Admins only"
    assert analysis_store.overrides == {}


def test_analysis_settings_update_stores_only_overrides(
    client: TestClient, admin: Headers, analysis_store: MemoryAnalysisSettingsStore
) -> None:
    response = client.put("/analysis-settings", headers=admin, json={"waves": {"beam_width": 150}})
    assert response.status_code == 200
    assert analysis_store.overrides == {"waves": {"beam_width": 150}}
    bad = client.put("/analysis-settings", headers=admin, json={"risk": {"max_leverage": 3}})
    assert bad.status_code == 422


# Members ----------------------------------------------------------------------------------------


def test_admin_invites_a_trader_with_a_one_time_password(
    client: TestClient, admin: Headers, members: MemoryMemberStore, auth_admin: FakeAuthAdmin
) -> None:
    response = client.post(
        "/admin/users", headers=admin, json={"email": "new@example.com", "display_name": "New"}
    )
    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "trader"
    assert body["must_change_password"] is True
    assert len(body["temporary_password"]) >= 20

    member = members.get(UUID(body["user_id"]))
    assert member is not None
    assert member.email == "new@example.com"
    assert auth_admin.accounts[member.user_id].password == body["temporary_password"]
    listed = client.get("/admin/users", headers=admin).json()
    assert [m["email"] for m in listed] == [
        "owner@example.com",
        "friend@example.com",
        "new@example.com",
    ]
    assert all("temporary_password" not in m for m in listed)


def test_inviting_an_existing_email_is_a_conflict(client: TestClient, admin: Headers) -> None:
    response = client.post("/admin/users", headers=admin, json={"email": "friend@example.com"})
    assert response.status_code == 409


def test_invite_needs_a_valid_email(client: TestClient, admin: Headers) -> None:
    assert client.post("/admin/users", headers=admin, json={"email": "nope"}).status_code == 422


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/admin/users", None),
        ("POST", "/admin/users", {"email": "x@example.com"}),
        ("DELETE", f"/admin/users/{ADMIN_ID}", None),
        ("POST", f"/admin/users/{ADMIN_ID}/reset", None),
    ],
)
def test_traders_cannot_manage_members(
    client: TestClient,
    trader: Headers,
    members: MemoryMemberStore,
    method: str,
    path: str,
    body: object,
) -> None:
    response = client.request(method, path, headers=trader, json=body)
    assert response.status_code == 403
    assert len(members.list()) == 2


def test_admin_removes_a_member(
    client: TestClient, admin: Headers, trader: Headers, members: MemoryMemberStore
) -> None:
    # The fake deletes only the membership; supabase/tests/users_test.sql checks that Postgres
    # cascades the removal to every personal table.
    assert client.delete(f"/admin/users/{TRADER_ID}", headers=admin).status_code == 204
    assert members.get(TRADER_ID) is None
    assert client.get("/settings", headers=trader).status_code == 403


def test_admin_resets_a_locked_out_member_without_losing_their_data(
    client: TestClient,
    admin: Headers,
    trader: Headers,
    members: MemoryMemberStore,
    auth_admin: FakeAuthAdmin,
    user_store: MemoryUserSettingsStore,
) -> None:
    client.put("/settings", headers=trader, json={"risk": {"max_leverage": 4}})
    response = client.post(f"/admin/users/{TRADER_ID}/reset", headers=admin)
    assert response.status_code == 200
    password = response.json()["temporary_password"]
    assert auth_admin.accounts[TRADER_ID].password == password
    assert TRADER_ID in auth_admin.factors_removed
    member = members.get(TRADER_ID)
    assert member is not None
    assert member.must_change_password is True
    assert client.get("/settings", headers=trader).status_code == 401
    # Every session is signed out: the trader's old token is refused outright.
    assert client.post("/me/password-changed", headers=trader).status_code == 401
    assert user_store.overrides[TRADER_ID] == {"risk": {"max_leverage": 4.0}}


def test_admin_cannot_reset_their_own_sign_in(client: TestClient, admin: Headers) -> None:
    assert client.post(f"/admin/users/{ADMIN_ID}/reset", headers=admin).status_code == 409


def test_admins_are_reset_or_removed_only_from_the_command_line(
    client: TestClient, admin: Headers, members: MemoryMemberStore, accounts: Accounts
) -> None:
    other = uuid4()
    accounts[other] = Account("admin2@example.com", "own password")
    members.add(Member(other, "admin", must_change_password=False, email="admin2@example.com"))
    for response in (
        client.post(f"/admin/users/{other}/reset", headers=admin),
        client.delete(f"/admin/users/{other}", headers=admin),
    ):
        assert response.status_code == 409
        assert "swellchart-admin" in response.json()["detail"]
    assert members.get(other) is not None


def test_unknown_member_cannot_be_reset_or_removed(client: TestClient, admin: Headers) -> None:
    assert client.post(f"/admin/users/{uuid4()}/reset", headers=admin).status_code == 409
    assert client.delete(f"/admin/users/{uuid4()}", headers=admin).status_code == 409


def test_admin_cannot_remove_their_own_account(
    client: TestClient, admin: Headers, members: MemoryMemberStore
) -> None:
    response = client.delete(f"/admin/users/{ADMIN_ID}", headers=admin)
    assert response.status_code == 409
    assert members.get(ADMIN_ID) is not None


def test_an_unhandled_error_is_readable_across_origins(client: TestClient) -> None:
    app = client.app
    assert isinstance(app, FastAPI)

    @app.get("/broken")
    def broken() -> None:
        raise RuntimeError("boom")

    origin = "http://localhost:5173"
    with TestClient(app, raise_server_exceptions=False) as browser:
        response = browser.get("/broken", headers={"Origin": origin})
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == origin
    assert response.json() == {"detail": "Internal Server Error"}
    # Still raised to the server, which logs it.
    with pytest.raises(RuntimeError, match="boom"):
        client.get("/broken")


def test_a_newer_versions_view_and_seen_keys_do_not_break_the_settings(
    client: TestClient, trader: Headers, user_store: MemoryUserSettingsStore
) -> None:
    user_store.overrides[TRADER_ID] = {
        "risk": {"max_leverage": 4},
        "display": {"view": "expert", "seen": ["tour", "screen-of-tomorrow"]},
    }
    body = client.get("/settings", headers=trader).json()
    assert body["risk"]["max_leverage"] == 4
    assert (body["display"]["view"], body["display"]["seen"]) == (None, ["tour"])

    # A change may still not name them.
    for display in ({"view": "expert"}, {"seen": ["screen-of-tomorrow"]}):
        assert client.put("/settings", headers=trader, json={"display": display}).status_code == 422

    response = client.put("/settings", headers=trader, json={"risk": {"fee_per_side": 0.0004}})
    assert response.status_code == 200
    assert user_store.overrides[TRADER_ID] == {
        "risk": {"max_leverage": 4.0, "fee_per_side": 0.0004},
        "display": {"seen": ["tour"]},
    }
