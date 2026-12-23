"""The conversation store's rules, on the in-memory implementation."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from swellchart.copilot.model import Usage
from swellchart.copilot.store import (
    ConversationGoneError,
    DuplicateQuestionError,
    MemoryConversationStore,
    NewTurn,
)
from swellchart.domain import TurnStatus
from tests.conftest import ADMIN_ID, TRADER_ID

DAY = date(2026, 12, 22)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 22, 12, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


def turn(conversation_id: int | None = None, question: str = "q") -> NewTurn:
    return NewTurn(
        conversation_id,
        "Title",
        question,
        {"kind": "gap", "id": "1"},
        "a",
        TurnStatus.ANSWERED,
        {"status": "passed", "removed": [], "note": None},
        [{"name": "list_gaps", "input": {}, "ok": True}],
        "claude-opus-5-5",
        Usage(1, 2, 3, 4),
        DAY,
    )


def test_the_cap() -> None:
    store = MemoryConversationStore()
    assert [store.reserve(TRADER_ID, DAY, 2) for _ in range(3)] == [1, 2, None]
    assert store.reserve(ADMIN_ID, DAY, 2) == 1
    assert store.reserve(TRADER_ID, DAY + timedelta(days=1), 2) == 1
    assert store.reserve(TRADER_ID, DAY, 0) is None
    assert store.used(TRADER_ID, DAY) == 2


def test_release_gives_one_back_and_record_adds_tokens() -> None:
    store = MemoryConversationStore()
    store.reserve(TRADER_ID, DAY, 5)
    store.record(TRADER_ID, DAY, Usage(5, 6))
    store.record(TRADER_ID, DAY, Usage(1, 1))
    assert store.used(TRADER_ID, DAY) == 1
    store.release(TRADER_ID, DAY)
    store.release(TRADER_ID, DAY)
    assert store.used(TRADER_ID, DAY) == 0
    assert store.usage[(TRADER_ID, DAY)][1] == Usage(6, 7)


def test_older_messages_are_reached_with_a_cursor() -> None:
    store = MemoryConversationStore(Clock())
    first = store.save_turn(TRADER_ID, turn()).conversation
    for question in ("two", "three"):
        store.save_turn(TRADER_ID, turn(first.id, question))
    newest, more = store.messages(TRADER_ID, first.id, 2)
    assert ([m.content for m in newest], more) == (["three", "a"], True)
    older, more = store.messages(TRADER_ID, first.id, 2, newest[0].id)
    assert ([m.content for m in older], more) == (["two", "a"], True)
    oldest, more = store.messages(TRADER_ID, first.id, 2, older[0].id)
    assert ([m.content for m in oldest], more) == (["q", "a"], False)


def test_saving_and_continuing() -> None:
    store = MemoryConversationStore(Clock())
    first = store.save_turn(TRADER_ID, turn())
    second = store.save_turn(TRADER_ID, turn(first.conversation.id, "again"))
    assert second.conversation.id == first.conversation.id
    assert second.conversation.updated_at > first.conversation.updated_at
    rows, more = store.messages(TRADER_ID, first.conversation.id, 10)
    assert [(m.role, m.content) for m in rows] == [
        ("user", "q"),
        ("assistant", "a"),
        ("user", "again"),
        ("assistant", "a"),
    ]
    assert not more
    assert rows[0].topic == {"kind": "gap", "id": "1"}
    assert rows[1].status == "answered"
    rows, more = store.messages(TRADER_ID, first.conversation.id, 3)
    assert [m.content for m in rows] == ["a", "again", "a"]
    assert more


def test_the_list_is_most_recent_first() -> None:
    store = MemoryConversationStore(Clock())
    a = store.save_turn(TRADER_ID, turn()).conversation
    b = store.save_turn(TRADER_ID, turn()).conversation
    store.save_turn(TRADER_ID, turn(a.id))
    assert [c.id for c in store.list_conversations(TRADER_ID, 10)] == [a.id, b.id]
    assert [c.id for c in store.list_conversations(TRADER_ID, 1)] == [a.id]


def test_a_deleted_conversation_is_gone() -> None:
    store = MemoryConversationStore()
    a = store.save_turn(TRADER_ID, turn()).conversation
    assert store.delete_conversation(TRADER_ID, a.id)
    assert not store.delete_conversation(TRADER_ID, a.id)
    with pytest.raises(ConversationGoneError):
        store.save_turn(TRADER_ID, turn(a.id))


def test_isolation() -> None:
    store = MemoryConversationStore()
    a = store.save_turn(TRADER_ID, turn()).conversation
    assert store.get_conversation(ADMIN_ID, a.id) is None
    assert store.list_conversations(ADMIN_ID, 10) == []
    assert store.messages(ADMIN_ID, a.id, 10) == ([], False)
    assert not store.delete_conversation(ADMIN_ID, a.id)
    with pytest.raises(ConversationGoneError):
        store.save_turn(ADMIN_ID, replace(turn(a.id), question="mine now"))
    assert store.get_conversation(TRADER_ID, a.id) is not None


def test_a_question_key_is_saved_once_per_user() -> None:
    store = MemoryConversationStore(Clock())
    key = uuid4()
    saved = store.save_turn(TRADER_ID, replace(turn(), question_key=key))
    with pytest.raises(DuplicateQuestionError):
        store.save_turn(TRADER_ID, replace(turn(), question_key=key))
    assert len(store.list_conversations(TRADER_ID, 10)) == 1
    assert store.saved_turn(TRADER_ID, key) == saved
    assert store.saved_turn(ADMIN_ID, key) is None
    theirs = store.save_turn(ADMIN_ID, replace(turn(), question_key=key))
    assert store.saved_turn(ADMIN_ID, key) == theirs
    assert store.saved_turn(TRADER_ID, key) == saved
    store.delete_conversation(TRADER_ID, saved.conversation.id)
    assert store.saved_turn(TRADER_ID, key) is None
