"""Telegram's limits: about one message a second per chat and 30 a second overall."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

MAX_PAUSE = 30.0  # a bot-wide pause; each limited chat keeps its own back-off


class RateLimiter:
    """Thread-safe: the sender and the bot's replies share one. A slot is reserved under the lock
    and waited for outside it, and is never more than a few seconds away. A 429's back-off is not
    a slot: it is only recorded, for the caller to skip the chat rather than sleep."""

    def __init__(
        self,
        *,
        per_chat_seconds: float = 1.0,
        global_per_second: int = 25,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._per_chat = per_chat_seconds
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next_chat: dict[int, float] = {}
        self._recent: deque[float] = deque(maxlen=global_per_second)
        self._backed_off: dict[int, float] = {}  # chat -> until
        self._paused_until = 0.0
        self._limited: set[int] = set()  # chats whose last answer was a 429
        self._since_success: set[int] = set()  # chats limited since anything was last delivered
        self._paused_since_success = False

    def wait(self, chat_id: int) -> None:
        """Sleeps until both limits allow one message to the chat."""
        with self._lock:
            now = self._clock()
            at = max(now, self._next_chat.get(chat_id, now))
            if len(self._recent) == self._recent.maxlen:
                at = max(at, self._recent[0] + 1.0)
            self._recent.append(at)
            self._next_chat[chat_id] = at + self._per_chat
        if at > now:
            self._sleep(at - now)

    def try_wait(self, chat_id: int) -> bool:
        """Takes a slot only if one is free now; never sleeps."""
        with self._lock:
            now = self._clock()
            full = len(self._recent) == self._recent.maxlen and self._recent[0] + 1.0 > now
            if full or max(self._next_chat.get(chat_id, now), self._until(chat_id)) > now:
                return False
            self._recent.append(now)
            self._next_chat[chat_id] = now + self._per_chat
            return True

    def _until(self, chat_id: int) -> float:
        return max(self._backed_off.get(chat_id, 0.0), self._paused_until)

    def back_off(self, chat_id: int, seconds: float) -> None:
        """After a 429: nothing more to this chat for that long. Telegram does not say whether
        the limit is the chat's or the bot's: it is taken as the bot's only when a second chat is
        limited with nothing delivered to anyone since the first, and then everything pauses,
        for `MAX_PAUSE` at most. One pause only until something is delivered: further refusals
        may be more chats with their own limit, and each keeps its own back-off anyway."""
        with self._lock:
            now = self._clock()
            self._backed_off[chat_id] = max(self._backed_off.get(chat_id, 0.0), now + seconds)
            self._limited.add(chat_id)
            self._since_success.add(chat_id)
            if len(self._since_success) > 1 and not self._paused_since_success:
                self._paused_since_success = True
                self._paused_until = now + min(seconds, MAX_PAUSE)

    def succeeded(self, chat_id: int) -> None:
        """A message was delivered: the bot as a whole is not limited."""
        with self._lock:
            self._limited.discard(chat_id)
            self._since_success.clear()
            self._paused_since_success = False

    def was_limited(self, chat_id: int) -> bool:
        """Whether the chat's last answer was a 429: such chats are tried after the others."""
        with self._lock:
            return chat_id in self._limited

    def backed_off(self, chat_id: int) -> float:
        """Seconds until the chat's own back-off ends, 0 if it has none."""
        with self._lock:
            return max(0.0, self._backed_off.get(chat_id, 0.0) - self._clock())

    def backed_off_chats(self) -> set[int]:
        with self._lock:
            now = self._clock()
            return {chat for chat, until in self._backed_off.items() if until > now}

    def paused(self) -> float:
        """Seconds until anything may be sent again, 0 if now."""
        with self._lock:
            return max(0.0, self._paused_until - self._clock())
