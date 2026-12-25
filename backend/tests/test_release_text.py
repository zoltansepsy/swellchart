"""Every sentence about a release."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from swellchart.domain import ReleaseEvent
from swellchart.releases.model import Release
from swellchart.releases.text import duration_text, heads_up, warning_line

BUDAPEST = ZoneInfo("Europe/Budapest")
DUE = datetime(2027, 1, 13, 13, 30, tzinfo=UTC)
CPI = Release(DUE, ReleaseEvent.CPI)
WARNING = "moves are larger than usual around releases."


@pytest.mark.parametrize(
    ("minutes", "text"),
    [(1, "1 minute"), (40, "40 minutes"), (60, "60 minutes"), (80, "1 h 20 min"), (120, "2 h")],
)
def test_durations(minutes: int, text: str) -> None:
    assert duration_text(minutes) == text


@pytest.mark.parametrize(
    ("before", "expected"),
    [
        (timedelta(minutes=39, seconds=1), f"CPI in 40 minutes (14:30 CET): {WARNING}"),
        (timedelta(seconds=20), f"CPI in 1 minute (14:30 CET): {WARNING}"),
        (timedelta(0), f"CPI is due now (14:30 CET): {WARNING}"),
        (timedelta(seconds=-59), f"CPI is due now (14:30 CET): {WARNING}"),
        (timedelta(seconds=-60), f"CPI was due 1 minute ago (14:30 CET): {WARNING}"),
        (timedelta(minutes=-20, seconds=-50), f"CPI was due 20 minutes ago (14:30 CET): {WARNING}"),
    ],
)
def test_the_warning_line(before: timedelta, expected: str) -> None:
    assert warning_line(CPI, DUE - before, BUDAPEST) == expected


def test_another_day_is_named() -> None:
    line = warning_line(CPI, DUE - timedelta(hours=20), BUDAPEST)
    assert line == f"CPI in 20 h (13 Jan 14:30 CET): {WARNING}"


def test_when_the_us_has_changed_its_clocks_and_europe_has_not() -> None:
    release = Release(datetime(2027, 3, 16, 12, 30, tzinfo=UTC), ReleaseEvent.JOBS_REPORT)
    line = warning_line(release, release.ts - timedelta(minutes=10), BUDAPEST)
    assert line == f"US jobs report in 10 minutes (13:30 CET): {WARNING}"


def test_the_heads_up() -> None:
    text = heads_up(CPI, DUE - timedelta(minutes=60), BUDAPEST)
    assert text.summary == "CPI in 60 minutes"
    assert text.body == (
        "<b>CPI in 60 minutes</b>\n"
        "Due 14:30 CET. Moves are larger than usual around releases.\n"
        "From the official schedule. Not a trade signal."
    )
