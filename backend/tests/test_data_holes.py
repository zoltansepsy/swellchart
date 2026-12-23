"""The hole check asks for the missing minutes only (#75)."""

from __future__ import annotations

from datetime import datetime, timedelta

import polars as pl
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.data.quality import find_missing_minutes
from swellchart.data.service import CandleService
from swellchart.domain import Timeframe
from swellchart.settings import AnalysisSettings
from tests.data_fakes import BINANCE, T0, MemoryCandleStore, flat_bars

MIN = timedelta(minutes=1)


class Closed:
    """Trading hours with the given minutes after T0 closed."""

    def __init__(self, closed: set[int]) -> None:
        self.closed = closed

    def is_open(self, ts: datetime) -> bool:
        return (ts - T0) // MIN not in self.closed

    def trading_time_between(self, start: datetime, end: datetime) -> timedelta:
        return end - start


offsets = st.sets(st.integers(0, 199))


@settings(deadline=None)
@given(holes=offsets, closed=offsets, start=st.integers(0, 199), length=st.integers(1, 200))
def test_the_missing_minutes_are_those_the_bars_leave_out(
    holes: set[int], closed: set[int], start: int, length: int
) -> None:
    store = MemoryCandleStore()
    bars = flat_bars(T0, 200).filter(~pl.col("ts_open").is_in([T0 + i * MIN for i in holes]))
    if not bars.is_empty():
        store.upsert(BINANCE.id, Timeframe.M1, bars)
    service = CandleService(store, AnalysisSettings().data)
    hours = Closed(closed)
    span = (T0 + start * MIN, T0 + (start + length) * MIN)
    present = store.read_range(BINANCE.id, Timeframe.M1, *span)["ts_open"]
    want = find_missing_minutes(present, *span, hours)
    assert service._missing(store, BINANCE, span, hours) == want


def test_a_full_window_returns_no_rows() -> None:
    store = MemoryCandleStore()
    store.upsert(BINANCE.id, Timeframe.M1, flat_bars(T0, 72 * 60))
    assert store.missing_minutes(BINANCE.id, T0, T0 + timedelta(hours=72)) == []
    assert store.sent == 0
