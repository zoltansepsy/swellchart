from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from websockets.sync.client import reconnect

from swellchart.account.hosts import Host
from swellchart.account.store import get_account_store
from swellchart.api import auth
from swellchart.api.app import create_app
from swellchart.api.calibrated import get_calibrator
from swellchart.api.routes import get_auth_admin
from swellchart.api.sizing import get_perp_facts
from swellchart.calibration.serve import NO_CALIBRATION
from swellchart.data.perps import PerpFacts
from swellchart.db import get_analysis_settings_store, get_member_store, get_user_settings_store
from swellchart.env import Env, get_env
from swellchart.users import Member, UserError
from tests.account_fakes import MemoryAccountStore

SUPABASE_URL = "https://project.supabase.test"
ADMIN_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
TRADER_ID = uuid.UUID("22222222-2222-4222-8222-222222222222")
SIGNING_KEY = ec.generate_private_key(ec.SECP256R1())

Headers = dict[str, str]


class FakeSigningKey:
    key = SIGNING_KEY.public_key()


class FakeJwksClient:
    def get_signing_key_from_jwt(self, token: str) -> FakeSigningKey:
        return FakeSigningKey()


class MemoryAnalysisSettingsStore:
    def __init__(self) -> None:
        self.overrides: dict[str, Any] = {}

    def load_overrides(self) -> dict[str, Any]:
        return dict(self.overrides)

    def save_overrides(self, overrides: dict[str, Any]) -> None:
        self.overrides = overrides

    def change_overrides(self, change: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        self.overrides = change(dict(self.overrides))


class MemoryUserSettingsStore:
    def __init__(self) -> None:
        self.overrides: dict[uuid.UUID, dict[str, Any]] = {}

    def load_overrides(self, user_id: uuid.UUID) -> dict[str, Any]:
        return dict(self.overrides.get(user_id, {}))

    def change_overrides(
        self, user_id: uuid.UUID, change: Callable[[dict[str, Any]], dict[str, Any]]
    ) -> None:
        self.overrides[user_id] = change(self.load_overrides(user_id))


@dataclass
class Account:
    """A Supabase Auth user, as the fakes below share it."""

    email: str
    password: str


Accounts = dict[uuid.UUID, Account]


class MemoryMemberStore:
    """Like PostgresMemberStore: remembers the one-time password an account had when it was added
    or reset, and clears must_change_password only once the account's password differs."""

    def __init__(self, accounts: Accounts, *members: Member) -> None:
        self.accounts = accounts
        self.members = {m.user_id: m for m in members}
        self.one_time: dict[uuid.UUID, str | None] = {}
        # Supabase sessions that exist, by session id: the user each belongs to.
        self.sessions: dict[uuid.UUID, uuid.UUID] = {}

    def get(self, user_id: uuid.UUID) -> Member | None:
        return self.members.get(user_id)

    def list(self) -> list[Member]:
        return list(self.members.values())

    def add(self, member: Member) -> None:
        if member.user_id not in self.accounts:
            raise RuntimeError(f"No Supabase user {member.user_id}")
        if member.user_id in self.members:
            raise RuntimeError("duplicate member")
        self.members[member.user_id] = member
        self.one_time[member.user_id] = self.accounts[member.user_id].password

    def password_changed(self, user_id: uuid.UUID) -> bool:
        if self.accounts[user_id].password == self.one_time.get(user_id):
            return False
        self.members[user_id] = replace(self.members[user_id], must_change_password=False)
        self.one_time[user_id] = None
        return True

    def require_password_change(self, user_id: uuid.UUID) -> None:
        self.members[user_id] = replace(self.members[user_id], must_change_password=True)
        self.one_time[user_id] = self.accounts[user_id].password

    def session_active(self, user_id: uuid.UUID, session_id: uuid.UUID) -> bool:
        return self.sessions.get(session_id) == user_id

    def sign_out_everywhere(self, user_id: uuid.UUID) -> None:
        self.sessions = {s: u for s, u in self.sessions.items() if u != user_id}


class FakeAuthAdmin:
    """Stands in for Supabase Auth. Deleting an account also deletes its membership (cascade)."""

    def __init__(self, accounts: Accounts, members: MemoryMemberStore) -> None:
        self.accounts = accounts
        self.members = members
        self.factors_removed: set[uuid.UUID] = set()

    def create_user(self, email: str, password: str) -> uuid.UUID:
        if any(a.email == email for a in self.accounts.values()):
            raise UserError("A user with this email address has already been registered")
        user_id = uuid.uuid4()
        self.accounts[user_id] = Account(email, password)
        return user_id

    def reset_sign_in(self, user_id: uuid.UUID, password: str) -> None:
        if user_id not in self.accounts:
            raise UserError("No such user")
        self.accounts[user_id].password = password
        self.factors_removed.add(user_id)
        self.members.sign_out_everywhere(user_id)  # as Supabase does when an admin sets a password

    def delete_user(self, user_id: uuid.UUID) -> None:
        if self.accounts.pop(user_id, None) is None:
            raise UserError("No such user")
        self.members.members.pop(user_id, None)
        self.members.sign_out_everywhere(user_id)


@pytest.fixture(autouse=True)
def no_real_telegram(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test can reach Telegram: the API base cannot resolve."""
    monkeypatch.setattr("swellchart.alerts.telegram.API_BASE", "http://telegram.invalid")


@pytest.fixture(autouse=True)
def no_real_bybit(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test can reach Bybit with an account key: the hosts cannot resolve, and the websocket
    library opens no socket beyond this machine."""
    nowhere = Host(rest="bybit.invalid", stream="bybit.invalid")
    monkeypatch.setattr("swellchart.account.client.HOST", nowhere)
    monkeypatch.setattr("swellchart.account.route.HOST", nowhere)
    monkeypatch.setattr("swellchart.account.stream.HOST", nowhere)
    open_socket = reconnect.open_socket

    def local_only(connector: reconnect, deadline: Any) -> Any:
        if connector.ws_uri.host not in ("127.0.0.1", "bybit.invalid"):
            raise AssertionError("a test tried to open a websocket beyond this machine")
        return open_socket(connector, deadline)

    monkeypatch.setattr(reconnect, "open_socket", local_only)


@pytest.fixture
def env() -> Env:
    return Env(_env_file=None, supabase_url=SUPABASE_URL)


@pytest.fixture
def make_token(members: MemoryMemberStore) -> Callable[..., str]:
    """A signed access token. Each call starts a new Supabase session for `sub`, unless a
    `session_id` is given: then the session exists only if the test created it."""

    def _make(
        sub: uuid.UUID = ADMIN_ID,
        aal: str = "aal2",
        key: Any = SIGNING_KEY,
        session_id: uuid.UUID | None = None,
        **claims: Any,
    ) -> str:
        if session_id is None:
            session_id = uuid.uuid4()
            members.sessions[session_id] = sub
        payload = {
            "sub": str(sub),
            "aud": "authenticated",
            "iss": f"{SUPABASE_URL}/auth/v1",
            "exp": int(time.time()) + 300,
            "aal": aal,
            "session_id": str(session_id),
            **claims,
        }
        return jwt.encode(payload, key, algorithm="ES256", headers={"kid": "test"})

    return _make


@pytest.fixture
def headers_for(make_token: Callable[..., str]) -> Callable[[uuid.UUID], Headers]:
    return lambda user_id: {"Authorization": f"Bearer {make_token(sub=user_id)}"}


@pytest.fixture
def admin(headers_for: Callable[[uuid.UUID], Headers]) -> Headers:
    """The owner: an admin who has set their own password."""
    return headers_for(ADMIN_ID)


@pytest.fixture
def trader(headers_for: Callable[[uuid.UUID], Headers]) -> Headers:
    """An invited friend who has set their own password."""
    return headers_for(TRADER_ID)


@pytest.fixture
def accounts() -> Accounts:
    return {
        ADMIN_ID: Account("owner@example.com", "the owner's own password"),
        TRADER_ID: Account("friend@example.com", "the friend's own password"),
    }


@pytest.fixture
def members(accounts: Accounts) -> MemoryMemberStore:
    return MemoryMemberStore(
        accounts,
        Member(ADMIN_ID, "admin", "Owner", must_change_password=False, email="owner@example.com"),
        Member(
            TRADER_ID, "trader", "Friend", must_change_password=False, email="friend@example.com"
        ),
    )


@pytest.fixture
def auth_admin(accounts: Accounts, members: MemoryMemberStore) -> FakeAuthAdmin:
    return FakeAuthAdmin(accounts, members)


@pytest.fixture
def analysis_store() -> MemoryAnalysisSettingsStore:
    return MemoryAnalysisSettingsStore()


@pytest.fixture
def user_store() -> MemoryUserSettingsStore:
    return MemoryUserSettingsStore()


@pytest.fixture
def account_store() -> MemoryAccountStore:
    return MemoryAccountStore()


@pytest.fixture
def client(
    env: Env,
    members: MemoryMemberStore,
    auth_admin: FakeAuthAdmin,
    analysis_store: MemoryAnalysisSettingsStore,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    monkeypatch.setattr(auth, "_jwks_client", lambda url: FakeJwksClient())
    app = create_app()
    app.dependency_overrides[get_env] = lambda: env
    app.dependency_overrides[get_member_store] = lambda: members
    app.dependency_overrides[get_auth_admin] = lambda: auth_admin
    app.dependency_overrides[get_analysis_settings_store] = lambda: analysis_store
    app.dependency_overrides[get_user_settings_store] = lambda: user_store
    app.dependency_overrides[get_perp_facts] = lambda: PerpFacts((), None)
    app.dependency_overrides[get_calibrator] = lambda: NO_CALIBRATION
    app.dependency_overrides[get_account_store] = lambda: account_store
    with TestClient(app) as test_client:
        yield test_client
