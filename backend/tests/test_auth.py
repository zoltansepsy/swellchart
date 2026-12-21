from __future__ import annotations

import uuid
from collections.abc import Callable

import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from swellchart.env import Env
from swellchart.users import Member
from tests.conftest import TRADER_ID, Account, Accounts, MemoryMemberStore


def _get(client: TestClient, token: str | None) -> int:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.get("/settings", headers=headers).status_code


def test_missing_token_is_rejected(client: TestClient) -> None:
    assert _get(client, None) == 401


def test_members_with_totp_are_accepted(client: TestClient, make_token: Callable[..., str]) -> None:
    assert _get(client, make_token()) == 200
    assert _get(client, make_token(sub=TRADER_ID)) == 200


def test_signed_in_user_who_is_not_a_member_is_forbidden(
    client: TestClient, make_token: Callable[..., str]
) -> None:
    # A valid Supabase session is not enough: only invited users get in.
    response = client.get(
        "/me", headers={"Authorization": f"Bearer {make_token(sub=uuid.uuid4())}"}
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "This account has no access to Swellchart"


def test_session_without_totp_is_forbidden(
    client: TestClient, make_token: Callable[..., str]
) -> None:
    assert _get(client, make_token(aal="aal1")) == 403


def test_token_signed_by_another_key_is_rejected(
    client: TestClient, make_token: Callable[..., str]
) -> None:
    assert _get(client, make_token(key=ec.generate_private_key(ec.SECP256R1()))) == 401


def test_expired_token_is_rejected(client: TestClient, make_token: Callable[..., str]) -> None:
    assert _get(client, make_token(exp=1)) == 401


def test_wrong_issuer_is_rejected(client: TestClient, make_token: Callable[..., str]) -> None:
    assert _get(client, make_token(iss="https://elsewhere.test/auth/v1")) == 401


def test_hs256_token_is_rejected_without_a_secret(client: TestClient) -> None:
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "aud": "authenticated", "exp": 9_999_999_999},
        "guessable-secret-of-at-least-32-bytes",
        algorithm="HS256",
    )
    assert _get(client, token) == 401


def test_unsigned_token_is_rejected(client: TestClient) -> None:
    token = jwt.encode({"sub": "x", "aud": "authenticated"}, "", algorithm="none")
    assert _get(client, token) == 401


def test_issuer_can_differ_from_the_url_used_to_reach_supabase(
    client: TestClient, make_token: Callable[..., str], env: Env
) -> None:
    # Docker Compose: the API reaches Supabase at host.docker.internal, tokens name 127.0.0.1.
    env.supabase_url = "http://host.docker.internal:54321"
    env.supabase_jwt_issuer = "http://127.0.0.1:54321/auth/v1"
    assert _get(client, make_token(iss="http://127.0.0.1:54321/auth/v1")) == 200
    assert _get(client, make_token()) == 401


def test_one_time_password_must_be_replaced_before_anything_but_me(
    client: TestClient,
    make_token: Callable[..., str],
    members: MemoryMemberStore,
    accounts: Accounts,
) -> None:
    new_id = uuid.uuid4()
    accounts[new_id] = Account("new@example.com", "one-time password")
    members.add(Member(new_id, "trader", email="new@example.com"))
    headers = {"Authorization": f"Bearer {make_token(sub=new_id)}"}

    me = client.get("/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["must_change_password"] is True
    blocked = client.get("/settings", headers=headers)
    assert blocked.status_code == 403
    assert blocked.json()["detail"] == "Set a new password first"
    assert client.get("/analysis-settings", headers=headers).status_code == 403
    assert client.get("/plans", headers=headers).status_code == 403

    # Claiming a change without making one does not unlock the account.
    skipped = client.post("/me/password-changed", headers=headers)
    assert skipped.status_code == 409
    assert client.get("/settings", headers=headers).status_code == 403

    accounts[new_id].password = "the user's own long password"  # supabase.auth.updateUser
    assert client.post("/me/password-changed", headers=headers).status_code == 204
    assert client.get("/me", headers=headers).json()["must_change_password"] is False
    assert client.get("/settings", headers=headers).status_code == 200


def test_token_without_a_session_is_rejected(
    client: TestClient, make_token: Callable[..., str]
) -> None:
    assert _get(client, make_token(session_id=uuid.uuid4())) == 401
    assert _get(client, make_token(session_id="not-a-uuid")) == 401


def test_token_from_before_a_reset_stays_dead_after_the_member_unlocks_again(
    client: TestClient,
    make_token: Callable[..., str],
    admin: dict[str, str],
    accounts: Accounts,
) -> None:
    stolen = {"Authorization": f"Bearer {make_token(sub=TRADER_ID)}"}
    assert client.get("/settings", headers=stolen).status_code == 200

    assert client.post(f"/admin/users/{TRADER_ID}/reset", headers=admin).status_code == 200
    assert client.get("/settings", headers=stolen).status_code == 401

    # The trader signs in with the new one-time password and replaces it.
    fresh = {"Authorization": f"Bearer {make_token(sub=TRADER_ID)}"}
    accounts[TRADER_ID].password = "the trader's new own password"
    assert client.post("/me/password-changed", headers=fresh).status_code == 204
    assert client.get("/settings", headers=fresh).status_code == 200
    assert client.get("/settings", headers=stolen).status_code == 401


def test_new_admin_cannot_manage_members_before_replacing_the_one_time_password(
    client: TestClient,
    make_token: Callable[..., str],
    members: MemoryMemberStore,
    accounts: Accounts,
) -> None:
    new_id = uuid.uuid4()
    accounts[new_id] = Account("admin2@example.com", "one-time password")
    members.add(Member(new_id, "admin", email="admin2@example.com"))
    headers = {"Authorization": f"Bearer {make_token(sub=new_id)}"}
    assert client.get("/admin/users", headers=headers).status_code == 403


def test_me_still_needs_totp(client: TestClient, make_token: Callable[..., str]) -> None:
    headers = {"Authorization": f"Bearer {make_token(aal='aal1')}"}
    assert client.get("/me", headers=headers).status_code == 403
    assert client.post("/me/password-changed", headers=headers).status_code == 403
