"""Members and invitations (spec: Users and access).

Swellchart serves a small invite-only group. Supabase sign-ups are disabled: an admin creates each
account with a one-time password and passes it on privately. On first sign-in the new user sets
their own password and enrolls TOTP; until then the API answers only /me.

The API's admin endpoints and the `swellchart-admin` command both use `invite` and `remove`.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

import httpx

from swellchart.env import Env

Role = Literal["admin", "trader"]


@dataclass(frozen=True, slots=True)
class Member:
    user_id: UUID
    role: Role
    display_name: str | None = None
    must_change_password: bool = True
    email: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


class MemberStore(Protocol):
    def get(self, user_id: UUID) -> Member | None: ...

    def list(self) -> list[Member]: ...

    def add(self, member: Member) -> None: ...

    def password_changed(self, user_id: UUID) -> None: ...

    def require_password_change(self, user_id: UUID) -> None: ...


class AuthAdmin(Protocol):
    """Supabase Auth's admin API: creates, resets and deletes sign-in accounts."""

    def create_user(self, email: str, password: str) -> UUID: ...

    def reset_sign_in(self, user_id: UUID, password: str) -> None:
        """Set a new password and remove every TOTP factor, so the user enrolls again."""
        ...

    def delete_user(self, user_id: UUID) -> None: ...


class UserError(Exception):
    """A request about members that cannot be carried out, with a reason fit to show."""


@dataclass(frozen=True, slots=True)
class Invitation:
    member: Member
    # Shown once to the admin, who passes it on privately. Never stored or logged.
    temporary_password: str


def _one_time_password() -> str:
    # 24 URL-safe characters (144 bits); Supabase's minimum length is 12.
    return secrets.token_urlsafe(18)


def invite(
    email: str,
    role: Role,
    display_name: str | None,
    auth_admin: AuthAdmin,
    members: MemberStore,
) -> Invitation:
    password = _one_time_password()
    user_id = auth_admin.create_user(email, password)
    member = Member(
        user_id=user_id,
        role=role,
        display_name=display_name,
        must_change_password=True,
        email=email,
    )
    try:
        members.add(member)
    except Exception:
        # Do not leave a sign-in account without a membership behind.
        auth_admin.delete_user(user_id)
        raise
    return Invitation(member=member, temporary_password=password)


def reset_sign_in(
    user_id: UUID, acting_user_id: UUID | None, auth_admin: AuthAdmin, members: MemberStore
) -> str:
    """For a member who lost their password or authenticator. Keeps all their data.

    Returns a new one-time password; the member signs in with it, enrolls TOTP again and chooses a
    new password. The `swellchart-admin` command passes no acting user, so an admin who is locked
    out can recover their own account from a terminal.
    """
    if acting_user_id is not None and user_id == acting_user_id:
        raise UserError("Change your own password in the app; a reset is for other members")
    if members.get(user_id) is None:
        raise UserError("No such member")
    password = _one_time_password()
    auth_admin.reset_sign_in(user_id, password)
    members.require_password_change(user_id)
    return password


def remove(user_id: UUID, acting_user_id: UUID | None, auth_admin: AuthAdmin) -> None:
    """Delete the account. Every personal row cascades from it: settings, plans, journal, alerts."""
    if acting_user_id is not None and user_id == acting_user_id:
        raise UserError("You cannot remove your own account")
    auth_admin.delete_user(user_id)


class SupabaseAuthAdmin:
    """Calls Supabase Auth's admin endpoints with the service role key (server side only)."""

    def __init__(self, env: Env) -> None:
        if env.supabase_url is None or env.supabase_service_role_key is None:
            raise UserError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required")
        key = env.supabase_service_role_key.get_secret_value()
        self._client = httpx.Client(
            base_url=f"{env.supabase_url.rstrip('/')}/auth/v1",
            headers={"apikey": key, "Authorization": f"Bearer {key}"},
            timeout=15,
        )

    def create_user(self, email: str, password: str) -> UUID:
        response = self._client.post(
            "/admin/users", json={"email": email, "password": password, "email_confirm": True}
        )
        if response.status_code == 422:
            raise UserError(f"Supabase refused the account: {response.json().get('msg', '')}")
        response.raise_for_status()
        return UUID(response.json()["id"])

    def reset_sign_in(self, user_id: UUID, password: str) -> None:
        response = self._client.put(f"/admin/users/{user_id}", json={"password": password})
        if response.status_code == 404:
            raise UserError("No such user")
        response.raise_for_status()
        factors = self._client.get(f"/admin/users/{user_id}/factors")
        factors.raise_for_status()
        for factor in factors.json():
            self._client.delete(f"/admin/users/{user_id}/factors/{factor['id']}").raise_for_status()

    def delete_user(self, user_id: UUID) -> None:
        response = self._client.delete(f"/admin/users/{user_id}")
        if response.status_code == 404:
            raise UserError("No such user")
        response.raise_for_status()
