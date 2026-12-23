"""Integration tests for PostgresConversationStore. They need a database with the migrations
applied: set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped."""

from __future__ import annotations

import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from uuid import UUID, uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.copilot.model import Usage
from swellchart.copilot.store import (
    ConversationGoneError,
    DuplicateQuestionError,
    NewTurn,
    PostgresConversationStore,
)
from swellchart.domain import ChatRole, TurnStatus

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

DAY = date(2026, 12, 22)


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=8, open=True) as pool:
        yield pool


@pytest.fixture
def store(pool: ConnectionPool) -> PostgresConversationStore:
    return PostgresConversationStore(pool)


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


def turn(conversation_id: int | None = None) -> NewTurn:
    return NewTurn(
        conversation_id,
        "Title",
        "question",
        {"kind": "scenario", "id": "btc-1d-000001"},
        "answer",
        TurnStatus.ANSWERED,
        {"status": "stripped", "removed": ["95,300"], "note": "n"},
        [{"name": "list_gaps", "input": {"instrument": "BTC@cme-continuous"}, "ok": True}],
        "claude-opus-5-5",
        Usage(1, 2, 3, 4),
        DAY,
    )


def tokens(pool: ConnectionPool, user_id: UUID) -> tuple[int, ...]:
    with pool.connection() as conn:
        row = conn.execute(
            "select input_tokens, output_tokens, cache_read_tokens, cache_write_tokens "
            "from copilot_usage where user_id = %s and day = %s",
            [user_id, DAY],
        ).fetchone()
    assert row is not None
    return tuple(row)


def test_the_cap_holds_under_concurrency(
    store: PostgresConversationStore, users: tuple[UUID, UUID]
) -> None:
    one, two = users
    with ThreadPoolExecutor(8) as threads:
        got = list(threads.map(lambda _: store.reserve(one, DAY, 5), range(8)))
    assert sorted(n for n in got if n is not None) == [1, 2, 3, 4, 5]
    assert store.used(one, DAY) == 5
    assert store.used(two, DAY) == 0
    assert store.reserve(two, DAY, 0) is None
    assert store.reserve(one, DAY + timedelta(days=1), 5) == 1


def test_release_floors_at_zero_and_record_adds_tokens(
    pool: ConnectionPool, store: PostgresConversationStore, users: tuple[UUID, UUID]
) -> None:
    one, _ = users
    store.reserve(one, DAY, 5)
    store.record(one, DAY, Usage(5, 6, 7, 8))
    store.record(one, DAY, Usage(1, 1, 1, 1))
    assert store.used(one, DAY) == 1
    store.release(one, DAY)
    store.release(one, DAY)
    assert store.used(one, DAY) == 0
    assert tokens(pool, one) == (6, 7, 8, 9)


def test_a_turn_round_trips(
    pool: ConnectionPool, store: PostgresConversationStore, users: tuple[UUID, UUID]
) -> None:
    one, _ = users
    store.reserve(one, DAY, 5)
    saved = store.save_turn(one, turn())
    again = store.save_turn(one, turn(saved.conversation.id))
    assert again.conversation.id == saved.conversation.id
    assert again.conversation.updated_at > saved.conversation.updated_at
    rows, more = store.messages(one, saved.conversation.id, 10)
    assert [m.role for m in rows] == ["user", "assistant", "user", "assistant"]
    assert not more
    assert rows == [saved.user_message, saved.reply, again.user_message, again.reply]
    assert saved.reply.number_check == {"status": "stripped", "removed": ["95,300"], "note": "n"}
    assert saved.reply.tool_calls[0]["input"] == {"instrument": "BTC@cme-continuous"}
    assert saved.user_message.topic == {"kind": "scenario", "id": "btc-1d-000001"}
    assert saved.user_message.tool_calls == []
    assert store.messages(one, saved.conversation.id, 1)[1]
    older, more = store.messages(one, saved.conversation.id, 2, again.user_message.id)
    assert (older, more) == ([saved.user_message, saved.reply], False)
    older, more = store.messages(one, saved.conversation.id, 1, again.user_message.id)
    assert (older, more) == ([saved.reply], True)
    assert [type(m.role) for m in rows] == [ChatRole] * 4
    assert type(saved.reply.status) is TurnStatus
    assert tokens(pool, one) == (2, 4, 6, 8)


def test_isolation_and_deletion(
    pool: ConnectionPool, store: PostgresConversationStore, users: tuple[UUID, UUID]
) -> None:
    one, two = users
    store.reserve(one, DAY, 5)
    mine = store.save_turn(one, turn()).conversation
    assert store.get_conversation(one, mine.id) == mine
    assert store.get_conversation(two, mine.id) is None
    assert store.list_conversations(two, 10) == []
    assert store.messages(two, mine.id, 10) == ([], False)
    assert not store.delete_conversation(two, mine.id)
    with pytest.raises(ConversationGoneError):
        store.save_turn(two, replace(turn(mine.id), question="mine now"))
    assert [c.id for c in store.list_conversations(one, 10)] == [mine.id]
    assert store.delete_conversation(one, mine.id)
    assert store.messages(one, mine.id, 10) == ([], False)
    assert store.used(one, DAY) == 1
    with pytest.raises(ConversationGoneError):
        store.save_turn(one, turn(mine.id))


def test_removing_a_user_removes_their_rows(
    pool: ConnectionPool, store: PostgresConversationStore, users: tuple[UUID, UUID]
) -> None:
    one, two = users
    for user in users:
        store.reserve(user, DAY, 5)
        store.save_turn(user, turn())
    with pool.connection() as conn:
        conn.execute("delete from auth.users where id = %s", [one])
    assert store.list_conversations(one, 10) == []
    assert store.used(one, DAY) == 0
    assert len(store.list_conversations(two, 10)) == 1
    assert store.used(two, DAY) == 1


def test_a_question_key_is_saved_once_per_user(
    pool: ConnectionPool, store: PostgresConversationStore, users: tuple[UUID, UUID]
) -> None:
    one, _ = users
    key = uuid4()
    store.reserve(one, DAY, 5)
    saved = store.save_turn(one, replace(turn(), question_key=key))
    assert store.saved_turn(one, key) == saved
    assert store.saved_turn(one, uuid4()) is None
    before = tokens(pool, one)
    for conversation_id in (None, saved.conversation.id):
        with pytest.raises(DuplicateQuestionError):
            store.save_turn(one, replace(turn(conversation_id), question_key=key))
    # Nothing of the refused turns stays: no conversation, message or tokens.
    assert [c.id for c in store.list_conversations(one, 10)] == [saved.conversation.id]
    assert len(store.messages(one, saved.conversation.id, 10)[0]) == 2
    assert tokens(pool, one) == before
    # A later turn of the conversation does not change what the key returns.
    store.save_turn(one, replace(turn(saved.conversation.id), question_key=uuid4()))
    replayed = store.saved_turn(one, key)
    assert replayed is not None
    assert (replayed.user_message, replayed.reply) == (saved.user_message, saved.reply)
    assert store.delete_conversation(one, saved.conversation.id)
    assert store.saved_turn(one, key) is None


def test_two_members_can_use_one_key(
    store: PostgresConversationStore, users: tuple[UUID, UUID]
) -> None:
    one, two = users
    key = uuid4()
    mine = store.save_turn(one, replace(turn(), question_key=key, reply="mine"))
    assert store.saved_turn(two, key) is None
    theirs = store.save_turn(two, replace(turn(), question_key=key, reply="theirs"))
    assert store.saved_turn(one, key) == mine
    assert store.saved_turn(two, key) == theirs
