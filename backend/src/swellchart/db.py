"""Postgres access. The schema lives in supabase/migrations at the repository root.

Every query on a per-user table takes the user id as a required argument, so no code path can read
or change another user's rows by forgetting a filter.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Protocol
from uuid import UUID

from psycopg import Connection
from psycopg import Error as DatabaseError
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


@contextmanager
def exact_connection(pool: ConnectionPool) -> Iterator[Connection[Any]]:
    """A pooled connection that reads float8 exactly. psycopg reads results as text, and a server
    configured with `extra_float_digits = 0` (the local Supabase stack is) sends 15 significant
    digits, so 100.00000000000001 would come back as 100.0. 3 asks for the shortest text that reads
    back as the same double, on every server version. `set local` lasts until the transaction
    ends, so it also holds under a transaction-mode pooler. Every store opens connections here."""
    with pool.connection() as conn:
        conn.execute("set local extra_float_digits = 3")
        yield conn


def why(exc: DatabaseError) -> str:
    """A database error for the log: its kind, and the constraint and column it names. Never its
    message or detail, which can quote the row (with an alert's text in it). The exception is a
    schema error (class 42), whose message names objects, never values."""
    named = ", ".join(n for n in (exc.diag.constraint_name, exc.diag.column_name) if n)
    said = f"{type(exc).__name__} ({named})" if named else type(exc).__name__
    message = exc.diag.message_primary if (exc.sqlstate or "").startswith("42") else None
    return f"{said}: {message}" if message else said


# Settings -----------------------------------------------------------------------------------------


class AnalysisSettingsStore(Protocol):
    def load_overrides(self) -> dict[str, Any]: ...

    def save_overrides(self, overrides: dict[str, Any]) -> None: ...

    def change_overrides(self, change: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        """Replaces the stored overrides with what `change` makes of them, with nothing else
        writing in between: not another change, and not a calibration being applied."""
        ...


class UserSettingsStore(Protocol):
    def load_overrides(self, user_id: UUID) -> dict[str, Any]: ...

    def change_overrides(
        self, user_id: UUID, change: Callable[[dict[str, Any]], dict[str, Any]]
    ) -> None:
        """Store what `change` makes of the member's stored overrides. No other save of theirs
        happens in between; if `change` raises, nothing is stored."""
        ...


class PostgresAnalysisSettingsStore:
    """The `analysis_settings` table holds one row (id = 1) of shared overrides."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def change_overrides(self, change: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        with exact_connection(self._given or get_pool()) as conn, conn.transaction():
            conn.execute(
                "insert into analysis_settings (id, data) values (1, '{}') "
                "on conflict (id) do nothing"
            )
            # The row lock `calibration.store` takes to apply or undo.
            row = conn.execute(
                "select data from analysis_settings where id = 1 for update"
            ).fetchone()
            assert row is not None  # noqa: S101
            conn.execute(
                "update analysis_settings set data = %s, updated_at = now() where id = 1",
                [Jsonb(change(dict(row[0])))],
            )

    def load_overrides(self) -> dict[str, Any]:
        with exact_connection(self._given or get_pool()) as conn:
            row = conn.execute("select data from analysis_settings where id = 1").fetchone()
        return dict(row[0]) if row else {}

    def save_overrides(self, overrides: dict[str, Any]) -> None:
        with exact_connection(self._given or get_pool()) as conn:
            conn.execute(
                "insert into analysis_settings (id, data) values (1, %s) "
                "on conflict (id) do update set data = excluded.data, updated_at = now()",
                [Jsonb(overrides)],
            )


class PostgresUserSettingsStore:
    def load_overrides(self, user_id: UUID) -> dict[str, Any]:
        with exact_connection(get_pool()) as conn:
            row = conn.execute(
                "select data from user_settings where user_id = %s", [user_id]
            ).fetchone()
        return dict(row[0]) if row else {}

    def change_overrides(
        self, user_id: UUID, change: Callable[[dict[str, Any]], dict[str, Any]]
    ) -> None:
        with exact_connection(get_pool()) as conn, conn.transaction():
            # A row to lock, also for a member who has never saved.
            conn.execute(
                "insert into user_settings (user_id) values (%s) on conflict (user_id) do nothing",
                [user_id],
            )
            row = conn.execute(
                "select data from user_settings where user_id = %s for update", [user_id]
            ).fetchone()
            assert row is not None  # noqa: S101
            conn.execute(
                "update user_settings set data = %s, updated_at = now() where user_id = %s",
                [Jsonb(change(dict(row[0]))), user_id],
            )


# Members ------------------------------------------------------------------------------------------

_MEMBER_COLUMNS = (
    "select m.user_id, m.role, m.display_name, m.must_change_password, u.email, m.created_at "
    "from private.app_user m join auth.users u on u.id = m.user_id"
)


def _member(row: tuple[Any, ...]) -> Member:
    user_id, role, display_name, must_change_password, email, created_at = row
    return Member(
        user_id=user_id,
        role=role,
        display_name=display_name,
        must_change_password=must_change_password,
        email=email,
        member_since=created_at,
    )


class PostgresMemberStore:
    def get(self, user_id: UUID) -> Member | None:
        with exact_connection(get_pool()) as conn:
            row = conn.execute(f"{_MEMBER_COLUMNS} where m.user_id = %s", [user_id]).fetchone()
        return _member(row) if row else None

    def list(self) -> list[Member]:
        with exact_connection(get_pool()) as conn:
            rows = conn.execute(f"{_MEMBER_COLUMNS} order by m.created_at").fetchall()
        return [_member(row) for row in rows]

    # The membership updates are SQL functions in the users migration, covered by
    # supabase/tests/users_test.sql.

    def add(self, member: Member) -> None:
        with exact_connection(get_pool()) as conn:
            row = conn.execute(
                "select private.add_member(%s, %s, %s, %s)",
                [member.user_id, member.role, member.display_name, member.must_change_password],
            ).fetchone()
        if row is None or row[0] is not True:
            raise RuntimeError(f"No Supabase user {member.user_id}")

    def password_changed(self, user_id: UUID) -> bool:
        with exact_connection(get_pool()) as conn:
            row = conn.execute("select private.confirm_password_changed(%s)", [user_id]).fetchone()
        return row is not None and row[0] is True

    def require_password_change(self, user_id: UUID) -> None:
        with exact_connection(get_pool()) as conn:
            conn.execute("select private.require_password_change(%s)", [user_id])

    def session_active(self, user_id: UUID, session_id: UUID) -> bool:
        with exact_connection(get_pool()) as conn:
            row = conn.execute(
                "select private.session_active(%s, %s)", [user_id, session_id]
            ).fetchone()
        return row is not None and row[0] is True


# Watched and followed instruments ---------------------------------------------------------------


class WatchlistStore(Protocol):
    """Which instruments are watched (shared, admin) and which of them each user follows."""

    def followed(self, user_id: UUID) -> list[int]:
        """Ids of the WATCHED instruments the user follows, ascending."""
        ...

    def set_followed(self, user_id: UUID, instrument_ids: Sequence[int]) -> None:
        """Follow exactly these watched instruments. Ids of unwatched instruments are ignored, and
        the user's rows for unwatched instruments are kept (hidden), so they come back if the
        instrument is watched again."""
        ...

    def set_watched(self, instrument_id: int, watched: bool) -> None: ...


class PostgresWatchlistStore:
    def followed(self, user_id: UUID) -> list[int]:
        with exact_connection(get_pool()) as conn:
            rows = conn.execute(
                "select w.instrument_id from user_watchlist w "
                "join instrument i on i.id = w.instrument_id "
                "where w.user_id = %s and i.watched order by w.instrument_id",
                [user_id],
            ).fetchall()
        return [row[0] for row in rows]

    def set_followed(self, user_id: UUID, instrument_ids: Sequence[int]) -> None:
        ids = list(instrument_ids)
        with exact_connection(get_pool()) as conn, conn.transaction():
            conn.execute(
                "delete from user_watchlist w using instrument i "
                "where w.user_id = %s and i.id = w.instrument_id and i.watched "
                "and not (w.instrument_id = any(%s::bigint[]))",
                [user_id, ids],
            )
            conn.execute(
                "insert into user_watchlist (user_id, instrument_id) "
                "select %s, i.id from instrument i where i.id = any(%s::bigint[]) and i.watched "
                "on conflict do nothing",
                [user_id, ids],
            )

    def set_watched(self, instrument_id: int, watched: bool) -> None:
        with exact_connection(get_pool()) as conn:
            conn.execute(
                "update instrument set watched = %s where id = %s", [watched, instrument_id]
            )


def get_analysis_settings_store() -> AnalysisSettingsStore:
    return PostgresAnalysisSettingsStore()


def get_user_settings_store() -> UserSettingsStore:
    return PostgresUserSettingsStore()


def get_member_store() -> MemberStore:
    return PostgresMemberStore()


def get_watchlist_store() -> WatchlistStore:
    return PostgresWatchlistStore()
