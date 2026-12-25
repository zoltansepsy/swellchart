"""The hourly read of the market readings (#113): the long/short ratio of the source the admin
chose, and Deribit's volatility index. Each on its own, so one failing leaves the other. A source
that fails is never replaced by another: its series stands still and says why.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from psycopg import Error as DatabaseError

from swellchart.db import why
from swellchart.domain import ContextMetric, ContextSource, ContextSourceError
from swellchart.market_context.model import VOLATILITY, SeriesKey, SourceError, ratio_series
from swellchart.market_context.sources import (
    Fetch,
    Transport,
    fetch_binance_ratio,
    fetch_bybit_ratio,
    fetch_volatility,
)
from swellchart.market_context.store import MarketStore
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)

# How far back the first read of the volatility index goes. What was stored is never deleted.
VOLATILITY_FIRST = timedelta(days=120)
# Binance serves the latest 30 days and refuses an older start.
RATIO_FIRST = timedelta(days=29, hours=23)
# Asked again with each run, so late hours are filled in.
OVERLAP = timedelta(hours=24)

FETCHERS: dict[ContextSource, Fetch] = {
    ContextSource.BINANCE: fetch_binance_ratio,
    ContextSource.BYBIT: fetch_bybit_ratio,
    ContextSource.DERIBIT: fetch_volatility,
}
_NAMES = {
    ContextMetric.LONG_SHORT: "long/short ratio",
    ContextMetric.IMPLIED_VOLATILITY: "implied volatility",
}


class MarketContextJob:
    def __init__(
        self,
        store: MarketStore,
        *,
        settings: Callable[[], AnalysisSettings],
        clock: Callable[[], datetime],
        transport: Transport = None,
    ) -> None:
        self._store = store
        self._transport = transport
        self._settings = settings
        self._clock = clock

    def run(self) -> dict[SeriesKey, int | SourceError]:
        """For each series asked for, the number of points read or why none were."""
        ratio = ratio_series(self._settings().context.ratio_source)
        out: dict[SeriesKey, int | SourceError] = {}
        for key, depth in ((ratio, RATIO_FIRST), (VOLATILITY, VOLATILITY_FIRST)):
            try:
                out[key] = self._read(key, depth)
            except DatabaseError as exc:
                log.error("%s: not stored: %s", _NAMES[key.metric], why(exc))
        return out

    def _read(self, key: SeriesKey, depth: timedelta) -> int | SourceError:
        now = self._clock()
        # A row stamped ahead of the clock is passed over, so the start is never after the end.
        latest = self._store.latest(key, now)
        start = now - depth if latest is None else max(now - depth, latest.ts - OVERLAP)
        try:
            points = FETCHERS[key.source](self._transport, start, now, now)
        except SourceError as exc:
            return self._failed(key, exc)
        except Exception as exc:  # an answer that trips the reader
            error = SourceError(ContextSourceError.CHANGED, type(exc).__name__)
            if self._is_new(key, error):
                log.exception("%s: %s could not be read", _NAMES[key.metric], key.source.value)
            return self._failed(key, error)
        # Every request covers a day at least: an answer without an hour of it is no success.
        if not points:
            return self._failed(
                key, SourceError(ContextSourceError.CHANGED, "no hours in the answer")
            )
        self._store.save(key, points, self._clock())
        return len(points)

    def _is_new(self, key: SeriesKey, error: SourceError) -> bool:
        before = self._store.state(key)
        return before is None or before.error is not error.kind

    def _failed(self, key: SeriesKey, error: SourceError) -> SourceError:
        # Once for each new kind of failure, not every hour.
        level = logging.WARNING if self._is_new(key, error) else logging.DEBUG
        name, source = _NAMES[key.metric], key.source.value
        if error.kind is ContextSourceError.REFUSED:
            advice = (
                " An admin can choose the other source in Settings › Analysis › Market context."
                " Two sources are never mixed."
                if key.metric is ContextMetric.LONG_SHORT
                else ""
            )
            log.log(
                level,
                "%s: %s refused the request (%s), probably because of this server's region.%s",
                name,
                source,
                error.detail,
                advice,
            )
        else:
            log.log(
                level,
                "%s: %s could not be read (%s: %s); the stored values stay",
                name,
                source,
                error.kind.value,
                error.detail,
            )
        self._store.save_failure(key, error.kind, self._clock())
        return error
