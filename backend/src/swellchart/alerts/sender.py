"""Delivers due alerts (spec: Alerts). Claim, then send outside any transaction, then record.

Delivery is at-least-once at Telegram's edge: a crash after Telegram accepted a message but before
its result is stored sends it again after `CLAIM_TIMEOUT`. A rare duplicate is preferred to a lost
invalidation.

No chat can hold up the others: chats take turns, one message each, a chat gets at most
`MESSAGES_PER_CHAT` a run, and a 429 moves the chat's alerts to later instead of sleeping.
"""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from swellchart.alerts.messages import render_batch
from swellchart.alerts.model import Claimed, Delivery, Outcome
from swellchart.alerts.ratelimit import RateLimiter
from swellchart.alerts.store import AlertStore
from swellchart.alerts.telegram import TelegramClient, TelegramError

log = logging.getLogger(__name__)

UNAUTHORIZED_LOG_EVERY = timedelta(minutes=10)
MESSAGES_PER_CHAT = 4  # a second apart, so a run waits a few seconds at most

_OUTCOMES: dict[str, Outcome] = {
    "retry_after": "retry_after",
    "forbidden": "blocked",
    "bad_request": "rejected",
    "unauthorized": "unauthorized",
    "conflict": "transient",
    "transient": "transient",
}


@dataclass(frozen=True, slots=True)
class SendReport:
    sent: int = 0  # alerts
    retried: int = 0
    failed: int = 0


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


@dataclass
class _Chat:
    claimed: Claimed
    messages: deque[tuple[str, tuple[int, ...]]]
    tried: int = 0

    def delivery(
        self,
        ids: tuple[int, ...],
        outcome: Outcome,
        *,
        message_id: int | None = None,
        error: str | None = None,
        retry_after: float | None = None,
    ) -> Delivery:
        c = self.claimed
        return Delivery(c.user_id, c.chat_id, ids, outcome, message_id, error, retry_after)

    def rest(self) -> tuple[int, ...]:
        """The ids of the messages not tried, which leave the queue."""
        ids = tuple(i for _, message in self.messages for i in message)
        self.messages.clear()
        return ids


class AlertSender:
    def __init__(
        self,
        store: AlertStore,
        telegram: TelegramClient,
        limiter: RateLimiter,
        *,
        clock: Callable[[], datetime] | None = None,
        max_per_run: int = 100,
    ) -> None:
        self._store = store
        self._telegram = telegram
        self._limiter = limiter
        self._clock = clock  # when a result is stored; the run's start without one
        self._max = max_per_run
        self._unauthorized_logged: datetime | None = None
        self._counts = {"sent": 0, "retried": 0, "failed": 0}
        self._bad_token = False
        self._backed_off: set[int] = set()

    def run(self, now: datetime) -> SendReport:
        if self._limiter.paused():
            return SendReport()
        self._counts = {"sent": 0, "retried": 0, "failed": 0}
        self._bad_token = False
        # Taken before the claim: a back-off that ends during the run still holds for it, so
        # what is newer cannot overtake the older alerts moved to the back-off's end.
        self._backed_off = self._limiter.backed_off_chats()
        chats = [
            _Chat(c, deque(render_batch(c.alerts, _zone(c.tz), now)))
            for c in self._store.claim_due(now, self._max)
        ]
        # Chats that were just refused go last, so they cannot pause the bot before the others
        # have had their turn.
        chats.sort(key=lambda c: self._limiter.was_limited(c.claimed.chat_id))
        while chats:
            for chat in chats:
                self._turn(chat, now)
            chats = [c for c in chats if c.messages]
        if self._bad_token and (
            self._unauthorized_logged is None
            or now - self._unauthorized_logged >= UNAUTHORIZED_LOG_EVERY
        ):
            log.error("Telegram refused the bot token: check TELEGRAM_BOT_TOKEN")
            self._unauthorized_logged = now
        report = SendReport(**self._counts)
        if report != SendReport():
            log.info("alerts delivery: %s", report)
        return report

    def _turn(self, chat: _Chat, now: datetime) -> None:
        """Sends the chat's next message, or gives back what is left of it."""
        chat_id = chat.claimed.chat_id
        if self._bad_token:
            self._record(chat.delivery(chat.rest(), "unauthorized"), now)
            return
        wait = self._limiter.backed_off(chat_id)
        # A chat's alerts move to the end of its own back-off.
        if wait or chat_id in self._backed_off:
            self._record(chat.delivery(chat.rest(), "retry_after", retry_after=wait), now)
            return
        if self._limiter.paused():  # the others stay due
            self._record(chat.delivery(chat.rest(), "deferred"), now)
            return
        if chat.tried >= MESSAGES_PER_CHAT:
            self._record(chat.delivery(chat.rest(), "deferred"), now)
            return
        chat.tried += 1
        text, ids = chat.messages.popleft()
        self._limiter.wait(chat_id)
        try:
            message_id = self._telegram.send_message(chat_id, text)
        except TelegramError as exc:
            self._failed(chat, ids, exc, now)
        else:
            self._limiter.succeeded(chat_id)
            self._record(chat.delivery(ids, "sent", message_id=message_id), now)

    def _failed(self, chat: _Chat, ids: tuple[int, ...], exc: TelegramError, now: datetime) -> None:
        outcome = _OUTCOMES[exc.kind]
        if outcome == "rejected" and len(ids) > 1:
            # One bad alert must not fail those joined with it: each goes alone.
            zone = _zone(chat.claimed.tz)
            alone = [
                message
                for a in chat.claimed.alerts
                if a.id in ids
                for message in render_batch([a], zone, now)
            ]
            chat.messages.extendleft(reversed(alone))
            return
        if outcome == "retry_after":
            self._limiter.back_off(chat.claimed.chat_id, exc.retry_after or 0)
        if outcome == "unauthorized":
            self._bad_token = True
        if outcome in ("retry_after", "blocked", "unauthorized"):
            ids += chat.rest()  # the same answer holds for the chat's other messages
        self._record(
            chat.delivery(ids, outcome, error=exc.description, retry_after=exc.retry_after), now
        )

    def _record(self, delivery: Delivery, now: datetime) -> None:
        self._store.finish([delivery], self._clock() if self._clock else now)
        n = len(delivery.alert_ids)
        if delivery.outcome == "sent":
            self._counts["sent"] += n
        elif delivery.outcome in ("retry_after", "transient"):
            self._counts["retried"] += n
        elif delivery.outcome in ("blocked", "rejected"):
            self._counts["failed"] += n
