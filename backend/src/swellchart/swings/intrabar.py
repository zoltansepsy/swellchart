"""Which extreme of a bar came first (spec: Swing detection)."""

from __future__ import annotations

import logging
from bisect import bisect_left
from collections.abc import Callable
from datetime import datetime, timedelta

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
        """Record an order the 1m bars decided. A stored one that is the same is not written."""
        if self._known is None:
            self._known = self._load()
        order = StoredOrder(bar.ts_open, bar.h, bar.l, first)
        if self._known.get(bar.ts_open) == order:
            return
        self._known[bar.ts_open] = order
        self.new.append(order)


_ALL_ROWS = 2**31 - 1
# How far ahead of the asked bar the 1m bars are read at once: 10,080 rows, a few MB.
MINUTE_WINDOW = timedelta(days=7)


class MinuteOrder:
    """Decides from the 1m bars inside the bar.

    The 1m bars are read forward in windows of `MINUTE_WINDOW` from the asked bar, replacing the
    previous window, so a feed over years of 1m history holds one week of it at a time. Every
    decision is kept for the run: the other levels, which feed the same bars again, read nothing.

    Whenever a bar's minutes are stored they decide, and the order is recorded in `decided` (the
    step saves it): the minutes are the more recent evidence than an order decided earlier.
    `decided` answers only when the minutes are gone (older than the series' first stored 1m bar,
    which is looked up once per run: no query for those bars), and `ohlc_order` when neither can
    decide."""

    def __init__(
        self,
        reader: MarketReader,
        instrument: Instrument,
        tf: Timeframe,
        decided: DecidedOrders | None = None,
    ) -> None:
        self._reader = reader
        self._instrument = instrument
        self._tf = tf
        self._decided = decided
        self._first_minute: datetime | None = None
        self._first_known = False
        self._lo: datetime | None = None
        self._hi: datetime | None = None
        self._ts: list[datetime] = []
        self._rows: list[tuple[float, float, float, float, str | None, bool]] = []
        self._memo: dict[tuple[datetime, float, float], BarOrder | None] = {}
        self.lookups = 0  # range queries
        self.fallbacks = 0

    def __call__(self, bar: BarRow) -> BarOrder:
        first = self._from_minutes(bar)
        if first is not None:
            if self._decided is not None:
                self._decided.add(bar, first)
            return first
        if self._decided is not None:
            known = self._decided.get(bar)
            if known is not None:
                return known
        self.fallbacks += 1
        log.debug("1m data cannot order the bar at %s: using its OHLC", bar.ts_open)
        return ohlc_order(bar.o, bar.h, bar.l, bar.c)

    def _has_minutes(self, bar: BarRow) -> bool:
        if not self._first_known:
            self._first_minute = self._reader.first_ts(self._instrument.id, Timeframe.M1)
            self._first_known = True
        return self._first_minute is not None and bar.ts_open >= self._first_minute

    def _cover(self, bar: BarRow) -> None:
        need_lo, need_hi = bar.ts_open, bucket_end(bar.ts_open, self._tf)
        if (
            self._lo is not None
            and self._hi is not None
            and self._lo <= need_lo
            and need_hi <= self._hi
        ):
            return
        lo, hi = need_lo, max(need_hi, need_lo + MINUTE_WINDOW)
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
        """The order the stored 1m bars give; None when they are gone or cannot decide."""
        key = (bar.ts_open, bar.h, bar.l)
        if key in self._memo:
            return self._memo[key]
        first = self._decide(bar) if self._has_minutes(bar) else None
        self._memo[key] = first
        return first

    def _decide(self, bar: BarRow) -> BarOrder | None:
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
