"""Members and invitations (spec: Users and access).

Swellchart serves a small invite-only group. Supabase sign-ups are disabled: an admin creates each
account with a one-time password and passes it on privately. On first sign-in the new user enrolls
TOTP and sets their own password; until then the API answers only /me and the call that confirms
the new password, which checks that the password really changed.

Admins can be reset or removed only from the `swellchart-admin` command, which needs the production
environment, so one admin cannot take over another through the app.

The API's admin endpoints and the `swellchart-admin` command both use `invite` and `remove`.
"""

from __future__ import annotations

import secrets
import string
from dataclasses import dataclass
from datetime import datetime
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
    # When the membership was made. Set by the database; None for a member not stored yet.
    member_since: datetime | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


class MemberStore(Protocol):
    def get(self, user_id: UUID) -> Member | None: ...

    def list(self) -> list[Member]: ...

    def add(self, member: Member) -> None: ...

    def password_changed(self, user_id: UUID) -> bool:
        """Clear must_change_password if the password differs from the one-time password.

        Returns False, changing nothing, while the one-time password is still the password.
        """
        ...

    def require_password_change(self, user_id: UUID) -> None:
        """Called right after a reset: remembers the new one-time password's hash."""
        ...

    def session_active(self, user_id: UUID, session_id: UUID) -> bool:
        """Whether a Supabase session still exists. A reset or sign-out deletes sessions, and the
        API must refuse their access tokens at once, not when they expire."""
        ...


class AuthAdmin(Protocol):
    """Supabase Auth's admin API: creates, resets and deletes sign-in accounts."""

    def create_user(self, email: str, password: str) -> UUID: ...

    def reset_sign_in(self, user_id: UUID, password: str) -> None:
        """Set a new password (which signs out every session) and remove every TOTP factor."""
        ...

    def delete_user(self, user_id: UUID) -> None: ...


class UserError(Exception):
    """A request about members that cannot be carried out, with a reason fit to show."""


@dataclass(frozen=True, slots=True)
class Invitation:
    member: Member
    # Shown once to the admin, who passes it on privately. Never stored or logged.
    temporary_password: str


_CHARACTER_CLASSES = (string.ascii_lowercase, string.ascii_uppercase, string.digits, "-_")


def _one_time_password() -> str:
    """24 URL-safe characters (144 bits), with a lower and upper case letter, a digit and a symbol,
    so it passes any password_requirements a Supabase project sets. Its minimum length is 12."""
    while True:
        password = secrets.token_urlsafe(18)
        if all(any(c in chars for c in password) for chars in _CHARACTER_CLASSES):
            return password


def _check_target(user_id: UUID, acting_user_id: UUID | None, members: MemberStore) -> None:
    """Rules for resetting or removing a member. `acting_user_id` is None on the command line."""
    member = members.get(user_id)
    if member is None:
        raise UserError("No such member")
    if acting_user_id is None:
        return
    if user_id == acting_user_id:
        raise UserError("You cannot reset or remove your own account here")
    if member.is_admin:
        raise UserError("Admins are reset or removed with the swellchart-admin command")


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
    _check_target(user_id, acting_user_id, members)
    password = _one_time_password()
    auth_admin.reset_sign_in(user_id, password)
    members.require_password_change(user_id)
    return password


def remove(
    user_id: UUID, acting_user_id: UUID | None, auth_admin: AuthAdmin, members: MemberStore
) -> None:
    """Delete the account. Every personal row cascades from it: settings, plans, journal, alerts.

    On the command line this also deletes a Supabase user that never became a member, for example
    one a failed invite left behind."""
    if acting_user_id is not None:
        _check_target(user_id, acting_user_id, members)
    auth_admin.delete_user(user_id)


class SupabaseAuthAdmin:
    """Calls Supabase Auth's admin endpoints with the service role key (server side only)."""

    def __init__(self, env: Env, transport: httpx.BaseTransport | None = None) -> None:
        if env.supabase_url is None or env.supabase_service_role_key is None:
            raise UserError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required")
        key = env.supabase_service_role_key.get_secret_value()
        self._client = httpx.Client(
            base_url=f"{env.supabase_url.rstrip('/')}/auth/v1",
            headers={"apikey": key, "Authorization": f"Bearer {key}"},
            timeout=15,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    @staticmethod
    def _refused(response: httpx.Response, what: str) -> UserError:
        try:
            body = response.json()
        except ValueError:
            body = {}
        reason = body.get("msg") or body.get("message") or body.get("error_description") or ""
        return UserError(f"Supabase refused {what}: {reason}".rstrip(": "))

    def create_user(self, email: str, password: str) -> UUID:
        response = self._client.post(
            "/admin/users", json={"email": email, "password": password, "email_confirm": True}
        )
        if response.status_code == 422:
            raise self._refused(response, "the account")
        response.raise_for_status()
        return UUID(response.json()["id"])

    def reset_sign_in(self, user_id: UUID, password: str) -> None:
        response = self._client.put(f"/admin/users/{user_id}", json={"password": password})
        if response.status_code == 404:
            raise UserError("No such user")
        if response.status_code == 422:
            raise self._refused(response, "the new password")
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
