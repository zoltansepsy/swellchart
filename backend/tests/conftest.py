from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from swellchart.api import auth
from swellchart.api.app import create_app
from swellchart.db import get_settings_store
from swellchart.env import Env, get_env

SUPABASE_URL = "https://project.supabase.test"
OWNER_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
SIGNING_KEY = ec.generate_private_key(ec.SECP256R1())


class FakeSigningKey:
    key = SIGNING_KEY.public_key()


class FakeJwksClient:
    def get_signing_key_from_jwt(self, token: str) -> FakeSigningKey:
        return FakeSigningKey()


class MemorySettingsStore:
    def __init__(self) -> None:
        self.overrides: dict[str, Any] = {}

    def load_overrides(self) -> dict[str, Any]:
        return dict(self.overrides)

    def save_overrides(self, overrides: dict[str, Any]) -> None:
        self.overrides = overrides


@pytest.fixture
def env() -> Env:
    return Env(_env_file=None, supabase_url=SUPABASE_URL, owner_user_id=OWNER_ID)


@pytest.fixture
def make_token() -> Callable[..., str]:
    def _make(
        sub: uuid.UUID = OWNER_ID, aal: str = "aal2", key: Any = SIGNING_KEY, **claims: Any
    ) -> str:
        payload = {
            "sub": str(sub),
            "aud": "authenticated",
            "iss": f"{SUPABASE_URL}/auth/v1",
            "exp": int(time.time()) + 300,
            "aal": aal,
            **claims,
        }
        return jwt.encode(payload, key, algorithm="ES256", headers={"kid": "test"})

    return _make


@pytest.fixture
def store() -> MemorySettingsStore:
    return MemorySettingsStore()


@pytest.fixture
def client(
    env: Env, store: MemorySettingsStore, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setattr(auth, "_jwks_client", lambda url: FakeJwksClient())
    app = create_app()
    app.dependency_overrides[get_env] = lambda: env
    app.dependency_overrides[get_settings_store] = lambda: store
    with TestClient(app) as test_client:
        yield test_client
