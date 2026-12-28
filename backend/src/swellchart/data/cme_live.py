"""The live CME feeds (spec: Data layer › Sources), by polling the historical API every 15
minutes: store and resample the new minutes, record feed health, and hand the closed bars of the
continuous series to the bar-close dispatcher."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from swellchart.data.cme import CmeProduct
from swellchart.data.cme_costs import CostGuard
from swellchart.data.cme_ingest import CmeIngest
from swellchart.data.databento_client import DatabentoClient
from swellchart.data.frame import Instrument
from swellchart.data.health import FeedTransition
from swellchart.data.hours import TradingHours
from swellchart.data.live import CloseSink, SerialFeedHealth
from swellchart.data.store import MarketReader
from swellchart.data.timeframes import bucket_start
from swellchart.domain import DatabentoSchema, Timeframe
from swellchart.settings import DataSettings

log = logging.getLogger(__name__)

CADENCE = timedelta(minutes=15)
LIVE_START = timedelta(days=1)  # where a feed with no stored bars starts
LIVE_MAX_CATCHUP = timedelta(days=3)  # older holes need `swellchart-data cme backfill`
_MINUTE = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class CmePollReport:
    key: str
    since: datetime
    end: datetime
    stored: int
    closed: int
    rolls: int
    filled: int
    newest_close: datetime | None
    transition: FeedTransition | None


class CmeFeed:
    def __init__(
        self,
        product: CmeProduct,
        instrument: Instrument,
        ingest: CmeIngest,
        client: DatabentoClient,
        guard: CostGuard,
        reader: MarketReader,
        health: SerialFeedHealth,
        sink: CloseSink,
        settings: DataSettings,
        *,
        clock: Callable[[], datetime],
        hours: TradingHours | None = None,
    ) -> None:
        self.product = product
        self.instrument = instrument
        self._ingest = ingest
        self._client = client
        self._guard = guard
        self._reader = reader
        self._health = health
        self._sink = sink
        self._settings = settings
        self._clock = clock
        self._hours = hours

    def poll(self, now: datetime) -> CmePollReport:
        cont = self.instrument
        key = self.product.key
        last = self._reader.latest_bar(cont.id, Timeframe.M1)
        prev_close = None if last is None else last.ts_open + _MINUTE
        end = bucket_start(
            min(now, self._client.available_end(DatabentoSchema.OHLCV_1M)), Timeframe.M1
        )
        if last is None:
            since = end - LIVE_START
            log.warning(
                "%s has no stored bars: starting a day back. Run `swellchart-data cme backfill %s`",
                key,
                key,
            )
        else:
            since = last.ts_open + _MINUTE - self._settings.cme_poll_overlap_minutes * _MINUTE
        if end - since > LIVE_MAX_CATCHUP:
            since = end - LIVE_MAX_CATCHUP
            # A long weekend or a holiday leaves nothing out: only trading time is missed. Unknown
            # hours count as trading.
            if last is not None and (
                self._hours is None
                or self._hours.trading_time_between(last.ts_open + _MINUTE, since)
            ):
                log.warning(
                    "%s: more than %s behind; older minutes need `swellchart-data cme backfill %s`",
                    key,
                    LIVE_MAX_CATCHUP,
                    key,
                )
        if since >= end:
            return CmePollReport(key, since, end, 0, 0, 0, 0, None, None)
        w = self._ingest.window(
            self.product, since, end, self._guard, now=now, resample=True, changed_only=True
        )
        closed = 0
        newest: datetime | None = None
        stored = sum(r.stored for _, r in w.contracts)
        if w.continuous is not None:
            closed = self._sink.submit_result(w.continuous, now)
            stored = w.continuous.stored
            newest = w.continuous.last_bar_close
        transition = None
        if newest is not None and (prev_close is None or newest > prev_close):
            # Overlap minutes stored again must never revive a stale feed.
            transition = self._health.record(
                cont, newest, CADENCE, now, source_delay=max(now - end, timedelta(0))
            )
        summary = (key, since, stored, closed, len(w.rolls), len(w.filled))
        message = "%s: polled since %s: %d stored, %d closed bars, %d rolls, %d filled"
        if stored or w.rolls:
            log.info(message, *summary)
        else:
            log.debug(message, *summary)
        return CmePollReport(
            key, since, end, stored, closed, len(w.rolls), len(w.filled), newest, transition
        )
