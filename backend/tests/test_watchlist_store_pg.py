"""Integration tests for PostgresWatchlistStore. They need a database with the migrations applied:
set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped."""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.db import PostgresWatchlistStore

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=3, open=True) as pool:
        yield pool


@pytest.fixture
def store(pool: ConnectionPool, monkeypatch: pytest.MonkeyPatch) -> PostgresWatchlistStore:
    monkeypatch.setattr("swellchart.db.get_pool", lambda: pool)
    return PostgresWatchlistStore()


@pytest.fixture
def users(pool: ConnectionPool) -> Iterator[tuple[UUID, UUID]]:
    ids = (uuid4(), uuid4())
    with pool.connection() as conn:
        for user_id in ids:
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
    yield ids
    with pool.connection() as conn:
        conn.execute("delete from auth.users where id = any(%s)", [list(ids)])


@pytest.fixture
def instruments(pool: ConnectionPool) -> Iterator[tuple[int, int]]:
    ids: list[int] = []
    with pool.connection() as conn:
        for _ in range(2):
            row = conn.execute(
                "insert into instrument (symbol, venue, kind, tick_size, watched) "
                "values (%s, 'test', 'spot', 0.01, true) returning id",
                [f"T{uuid4().hex[:10]}"],
            ).fetchone()
            assert row is not None
            ids.append(row[0])
    yield ids[0], ids[1]
    with pool.connection() as conn:
        conn.execute("delete from instrument where id = any(%s)", [ids])


def test_follow_round_trip_per_user(
    store: PostgresWatchlistStore, users: tuple[UUID, UUID], instruments: tuple[int, int]
) -> None:
    one, two = users
    a, b = instruments
    store.set_followed(one, [b, a])
    store.set_followed(two, [b])
    assert store.followed(one) == [a, b]
    assert store.followed(two) == [b]
    store.set_followed(one, [a])
    assert store.followed(one) == [a]
    assert store.followed(two) == [b]
    store.set_followed(one, [])
    assert store.followed(one) == []


def test_an_unwatched_id_is_ignored(
    store: PostgresWatchlistStore, users: tuple[UUID, UUID], instruments: tuple[int, int]
) -> None:
    a, b = instruments
    store.set_watched(b, False)
    store.set_followed(users[0], [a, b])
    assert store.followed(users[0]) == [a]
    store.set_watched(b, True)
    assert store.followed(users[0]) == [a]


def test_rows_of_an_unwatched_instrument_survive_and_come_back(
    store: PostgresWatchlistStore, users: tuple[UUID, UUID], instruments: tuple[int, int]
) -> None:
    one, two = users
    a, b = instruments
    store.set_followed(one, [a, b])
    store.set_followed(two, [b])
    store.set_watched(b, False)
    assert store.followed(one) == [a]
    store.set_followed(one, [])  # a visible change must not delete the hidden row
    assert store.followed(one) == []
    store.set_watched(b, True)
    assert store.followed(one) == [b]
    assert store.followed(two) == [b]
