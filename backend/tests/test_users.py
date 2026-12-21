from __future__ import annotations

import pytest

from swellchart import admin_cli
from swellchart.users import Member, UserError, invite, remove
from tests.conftest import ADMIN_ID, TRADER_ID, FakeAuthAdmin, MemoryMemberStore


class BrokenMemberStore(MemoryMemberStore):
    def add(self, member: Member) -> None:
        raise RuntimeError("database is down")


def test_failed_invite_leaves_no_sign_in_account_behind() -> None:
    members = BrokenMemberStore()
    auth_admin = FakeAuthAdmin(members)
    with pytest.raises(RuntimeError):
        invite("new@example.com", "trader", None, auth_admin, members)
    assert auth_admin.accounts == {}


def test_one_time_passwords_differ(members: MemoryMemberStore, auth_admin: FakeAuthAdmin) -> None:
    first = invite("a@example.com", "trader", None, auth_admin, members)
    second = invite("b@example.com", "trader", None, auth_admin, members)
    assert first.temporary_password != second.temporary_password


def test_nobody_removes_their_own_account(auth_admin: FakeAuthAdmin) -> None:
    with pytest.raises(UserError):
        remove(ADMIN_ID, ADMIN_ID, auth_admin)


def test_admin_command_invites_lists_and_removes(
    members: MemoryMemberStore,
    auth_admin: FakeAuthAdmin,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(admin_cli, "PostgresMemberStore", lambda: members)
    monkeypatch.setattr(admin_cli, "SupabaseAuthAdmin", lambda env: auth_admin)

    assert admin_cli.main(["invite", "new@example.com", "--admin", "--name", "New"]) == 0
    out = capsys.readouterr().out
    created = next(m for m in members.list() if m.email == "new@example.com")
    assert created.role == "admin"
    assert created.display_name == "New"
    assert auth_admin.accounts[created.user_id][1] in out

    assert admin_cli.main(["list"]) == 0
    listed = capsys.readouterr().out
    assert "new@example.com  (has not set a password yet)" in listed
    assert str(TRADER_ID) in listed

    # The command line is how a locked-out admin recovers their own account.
    assert admin_cli.main(["reset", str(ADMIN_ID)]) == 0
    assert auth_admin.accounts[ADMIN_ID][1] in capsys.readouterr().out
    admin_member = members.get(ADMIN_ID)
    assert admin_member is not None
    assert admin_member.must_change_password is True

    assert admin_cli.main(["remove", str(TRADER_ID)]) == 0
    assert members.get(TRADER_ID) is None
    assert admin_cli.main(["remove", str(TRADER_ID)]) == 1
    assert "No such user" in capsys.readouterr().err
