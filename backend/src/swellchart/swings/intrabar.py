"""Which extreme of a bar came first (spec: Swing detection)."""

from __future__ import annotations

import logging
from bisect import bisect_left
from collections.abc import Callable
from datetime import datetime

from swellchart.data.frame import Instrument
from swellchart.data.store import MarketReader
from swellchart.data.timeframes import bucket_end
from swellchart.domain import Timeframe
from swellchart.swings.store import StoredOrder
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


class DecidedOrders:
    """The orders already decided from 1m bars and stored, and the ones decided in this run. The
    stored ones are loaded on first use, so a run that never meets an ambiguous bar reads none."""

    def __init__(self, load: Callable[[], dict[datetime, StoredOrder]]) -> None:
        self._load = load
        self._known: dict[datetime, StoredOrder] | None = None
        self.new: list[StoredOrder] = []

    def get(self, bar: BarRow) -> BarOrder | None:
        """The stored order of this bar, unless the bar's high or low has changed since."""
        if self._known is None:
            self._known = self._load()
        stored = self._known.get(bar.ts_open)
        if stored is None or (stored.h, stored.l) != (bar.h, bar.l):
            return None
        return stored.first

    def add(self, bar: BarRow, first: BarOrder) -> None:
        order = StoredOrder(bar.ts_open, bar.h, bar.l, first)
        if self._known is not None:
            self._known[bar.ts_open] = order
        self.new.append(order)


_ALL_ROWS = 2**31 - 1


class MinuteOrder:
    """Decides from the 1m bars inside the bar.

    An order that stored 1m bars decided is kept in `decided` (the step saves it), so a later run
    gives the same order after the 1m bars are deleted. The 1m bars come from one query for the
    whole range the run feeds (`end`), not one per bar: the first bar to ask loads them from its
    own time to `end`, and every other lookup is in memory. Bars the 1m data cannot decide (older
    than the retention, holes) use `ohlc_order`, with no query when nothing covers them."""

    def __init__(
        self,
        reader: MarketReader,
        instrument: Instrument,
        tf: Timeframe,
        decided: DecidedOrders | None = None,
        end: datetime | None = None,
    ) -> None:
        self._reader = reader
        self._instrument = instrument
        self._tf = tf
        self._decided = decided
        self._end = end
        self._lo: datetime | None = None
        self._hi: datetime | None = None
        self._ts: list[datetime] = []
        self._rows: list[tuple[float, float, float, float, str | None, bool]] = []
        self.lookups = 0  # range queries
        self.fallbacks = 0

    def __call__(self, bar: BarRow) -> BarOrder:
        if self._decided is not None:
            known = self._decided.get(bar)
            if known is not None:
                return known
        first = self._from_minutes(bar)
        if first is None:
            self.fallbacks += 1
            log.debug("1m data cannot order the bar at %s: using its OHLC", bar.ts_open)
            return ohlc_order(bar.o, bar.h, bar.l, bar.c)
        if self._decided is not None:
            self._decided.add(bar, first)
        return first

    def _cover(self, bar: BarRow) -> None:
        need_lo, need_hi = bar.ts_open, bucket_end(bar.ts_open, self._tf)
        if self._lo is not None and self._hi is not None:
            if self._lo <= need_lo and need_hi <= self._hi:
                return
            lo, hi = min(self._lo, need_lo), max(self._hi, need_hi)
        else:
            lo, hi = need_lo, need_hi
        if self._end is not None:
            hi = max(hi, self._end)
        self.lookups += 1
        minutes = self._reader.read_candles(
            self._instrument.id, Timeframe.M1, start=lo, end=hi, limit=_ALL_ROWS
        ).reverse()
        self._ts = minutes["ts_open"].to_list()
        self._rows = list(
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
        self._lo, self._hi = lo, hi

    def _from_minutes(self, bar: BarRow) -> BarOrder | None:
        self._cover(bar)
        a = bisect_left(self._ts, bar.ts_open)
        b = bisect_left(self._ts, bucket_end(bar.ts_open, self._tf))
        rows = self._rows[a:b]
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
            return None
        if i_high < i_low:
            return "HL"
        if i_low < i_high:
            return "LH"
        o, h, low, c = rows[i_high][:4]
        return ohlc_order(o, h, low, c)
