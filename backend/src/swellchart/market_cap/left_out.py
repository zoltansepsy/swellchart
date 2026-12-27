"""Which stored samples the line leaves out (`checks.faulty`), remembered by the process.

Judging nine years of samples takes a few seconds, and an old sample's neighbours do not change,
so the history is judged once and after that only its newest hours. All of it is judged again after
a day, for samples the history loader has filled in since."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

from swellchart.domain import MarketCapSource
from swellchart.market_cap.checks import FAULT, NEAR, faulty
from swellchart.market_cap.store import MarketCapStore

AGAIN_AFTER = timedelta(days=1)


@dataclass(slots=True)
class _Judged:
    first: datetime  # the oldest sample then: older ones loaded since change the whole
    at: datetime
    final: datetime | None  # everything before this is judged for good
    out: frozenset[datetime]


class LeftOut:
    def __init__(self) -> None:
        self._judged: dict[MarketCapSource, _Judged] = {}
        # One judging at a time: a second request waits for the first instead of repeating it.
        self._lock = threading.Lock()

    def times(
        self, store: MarketCapStore, source: MarketCapSource, now: datetime
    ) -> frozenset[datetime]:
        first, last = store.first_ts(source), store.last(source)
        if first is None or last is None:
            return frozenset()
        with self._lock:
            judged = self._judged.get(source)
            if judged is None or judged.first != first or now - judged.at >= AGAIN_AFTER:
                judged = _Judged(first, now, None, frozenset())
            low = judged.final
            found = [
                ts
                for ts in faulty(store.around_moves(source, low, spread=FAULT, near=NEAR))
                if low is None or ts >= low
            ]
            out = judged.out.union(found)
            # The newest samples still get neighbours, and the collector may store one late.
            final = last.ts - 2 * NEAR
            judged.final = final if low is None else max(low, final)
            judged.out = frozenset(ts for ts in out if ts < judged.final)
            self._judged[source] = judged
            return out
