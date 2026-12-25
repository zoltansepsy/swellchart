"""Keeps the trend filter's history up to date (#112; spec: Trend filter).

The Bitstamp daily series has no live feed, so a run first reads the completed days that are not
stored yet, then computes the whole history again when something changed: the no-flicker rule
depends on the days before, so a part would not be enough. It never downloads the first history:
that is `swellchart-data backfill`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from swellchart.data.exchanges import ExchangeClient, FeedError, bars_between, source_for
from swellchart.data.frame import Candle, Instrument
from swellchart.data.service import CandleService
from swellchart.data.store import CandleStore
from swellchart.data.timeframes import bucket_start
from swellchart.domain import Timeframe
from swellchart.settings import AnalysisSettings
from swellchart.trend.model import SERIES_KEY, DailyClose
from swellchart.trend.rules import trend_days
from swellchart.trend.store import Saved, TrendStore

log = logging.getLogger(__name__)

# Every request starts this far before the newest stored day, so that a day the exchange left out
# and a late correction are read with the next one.
_OVERLAP = timedelta(days=7)
# How long after a day's close it may be missing before that is logged: the API's margin.
_LATE_AFTER = timedelta(hours=2)
# More days than the series has had.
_HISTORY_LIMIT = 20_000


@dataclass(frozen=True, slots=True)
class TrendReport:
    fetched: int = 0  # daily bars stored after the newest known one
    saved: Saved | None = None  # None: nothing to compute
    waiting: bool = False  # the newest completed day is not stored yet


class TrendFilterJob:
    def __init__(
        self,
        store: TrendStore,
        candles: CandleStore,
        client: Callable[[], ExchangeClient],
        settings: Callable[[], AnalysisSettings],
    ) -> None:
        self._store = store
        self._candles = candles
        self._client = client
        self._settings = settings
        self._computed: tuple[datetime, float, int, str] | None = None
        self._warned: set[str] = set()  # each problem is logged once until it is over

    def run(self, now: datetime) -> TrendReport:
        instrument = next((i for i in self._candles.instruments() if i.key == SERIES_KEY), None)
        if instrument is None:
            self._warn("instrument", "trend filter: no instrument %s", SERIES_KEY)
            return TrendReport()
        last = self._candles.latest_bar(instrument.id, Timeframe.D1)
        if last is None:
            self._warn(
                "history",
                "trend filter: no daily candles; run `swellchart-data backfill %s`",
                SERIES_KEY,
            )
            return TrendReport()
        self._warned -= {"instrument", "history"}
        settings = self._settings()
        fetched, last = self._fetch(instrument, last, settings, now)
        newest = bucket_start(now, Timeframe.D1) - timedelta(days=1)
        waiting = last.ts_open < newest
        # The day after `last` closes two days after `last` opened.
        if now >= last.ts_open + timedelta(days=2) + _LATE_AFTER:
            self._warn(
                "waiting",
                "trend filter: the daily candle of %s has not arrived",
                (last.ts_open + timedelta(days=1)).date(),
            )
        else:
            self._warned.discard("waiting")
        fingerprint = (
            last.ts_open,
            last.c,
            self._candles.data_version(instrument.id, Timeframe.D1),
            settings.trend_filter.model_dump_json(),
        )
        if fingerprint == self._computed:
            return TrendReport(fetched, None, waiting)
        frame = self._candles.read_candles(
            instrument.id, Timeframe.D1, start=None, end=None, limit=_HISTORY_LIMIT
        )
        bars = [DailyClose(ts, c) for ts, c in frame.select("ts_open", "c").iter_rows()]
        days = trend_days(bars, settings.trend_filter, as_of=now)
        saved = self._store.save(instrument.id, days, settings.trend_filter.change_band)
        self._computed = fingerprint  # only now, so that a failed save is tried again
        return TrendReport(fetched, saved, waiting)

    def _fetch(
        self, instrument: Instrument, last: Candle, settings: AnalysisSettings, now: datetime
    ) -> tuple[int, Candle]:
        """Stores the completed days up to now; returns how many are after `last`, and the newest
        stored one."""
        if last.ts_open >= bucket_start(now, Timeframe.D1) - timedelta(days=1):
            return 0, last
        try:
            start = last.ts_open - _OVERLAP
            bars = bars_between(self._client(), source_for(SERIES_KEY), start, now, now=now)
        except FeedError as exc:
            self._warn("feed", "trend filter: Bitstamp's daily candles not read: %s", exc)
            return 0, last
        self._warned.discard("feed")
        result = CandleService(self._candles, settings.data).ingest(
            instrument, bars, tf=Timeframe.D1, now=now
        )
        newest = self._candles.latest_bar(instrument.id, Timeframe.D1)
        rejected = {r.ts_open for r in result.rejected}
        added = sum(ts > last.ts_open and ts not in rejected for ts in bars["ts_open"])
        return added, newest or last

    def _warn(self, problem: str, message: str, *args: object) -> None:
        if problem not in self._warned:
            self._warned.add(problem)
            log.warning(message, *args)
