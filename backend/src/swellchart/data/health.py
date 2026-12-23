"""Stale-feed logic and `health` events (spec: Data layer › Data quality).

A feed is stale when the *trading* time between its last bar's close and the end of the data its
source offers (`now` minus the source's delay) exceeds `after_bars` x its cadence, so a closed
market never makes a feed stale. A stale feed recovers when bars arrive again.

The delay is zero for exchange feeds. A CME source can end hours before now (#80): the delay is
measured when a new bar arrives, stored with the feed, and capped at `max_delay`. A poll that
brings nothing leaves it alone, so a source that stops moving turns the feed stale.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from swellchart.data.frame import Instrument
from swellchart.data.hours import TradingHours, trading_hours_for
from swellchart.domain import FeedState

NOTICEABLE_DELAY = timedelta(hours=1)  # a smaller delay is not worth a word


def delay_text(delay: timedelta | None) -> str | None:
    """ "about 8 h"; None for an unknown delay or one below an hour."""
    if delay is None or delay < NOTICEABLE_DELAY:
        return None
    return f"about {int(delay / timedelta(hours=1) + 0.5)} h"


def delay_seconds(delay: timedelta | None) -> int | None:
    return None if delay is None else int(delay.total_seconds())


def is_stale(
    last_bar_close: datetime,
    now: datetime,
    cadence: timedelta,
    hours: TradingHours,
    *,
    after_bars: float = 2.0,
    delay: timedelta = timedelta(0),
) -> bool:
    return hours.trading_time_between(last_bar_close, now - delay) > after_bars * cadence


@dataclass(frozen=True, slots=True)
class FeedRow:
    instrument_id: int
    cadence: timedelta
    last_bar_close: datetime
    last_received_at: datetime
    status: FeedState
    status_since: datetime
    source_delay: timedelta | None = None


@dataclass(frozen=True, slots=True)
class FeedTransition:
    instrument: str
    status: FeedState
    at: datetime
    last_bar_close: datetime
    source_delay: timedelta | None = None


def health_payload(t: FeedTransition) -> dict[str, Any]:
    """The `payload` of an `event` row of type 'health' (the web's FeedHealthEvent)."""
    return {
        "kind": "feed",
        "instrument": t.instrument,
        "status": t.status.value,
        "last_bar_close": t.last_bar_close.isoformat(),
        "since": t.at.isoformat(),
        "delay_seconds": delay_seconds(t.source_delay),
    }


class FeedStore(Protocol):
    def instruments(self) -> list[Instrument]: ...

    def feed_states(self) -> dict[int, FeedRow]: ...

    def record_bar(
        self,
        instrument_id: int,
        last_bar_close: datetime,
        cadence: timedelta,
        received_at: datetime,
        source_delay: timedelta | None = None,
    ) -> FeedRow:
        """Upsert the feed row and return it as it was before this bar changed its status."""
        ...

    def forget_feeds(self, instrument_ids: Collection[int]) -> int:
        """Delete these feeds' rows (products no longer active); the number deleted."""
        ...

    def set_feed_state(
        self,
        instrument_id: int,
        state: FeedState,
        at: datetime,
        ref_id: str,
        payload: dict[str, Any],
    ) -> bool:
        """Atomic: update only if the status differs, and then insert an `event` row (type
        'health', user null) in the same transaction. True if the status changed."""
        ...


class FeedHealth:
    def __init__(
        self,
        store: FeedStore,
        *,
        after_bars: float = 2.0,
        hours: Callable[[Instrument], TradingHours | None] = trading_hours_for,
        max_delay: timedelta = timedelta(0),
        ignored: Collection[str] = (),
    ) -> None:
        self._store = store
        self._after_bars = after_bars
        self._hours = hours
        self._max_delay = max_delay
        # Instrument keys `check` leaves alone (CME products that are switched off): an old worker
        # may write such a row again during a deployment, and nothing here would refresh it.
        self._ignored = frozenset(ignored)

    def _delay(self, row: FeedRow) -> timedelta:
        return min(row.source_delay or timedelta(0), self._max_delay)

    def _transition(
        self, inst: Instrument, state: FeedState, row: FeedRow, now: datetime
    ) -> FeedTransition | None:
        t = FeedTransition(inst.key, state, now, row.last_bar_close, row.source_delay)
        if self._store.set_feed_state(inst.id, state, now, inst.key, health_payload(t)):
            return t
        return None

    def record(
        self,
        instrument: Instrument,
        last_bar_close: datetime,
        cadence: timedelta,
        now: datetime,
        *,
        source_delay: timedelta | None = None,
    ) -> FeedTransition | None:
        """Called by live feeds (#9, #10) after each ingest; a stale feed becomes live again."""
        row = self._store.record_bar(instrument.id, last_bar_close, cadence, now, source_delay)
        if row.status is not FeedState.STALE:
            return None
        # A catch-up bar that is itself old does not make the feed live: the next check would
        # mark it stale again. Unknown hours keep the plain "any bar recovers" rule.
        hours = self._hours(instrument)
        if hours is not None and is_stale(
            row.last_bar_close,
            now,
            cadence,
            hours,
            after_bars=self._after_bars,
            delay=self._delay(row),
        ):
            return None
        return self._transition(instrument, FeedState.LIVE, row, now)

    def check(self, now: datetime) -> list[FeedTransition]:
        """Run every minute by the worker (#9): live -> stale when stale, stale -> live when not.
        Feeds whose trading hours are unknown are skipped."""
        by_id = {i.id: i for i in self._store.instruments()}
        out: list[FeedTransition] = []
        for instrument_id, row in self._store.feed_states().items():
            inst = by_id.get(instrument_id)
            hours = None if inst is None else self._hours(inst)
            if inst is None or hours is None or inst.key in self._ignored:
                continue
            stale = is_stale(
                row.last_bar_close,
                now,
                row.cadence,
                hours,
                after_bars=self._after_bars,
                delay=self._delay(row),
            )
            wanted = FeedState.STALE if stale else FeedState.LIVE
            if wanted is not row.status:
                t = self._transition(inst, wanted, row, now)
                if t is not None:
                    out.append(t)
        return out
