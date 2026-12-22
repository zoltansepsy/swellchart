"""The bot's side of the chat: `/start <code>` links it to a user, `/stop` unlinks it (spec:
Users and access › Engine, alerts and copilot).

Updates are read by long polling: the worker runs continuously anyway, and a webhook would need a
public endpoint and the token on the API. Each update is applied in one transaction with the
stored offset, so a crash redoes the whole update or none of it; the reply goes after the commit.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from html import escape

from swellchart.alerts.links import (
    CODE_PATTERN,
    Block,
    Link,
    LinkChange,
    TelegramStore,
    Unblock,
    Unlink,
    code_digest,
)
from swellchart.alerts.messages import screen_link
from swellchart.alerts.ratelimit import RateLimiter
from swellchart.alerts.telegram import TelegramClient, TelegramError, Update

log = logging.getLogger(__name__)

CONFLICT_WAIT = 30.0
MAX_BACKOFF = 60.0
CONFLICT_LOG_EVERY = timedelta(minutes=1)

GROUP_HINT = "Open a private chat with me to link Swellchart."
INVALID_CODE = (
    "This code is not valid any more: codes work once, for 15 minutes. "
    "Get a new one in Settings › Telegram."
)
UNLINKED = "This chat is unlinked. No more alerts will arrive here."


def parse_command(text: str) -> tuple[str, str | None]:
    """("start", "ABC") for "/start@SwellBot ABC"; ("", None) for anything but a command."""
    words = text.split()
    if not words or not words[0].startswith("/"):
        return "", None
    command = words[0][1:].split("@", 1)[0].lower()
    return command, words[1] if len(words) > 1 else None


class TelegramBot:
    def __init__(
        self,
        telegram: TelegramClient,
        store: TelegramStore,
        limiter: RateLimiter,
        *,
        clock: Callable[[], datetime],
        web_url: str | None,
        poll_timeout: int = 25,
    ) -> None:
        self._telegram = telegram
        self._store = store
        self._limiter = limiter
        self._clock = clock
        self._web_url = web_url
        self._poll_timeout = poll_timeout
        self._conflict_logged: datetime | None = None

    def start(self) -> None:
        self._store.set_bot_username(self._telegram.get_me())
        self._telegram.delete_webhook()  # getUpdates refuses to work while one is set

    def poll_once(self) -> int:
        updates = self._telegram.get_updates(
            self._store.update_offset(self._clock()), self._poll_timeout
        )
        for update in updates:
            self.handle(update)
        return len(updates)

    def handle(self, update: Update) -> None:
        now = self._clock()
        chat = update.chat_id
        private = update.chat_type == "private"
        change: LinkChange | None = None
        command, argument = "", None
        if chat is not None and private:
            if update.member_status == "kicked":
                change = Block(chat)
            elif update.member_status == "member":
                change = Unblock(chat)
            elif update.member_status is None:
                command, argument = parse_command(update.text or "")
                if command == "start" and argument and CODE_PATTERN.match(argument):
                    change = Link(
                        code_digest(argument),
                        chat,
                        update.username[:64] if update.username else None,
                        update.first_name[:128] if update.first_name else None,
                    )
                elif command == "stop":
                    change = Unlink(chat)
        outcome = self._store.apply_update(update.update_id, change, now)
        if not outcome.handled or chat is None or update.member_status is not None:
            return
        if not private:
            if parse_command(update.text or "")[0] == "start":
                self._reply(chat, GROUP_HINT)
            return
        found = None
        if not isinstance(change, Link | Unlink):
            found = self._store.chat_user(chat)
            # Strangers get an answer to /start and /status only.
            if found is None and parse_command(update.text or "")[0] not in ("start", "status"):
                return
        if isinstance(change, Link):
            if outcome.linked and outcome.user_id is not None:
                who = outcome.display_name or "your account"
                self._reply(
                    chat,
                    f"Linked. Swellchart alerts for {escape(who)} will arrive in this chat.",
                    wait=True,
                )
            else:
                self._reply(chat, INVALID_CODE)
        elif isinstance(change, Unlink):
            if outcome.user_id is not None:
                self._reply(chat, UNLINKED, wait=True)
        elif command == "start" and argument:
            self._reply(chat, INVALID_CODE)
        elif command == "status":
            self._reply(
                chat,
                "Not linked."
                if found is None
                else f"Linked to {escape(found[1] or 'your account')}.",
            )
        else:
            self._reply(chat, self._help())

    def _help(self) -> str:
        link = screen_link(self._web_url, "/settings/telegram")
        where = (
            f'<a href="{escape(link)}">Settings › Telegram</a>' if link else "Settings › Telegram"
        )
        return (
            f"To link this chat, open {where} in Swellchart and press Link Telegram.\n"
            "/status shows the link, /stop removes it."
        )

    def _reply(self, chat_id: int, text: str, *, wait: bool = False) -> None:
        """Waits for the chat's slot only to confirm a change; any other reply is dropped when
        the slot is taken, so one busy chat cannot hold up another member's linking."""
        if wait:
            self._limiter.wait(chat_id)
        elif not self._limiter.try_wait(chat_id):
            return
        try:
            self._telegram.send_message(chat_id, text)
        except TelegramError as exc:
            log.warning("Telegram reply failed: %s", exc)
        else:
            self._limiter.succeeded(chat_id)

    def run_forever(self, stop: threading.Event) -> None:
        started = False
        backoff = 1.0
        while not stop.is_set():
            try:
                if not started:
                    self.start()
                    started = True
                self.poll_once()
                backoff = 1.0
                continue
            except TelegramError as exc:
                if exc.kind == "unauthorized":
                    log.error("Telegram refused the bot token: the bot is off until a restart")
                    return
                if exc.kind == "conflict":
                    # Another poller, as for a moment during a deploy.
                    now = self._clock()
                    if (
                        self._conflict_logged is None
                        or now - self._conflict_logged >= CONFLICT_LOG_EVERY
                    ):
                        log.warning("Telegram: another worker is polling")
                        self._conflict_logged = now
                    stop.wait(CONFLICT_WAIT)
                    continue
                if exc.kind == "retry_after":
                    stop.wait(exc.retry_after or CONFLICT_WAIT)
                    continue
                log.warning("Telegram polling failed: %s", exc)
            except Exception:
                log.exception("Telegram bot failed")  # our errors carry no token
            stop.wait(backoff)
            backoff = min(backoff * 2, MAX_BACKOFF)
