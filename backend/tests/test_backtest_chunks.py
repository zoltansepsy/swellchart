"""The backtest's yearly chunks and the bar closes they replay."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import polars as pl

from swellchart.backtest.chunks import bar_closes, plan_chunks
from swellchart.data.timeframes import DURATION
from swellchart.domain import Timeframe
from swellchart.settings import BacktestSettings
from tests.data_fakes import flat_bars


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)  # type: ignore[misc, arg-type]


def test_one_chunk_per_calendar_year() -> None:
    chunks = plan_chunks(date(2018, 1, 1), date(2020, 6, 15), BacktestSettings())
    assert [c.year for c in chunks] == [2018, 2019, 2020]
    assert chunks[0].record_start == utc(2018, 1, 1)
    assert chunks[0].record_end == utc(2019, 1, 1)
    assert chunks[2].record_end == utc(2020, 6, 15)
    assert chunks[1].warmup_start == utc(2019, 1, 1) - timedelta(days=365)


def test_a_range_inside_one_year_and_an_end_on_new_year() -> None:
    (only,) = plan_chunks(date(2024, 3, 1), date(2024, 4, 1), BacktestSettings(warmup_days=0))
    assert (only.record_start, only.record_end) == (utc(2024, 3, 1), utc(2024, 4, 1))
    assert only.warmup_start == only.record_start
    chunks = plan_chunks(date(2023, 6, 1), date(2024, 1, 1), BacktestSettings())
    assert [c.year for c in chunks] == [2023]


class Frames:
    def __init__(self, frames: dict[Timeframe, pl.DataFrame]) -> None:
        self.frames = frames

    def frame(self, instrument_id: int, tf: Timeframe) -> pl.DataFrame:
        return self.frames[tf]


def test_bar_closes_are_the_close_times_in_dispatch_order() -> None:
    start = utc(2024, 1, 1)  # a Monday
    frames = Frames(
        {
            Timeframe.H1: flat_bars(start, 8, tf=Timeframe.H1),
            Timeframe.H4: flat_bars(start, 2, tf=Timeframe.H4),
            Timeframe.W1: flat_bars(start, 1, tf=Timeframe.W1),
        }
    )
    closes = bar_closes(
        frames,
        1,
        [Timeframe.H4, Timeframe.H1, Timeframe.W1],
        start + timedelta(hours=1),
        start + DURATION[Timeframe.W1],
    )
    # start is exclusive: the 01:00 close is left out, and 1h comes before 4h at 04:00.
    assert closes[0] == (start + timedelta(hours=2), Timeframe.H1)
    at_four = [tf for as_of, tf in closes if as_of == start + timedelta(hours=4)]
    assert at_four == [Timeframe.H1, Timeframe.H4]
    assert closes[-1] == (utc(2024, 1, 8), Timeframe.W1)
