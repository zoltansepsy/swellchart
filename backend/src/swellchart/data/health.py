"""Stale-feed logic and `health` events (spec: Data layer › Data quality).

A feed is stale when the *trading* time since its last bar's close exceeds `after_bars` x its
cadence, so a closed market never makes a feed stale. A stale feed recovers when bars arrive again.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from swellchart.data.frame import Instrument
from swellchart.data.hours import TradingHours, trading_hours_for
from swellchart.domain import FeedState


def is_stale(
    last_bar_close: datetime,
    now: datetime,
    cadence: timedelta,
    hours: TradingHours,
    *,
    after_bars: float = 2.0,
) -> bool:
    return hours.trading_time_between(last_bar_close, now) > after_bars * cadence


@dataclass(frozen=True, slots=True)
class FeedRow:
    instrument_id: int
    cadence: timedelta
    last_bar_close: datetime
    last_received_at: datetime
    status: FeedState
    status_since: datetime


@dataclass(frozen=True, slots=True)
class FeedTransition:
    instrument: str
    status: FeedState
    at: datetime
    last_bar_close: datetime


def health_payload(t: FeedTransition) -> dict[str, Any]:
    """The `payload` of an `event` row of type 'health' (the web's FeedHealthEvent)."""
    return {
        "kind": "feed",
        "instrument": t.instrument,
        "status": t.status.value,
        "last_bar_close": t.last_bar_close.isoformat(),
        "since": t.at.isoformat(),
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
    ) -> FeedRow:
        """Upsert the feed row and return it as it was before this bar changed its status."""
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
    ) -> None:
        self._store = store
        self._after_bars = after_bars
        self._hours = hours

    def _transition(
        self, inst: Instrument, state: FeedState, close: datetime, now: datetime
    ) -> FeedTransition | None:
        t = FeedTransition(inst.key, state, now, close)
        if self._store.set_feed_state(inst.id, state, now, inst.key, health_payload(t)):
            return t
        return None

    def record(
        self, instrument: Instrument, last_bar_close: datetime, cadence: timedelta, now: datetime
    ) -> FeedTransition | None:
        """Called by live feeds (#9, #10) after each ingest; a stale feed becomes live again."""
        row = self._store.record_bar(instrument.id, last_bar_close, cadence, now)
        if row.status is not FeedState.STALE:
            return None
        # A catch-up bar that is itself old does not make the feed live: the next check would
        # mark it stale again. Unknown hours keep the plain "any bar recovers" rule.
        hours = self._hours(instrument)
        if hours is not None and is_stale(
            row.last_bar_close, now, cadence, hours, after_bars=self._after_bars
        ):
            return None
        return self._transition(instrument, FeedState.LIVE, row.last_bar_close, now)

    def check(self, now: datetime) -> list[FeedTransition]:
        """Run every minute by the worker (#9): live -> stale when stale, stale -> live when not.
        Feeds whose trading hours are unknown are skipped."""
        by_id = {i.id: i for i in self._store.instruments()}
        out: list[FeedTransition] = []
        for instrument_id, row in self._store.feed_states().items():
            inst = by_id.get(instrument_id)
            hours = None if inst is None else self._hours(inst)
            if inst is None or hours is None:
                continue
            stale = is_stale(
                row.last_bar_close, now, row.cadence, hours, after_bars=self._after_bars
            )
            wanted = FeedState.STALE if stale else FeedState.LIVE
            if wanted is not row.status:
                t = self._transition(inst, wanted, row.last_bar_close, now)
                if t is not None:
                    out.append(t)
        return out
