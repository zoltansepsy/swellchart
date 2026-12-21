from __future__ import annotations

import json
import string
from collections.abc import Callable
from uuid import UUID, uuid4

import httpx
import pytest

from swellchart import admin_cli, users
from swellchart.env import Env
from swellchart.users import Member, SupabaseAuthAdmin, UserError, invite, remove
from tests.conftest import (
    ADMIN_ID,
    SUPABASE_URL,
    TRADER_ID,
    Account,
    Accounts,
    FakeAuthAdmin,
    MemoryMemberStore,
)


class BrokenMemberStore(MemoryMemberStore):
    def add(self, member: Member) -> None:
        raise RuntimeError("database is down")


def test_failed_invite_leaves_no_sign_in_account_behind() -> None:
    accounts: Accounts = {}
    members = BrokenMemberStore(accounts)
    auth_admin = FakeAuthAdmin(accounts, members)
    with pytest.raises(RuntimeError):
        invite("new@example.com", "trader", None, auth_admin, members)
    assert accounts == {}


def test_one_time_passwords_differ_and_pass_strict_password_rules(
    members: MemoryMemberStore, auth_admin: FakeAuthAdmin
) -> None:
    first = invite("a@example.com", "trader", None, auth_admin, members)
    second = invite("b@example.com", "trader", None, auth_admin, members)
    assert first.temporary_password != second.temporary_password
    for _ in range(200):
        password = users._one_time_password()
        assert len(password) == 24
        for chars in (string.ascii_lowercase, string.ascii_uppercase, string.digits, "-_"):
            assert any(c in chars for c in password)


def test_nobody_removes_their_own_account(
    members: MemoryMemberStore, auth_admin: FakeAuthAdmin
) -> None:
    with pytest.raises(UserError):
        remove(ADMIN_ID, ADMIN_ID, auth_admin, members)


def test_admin_command_invites_lists_resets_and_removes(
    members: MemoryMemberStore,
    auth_admin: FakeAuthAdmin,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    auth_admin.close = lambda: None  # type: ignore[attr-defined]
    monkeypatch.setattr(admin_cli, "PostgresMemberStore", lambda: members)
    monkeypatch.setattr(admin_cli, "SupabaseAuthAdmin", lambda env: auth_admin)

    assert admin_cli.main(["invite", "new@example.com", "--admin", "--name", "New"]) == 0
    out = capsys.readouterr().out
    created = next(m for m in members.list() if m.email == "new@example.com")
    assert created.role == "admin"
    assert created.display_name == "New"
    assert auth_admin.accounts[created.user_id].password in out

    assert admin_cli.main(["list"]) == 0
    listed = capsys.readouterr().out
    assert "new@example.com  (has not set a password yet)" in listed
    assert str(TRADER_ID) in listed

    # The command line is how a locked-out admin recovers, so it may reset an admin.
    assert admin_cli.main(["reset", str(ADMIN_ID)]) == 0
    assert auth_admin.accounts[ADMIN_ID].password in capsys.readouterr().out
    admin_member = members.get(ADMIN_ID)
    assert admin_member is not None
    assert admin_member.must_change_password is True

    assert admin_cli.main(["remove", str(TRADER_ID)]) == 0
    assert members.get(TRADER_ID) is None
    assert admin_cli.main(["remove", str(TRADER_ID)]) == 1
    assert "No such user" in capsys.readouterr().err


def test_command_line_removes_a_sign_in_account_left_without_membership(
    members: MemoryMemberStore,
    auth_admin: FakeAuthAdmin,
    accounts: Accounts,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auth_admin.close = lambda: None  # type: ignore[attr-defined]
    monkeypatch.setattr(admin_cli, "PostgresMemberStore", lambda: members)
    monkeypatch.setattr(admin_cli, "SupabaseAuthAdmin", lambda env: auth_admin)
    orphan = uuid4()
    accounts[orphan] = Account("orphan@example.com", "x")
    assert admin_cli.main(["remove", str(orphan)]) == 0
    assert orphan not in accounts


# SupabaseAuthAdmin against a recorded Supabase Auth -----------------------------------------------

Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler) -> SupabaseAuthAdmin:
    env = Env(_env_file=None, supabase_url=SUPABASE_URL, supabase_service_role_key="service-key")
    return SupabaseAuthAdmin(env, transport=httpx.MockTransport(handler))


def test_create_user_confirms_the_email_and_sends_the_service_key() -> None:
    seen: list[httpx.Request] = []
    new_id = uuid4()

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": str(new_id)})

    assert _client(handler).create_user("a@example.com", "pw") == new_id
    (request,) = seen
    assert (request.method, str(request.url)) == (
        "POST",
        f"{SUPABASE_URL}/auth/v1/admin/users",
    )
    assert json.loads(request.content) == {
        "email": "a@example.com",
        "password": "pw",
        "email_confirm": True,
    }
    assert request.headers["apikey"] == "service-key"
    assert request.headers["authorization"] == "Bearer service-key"


def test_create_user_reports_why_supabase_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"code": "email_exists", "msg": "Already registered"})

    with pytest.raises(UserError, match="Already registered"):
        _client(handler).create_user("a@example.com", "pw")


def test_reset_sets_the_password_and_removes_every_factor() -> None:
    user_id = uuid4()
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "GET":
            return httpx.Response(200, json=[{"id": "f1"}, {"id": "f2"}])
        return httpx.Response(200, json={})

    _client(handler).reset_sign_in(user_id, "new-pw")
    base = f"/auth/v1/admin/users/{user_id}"
    assert calls == [
        ("PUT", base),
        ("GET", f"{base}/factors"),
        ("DELETE", f"{base}/factors/f1"),
        ("DELETE", f"{base}/factors/f2"),
    ]


@pytest.mark.parametrize(
    ("status", "message"), [(404, "No such user"), (422, "refused the new password")]
)
def test_reset_maps_supabase_errors(status: int, message: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"msg": "Password is too weak"})

    with pytest.raises(UserError, match=message):
        _client(handler).reset_sign_in(UUID(int=1), "pw")


def test_delete_user_is_a_hard_delete_and_maps_404() -> None:
    calls: list[tuple[str, str, bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.content))
        return httpx.Response(404 if len(calls) > 1 else 200, json={})

    client = _client(handler)
    client.delete_user(UUID(int=1))
    assert calls[0][:2] == ("DELETE", f"/auth/v1/admin/users/{UUID(int=1)}")
    assert calls[0][2] == b""  # no should_soft_delete: personal data must cascade away
    with pytest.raises(UserError, match="No such user"):
        client.delete_user(UUID(int=1))
