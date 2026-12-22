"""The conversation store's rules, on the in-memory implementation."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from swellchart.copilot.model import Usage
from swellchart.copilot.store import ConversationGoneError, MemoryConversationStore, NewTurn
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
        "answered",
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


def test_release_gives_one_back_and_records_tokens() -> None:
    store = MemoryConversationStore()
    store.reserve(TRADER_ID, DAY, 5)
    store.release(TRADER_ID, DAY, Usage(5, 6))
    store.release(TRADER_ID, DAY, Usage(1, 1))
    assert store.used(TRADER_ID, DAY) == 0
    assert store.usage[(TRADER_ID, DAY)][1] == Usage(6, 7)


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
