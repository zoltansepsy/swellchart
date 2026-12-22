"""Quiet hours across time zones and daylight saving (acceptance)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given
from hypothesis import strategies as st

from swellchart.alerts.quiet import in_quiet_hours, quiet_until

BUDAPEST = ZoneInfo("Europe/Budapest")


def utc(
    year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0
) -> datetime:
    return datetime(year, month, day, hour, minute, second, tzinfo=UTC)


def test_off_and_empty_windows() -> None:
    at = utc(2026, 12, 22, 3)
    assert not in_quiet_hours(at, None, ZoneInfo("UTC"))
    assert not in_quiet_hours(at, ("03:00", "03:00"), ZoneInfo("UTC"))
    assert quiet_until(at, None, ZoneInfo("UTC")) is None


@pytest.mark.parametrize(
    ("quiet", "at", "quiet_now"),
    [
        (("09:00", "17:00"), (9, 0), True),
        (("09:00", "17:00"), (16, 59), True),
        (("09:00", "17:00"), (17, 0), False),
        (("09:00", "17:00"), (8, 59), False),
        (("23:00", "07:00"), (23, 0), True),
        (("23:00", "07:00"), (3, 0), True),
        (("23:00", "07:00"), (7, 0), False),
        (("23:00", "07:00"), (22, 59), False),
    ],
)
def test_windows_in_utc(quiet: tuple[str, str], at: tuple[int, int], quiet_now: bool) -> None:
    assert in_quiet_hours(utc(2026, 12, 22, *at), quiet, ZoneInfo("UTC")) is quiet_now


def test_until_the_end_of_an_overnight_window() -> None:
    at = utc(2026, 12, 22, 23, 30, 15)
    assert quiet_until(at, ("23:00", "07:00"), ZoneInfo("UTC")) == utc(2026, 12, 23, 7, 0)


def test_spring_forward_ends_at_the_jump() -> None:
    # 2027-03-28: 02:00 CET jumps to 03:00 CEST, so 02:30 never happens.
    at = utc(2027, 3, 27, 23, 0)  # 00:00 local
    assert quiet_until(at, ("23:00", "02:30"), BUDAPEST) == utc(2027, 3, 28, 1, 0)


def test_fall_back_repeats_the_window() -> None:
    quiet = ("23:00", "02:30")
    # 2027-10-31: 03:00 CEST falls back to 02:00 CET.
    assert quiet_until(utc(2027, 10, 30, 22, 0), quiet, BUDAPEST) == utc(2027, 10, 31, 0, 30)
    assert not in_quiet_hours(utc(2027, 10, 31, 0, 45), quiet, BUDAPEST)
    assert in_quiet_hours(utc(2027, 10, 31, 1, 10), quiet, BUDAPEST)
    assert quiet_until(utc(2027, 10, 31, 1, 10), quiet, BUDAPEST) == utc(2027, 10, 31, 1, 30)


@pytest.mark.parametrize(
    ("zone", "quiet", "at", "until"),
    [
        (
            "America/New_York",
            ("23:00", "02:30"),
            utc(2027, 3, 14, 5),
            utc(2027, 3, 14, 7),
        ),
        (
            "America/New_York",
            ("23:00", "01:30"),
            utc(2027, 11, 7, 4),
            utc(2027, 11, 7, 5, 30),
        ),
        ("Asia/Kolkata", ("22:00", "07:00"), utc(2026, 12, 22, 20), utc(2026, 12, 23, 1, 30)),
        # Chatham is +13:45 in December.
        ("Pacific/Chatham", ("22:00", "07:00"), utc(2026, 12, 22, 9), utc(2026, 12, 22, 17, 15)),
        # Lord Howe shifts by 30 minutes: 2027-04-04 02:00 (+11) becomes 01:30 (+10:30).
        ("Australia/Lord_Howe", ("23:00", "07:00"), utc(2027, 4, 3, 14), utc(2027, 4, 3, 20, 30)),
    ],
)
def test_other_zones(zone: str, quiet: tuple[str, str], at: datetime, until: datetime) -> None:
    assert quiet_until(at, quiet, ZoneInfo(zone)) == until


def test_the_same_instant_is_quiet_for_one_user_only() -> None:
    at = utc(2026, 12, 22, 23)  # 00:00 in Budapest, 18:00 in New York
    quiet = ("23:00", "07:00")
    assert in_quiet_hours(at, quiet, BUDAPEST)
    assert not in_quiet_hours(at, quiet, ZoneInfo("America/New_York"))


ZONES = [
    "UTC",
    "Europe/Budapest",
    "America/New_York",
    "Australia/Lord_Howe",
    "Pacific/Chatham",
    "Asia/Kathmandu",
    "America/Santiago",
]
CLOCKS = st.tuples(st.integers(0, 23), st.integers(0, 59)).map(lambda t: f"{t[0]:02d}:{t[1]:02d}")


@given(
    zone=st.sampled_from(ZONES),
    quiet=st.tuples(CLOCKS, CLOCKS),
    offset=st.integers(0, 3 * 365 * 24 * 3600),
)
def test_release_is_later_and_not_quiet(zone: str, quiet: tuple[str, str], offset: int) -> None:
    at = utc(2026, 1, 1) + timedelta(seconds=offset)
    tz = ZoneInfo(zone)
    until = quiet_until(at, quiet, tz)
    if until is None:
        assert not in_quiet_hours(at, quiet, tz)
    else:
        assert until > at
        assert not in_quiet_hours(until, quiet, tz)
