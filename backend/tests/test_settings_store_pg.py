"""Integration tests for PostgresUserSettingsStore. They need a database with the migrations
applied: set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.db import PostgresUserSettingsStore

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=3, open=True) as pool:
        yield pool


@pytest.fixture
def store(pool: ConnectionPool, monkeypatch: pytest.MonkeyPatch) -> PostgresUserSettingsStore:
    monkeypatch.setattr("swellchart.db.get_pool", lambda: pool)
    return PostgresUserSettingsStore()


@pytest.fixture
def user(pool: ConnectionPool) -> Iterator[UUID]:
    """A member who has never saved a setting."""
    user_id = uuid4()
    with pool.connection() as conn:
        conn.execute(
            "insert into auth.users (id, instance_id, aud, role, email) "
            "values (%s, '00000000-0000-0000-0000-000000000000', 'authenticated', "
            "'authenticated', %s)",
            [user_id, f"{user_id}@example.test"],
        )
        conn.execute(
            "insert into private.app_user (user_id, role, must_change_password) "
            "values (%s, 'trader', false)",
            [user_id],
        )
    yield user_id
    with pool.connection() as conn:
        conn.execute("delete from auth.users where id = %s", [user_id])


@pytest.mark.parametrize("saved_before", [False, True])
def test_two_saves_at_once_lose_neither(
    store: PostgresUserSettingsStore, user: UUID, saved_before: bool
) -> None:
    if saved_before:
        store.change_overrides(user, lambda stored: {**stored, "alerts": {}})
    first_is_inside, let_first_finish = threading.Event(), threading.Event()

    def first(stored: dict[str, Any]) -> dict[str, Any]:
        first_is_inside.set()
        assert let_first_finish.wait(10)
        return {**stored, "risk": {"max_leverage": 5}}

    def second(stored: dict[str, Any]) -> dict[str, Any]:
        return {**stored, "display": {"view": "pro"}}

    one = threading.Thread(target=store.change_overrides, args=(user, first))
    two = threading.Thread(target=store.change_overrides, args=(user, second))
    one.start()
    assert first_is_inside.wait(10)
    two.start()
    two.join(0.5)
    assert two.is_alive()  # it waits for the first one
    let_first_finish.set()
    one.join(10)
    two.join(10)

    stored = store.load_overrides(user)
    assert stored["risk"] == {"max_leverage": 5}
    assert stored["display"] == {"view": "pro"}


def test_a_refused_change_stores_nothing(
    store: PostgresUserSettingsStore, pool: ConnectionPool, user: UUID
) -> None:
    def refuse(stored: dict[str, Any]) -> dict[str, Any]:
        raise ValueError("refused")

    with pytest.raises(ValueError, match="refused"):
        store.change_overrides(user, refuse)

    with pool.connection() as conn:
        row = conn.execute(
            "select count(*) from user_settings where user_id = %s", [user]
        ).fetchone()
    assert row == (0,)
