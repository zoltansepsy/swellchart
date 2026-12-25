"""The job that keeps the trend filter's history up to date (#112), against fakes."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import polars as pl
import pytest

from swellchart.data.service import CandleService
from swellchart.domain import Timeframe
from swellchart.settings import AnalysisSettings
from swellchart.trend.job import TrendFilterJob
from swellchart.trend.model import DailyClose, TrendDay
from swellchart.trend.rules import trend_days
from swellchart.trend.store import MemoryTrendStore, Saved
from tests.crypto_fakes import FakeExchange
from tests.data_fakes import BITSTAMP, MemoryCandleStore
from tests.trend_fakes import DAY, START, candle_frame, closes

SMALL = {"base_lookback_days": 2, "volatility_days": 3}
# 40 days; the last one is still forming at NOW.
FRAME = candle_frame(closes([0.03, -0.01] * 20)[:40])
NOW = START + 39 * DAY + timedelta(seconds=90)


@dataclass
class Rig:
    stored: int  # how many days the database holds at the start
    overrides: dict[str, object] = field(default_factory=lambda: {"trend_filter": dict(SMALL)})

    def __post_init__(self) -> None:
        self.candles = MemoryCandleStore()
        if self.stored:
            self.candles.bars[BITSTAMP.id, Timeframe.D1] = FRAME.head(self.stored)
        self.exchange = FakeExchange(FRAME, tf=Timeframe.D1, paging="window")
        self.store = MemoryTrendStore()
        self.job = TrendFilterJob(
            self.store,
            self.candles,
            lambda: self.exchange,
            lambda: AnalysisSettings.from_overrides(self.overrides),
        )

    @property
    def days(self) -> Sequence[TrendDay]:
        return self.store.days.get(BITSTAMP.id, [])

    def newest_candle(self) -> datetime:
        bar = self.candles.latest_bar(BITSTAMP.id, Timeframe.D1)
        assert bar is not None
        return bar.ts_open


def _expected(frame: pl.DataFrame) -> list[TrendDay]:
    bars = [DailyClose(ts, c) for ts, c in frame.select("ts_open", "c").iter_rows()]
    settings = AnalysisSettings.from_overrides({"trend_filter": SMALL}).trend_filter
    return trend_days(bars, settings, as_of=NOW)


def test_missing_days_are_read_in_one_run_and_the_forming_day_is_left_out() -> None:
    rig = Rig(30)
    report = rig.job.run(NOW)
    assert report.fetched == 9  # the days read again are not counted
    assert not report.waiting
    assert rig.newest_candle() == START + 38 * DAY
    assert rig.days == _expected(FRAME.head(39))
    assert rig.days[-1].day == (START + 38 * DAY).date()


def test_a_day_the_exchange_left_out_is_read_with_the_next_one() -> None:
    rig = Rig(30)
    rig.exchange.hidden_once = {START + 32 * DAY}
    rig.job.run(NOW)
    assert rig.candles.bars[BITSTAMP.id, Timeframe.D1].height == 38
    rig.job.run(NOW + DAY)
    assert rig.candles.bars[BITSTAMP.id, Timeframe.D1].height == 40


def test_a_day_that_is_late_is_logged_once_until_it_arrives(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = Rig(39)
    rig.exchange.bars = FRAME.head(39)  # day 39 is not published
    closed = START + 40 * DAY
    with caplog.at_level(logging.WARNING):
        rig.job.run(closed + timedelta(hours=1))
        assert caplog.text == ""
        report = rig.job.run(closed + timedelta(hours=2))
        assert (report.fetched, report.waiting) == (0, True)
        rig.job.run(closed + timedelta(hours=3))
        assert caplog.text.count("2024-02-09 has not arrived") == 1
        rig.exchange.bars = FRAME
        assert rig.job.run(closed + timedelta(hours=4)).fetched == 1
        rig.exchange.bars = FRAME.head(40)
        rig.job.run(closed + DAY + timedelta(hours=2))
    assert caplog.text.count("2024-02-10 has not arrived") == 1


def test_a_second_run_asks_and_writes_nothing() -> None:
    rig = Rig(30)
    rig.job.run(NOW)
    asked, written = len(rig.exchange.requests), len(rig.candles.writes)
    report = rig.job.run(NOW + timedelta(minutes=5))
    assert (report.fetched, report.saved) == (0, None)
    assert (len(rig.exchange.requests), len(rig.candles.writes)) == (asked, written)


def test_an_exchange_failure_computes_from_what_is_stored_and_is_retried(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = Rig(30)
    rig.exchange.failures = 2
    with caplog.at_level(logging.WARNING):
        report = rig.job.run(NOW)
        assert report.waiting
        assert report.saved is not None
        assert rig.days == _expected(FRAME.head(30))
        assert rig.job.run(NOW).waiting
    assert caplog.text.count("not read") == 1
    report = rig.job.run(NOW)
    assert not report.waiting
    assert rig.days == _expected(FRAME.head(39))


def test_without_a_backfill_it_warns_once_and_downloads_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = Rig(0)
    with caplog.at_level(logging.WARNING):
        rig.job.run(NOW)
        rig.job.run(NOW)
    assert caplog.text.count("swellchart-data backfill BTCUSD@bitstamp-spot") == 1
    assert rig.exchange.requests == []
    assert rig.days == []


def _rewrite(rig: Rig, day_no: int) -> pl.DataFrame:
    """Stores another close for a day, as a data repair would; returns the candles as they are."""
    bar = FRAME.slice(day_no, 1).with_columns(o=pl.lit(150.0), h=pl.lit(150.0))
    bar = bar.with_columns(l=pl.lit(150.0), c=pl.lit(150.0))
    CandleService(rig.candles, AnalysisSettings().data).ingest(
        BITSTAMP, bar, tf=Timeframe.D1, now=NOW
    )
    return rig.candles.bars[BITSTAMP.id, Timeframe.D1]


@pytest.mark.parametrize("day_no", [38, 20], ids=["newest", "older"])
def test_a_rewritten_candle_computes_the_history_again(day_no: int) -> None:
    rig = Rig(39)
    rig.job.run(NOW)
    frame = _rewrite(rig, day_no)
    rig.job.run(NOW)
    assert rig.days == _expected(frame)
    assert rig.days != _expected(FRAME.head(39))


def test_a_stored_candle_that_is_still_forming_is_not_used() -> None:
    rig = Rig(40)
    rig.job.run(NOW)
    assert rig.days == _expected(FRAME.head(39))


def test_a_close_corrected_overnight_is_read_with_the_next_day() -> None:
    rig = Rig(30)
    _rewrite(rig, 29)  # the exchange has the right one
    rig.job.run(NOW)
    assert rig.days == _expected(FRAME.head(39))


def test_changed_settings_compute_the_history_again() -> None:
    rig = Rig(39)
    rig.job.run(NOW)
    rig.overrides = {"trend_filter": {**SMALL, "target_volatility": 0.1}}
    report = rig.job.run(NOW)
    assert report.saved is not None
    assert report.saved.written > 0
    assert rig.store.events == []


def test_a_failed_save_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(39)
    save = rig.store.save

    def refuse(*_: object) -> Saved:
        raise ConnectionError

    monkeypatch.setattr(rig.store, "save", refuse)
    with pytest.raises(ConnectionError):
        rig.job.run(NOW)
    monkeypatch.setattr(rig.store, "save", save)
    assert rig.job.run(NOW).saved == Saved(len(_expected(FRAME.head(39))), 0, False)
