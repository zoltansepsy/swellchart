from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl
from hypothesis import given
from hypothesis import strategies as st

from swellchart.data.resample import BarChanges, classify_buckets, resample
from swellchart.data.timeframes import (
    DURATION,
    ORDER,
    POLARS_EVERY,
    Bucket,
    bucket_end,
    bucket_start,
    higher_timeframes,
)
from swellchart.domain import Timeframe
from tests.data_fakes import minute_bars

MIN = timedelta(minutes=1)
SUNDAY = datetime(2026, 12, 20, 23, 59, tzinfo=UTC)
MONDAY = datetime(2026, 12, 21, 0, 0, tzinfo=UTC)


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def test_weeks_start_on_monday_utc() -> None:
    bars = minute_bars(SUNDAY, [(10, 11, 9, 10), (20, 22, 19, 21)])
    out = resample(bars, Timeframe.W1)
    assert out["ts_open"].to_list() == [utc(2026, 12, 14), utc(2026, 12, 21)]
    assert out["o"].to_list() == [10, 20]


@given(
    st.datetimes(
        min_value=datetime(2011, 1, 1, tzinfo=None),  # noqa: DTZ001
        max_value=datetime(2040, 1, 1, tzinfo=None),  # noqa: DTZ001
        timezones=st.just(UTC),
    ),
    st.sampled_from(ORDER),
)
def test_bucket_start_matches_polars_truncate(ts: datetime, tf: Timeframe) -> None:
    frame = pl.DataFrame({"ts": [ts]}, schema={"ts": pl.Datetime("us", "UTC")})
    expected = frame.select(pl.col("ts").dt.truncate(POLARS_EVERY[tf])).item()
    assert bucket_start(ts, tf) == expected
    assert bucket_end(ts, tf) == expected + DURATION[tf]


def test_higher_timeframes_and_naive_input() -> None:
    assert higher_timeframes(Timeframe.M1) == [Timeframe.M15, Timeframe.H1, Timeframe.H4,
                                               Timeframe.D1, Timeframe.W1]  # fmt: skip
    assert higher_timeframes(Timeframe.D1) == [Timeframe.W1]
    import pytest

    with pytest.raises(ValueError, match="aware"):
        bucket_start(datetime(2026, 1, 1, tzinfo=None), Timeframe.H1)  # noqa: DTZ001


def test_ohlcv_and_alignment_of_4h_and_1d() -> None:
    start = utc(2026, 12, 21, 3, 58)
    rows = [(10, 12, 9, 11, 1), (11, 15, 10, 12, 2), (12, 13, 5, 6, 3), (6, 7, 4, 5, 4)]
    bars = minute_bars(start, rows)
    h4 = resample(bars, Timeframe.H4)
    assert h4["ts_open"].to_list() == [utc(2026, 12, 21, 0), utc(2026, 12, 21, 4)]
    first, second = h4.to_dicts()
    assert (first["o"], first["h"], first["l"], first["c"], first["v"]) == (10, 15, 9, 12, 3)
    assert (second["o"], second["h"], second["l"], second["c"], second["v"]) == (12, 13, 4, 5, 7)
    d1 = resample(bars, Timeframe.D1)
    assert d1["ts_open"].to_list() == [utc(2026, 12, 21)]
    assert d1.row(0, named=True)["h"] == 15
    assert d1.row(0, named=True)["l"] == 4
    assert d1.row(0, named=True)["v"] == 10


def test_a_partial_bucket_is_still_a_bar_and_grows() -> None:
    bars = minute_bars(utc(2026, 12, 21, 10, 0), [(1, 2, 1, 2)] * 5)
    assert resample(bars, Timeframe.M15).height == 1
    more = minute_bars(utc(2026, 12, 21, 10, 5), [(2, 9, 1, 3)] * 10)
    full = resample(pl.concat([bars, more]), Timeframe.M15)
    assert full.row(0, named=True)["h"] == 9
    assert full.row(0, named=True)["v"] == 15


def test_a_contract_roll_inside_a_bucket_makes_two_bars() -> None:
    contracts = ["A"] * 60 + ["B"] * 60
    rows = [(10, 11, 9, 10)] * 60 + [(50, 51, 49, 50)] * 60
    bars = minute_bars(utc(2026, 12, 21, 22, 0), rows, contract=contracts)
    h4 = resample(bars, Timeframe.H4)
    assert h4["ts_open"].to_list() == [utc(2026, 12, 21, 20), utc(2026, 12, 21, 23)]
    assert h4["contract_symbol"].to_list() == ["A", "B"]
    assert h4["h"].to_list() == [11, 51]
    assert h4["l"].to_list() == [9, 49]
    h1 = resample(bars, Timeframe.H1)
    assert h1["ts_open"].to_list() == [utc(2026, 12, 21, 22), utc(2026, 12, 21, 23)]
    assert h1["contract_symbol"].to_list() == ["A", "B"]
    d1 = resample(bars, Timeframe.D1)
    assert d1["ts_open"].to_list() == [utc(2026, 12, 21), utc(2026, 12, 21, 23)]


def test_a_roll_run_keeps_its_own_bucket_in_the_next_bucket() -> None:
    contracts = ["A", "B", "B", "B"]
    bars = minute_bars(utc(2026, 12, 21, 10, 14), [(1, 2, 1, 2)] * 4, contract=contracts)
    out = resample(bars, Timeframe.M15)
    assert out["ts_open"].to_list() == [utc(2026, 12, 21, 10, 0), utc(2026, 12, 21, 10, 15)]
    assert out["contract_symbol"].to_list() == ["A", "B"]


def test_spike_bars_add_volume_but_no_prices() -> None:
    rows = [(100, 101, 99, 100, 1), (100, 150, 50, 100, 5), (100, 102, 98, 101, 1)]
    bars = minute_bars(utc(2026, 12, 21, 10, 0), rows, spikes=[1])
    out = resample(bars, Timeframe.M15).row(0, named=True)
    assert (out["h"], out["l"], out["v"], out["is_spike"]) == (102, 98, 7, False)


def test_a_bucket_of_only_spikes_is_flagged_and_keeps_prices() -> None:
    rows = [(100, 150, 50, 100, 5), (100, 160, 40, 100, 5)]
    bars = minute_bars(utc(2026, 12, 21, 10, 0), rows, spikes=[0, 1])
    out = resample(bars, Timeframe.M15).row(0, named=True)
    assert (out["h"], out["l"], out["is_spike"]) == (160, 40, True)


# classify_buckets -------------------------------------------------------------------------------

M15 = Timeframe.M15
B = Bucket(utc(2026, 12, 21, 10, 0), utc(2026, 12, 21, 10, 15))


def classify(touched: list[datetime], prev: datetime | None, new: datetime) -> BarChanges:
    return classify_buckets(M15, touched, prev, new, Timeframe.M1)


def test_the_last_minute_closes_the_bucket() -> None:
    last = utc(2026, 12, 21, 10, 14)
    out = classify([last], last - MIN, last)
    assert out.closed == (B,)
    assert not out.forming
    assert not out.revised


def test_a_bucket_is_forming_until_its_last_minute() -> None:
    last = utc(2026, 12, 21, 10, 13)
    out = classify([last], last - MIN, last)
    assert out.forming == (B,)
    assert not out.closed


def test_a_missing_last_minute_closes_with_the_next_bar() -> None:
    prev = utc(2026, 12, 21, 10, 13)
    new = utc(2026, 12, 21, 10, 15)
    out = classify([new], prev, new)
    assert out.closed == (B,)
    assert out.forming == (Bucket(utc(2026, 12, 21, 10, 15), utc(2026, 12, 21, 10, 30)),)


def test_a_late_bar_revises_a_closed_bucket() -> None:
    prev = utc(2026, 12, 21, 10, 20)
    late = utc(2026, 12, 21, 10, 5)
    out = classify([late], prev, prev)
    assert out.revised == (B,)
    assert not out.closed


def test_ingesting_the_same_bar_again_revises() -> None:
    last = utc(2026, 12, 21, 10, 14)
    out = classify([last], last, last)
    assert out.revised == (B,)
    assert not out.closed


def test_the_first_ingest_closes_every_complete_bucket() -> None:
    new = utc(2026, 12, 21, 10, 44)
    touched = [utc(2026, 12, 21, 10, 0), utc(2026, 12, 21, 10, 20), new]
    out = classify(touched, None, new)
    assert [b.start for b in out.closed] == [utc(2026, 12, 21, 10, 0), utc(2026, 12, 21, 10, 15),
                                             utc(2026, 12, 21, 10, 30)]  # fmt: skip
    assert not out.forming
