"""The account sync never takes the whole pool from the market jobs (M9·1)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from swellchart.account.sync_store import CONNECTIONS, PostgresAccountSyncStore


class SlowPool:
    """Connections whose query does not come back until released."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.full = threading.Event()
        self.held = self.most = 0
        self._lock = threading.Lock()

    @contextmanager
    def connection(self) -> Iterator[SlowConnection]:
        with self._lock:
            self.held += 1
            self.most = max(self.most, self.held)
            if self.held >= CONNECTIONS:
                self.full.set()
        try:
            yield SlowConnection(self)
        finally:
            with self._lock:
                self.held -= 1


class SlowConnection:
    def __init__(self, pool: SlowPool) -> None:
        self.pool = pool

    @contextmanager
    def transaction(self) -> Iterator[None]:
        yield

    def execute(self, query: str, params: Any = None) -> SlowConnection:
        if query.startswith("select id, user_id"):
            self.pool.release.wait(10)
        return self

    def fetchall(self) -> list[Any]:
        return []


def test_at_most_two_connections_at_once() -> None:
    assert CONNECTIONS == 2
    pool = SlowPool()
    store = PostgresAccountSyncStore(pool)  # type: ignore[arg-type]
    threads = [threading.Thread(target=store.active, daemon=True) for _ in range(5)]
    for thread in threads:
        thread.start()
    assert pool.full.wait(5)
    threads[0].join(0.3)  # time for the others to get in, if they could
    assert pool.held == CONNECTIONS
    pool.release.set()
    for thread in threads:
        thread.join(5)
    assert (pool.most, pool.held) == (CONNECTIONS, 0)
