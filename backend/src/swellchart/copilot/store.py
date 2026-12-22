"""Conversations, their messages and each user's daily message count.

Personal data: every method takes the user id first and every query filters by it. No connection
is held across a model call: the API reserves a message, runs the turn, then saves it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime
from typing import Any, Protocol
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.copilot.model import Usage
from swellchart.db import exact_connection, get_pool
from swellchart.domain import ChatRole, TurnStatus


@dataclass(frozen=True)
class Conversation:
    id: int
    title: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class StoredMessage:
    id: int
    conversation_id: int
    role: ChatRole
    content: str
    status: TurnStatus | None
    number_check: dict[str, Any] | None
    topic: dict[str, Any] | None
    tool_calls: list[dict[str, Any]]
    model: str | None
    created_at: datetime


@dataclass(frozen=True)
class NewTurn:
    conversation_id: int | None  # None: start a conversation titled `title`
    title: str
    question: str
    topic: dict[str, Any] | None
    reply: str
    status: TurnStatus
    number_check: dict[str, Any]  # {"status", "removed", "note"}
    tool_calls: list[dict[str, Any]]  # [{"name", "input", "ok"}]
    model: str
    usage: Usage
    day: date  # the UTC day the turn was counted on


@dataclass(frozen=True)
class SavedTurn:
    conversation: Conversation
    user_message: StoredMessage
    reply: StoredMessage


class ConversationGoneError(Exception):
    """The conversation was deleted while the turn ran."""


class ConversationStore(Protocol):
    def get_conversation(self, user_id: UUID, conversation_id: int) -> Conversation | None: ...

    def list_conversations(self, user_id: UUID, limit: int) -> list[Conversation]:
        """Most recently updated first."""
        ...

    def messages(
        self, user_id: UUID, conversation_id: int, limit: int, before: int | None = None
    ) -> tuple[list[StoredMessage], bool]:
        """The newest `limit` messages (older than message `before`, if given), oldest first, and
        whether older ones exist."""
        ...

    def delete_conversation(self, user_id: UUID, conversation_id: int) -> bool: ...

    def reserve(self, user_id: UUID, day: date, limit: int) -> int | None:
        """Counts one message; the new count, or None when the cap is reached."""
        ...

    def release(self, user_id: UUID, day: date) -> None:
        """Gives one count back (not below 0): for a message that spent no tokens."""
        ...

    def record(self, user_id: UUID, day: date, usage: Usage) -> None:
        """Records the tokens of a turn that was not saved. Its message stays counted."""
        ...

    def used(self, user_id: UUID, day: date) -> int: ...

    def save_turn(self, user_id: UUID, turn: NewTurn) -> SavedTurn:
        """Stores the question and the reply; raises ConversationGoneError."""
        ...


_CONVERSATION = "id, title, created_at, updated_at"
_MESSAGE = (
    "id, conversation_id, role, content, status, number_check, topic, tool_calls, model, created_at"
)
_TOKENS = (
    "input_tokens = input_tokens + %(input)s, output_tokens = output_tokens + %(output)s, "
    "cache_read_tokens = cache_read_tokens + %(read)s, "
    "cache_write_tokens = cache_write_tokens + %(write)s"
)


def _stored(row: dict[str, Any]) -> StoredMessage:
    status = row["status"]
    return StoredMessage(
        **{
            **row,
            "role": ChatRole(row["role"]),
            "status": None if status is None else TurnStatus(status),
        }
    )


def _token_params(usage: Usage) -> dict[str, int]:
    return {
        "input": usage.input_tokens,
        "output": usage.output_tokens,
        "read": usage.cache_read_tokens,
        "write": usage.cache_write_tokens,
    }


class PostgresConversationStore:
    """One `exact_connection` block, which is one transaction, per method."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def get_conversation(self, user_id: UUID, conversation_id: int) -> Conversation | None:
        with exact_connection(self._pool()) as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"select {_CONVERSATION} from copilot_conversation "  # noqa: S608
                "where id = %s and user_id = %s",
                [conversation_id, user_id],
            )
            row = cur.fetchone()
        return Conversation(**row) if row else None

    def list_conversations(self, user_id: UUID, limit: int) -> list[Conversation]:
        with exact_connection(self._pool()) as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"select {_CONVERSATION} from copilot_conversation where user_id = %s "  # noqa: S608
                "order by updated_at desc, id desc limit %s",
                [user_id, limit],
            )
            return [Conversation(**r) for r in cur.fetchall()]

    def messages(
        self, user_id: UUID, conversation_id: int, limit: int, before: int | None = None
    ) -> tuple[list[StoredMessage], bool]:
        with exact_connection(self._pool()) as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"select {_MESSAGE} from copilot_message "  # noqa: S608
                "where user_id = %(user)s and conversation_id = %(conversation)s "
                "and (%(before)s::bigint is null or id < %(before)s) "
                "order by id desc limit %(limit)s",
                {
                    "user": user_id,
                    "conversation": conversation_id,
                    "before": before,
                    "limit": limit + 1,
                },
            )
            rows = cur.fetchall()
        return [_stored(r) for r in reversed(rows[:limit])], len(rows) > limit

    def delete_conversation(self, user_id: UUID, conversation_id: int) -> bool:
        with exact_connection(self._pool()) as conn:
            cur = conn.execute(
                "delete from copilot_conversation where id = %s and user_id = %s",
                [conversation_id, user_id],
            )
            return cur.rowcount > 0

    def reserve(self, user_id: UUID, day: date, limit: int) -> int | None:
        if limit <= 0:
            return None
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "insert into copilot_usage as u (user_id, day, messages) "
                "values (%(user)s, %(day)s, 1) "
                "on conflict (user_id, day) do update set messages = u.messages + 1 "
                "where u.messages < %(limit)s returning messages",
                {"user": user_id, "day": day, "limit": limit},
            ).fetchone()
        return None if row is None else int(row[0])

    def release(self, user_id: UUID, day: date) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "update copilot_usage set messages = greatest(messages - 1, 0) "
                "where user_id = %s and day = %s",
                [user_id, day],
            )

    def record(self, user_id: UUID, day: date, usage: Usage) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                f"update copilot_usage set {_TOKENS} "  # noqa: S608
                "where user_id = %(user)s and day = %(day)s",
                {**_token_params(usage), "user": user_id, "day": day},
            )

    def used(self, user_id: UUID, day: date) -> int:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select messages from copilot_usage where user_id = %s and day = %s",
                [user_id, day],
            ).fetchone()
        return 0 if row is None else int(row[0])

    def save_turn(self, user_id: UUID, turn: NewTurn) -> SavedTurn:
        with exact_connection(self._pool()) as conn, conn.cursor(row_factory=dict_row) as cur:
            conversation_id = turn.conversation_id
            if conversation_id is None:
                cur.execute(
                    "insert into copilot_conversation (user_id, title) values (%s, %s) "
                    "returning id",
                    [user_id, turn.title],
                )
                created = cur.fetchone()
                assert created is not None  # noqa: S101
                conversation_id = created["id"]
            else:
                cur.execute(
                    "select id from copilot_conversation where id = %s and user_id = %s for update",
                    [conversation_id, user_id],
                )
                if cur.fetchone() is None:
                    raise ConversationGoneError
            cur.execute(
                "insert into copilot_message (conversation_id, user_id, role, content, topic) "  # noqa: S608
                f"values (%s, %s, 'user', %s, %s) returning {_MESSAGE}",
                [
                    conversation_id,
                    user_id,
                    turn.question,
                    Jsonb(turn.topic) if turn.topic is not None else None,
                ],
            )
            question = cur.fetchone()
            cur.execute(
                "insert into copilot_message (conversation_id, user_id, role, content, status, "  # noqa: S608
                "number_check, tool_calls, model, usage) "
                f"values (%s, %s, 'assistant', %s, %s, %s, %s, %s, %s) returning {_MESSAGE}",
                [
                    conversation_id,
                    user_id,
                    turn.reply,
                    turn.status,
                    Jsonb(turn.number_check),
                    Jsonb(turn.tool_calls),
                    turn.model,
                    Jsonb(asdict(turn.usage)),
                ],
            )
            reply = cur.fetchone()
            cur.execute(
                "update copilot_conversation set updated_at = now() "  # noqa: S608
                f"where id = %s and user_id = %s returning {_CONVERSATION}",
                [conversation_id, user_id],
            )
            conversation = cur.fetchone()
            cur.execute(
                f"update copilot_usage set {_TOKENS} "  # noqa: S608
                "where user_id = %(user)s and day = %(day)s",
                {**_token_params(turn.usage), "user": user_id, "day": turn.day},
            )
        assert question is not None  # noqa: S101
        assert reply is not None  # noqa: S101
        assert conversation is not None  # noqa: S101
        return SavedTurn(Conversation(**conversation), _stored(question), _stored(reply))


def get_conversation_store() -> ConversationStore:
    return PostgresConversationStore()


class MemoryConversationStore:
    """`ConversationStore` in memory, with the same rules as the SQL. `user_ids` records the user
    of every call, so tests can assert isolation."""

    def __init__(self, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._clock = clock
        self.conversations: dict[int, tuple[UUID, Conversation]] = {}
        self.stored: list[StoredMessage] = []
        self.usage: dict[tuple[UUID, date], tuple[int, Usage]] = {}
        self.user_ids: list[UUID] = []
        self._next_conversation = 0
        self._next_message = 0

    def get_conversation(self, user_id: UUID, conversation_id: int) -> Conversation | None:
        self.user_ids.append(user_id)
        owned = self.conversations.get(conversation_id)
        return owned[1] if owned and owned[0] == user_id else None

    def list_conversations(self, user_id: UUID, limit: int) -> list[Conversation]:
        self.user_ids.append(user_id)
        mine = [c for owner, c in self.conversations.values() if owner == user_id]
        return sorted(mine, key=lambda c: (c.updated_at, c.id), reverse=True)[:limit]

    def messages(
        self, user_id: UUID, conversation_id: int, limit: int, before: int | None = None
    ) -> tuple[list[StoredMessage], bool]:
        if self.get_conversation(user_id, conversation_id) is None:
            return [], False
        rows = [
            m
            for m in self.stored
            if m.conversation_id == conversation_id and (before is None or m.id < before)
        ]
        return rows[-limit:], len(rows) > limit

    def delete_conversation(self, user_id: UUID, conversation_id: int) -> bool:
        if self.get_conversation(user_id, conversation_id) is None:
            return False
        del self.conversations[conversation_id]
        self.stored = [m for m in self.stored if m.conversation_id != conversation_id]
        return True

    def reserve(self, user_id: UUID, day: date, limit: int) -> int | None:
        self.user_ids.append(user_id)
        count, tokens = self.usage.get((user_id, day), (0, Usage()))
        if limit <= 0 or count >= limit:
            return None
        self.usage[(user_id, day)] = (count + 1, tokens)
        return count + 1

    def release(self, user_id: UUID, day: date) -> None:
        self.user_ids.append(user_id)
        if (user_id, day) in self.usage:
            count, tokens = self.usage[(user_id, day)]
            self.usage[(user_id, day)] = (max(count - 1, 0), tokens)

    def record(self, user_id: UUID, day: date, usage: Usage) -> None:
        self.user_ids.append(user_id)
        if (user_id, day) in self.usage:
            count, tokens = self.usage[(user_id, day)]
            self.usage[(user_id, day)] = (count, tokens + usage)

    def used(self, user_id: UUID, day: date) -> int:
        self.user_ids.append(user_id)
        return self.usage.get((user_id, day), (0, Usage()))[0]

    def _message(
        self, conversation_id: int, role: ChatRole, content: str, at: datetime
    ) -> StoredMessage:
        self._next_message += 1
        return StoredMessage(
            self._next_message, conversation_id, role, content, None, None, None, [], None, at
        )

    def save_turn(self, user_id: UUID, turn: NewTurn) -> SavedTurn:
        self.user_ids.append(user_id)
        at = self._clock()
        if turn.conversation_id is None:
            self._next_conversation += 1
            conversation = Conversation(self._next_conversation, turn.title, at, at)
        else:
            found = self.get_conversation(user_id, turn.conversation_id)
            if found is None:
                raise ConversationGoneError
            conversation = replace(found, updated_at=at)
        self.conversations[conversation.id] = (user_id, conversation)
        question = replace(
            self._message(conversation.id, ChatRole.USER, turn.question, at), topic=turn.topic
        )
        reply = replace(
            self._message(conversation.id, ChatRole.ASSISTANT, turn.reply, at),
            status=turn.status,
            number_check=turn.number_check,
            tool_calls=turn.tool_calls,
            model=turn.model,
        )
        self.stored += [question, reply]
        if (user_id, turn.day) in self.usage:
            count, tokens = self.usage[(user_id, turn.day)]
            self.usage[(user_id, turn.day)] = (count, tokens + turn.usage)
        return SavedTurn(conversation, question, reply)
