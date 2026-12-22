"""Telegram's limits: about one message a second per chat and 30 a second overall."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable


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
        """After a 429: nothing more to this chat for that long. A second chat backed off at the
        same time means the limit is the bot's, not the chat's, so everything pauses."""
        with self._lock:
            now = self._clock()
            if any(until > now for c, until in self._backed_off.items() if c != chat_id):
                self._paused_until = max(self._paused_until, now + seconds)
            self._backed_off[chat_id] = max(self._backed_off.get(chat_id, 0.0), now + seconds)

    def backed_off(self, chat_id: int) -> float:
        """Seconds until the chat may be tried again, 0 if now."""
        with self._lock:
            return max(0.0, self._until(chat_id) - self._clock())

    def paused(self) -> float:
        """Seconds until anything may be sent again, 0 if now."""
        with self._lock:
            return max(0.0, self._paused_until - self._clock())
