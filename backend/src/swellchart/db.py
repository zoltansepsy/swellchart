"""Postgres access. The schema lives in supabase/migrations at the repository root.

Every query on a per-user table takes the user id as a required argument, so no code path can read
or change another user's rows by forgetting a filter.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Protocol
from uuid import UUID

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.env import get_env
from swellchart.users import Member, MemberStore


@lru_cache
def get_pool() -> ConnectionPool:
    url = get_env().database_url
    if url is None:
        raise RuntimeError("DATABASE_URL is not configured")
    return ConnectionPool(url.get_secret_value(), min_size=1, max_size=5, open=True)


# Settings -----------------------------------------------------------------------------------------


class AnalysisSettingsStore(Protocol):
    def load_overrides(self) -> dict[str, Any]: ...

    def save_overrides(self, overrides: dict[str, Any]) -> None: ...


class UserSettingsStore(Protocol):
    def load_overrides(self, user_id: UUID) -> dict[str, Any]: ...

    def save_overrides(self, user_id: UUID, overrides: dict[str, Any]) -> None: ...


class PostgresAnalysisSettingsStore:
    """The `analysis_settings` table holds one row (id = 1) of shared overrides."""

    def load_overrides(self) -> dict[str, Any]:
        with get_pool().connection() as conn:
            row = conn.execute("select data from analysis_settings where id = 1").fetchone()
        return dict(row[0]) if row else {}

    def save_overrides(self, overrides: dict[str, Any]) -> None:
        with get_pool().connection() as conn:
            conn.execute(
                "insert into analysis_settings (id, data) values (1, %s) "
                "on conflict (id) do update set data = excluded.data, updated_at = now()",
                [Jsonb(overrides)],
            )


class PostgresUserSettingsStore:
    def load_overrides(self, user_id: UUID) -> dict[str, Any]:
        with get_pool().connection() as conn:
            row = conn.execute(
                "select data from user_settings where user_id = %s", [user_id]
            ).fetchone()
        return dict(row[0]) if row else {}

    def save_overrides(self, user_id: UUID, overrides: dict[str, Any]) -> None:
        with get_pool().connection() as conn:
            conn.execute(
                "insert into user_settings (user_id, data) values (%s, %s) "
                "on conflict (user_id) do update set data = excluded.data, updated_at = now()",
                [user_id, Jsonb(overrides)],
            )


# Members ------------------------------------------------------------------------------------------

_MEMBER_COLUMNS = (
    "select m.user_id, m.role, m.display_name, m.must_change_password, u.email "
    "from private.app_user m join auth.users u on u.id = m.user_id"
)


def _member(row: tuple[Any, ...]) -> Member:
    user_id, role, display_name, must_change_password, email = row
    return Member(
        user_id=user_id,
        role=role,
        display_name=display_name,
        must_change_password=must_change_password,
        email=email,
    )


class PostgresMemberStore:
    def get(self, user_id: UUID) -> Member | None:
        with get_pool().connection() as conn:
            row = conn.execute(f"{_MEMBER_COLUMNS} where m.user_id = %s", [user_id]).fetchone()
        return _member(row) if row else None

    def list(self) -> list[Member]:
        with get_pool().connection() as conn:
            rows = conn.execute(f"{_MEMBER_COLUMNS} order by m.created_at").fetchall()
        return [_member(row) for row in rows]

    def add(self, member: Member) -> None:
        # Remembers a digest of the one-time password the account was just created with. It is
        # only compared, in password_changed, to tell whether the password is still that one.
        with get_pool().connection() as conn:
            inserted = conn.execute(
                "insert into private.app_user (user_id, role, display_name, must_change_password, "
                "one_time_password_digest) select u.id, %s, %s, %s, "
                "sha256(convert_to(u.encrypted_password, 'UTF8')) "
                "from auth.users u where u.id = %s",
                [member.role, member.display_name, member.must_change_password, member.user_id],
            ).rowcount
        if inserted != 1:
            raise RuntimeError(f"No Supabase user {member.user_id}")

    def password_changed(self, user_id: UUID) -> bool:
        with get_pool().connection() as conn:
            updated = conn.execute(
                "update private.app_user m "
                "set must_change_password = false, one_time_password_digest = null "
                "from auth.users u where m.user_id = %s and u.id = m.user_id "
                "and sha256(convert_to(u.encrypted_password, 'UTF8')) "
                "is distinct from m.one_time_password_digest",
                [user_id],
            ).rowcount
        return updated == 1

    def require_password_change(self, user_id: UUID) -> None:
        with get_pool().connection() as conn:
            conn.execute(
                "update private.app_user m set must_change_password = true, "
                "one_time_password_digest = sha256(convert_to(u.encrypted_password, 'UTF8')) "
                "from auth.users u where m.user_id = %s and u.id = m.user_id",
                [user_id],
            )


def get_analysis_settings_store() -> AnalysisSettingsStore:
    return PostgresAnalysisSettingsStore()


def get_user_settings_store() -> UserSettingsStore:
    return PostgresUserSettingsStore()


def get_member_store() -> MemberStore:
    return PostgresMemberStore()
