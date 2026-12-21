from __future__ import annotations

import uuid
from collections.abc import Callable

import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from swellchart.env import Env


def _get(client: TestClient, token: str | None) -> int:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.get("/settings", headers=headers).status_code


def test_missing_token_is_rejected(client: TestClient) -> None:
    assert _get(client, None) == 401


def test_owner_with_totp_is_accepted(client: TestClient, make_token: Callable[..., str]) -> None:
    assert _get(client, make_token()) == 200


def test_other_user_is_forbidden(client: TestClient, make_token: Callable[..., str]) -> None:
    assert _get(client, make_token(sub=uuid.uuid4())) == 403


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
