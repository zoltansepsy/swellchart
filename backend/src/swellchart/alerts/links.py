"""Linking a Telegram chat to a user with a one-time code (spec: Users and access › Engine,
alerts and copilot). Only the code's SHA-256 digest is stored.

The bot's methods act on behalf of a chat; the API's take the user id and filter on it.
`PostgresTelegramStore` opens one `exact_connection` per method and never a second one inside it.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from psycopg_pool import ConnectionPool

from swellchart.alerts.model import TelegramLink, TelegramStatus
from swellchart.alerts.store import write_event
from swellchart.db import exact_connection, get_pool

LINK_CODE_TTL = timedelta(minutes=15)
# Telegram picks a random next update_id after a week without updates, so a stored offset is only
# trusted while it is recent. Unconfirmed updates are kept for 24 hours: after that long there is
# nothing an older offset could skip.
OFFSET_TTL = timedelta(days=1)
CODE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16}$")


def code_digest(code: str) -> bytes:
    return hashlib.sha256(code.encode()).digest()


def new_link_code() -> tuple[str, bytes]:
    code = secrets.token_urlsafe(12)  # 16 characters
    return code, code_digest(code)


def deep_link(bot_username: str, code: str) -> str:
    return f"https://t.me/{bot_username}?start={code}"


def chat_label(link: TelegramLink) -> str:
    if link.username:
        return f"@{link.username}"
    return link.first_name or "Telegram chat"


@dataclass(frozen=True, slots=True)
class Link:
    digest: bytes
    chat_id: int
    username: str | None
    first_name: str | None


@dataclass(frozen=True, slots=True)
class Unlink:
    chat_id: int


@dataclass(frozen=True, slots=True)
class Block:
    chat_id: int


@dataclass(frozen=True, slots=True)
class Unblock:
    chat_id: int


LinkChange = Link | Unlink | Block | Unblock


@dataclass(frozen=True, slots=True)
class UpdateOutcome:
    handled: bool  # False: this update was handled before
    user_id: UUID | None = None
    display_name: str | None = None
    linked: bool = False  # a Link change that linked


class TelegramStore(Protocol):
    # The bot (worker) ----------------------------------------------------------------------------
    def set_bot_username(self, username: str | None) -> None: ...

    def update_offset(self, now: datetime) -> int:
        """The next update to ask for; 0 (whatever is queued) once OFFSET_TTL has passed."""
        ...

    def apply_update(
        self, update_id: int, change: LinkChange | None, now: datetime
    ) -> UpdateOutcome:
        """One transaction: advances the offset past `update_id` and applies the change."""
        ...

    def chat_user(self, chat_id: int) -> tuple[UUID, str | None] | None:
        """(user, display name) of a linked chat."""
        ...

    # The signed-in user (API) -----------------------------------------------------------------
    def status(self, user_id: UUID) -> TelegramStatus: ...

    def create_code(self, user_id: UUID, digest: bytes, expires_at: datetime) -> None: ...

    def unlink(self, user_id: UUID, now: datetime) -> bool: ...


EVENTS = {
    "linked": ("telegram_linked", "Telegram linked"),
    "unlinked": ("telegram_unlinked", "Telegram unlinked"),
    "blocked": ("telegram_blocked", "Telegram cannot reach your chat"),
}


def event_payload(what: str) -> dict[str, str]:
    kind, summary = EVENTS[what]
    return {"kind": kind, "summary": summary}


class PostgresTelegramStore:
    """`TelegramStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def set_bot_username(self, username: str | None) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute("update telegram_bot_state set bot_username = %s where id = 1", [username])

    def update_offset(self, now: datetime) -> int:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select update_offset from telegram_bot_state where id = 1 and updated_at > %s",
                [now - OFFSET_TTL],
            ).fetchone()
        return int(row[0]) if row else 0

    def apply_update(
        self, update_id: int, change: LinkChange | None, now: datetime
    ) -> UpdateOutcome:
        with exact_connection(self._pool()) as conn, conn.transaction():
            advanced = conn.execute(
                "update telegram_bot_state set update_offset = %s, updated_at = %s "
                "where id = 1 and (update_offset <= %s or updated_at <= %s) returning 1",
                [update_id + 1, now, update_id, now - OFFSET_TTL],
            ).fetchone()
            if advanced is None:
                return UpdateOutcome(False)
            user_id: UUID | None = None
            event: str | None = None
            match change:
                case Link():
                    held = conn.execute(
                        "select user_id from telegram_link where chat_id = %s", [change.chat_id]
                    ).fetchone()
                    row = conn.execute(
                        "select private.consume_telegram_link_code(%s, %s, %s, %s, %s)",
                        [change.digest, change.chat_id, change.username, change.first_name, now],
                    ).fetchone()
                    user_id = row[0] if row else None
                    event = "linked" if user_id else None
                    if held and user_id and held[0] != user_id:  # the chat moved away from them
                        write_event(conn, held[0], "telegram", event_payload("unlinked"))
                case Unlink():
                    row = conn.execute(
                        "delete from telegram_link where chat_id = %s returning user_id",
                        [change.chat_id],
                    ).fetchone()
                    user_id = row[0] if row else None
                    event = "unlinked" if user_id else None
                case Block():
                    row = conn.execute(
                        "update telegram_link set blocked_at = %s "
                        "where chat_id = %s and blocked_at is null returning user_id",
                        [now, change.chat_id],
                    ).fetchone()
                    user_id = row[0] if row else None
                    event = "blocked" if user_id else None
                case Unblock():
                    row = conn.execute(
                        "update telegram_link set blocked_at = null "
                        "where chat_id = %s and blocked_at is not null returning user_id",
                        [change.chat_id],
                    ).fetchone()
                    user_id = row[0] if row else None
                    event = "linked" if user_id else None
            if user_id is None:
                return UpdateOutcome(True)
            if event is not None:
                write_event(conn, user_id, "telegram", event_payload(event))
            name = conn.execute(
                "select display_name from private.app_user where user_id = %s", [user_id]
            ).fetchone()
        return UpdateOutcome(
            True, user_id, name[0] if name else None, linked=isinstance(change, Link)
        )

    def chat_user(self, chat_id: int) -> tuple[UUID, str | None] | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select l.user_id, m.display_name from telegram_link l "
                "join private.app_user m on m.user_id = l.user_id where l.chat_id = %s",
                [chat_id],
            ).fetchone()
        return (row[0], row[1]) if row else None

    def status(self, user_id: UUID) -> TelegramStatus:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select b.bot_username, l.username, l.first_name, l.linked_at, l.blocked_at "
                "from telegram_bot_state b left join telegram_link l on l.user_id = %s "
                "where b.id = 1",
                [user_id],
            ).fetchone()
        if row is None:
            return TelegramStatus(None, None)
        link = None if row[3] is None else TelegramLink(row[1], row[2], row[3], row[4])
        return TelegramStatus(row[0], link)

    def create_code(self, user_id: UUID, digest: bytes, expires_at: datetime) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute(
                "select private.create_telegram_link_code(%s, %s, %s)",
                [user_id, digest, expires_at],
            )

    def unlink(self, user_id: UUID, now: datetime) -> bool:
        with exact_connection(self._pool()) as conn, conn.transaction():
            row = conn.execute(
                "delete from telegram_link where user_id = %s returning 1", [user_id]
            ).fetchone()
            # A code asked for before unlinking must not link a chat afterwards.
            conn.execute("delete from telegram_link_code where user_id = %s", [user_id])
            if row is not None:
                write_event(conn, user_id, "telegram", event_payload("unlinked"))
        return row is not None


def get_telegram_store() -> TelegramStore:
    return PostgresTelegramStore()
