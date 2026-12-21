"""Postgres access. The schema lives in supabase/migrations at the repository root."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Protocol

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.env import get_env


@lru_cache
def get_pool() -> ConnectionPool:
    url = get_env().database_url
    if url is None:
        raise RuntimeError("DATABASE_URL is not configured")
    return ConnectionPool(url.get_secret_value(), min_size=1, max_size=5, open=True)


class SettingsStore(Protocol):
    def load_overrides(self) -> dict[str, Any]: ...

    def save_overrides(self, overrides: dict[str, Any]) -> None: ...


class PostgresSettingsStore:
    """The `settings` table holds one row (id = 1) with the owner's overrides."""

    def load_overrides(self) -> dict[str, Any]:
        with get_pool().connection() as conn:
            row = conn.execute("select data from settings where id = 1").fetchone()
        return dict(row[0]) if row else {}

    def save_overrides(self, overrides: dict[str, Any]) -> None:
        with get_pool().connection() as conn:
            conn.execute(
                "insert into settings (id, data) values (1, %s) "
                "on conflict (id) do update set data = excluded.data, updated_at = now()",
                [Jsonb(overrides)],
            )


def get_settings_store() -> SettingsStore:
    return PostgresSettingsStore()
