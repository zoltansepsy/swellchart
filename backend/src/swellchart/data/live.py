"""The live crypto 1m feeds (spec: Data layer › Sources, Data quality), by REST polling.

Every minute a feed asks for the bars since its newest stored bar (minus a short overlap, so a
minute an exchange revised or published late is stored again; an hour back instead when that bar
is older than the 1m retention), validates and stores them through
`CandleService.ingest`, records feed health, and hands what the ingest closed or revised to the
bar-close dispatcher. A refused poll is tried again within its minute.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

import polars as pl

from swellchart.data.backfill import utcnow
from swellchart.data.exchanges import (
    CryptoSource,
    ExchangeClient,
    FeedUnavailable,
    bars_between,
    fetch_bars,
)
from swellchart.data.frame import Candle, Instrument
from swellchart.data.health import FeedHealth, FeedTransition
from swellchart.data.quality import HoleRange
from swellchart.data.service import CandleService, IngestResult
from swellchart.data.store import MarketReader
from swellchart.data.timeframes import bucket_start
from swellchart.domain import FeedState, Timeframe
from swellchart.settings import DataSettings

log = logging.getLogger(__name__)

LIVE_START = timedelta(hours=1)  # where a feed with no stored bars starts
CADENCE = timedelta(minutes=1)
# A refused poll is tried again within its minute, at spread-out moments: the outgoing address is
# shared, and a rate limit counts everyone on it.
RETRY_WAITS: tuple[tuple[float, float], ...] = ((3.0, 6.0), (8.0, 14.0))  # seconds, uniform
RETRY_UNTIL = timedelta(seconds=25)  # no try starts later than this after the poll began
_PRICES = ["o", "h", "l", "c", "v"]


class CloseSink(Protocol):
    """`BarCloseDispatcher` implements it."""

    def submit_result(self, result: IngestResult, now: datetime) -> int: ...


class SerialFeedHealth:
    """FeedHealth whose record and check never interleave (one lock): a check reading a feed row
    while a poll records a new bar would otherwise mark a fresh feed stale."""

    def __init__(self, health: FeedHealth) -> None:
        self._health = health
        self._lock = threading.Lock()

    def record(
        self,
        instrument: Instrument,
        last_bar_close: datetime,
        cadence: timedelta,
        now: datetime,
        *,
        source_delay: timedelta | None = None,
    ) -> FeedTransition | None:
        with self._lock:
            transition = self._health.record(
                instrument, last_bar_close, cadence, now, source_delay=source_delay
            )
        if transition is not None:
            _log_transition(transition)
        return transition

    def check(self, now: datetime) -> list[FeedTransition]:
        with self._lock:
            transitions = self._health.check(now)
        for t in transitions:
            _log_transition(t)
        return transitions


def _log_transition(t: FeedTransition) -> None:
    if t.status is FeedState.STALE:
        log.warning("Feed %s is stale: last bar closed at %s", t.instrument, t.last_bar_close)
    else:
        log.info("Feed %s is live again", t.instrument)


@dataclass(frozen=True, slots=True)
class PollReport:
    instrument: str
    since: datetime
    stored: int
    rejected: int
    spikes: int
    closed: int
    newest_close: datetime | None
    transition: FeedTransition | None


class CryptoFeed:
    def __init__(
        self,
        source: CryptoSource,
        instrument: Instrument,
        client: ExchangeClient,
        service: CandleService,
        reader: MarketReader,
        health: SerialFeedHealth,
        sink: CloseSink,
        settings: DataSettings,
        *,
        clock: Callable[[], datetime] = utcnow,
        sleep: Callable[[float], None] = time.sleep,
        spread: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self.source = source
        self.instrument = instrument
        self._client = client
        self._service = service
        self._reader = reader
        self._health = health
        self._sink = sink
        self._settings = settings
        self._clock = clock
        self._sleep = sleep
        self._spread = spread
        # Retries only after a minute that worked: during a long refusal or a ban, one call a
        # minute. A new worker counts as having worked.
        self._last_poll_worked = True
        # Where the last repair gave up: the next one starts after it. In memory only, so a
        # restart begins with the oldest again.
        self._holes_after: datetime | None = None

    def poll(self, now: datetime) -> PollReport:
        """One minute's poll. A transient refusal is tried again, at most twice and not late in
        the minute, unless the previous minute's poll failed too; any other error is raised at
        once."""
        waits = list(RETRY_WAITS) if self._last_poll_worked else []
        self._last_poll_worked = False
        report = self._poll_with_retries(now, waits)
        self._last_poll_worked = True
        return report

    def _poll_with_retries(self, now: datetime, waits: list[tuple[float, float]]) -> PollReport:
        inst = self.instrument
        # Read before the first try: bars a failed try stored still revive the feed.
        last = self._reader.latest_bar(inst.id, Timeframe.M1)
        prev_close = None if last is None else last.ts_open + CADENCE
        started = self._clock()
        while True:
            try:
                return self._poll_once(now, prev_close, last)
            except FeedUnavailable as exc:
                if not waits:
                    raise
                wait = self._spread(*waits.pop(0))
                if self._clock() - started + timedelta(seconds=wait) > RETRY_UNTIL:
                    raise
                log.info("%s: %s; trying again in %.0f s", inst.key, exc, wait)
                self._sleep(wait)
                now = self._clock()
                last = self._reader.latest_bar(inst.id, Timeframe.M1)  # a failed try stores too

    def _poll_once(
        self, now: datetime, prev_close: datetime | None, last: Candle | None
    ) -> PollReport:
        inst = self.instrument
        if last is None:
            since = bucket_start(now, Timeframe.M1) - LIVE_START
            log.warning(
                "%s has no stored bars: starting an hour back. Run `swellchart-data backfill %s`",
                inst.key,
                inst.key,
            )
        elif now - (last.ts_open + CADENCE) > timedelta(
            days=self._settings.one_minute_days_in_postgres
        ):
            # A history loaded in stages ends long ago: catching up from there would page
            # through years in one poll, with no higher bars that old.
            since = bucket_start(now, Timeframe.M1) - LIVE_START
            log.warning(
                "%s: the newest stored bar closed at %s, more than %d days ago: starting an hour "
                "back. The minutes between need `swellchart-data backfill %s`",
                inst.key,
                (last.ts_open + CADENCE).isoformat(),
                self._settings.one_minute_days_in_postgres,
                inst.key,
            )
        else:
            since = last.ts_open + CADENCE - self._settings.live_overlap_minutes * CADENCE
        stored = rejected = spikes = closed = 0
        newest: datetime | None = None
        spike_minutes: list[datetime] = []
        for page in fetch_bars(self._client, self.source, since, now, now=now):
            page_last = page["ts_open"].max()
            if isinstance(page_last, datetime) and (newest is None or page_last + CADENCE > newest):
                newest = page_last + CADENCE
            fresh = self._changed(page)
            if fresh.is_empty():
                continue
            result = self._service.ingest(inst, fresh, now=now)
            closed += self._sink.submit_result(result, now)
            stored += result.stored
            rejected += len(result.rejected)
            spikes += len(result.spikes)
            spike_minutes.extend(result.spikes)
        transition = None
        if newest is not None and (prev_close is None or newest > prev_close):
            # Overlap minutes stored again must never revive a stale feed.
            transition = self._health.record(inst, newest, CADENCE, now)
        if spike_minutes:
            log.info("%s: %d spike minutes flagged: %s", inst.key, spikes, spike_minutes[:5])
        log.debug("%s: polled since %s: %d stored, %d closed bars", inst.key, since, stored, closed)
        return PollReport(inst.key, since, stored, rejected, spikes, closed, newest, transition)

    def _changed(self, page: pl.DataFrame) -> pl.DataFrame:
        """The bars of `page` that are not already stored with the same prices and volume. A
        re-fetched overlap minute that did not change must not revise (and so re-dispatch) bars."""
        first, last = page["ts_open"].min(), page["ts_open"].max()
        if not isinstance(first, datetime) or not isinstance(last, datetime):
            return page
        stored = self._reader.read_candles(
            self.instrument.id,
            Timeframe.M1,
            start=first,
            end=last + CADENCE,
            limit=page.height + 1,
        )
        if stored.is_empty():
            return page
        same = page.join(stored.select("ts_open", *_PRICES), on=["ts_open", *_PRICES], how="semi")
        return page.join(same.select("ts_open"), on="ts_open", how="anti")

    def refetch(self, instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        """The `Refetch` hook of `CandleService.repair_holes`."""
        return bars_between(self._client, self.source, start, end, now=self._clock())

    def repair(self, now: datetime) -> list[HoleRange]:
        """Re-fetch, once, the missing minutes of the trailing window; returns the holes left.
        A range that could not be fetched raises, but only after the others are stored,
        recorded and dispatched; a permanent error before a transient one."""
        window = timedelta(hours=self._settings.hole_check_hours)
        repaired = self._service.repair_holes(
            self.instrument,
            now - window,
            now,
            self.refetch,
            now=now,
            keep_going=True,
            start_after=self._holes_after,
        )
        self._holes_after = repaired.failures[-1][0].start if repaired.gave_up else None
        for ingest in repaired.ingests:
            self._sink.submit_result(ingest, now)
        if repaired.holes:
            log.info("%s: %d hole ranges remain", self.instrument.key, len(repaired.holes))
        for rng, error in repaired.failures:  # the job logs the raised one without its range
            level = logging.WARNING if isinstance(error, FeedUnavailable) else logging.ERROR
            log.log(level, "%s: %s to %s: %s", self.instrument.key, rng.start, rng.end, error)
        if repaired.failure is not None:
            raise repaired.failure
        return repaired.holes
