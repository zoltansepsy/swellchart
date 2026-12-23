"""Integration tests for PostgresTelegramStore. They need a database with the migrations applied:
set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.alerts.links import Block, Link, PostgresTelegramStore, Unblock, Unlink, code_digest

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")


@pytest.fixture
def now() -> datetime:
    """When the test runs, not when it was collected: codes expire minutes after it."""
    return datetime.now(UTC).replace(microsecond=0)


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, open=True, timeout=10) as pool:
        yield pool


def query(pool: ConnectionPool, sql: str, params: list[Any] | None = None) -> list[Any]:
    with pool.connection() as conn:
        cur = conn.execute(sql, params or [])
        return cur.fetchall() if cur.description else []


@pytest.fixture
def users(pool: ConnectionPool) -> Iterator[tuple[UUID, UUID]]:
    ids = (uuid4(), uuid4())
    for n, user in enumerate(ids):
        query(
            pool,
            "insert into auth.users (id, instance_id, aud, role, email) values "
            "(%s, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', %s)",
            [user, f"{user}@example.test"],
        )
        query(
            pool,
            "insert into private.app_user (user_id, role, display_name, must_change_password) "
            "values (%s, 'trader', %s, false)",
            [user, f"User {n}"],
        )
    query(pool, "update telegram_bot_state set update_offset = 0, bot_username = null")
    yield ids
    query(pool, "delete from auth.users where id = any(%s)", [list(ids)])
    query(pool, "update telegram_bot_state set update_offset = 0, bot_username = null")


@pytest.fixture
def store(pool: ConnectionPool) -> PostgresTelegramStore:
    return PostgresTelegramStore(pool)


def link(code: str, chat: int = 7) -> Link:
    return Link(code_digest(code), chat, "ann", "Ann")


def events(pool: ConnectionPool, user: UUID) -> list[str]:
    return [
        r[0]
        for r in query(
            pool,
            "select payload ->> 'kind' from event where user_id = %s order by id",
            [user],
        )
    ]


def test_codes_are_digests_and_replace_older_ones(
    store: PostgresTelegramStore, pool: ConnectionPool, users: tuple[UUID, UUID], now: datetime
) -> None:
    one, _ = users
    store.create_code(one, code_digest("a"), now + timedelta(minutes=15))
    store.create_code(one, code_digest("b"), now + timedelta(minutes=15))
    rows = query(pool, "select code_digest from telegram_link_code where user_id = %s", [one])
    assert [bytes(r[0]) for r in rows] == [code_digest("b")]


def test_updates_link_once_move_the_chat_and_advance_the_offset(
    store: PostgresTelegramStore, pool: ConnectionPool, users: tuple[UUID, UUID], now: datetime
) -> None:
    one, two = users
    store.set_bot_username("SwellBot")
    store.create_code(one, code_digest("a"), now + timedelta(minutes=15))
    outcome = store.apply_update(10, link("a"), now)
    assert (outcome.user_id, outcome.display_name, outcome.linked) == (one, "User 0", True)
    assert store.update_offset(now) == 11
    assert store.apply_update(10, link("a"), now).handled is False
    assert store.apply_update(11, link("a", 8), now).user_id is None  # single use
    store.create_code(two, code_digest("c"), now + timedelta(minutes=10))
    assert store.apply_update(12, link("c"), now + timedelta(minutes=11)).user_id is None
    store.create_code(two, code_digest("d"), now + timedelta(minutes=10))
    assert store.apply_update(13, link("d"), now).user_id == two
    assert store.status(one).link is None
    status = store.status(two)
    assert status.bot_username == "SwellBot"
    assert status.link is not None
    assert status.link.username == "ann"
    assert store.chat_user(7) == (two, "User 1")
    assert events(pool, two) == ["telegram_linked"]
    assert events(pool, one) == ["telegram_linked", "telegram_unlinked"]  # the chat moved away


def test_block_unblock_and_unlink(
    store: PostgresTelegramStore, pool: ConnectionPool, users: tuple[UUID, UUID], now: datetime
) -> None:
    one, _ = users
    store.create_code(one, code_digest("a"), now + timedelta(minutes=15))
    store.apply_update(1, link("a"), now)
    store.apply_update(2, Block(7), now)
    status = store.status(one)
    assert status.link is not None
    assert status.link.blocked_at == now
    store.apply_update(3, Unblock(7), now)
    status = store.status(one)
    assert status.link is not None
    assert status.link.blocked_at is None
    store.apply_update(4, Unlink(7), now)
    assert store.status(one).link is None
    assert store.unlink(one, now) is False
    store.create_code(one, code_digest("b"), now + timedelta(minutes=15))
    store.apply_update(5, link("b"), now)
    store.create_code(one, code_digest("e"), now + timedelta(minutes=15))
    assert store.unlink(one, now) is True
    assert store.apply_update(6, link("e"), now).user_id is None  # unlinking drops codes
    assert events(pool, one) == [
        "telegram_linked",
        "telegram_blocked",
        "telegram_linked",
        "telegram_unlinked",
        "telegram_linked",
        "telegram_unlinked",
    ]


def test_removing_a_user_removes_their_links_and_alerts(
    store: PostgresTelegramStore, pool: ConnectionPool, users: tuple[UUID, UUID], now: datetime
) -> None:
    one, _ = users
    store.create_code(one, code_digest("a"), now + timedelta(minutes=15))
    store.apply_update(1, link("a"), now)
    store.create_code(one, code_digest("b"), now + timedelta(minutes=15))
    query(pool, "insert into alert (user_id, type, dedupe_key) values (%s, 'test', 'k')", [one])
    query(pool, "delete from auth.users where id = %s", [one])
    for table in ("telegram_link", "telegram_link_code", "alert", "event"):
        assert query(pool, f"select 1 from {table} where user_id = %s", [one]) == []  # noqa: S608


def test_an_old_offset_is_not_trusted(
    store: PostgresTelegramStore, users: tuple[UUID, UUID], now: datetime
) -> None:
    store.apply_update(500, None, now)
    later = now + timedelta(days=8)
    store.set_bot_username("SwellBot")  # a restart does not make the offset recent
    assert store.update_offset(now + timedelta(hours=23)) == 501
    assert store.update_offset(later) == 0
    assert store.apply_update(3, None, later).handled is True  # Telegram restarted its ids
    assert store.update_offset(later) == 4
