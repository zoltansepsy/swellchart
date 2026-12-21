"""Which extreme of a bar came first (spec: Swing detection)."""

from __future__ import annotations

import logging
from datetime import datetime

from swellchart.data.frame import Instrument
from swellchart.data.store import MarketReader
from swellchart.data.timeframes import DURATION, bucket_end
from swellchart.domain import Timeframe
from swellchart.swings.zigzag import BarOrder, BarRow

log = logging.getLogger(__name__)


def ohlc_order(o: float, h: float, l: float, c: float) -> BarOrder:  # noqa: E741
    """Fallback when 1m data cannot decide:
    - an open nearer the high gives "HL" (open, high, low, close);
    - an open nearer the low gives "LH";
    - an open exactly in the middle gives "HL" if c < o, else "LH"."""
    to_high, to_low = h - o, o - l
    if to_high < to_low:
        return "HL"
    if to_low < to_high:
        return "LH"
    return "HL" if c < o else "LH"


class MinuteOrder:
    """Decides from the 1m bars inside the bar. Caches by ts_open, so the three levels of one run
    look a bar up once."""

    def __init__(self, reader: MarketReader, instrument: Instrument, tf: Timeframe) -> None:
        self._reader = reader
        self._instrument = instrument
        self._tf = tf
        self._cache: dict[datetime, BarOrder] = {}
        self.lookups = 0
        self.fallbacks = 0

    def __call__(self, bar: BarRow) -> BarOrder:
        cached = self._cache.get(bar.ts_open)
        if cached is None:
            cached = self._cache[bar.ts_open] = self._decide(bar)
        return cached

    def _decide(self, bar: BarRow) -> BarOrder:
        self.lookups += 1
        minutes = self._reader.read_candles(
            self._instrument.id,
            Timeframe.M1,
            start=bar.ts_open,
            end=bucket_end(bar.ts_open, self._tf),
            limit=DURATION[self._tf] // DURATION[Timeframe.M1] + 1,
        ).reverse()
        rows = list(
            zip(
                minutes["o"].to_list(),
                minutes["h"].to_list(),
                minutes["l"].to_list(),
                minutes["c"].to_list(),
                minutes["contract_symbol"].to_list(),
                minutes["is_spike"].to_list(),
                strict=True,
            )
        )
        if bar.contract_symbol is not None:
            # A roll segment is resampled from the minutes of its own contract only.
            kept = []
            for row in rows:
                if row[4] != bar.contract_symbol:
                    break
                kept.append(row)
            rows = kept
        # Spike minutes add no prices to higher bars.
        rows = [row for row in rows if not row[5]]
        i_high = next((i for i, row in enumerate(rows) if row[1] >= bar.h), None)
        i_low = next((i for i, row in enumerate(rows) if row[2] <= bar.l), None)
        if i_high is None or i_low is None:
            self.fallbacks += 1
            log.debug("1m data cannot order the bar at %s: using its OHLC", bar.ts_open)
            return ohlc_order(bar.o, bar.h, bar.l, bar.c)
        if i_high < i_low:
            return "HL"
        if i_low < i_high:
            return "LH"
        o, h, low, c = rows[i_high][:4]
        return ohlc_order(o, h, low, c)
