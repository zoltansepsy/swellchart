"""Telegram's limits: about one message a second per chat and 30 a second overall."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable


class RateLimiter:
    """Thread-safe: the sender and the bot's replies share one. A slot is reserved under the lock
    and waited for outside it."""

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

    def back_off(self, chat_id: int, seconds: float) -> None:
        """After a 429: nothing more to this chat for that long."""
        with self._lock:
            until = self._clock() + seconds
            self._next_chat[chat_id] = max(self._next_chat.get(chat_id, until), until)
