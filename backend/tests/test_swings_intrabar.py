from __future__ import annotations

from datetime import datetime, timedelta

import polars as pl

from swellchart.data.timeframes import DURATION
from swellchart.domain import Timeframe
from swellchart.swings.intrabar import MINUTE_WINDOW, DecidedOrders, MinuteOrder, ohlc_order
from swellchart.swings.store import StoredOrder
from swellchart.swings.zigzag import BarRow
from tests.data_fakes import BINANCE, T0, MemoryCandleStore, minute_bars

HOUR = timedelta(hours=1)
HOUR_BAR = BarRow(T0, 100.0, 110.0, 90.0, 100.0, None)  # an H1 bar from T0: high 110, low 90


def test_ohlc_order() -> None:
    assert ohlc_order(108, 110, 90, 95) == "HL"  # open nearer the high
    assert ohlc_order(92, 110, 90, 95) == "LH"  # open nearer the low
    assert ohlc_order(100, 110, 90, 95) == "HL"  # in the middle, bearish
    assert ohlc_order(100, 110, 90, 105) == "LH"  # in the middle, bullish
    assert ohlc_order(100, 110, 90, 100) == "LH"  # a doji


class Reads(MemoryCandleStore):
    def __init__(self) -> None:
        super().__init__()
        self.reads = 0
        self.sizes: list[int] = []

    def read_candles(
        self,
        instrument_id: int,
        tf: Timeframe,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> pl.DataFrame:
        self.reads += 1
        rows = super().read_candles(instrument_id, tf, start=start, end=end, limit=limit)
        self.sizes.append(rows.height)
        return rows


def order_for(
    minutes: list[tuple[float, float, float, float]],
    *,
    bar: BarRow = HOUR_BAR,
    contract: str | list[str | None] | None = None,
    spikes: tuple[int, ...] = (),
    store: Reads | None = None,
    start: datetime = T0,
) -> str:
    store = store or Reads()
    with store.session() as s:
        s.upsert(
            BINANCE.id,
            Timeframe.M1,
            minute_bars(start, minutes, contract=contract, spikes=spikes),
        )
    return MinuteOrder(store, BINANCE, Timeframe.H1)(bar)


FLAT = (100.0, 101.0, 99.0, 100.0)


def test_the_high_minute_before_the_low_minute_gives_hl() -> None:
    assert order_for([FLAT, (100.0, 110.0, 99.0, 100.0), FLAT, (100.0, 101.0, 90.0, 95.0)]) == "HL"


def test_the_low_minute_before_the_high_minute_gives_lh() -> None:
    assert order_for([FLAT, (100.0, 101.0, 90.0, 95.0), FLAT, (100.0, 110.0, 99.0, 100.0)]) == "LH"


def test_both_extremes_in_one_minute_use_that_minutes_ohlc() -> None:
    assert order_for([FLAT, (108.0, 110.0, 90.0, 95.0)]) == "HL"
    assert order_for([FLAT, (92.0, 110.0, 90.0, 95.0)]) == "LH"


def test_a_spike_minute_is_ignored() -> None:
    minutes = [(100.0, 150.0, 99.0, 100.0), (100.0, 101.0, 90.0, 95.0), (100.0, 110.0, 99.0, 100.0)]
    # The spike's high is beyond the bar's high, but it does not count: the low minute is first.
    assert order_for(minutes, spikes=(0,)) == "LH"


def test_missing_data_falls_back_to_the_bars_ohlc() -> None:
    assert order_for([]) == "LH"  # open 100 in the middle, close 100: a doji
    bar = BarRow(T0, 108.0, 110.0, 90.0, 95.0, None)
    assert order_for([], bar=bar) == "HL"
    # A hole: the minute holding the high is missing.
    assert order_for([FLAT, (100.0, 101.0, 90.0, 95.0)], bar=bar) == "HL"


def test_only_the_leading_run_of_the_bars_contract_counts() -> None:
    minutes = [FLAT, (100.0, 101.0, 90.0, 95.0), (100.0, 110.0, 99.0, 100.0)]
    # Every minute counts when the bar has no contract: the low comes before the high.
    assert order_for(minutes) == "LH"
    # The high minute belongs to the next contract, so it is not part of this bar's segment.
    # The segment has no high minute, and the bar's own OHLC decides (open nearer the high).
    bar = BarRow(T0, 108.0, 110.0, 90.0, 95.0, "BTCZ6")
    assert order_for(minutes, bar=bar, contract=["BTCZ6", "BTCZ6", "BTCF7"]) == "HL"


def test_a_bar_is_looked_up_once() -> None:
    store = Reads()
    with store.session() as s:
        s.upsert(BINANCE.id, Timeframe.M1, minute_bars(T0, [FLAT, (100.0, 110.0, 90.0, 95.0)]))
    order = MinuteOrder(store, BINANCE, Timeframe.H1)
    results = {order(HOUR_BAR) for _ in range(3)}
    assert len(results) == 1
    assert store.reads == 1


def test_only_the_bars_own_minutes_are_read() -> None:
    store = Reads()
    nxt = T0 + DURATION[Timeframe.H1]
    with store.session() as s:
        s.upsert(BINANCE.id, Timeframe.M1, minute_bars(nxt, [(100.0, 110.0, 90.0, 95.0)]))
    # The next bar's minute has the high and the low, but this bar has no minutes.
    assert (
        MinuteOrder(store, BINANCE, Timeframe.H1)(BarRow(T0, 108.0, 110.0, 90.0, 95.0, None))
        == "HL"
    )


def hour_minutes(first: str) -> list[tuple[float, float, float, float]]:
    high = (100.0, 110.0, 99.0, 100.0)
    low = (100.0, 101.0, 90.0, 95.0)
    return [FLAT, high, low] if first == "HL" else [FLAT, low, high]


def test_bars_within_a_window_are_decided_from_one_query() -> None:
    store = Reads()
    with store.session() as s:
        for i, first in enumerate(["HL", "LH", "HL"]):
            s.upsert(BINANCE.id, Timeframe.M1, minute_bars(T0 + i * HOUR, hour_minutes(first)))
    order = MinuteOrder(store, BINANCE, Timeframe.H1, DecidedOrders(dict))
    # Asked out of order too: bar 0 first, then a later one, then an earlier one again.
    got = [order(HOUR_BAR._replace(ts_open=T0 + i * HOUR)) for i in (0, 2, 1, 0)]
    assert got == ["HL", "HL", "LH", "HL"]
    assert store.reads == 1


def test_the_minutes_are_read_in_bounded_windows_going_forward() -> None:
    store = Reads()
    days = 30
    per_day = 24 * 60
    with store.session() as s:
        s.upsert(
            BINANCE.id,
            Timeframe.M1,
            minute_bars(T0, [hour_minutes("HL")[1]] * (days * per_day), spikes=()),
        )
    order = MinuteOrder(store, BINANCE, Timeframe.H1, DecidedOrders(dict))
    for d in range(days):
        order(HOUR_BAR._replace(ts_open=T0 + timedelta(days=d, hours=3)))
    # One window per 7 days, none of them more than a week of minutes.
    assert store.reads == 5
    assert max(store.sizes) <= MINUTE_WINDOW // timedelta(minutes=1) + 60
    assert sum(store.sizes) <= days * per_day + 4 * 60


def test_bars_older_than_the_first_minute_cost_no_query() -> None:
    store = Reads()
    with store.session() as s:
        s.upsert(BINANCE.id, Timeframe.M1, minute_bars(T0 + 5 * HOUR, hour_minutes("HL")))
    order = MinuteOrder(store, BINANCE, Timeframe.H1, DecidedOrders(dict))
    old = BarRow(T0, 108.0, 110.0, 90.0, 95.0, None)
    assert [order(old._replace(ts_open=T0 + i * HOUR)) for i in range(4)] == ["HL"] * 4
    assert store.reads == 0  # the series' first 1m bar is after them: OHLC, no range query


def test_stored_orders_decide_only_when_the_minutes_are_gone() -> None:
    stored = StoredOrder(T0, 110.0, 90.0, "LH")
    decided = DecidedOrders(lambda: {T0: stored})
    # The minutes are stored and say HL: they win over the stored LH, and the order is updated.
    store = Reads()
    with store.session() as s:
        s.upsert(BINANCE.id, Timeframe.M1, minute_bars(T0, hour_minutes("HL")))
    assert MinuteOrder(store, BINANCE, Timeframe.H1, decided)(HOUR_BAR) == "HL"
    assert decided.new == [StoredOrder(T0, 110.0, 90.0, "HL")]
    # The same order again writes nothing.
    again = DecidedOrders(lambda: {T0: StoredOrder(T0, 110.0, 90.0, "HL")})
    assert MinuteOrder(store, BINANCE, Timeframe.H1, again)(HOUR_BAR) == "HL"
    assert again.new == []
    # The minutes are gone (the series starts later): the stored order answers, with no query.
    later = Reads()
    with later.session() as s:
        s.upsert(BINANCE.id, Timeframe.M1, minute_bars(T0 + 3 * HOUR, hour_minutes("HL")))
    gone = DecidedOrders(lambda: {T0: stored})
    assert MinuteOrder(later, BINANCE, Timeframe.H1, gone)(HOUR_BAR) == "LH"
    assert later.reads == 0
    # A bar revised since (its high differs) has no stored order: its own OHLC.
    revised = HOUR_BAR._replace(h=111.0)
    assert MinuteOrder(later, BINANCE, Timeframe.H1, gone)(revised) == ohlc_order(
        100.0, 111.0, 90.0, 100.0
    )
