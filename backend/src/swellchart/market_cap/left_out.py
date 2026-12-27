"""Which stored samples the line leaves out (`checks.faulty`), remembered by the process.

Judging nine years of samples takes a few seconds, too long for a request: it runs on a thread of
its own, when first asked for and then once a day, for samples the history loader has filled in
since. Until the first is ready nothing is left out; a later one is served the old result until it
is done. The newest hours are judged at each request, as they are few."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from swellchart.domain import MarketCapSource
from swellchart.market_cap.checks import FAULT, NEAR, faulty
from swellchart.market_cap.store import MarketCapStore

log = logging.getLogger(__name__)

AGAIN_AFTER = timedelta(days=1)
# After a judging that failed.
RETRY_AFTER = timedelta(minutes=10)


@dataclass(frozen=True, slots=True)
class _Judged:
    first: datetime  # the oldest sample then: older ones loaded since change the whole
    at: datetime
    final: datetime  # everything before this is judged for good
    out: frozenset[datetime]


def _on_a_thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="market-cap-judging", daemon=True).start()


class LeftOut:
    def __init__(self, run: Callable[[Callable[[], None]], None] = _on_a_thread) -> None:
        self._run = run
        self._judged: dict[MarketCapSource, _Judged] = {}
        self._running: set[MarketCapSource] = set()
        self._not_before: dict[MarketCapSource, datetime] = {}
        self._lock = threading.Lock()  # guards the three above, never held over a query

    def times(
        self, store: MarketCapStore, source: MarketCapSource, now: datetime
    ) -> frozenset[datetime]:
        first, last = store.first_ts(source), store.last(source)
        if first is None or last is None:
            return frozenset()
        with self._lock:
            judged = self._judged.get(source)
            start = (
                (judged is None or judged.first != first or now - judged.at >= AGAIN_AFTER)
                and source not in self._running
                and now >= self._not_before.get(source, now)
            )
            if start:
                self._running.add(source)
        if start:
            self._run(lambda: self._judge_all(store, source, first, last.ts, now))
        with self._lock:
            judged = self._judged.get(source)
        if judged is None:
            return frozenset()

        low = judged.final
        read = store.around_moves(source, low, spread=FAULT, near=NEAR)
        out = judged.out.union(ts for ts in faulty(read) if ts >= low)
        # The newest samples still get neighbours, and the collector may store one late.
        final = max(low, last.ts - 2 * NEAR)
        newer = _Judged(judged.first, judged.at, final, frozenset(t for t in out if t < final))
        with self._lock:
            if self._judged.get(source) is judged:
                self._judged[source] = newer
        return out

    def _judge_all(
        self,
        store: MarketCapStore,
        source: MarketCapSource,
        first: datetime,
        last: datetime,
        now: datetime,
    ) -> None:
        try:
            final = last - 2 * NEAR
            read = store.around_moves(source, None, spread=FAULT, near=NEAR)
            judged = _Judged(first, now, final, frozenset(t for t in faulty(read) if t < final))
        except Exception:
            log.exception("judging the market cap samples of %s failed", source.value)
            with self._lock:
                self._not_before[source] = now + RETRY_AFTER
                self._running.discard(source)
            return
        with self._lock:
            self._judged[source] = judged
            self._running.discard(source)
