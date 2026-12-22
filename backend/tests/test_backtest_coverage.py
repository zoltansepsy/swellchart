"""Which days a backtest can cover."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from swellchart.backtest.coverage import (
    MonthSpan,
    SeriesCoverage,
    covered,
    covered_days,
    merge_spans,
    missing_minutes,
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


def test_covered_days_count_only_what_there_is() -> None:
    spans = [*month_spans(at(2024, 1), at(2024, 2)), *month_spans(at(2024, 3), at(2024, 3, 3))]
    both = SeriesCoverage("w", spans, ALWAYS_OPEN), SeriesCoverage("p", spans, ALWAYS_OPEN)
    assert covered_days(*both, at(2024, 1), at(2025, 1)) == 33
    assert covered_days(*both, at(2024, 1, 31), at(2024, 3, 2)) == 2


def test_the_two_halves_of_a_month_are_one_span() -> None:
    half = timedelta(days=10)
    month = date(2024, 1, 1)
    archived = MonthSpan(month, at(2024, 1), at(2024, 1) + half)
    stored = MonthSpan(month, at(2024, 1) + half, at(2024, 1) + 2 * half)
    assert merge_spans([stored, archived]) == [
        MonthSpan(month, at(2024, 1), at(2024, 1) + 2 * half)
    ]


def march_hole(key: str) -> SeriesCoverage:
    """2024 with 2 to 29 March missing."""
    spans = month_spans(at(2024, 1), at(2025, 1))
    spans[2] = MonthSpan(date(2024, 3, 1), at(2024, 3), at(2024, 4), 3 * 1440)
    return SeriesCoverage(key, spans, ALWAYS_OPEN)


def test_a_hole_inside_a_month_is_not_covered() -> None:
    whole = SeriesCoverage("w", month_spans(at(2024, 1), at(2025, 1)), ALWAYS_OPEN)
    year = at(2024, 1), at(2025, 1)
    for wave, perp in ((march_hole("w"), march_hole("p")), (whole, march_hole("p"))):
        assert covered_days(wave, perp, *year) == pytest.approx(366 - 28)
        assert missing_minutes(perp, *year, at(2025, 1)) == 28 * 1440
    assert missing_minutes(whole, *year, at(2025, 1)) == 0


def test_missing_months_and_a_feed_that_stopped_count_as_missing() -> None:
    spans = [*month_spans(at(2024, 1), at(2024, 2)), *month_spans(at(2024, 3), at(2024, 4))]
    series = SeriesCoverage("w", spans, ALWAYS_OPEN)
    year = at(2024, 1), at(2025, 1)
    assert missing_minutes(series, *year, at(2024, 4)) == 29 * 1440
    assert missing_minutes(series, *year, at(2024, 5)) == (29 + 30) * 1440
    unknown_hours = SeriesCoverage("c", spans, None)
    assert missing_minutes(unknown_hours, *year, at(2024, 5)) == 0
