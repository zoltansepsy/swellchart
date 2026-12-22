"""Which days a backtest can cover."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest

from swellchart.backtest.coverage import (
    MinuteCount,
    MonthSpan,
    SeriesMinutes,
    count_minutes,
    covered,
    merge_spans,
    trim,
)
from swellchart.data.hours import ALWAYS_OPEN
from tests.backtest_fakes import month_spans


def at(year: int, month: int, day: int = 1) -> datetime:
    return datetime(year, month, day, tzinfo=UTC)


def test_the_perpetual_is_needed_only_from_its_first_month() -> None:
    wave = month_spans(at(2019, 1), at(2021, 1))
    perp = month_spans(at(2020, 3, 25), at(2020, 7))
    months = [s.month for s in covered(wave, perp)]
    # Before the perpetual the analysed series stands in; after it, both are needed.
    assert months[0] == date(2019, 1, 1)
    assert months[-1] == date(2020, 6, 1)
    assert date(2020, 3, 1) in months
    assert covered(wave, []) == wave


def test_a_range_is_trimmed_to_the_first_and_last_covered_day() -> None:
    spans = month_spans(at(2025, 12, 22), at(2026, 3, 10))
    assert trim(spans, date(2018, 1, 1), date(2026, 12, 22)) == (
        date(2025, 12, 22),
        date(2026, 3, 10),
    )
    assert trim(spans, date(2026, 1, 5), date(2026, 1, 20)) == (date(2026, 1, 5), date(2026, 1, 20))
    assert trim(spans, date(2018, 1, 1), date(2025, 12, 22)) is None
    assert trim([], date(2018, 1, 1), date(2026, 1, 1)) is None


def test_the_two_halves_of_a_month_are_one_span() -> None:
    half = timedelta(days=10)
    month = date(2024, 1, 1)
    archived = MonthSpan(month, at(2024, 1), at(2024, 1) + half)
    stored = MonthSpan(month, at(2024, 1) + half, at(2024, 1) + 2 * half)
    assert merge_spans([stored, archived]) == [
        MonthSpan(month, at(2024, 1), at(2024, 1) + 2 * half)
    ]


Range = tuple[datetime, datetime]


def series(first: datetime, last: datetime, *without: Range) -> SeriesMinutes:
    """A 24/7 series with every minute of [first, last) but the ones in `without`."""

    def naive(t: datetime) -> np.datetime64:
        return np.datetime64(t.replace(tzinfo=None), "us")

    step = np.timedelta64(1, "m")
    opens = np.arange(naive(first), naive(last), step)
    for a, b in without:
        opens = opens[(opens < naive(a)) | (opens >= naive(b))]
    return SeriesMinutes(ALWAYS_OPEN, first, [opens[:50_000], opens[50_000:]])


RUN = at(2024, 3, 15), at(2024, 6, 1)  # 78 days
DATA = at(2024, 1), at(2024, 7)


def counted(wave: SeriesMinutes, perp: SeriesMinutes, lo: datetime, hi: datetime) -> MinuteCount:
    return count_minutes(wave, perp, lo, hi, DATA[1])


@pytest.mark.parametrize(
    ("hole", "missing", "days"),
    [
        ((at(2024, 3, 3), at(2024, 3, 5)), 0, 78),  # before the run, in its first month
        ((at(2024, 3, 16), at(2024, 3, 26)), 14_400, 68),
    ],
)
def test_only_the_runs_own_minutes_are_counted(hole: Range, missing: int, days: int) -> None:
    found = counted(series(*DATA, hole), series(*DATA, hole), *RUN)
    assert found == MinuteCount(days, missing, missing)


def test_holes_in_different_places_of_the_two_series_add_up() -> None:
    wave = series(*DATA, (at(2024, 3, 1), at(2024, 3, 11)))
    perp = series(*DATA, (at(2024, 3, 11), at(2024, 3, 21)))
    found = counted(wave, perp, at(2024, 3), at(2024, 4))
    assert found == MinuteCount(11, 14_400, 14_400)
    overlapping = series(*DATA, (at(2024, 3, 6), at(2024, 3, 16)))
    assert counted(wave, overlapping, at(2024, 3), at(2024, 4)).covered_days == 16


def test_the_perpetual_counts_from_its_first_minute() -> None:
    wave = series(at(2025, 12, 1), at(2026, 1))
    perp = series(at(2025, 12, 22), at(2026, 1), (at(2025, 12, 23), at(2025, 12, 31)))
    found = count_minutes(wave, perp, at(2025, 12, 22), at(2026, 1), at(2026, 1))
    assert found == MinuteCount(2, 0, 8 * 1440)
    # Before it the analysed series stands in.
    earlier = count_minutes(wave, perp, at(2025, 12, 1), at(2025, 12, 22), at(2026, 1))
    assert earlier == MinuteCount(21, 0, 0)


def test_a_feed_that_stopped_counts_as_missing_and_time_without_data_does_not() -> None:
    wave = series(at(2024, 1, 10), at(2024, 3))
    perp = series(at(2024, 1, 10), at(2024, 4))
    found = count_minutes(wave, perp, at(2024, 1), at(2025, 1), at(2024, 4))
    # From the first minute to the newest bar of either; the analysed series lacks March.
    assert found == MinuteCount(22 + 29, 31 * 1440, 0)
    unknown = SeriesMinutes(None, at(2024, 1, 10), [])
    assert count_minutes(unknown, unknown, at(2024, 2), at(2024, 3), at(2024, 4)) == MinuteCount(
        29, 0, 0
    )
    nothing = SeriesMinutes(ALWAYS_OPEN, None, [])
    assert count_minutes(nothing, perp, *RUN, None) == MinuteCount(0, 0, 0)
