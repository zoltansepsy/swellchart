"""When the daily brief is due."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from swellchart.copilot.brief.schedule import brief_due, brief_missed, due_at
from swellchart.settings import AlertSettings

BUDAPEST = ZoneInfo("Europe/Budapest")


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)  # type: ignore[arg-type,misc]


def settings(zone: str = "Europe/Budapest", clock: str = "08:00", **kw: Any) -> AlertSettings:
    return AlertSettings(daily_brief=True, daily_brief_time=clock, timezone=zone, **kw)


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 10, 24), utc(2026, 10, 24, 6)),
        (date(2026, 10, 25), utc(2026, 10, 25, 7)),
        (date(2027, 3, 27), utc(2027, 3, 27, 7)),
        (date(2027, 3, 28), utc(2027, 3, 28, 6)),
    ],
)
def test_due_at_follows_daylight_saving(day: date, expected: datetime) -> None:
    assert due_at(day, "08:00", BUDAPEST) == expected


@pytest.mark.parametrize(
    ("zone", "day", "clock", "expected"),
    [
        ("Europe/Budapest", date(2027, 3, 28), "02:30", utc(2027, 3, 28, 1)),
        ("America/New_York", date(2027, 3, 14), "02:30", utc(2027, 3, 14, 7)),
        # 2028: newer tzdata has no spring-forward in Cuba in 2027, older tzdata agrees here.
        ("America/Havana", date(2028, 3, 12), "00:30", utc(2028, 3, 12, 5)),
    ],
)
def test_a_time_the_clocks_skip_is_due_at_the_jump(
    zone: str, day: date, clock: str, expected: datetime
) -> None:
    assert due_at(day, clock, ZoneInfo(zone)) == expected


def test_a_repeated_time_is_due_once_at_the_first() -> None:
    first = utc(2026, 10, 25, 0, 30)
    assert due_at(date(2026, 10, 25), "02:30", BUDAPEST) == first
    assert brief_due(utc(2026, 10, 25, 1, 30), settings(clock="02:30"), first) is None


def test_a_skipped_date_has_no_brief() -> None:
    assert due_at(date(2011, 12, 30), "08:00", ZoneInfo("Pacific/Apia")) is None


def test_due_at_the_minute_and_within_three_hours() -> None:
    s, at = settings(), utc(2026, 12, 22, 7)
    assert brief_due(at - timedelta(seconds=1), s, None) is None
    assert brief_due(at, s, None) == at
    assert brief_due(at + timedelta(hours=2, minutes=59), s, None) == at
    assert brief_due(at + timedelta(hours=3, minutes=1), s, None) is None


@pytest.mark.parametrize(
    ("zone", "start"),
    [
        ("Europe/Budapest", utc(2026, 10, 24)),
        ("Europe/Budapest", utc(2027, 3, 27)),
        ("America/New_York", utc(2027, 3, 13)),
        ("Asia/Kolkata", utc(2026, 12, 22)),
        ("Pacific/Auckland", utc(2026, 12, 22)),
    ],
)
def test_one_brief_a_local_date(zone: str, start: datetime) -> None:
    s, tz = settings(zone, "02:30"), ZoneInfo(zone)
    last: datetime | None = None
    sent: list[date] = []
    for minute in range(48 * 60):
        at = brief_due(start + timedelta(minutes=minute), s, last)
        if at is not None:
            last = at
            sent.append(at.astimezone(tz).date())
    assert len(sent) >= 2
    assert sent == [sent[0] + timedelta(days=i) for i in range(len(sent))]


def test_after_todays_brief_nothing_more_until_the_next_date() -> None:
    sent = utc(2026, 12, 22, 7)
    later = settings(clock="12:00")
    assert brief_due(utc(2026, 12, 22, 11), later, sent) is None
    assert brief_due(utc(2026, 12, 23, 11), later, sent) == utc(2026, 12, 23, 11)
    for zone in ("America/New_York", "Pacific/Auckland"):
        moved, tz = settings(zone), ZoneInfo(zone)
        served = sent.astimezone(tz).date()
        dates = set()
        for minute in range(48 * 60):
            at = brief_due(sent + timedelta(minutes=minute), moved, sent)
            if at is not None:
                dates.add(at.astimezone(tz).date())
        assert dates
        assert served not in dates


def test_quiet_hours_move_the_brief_to_their_end() -> None:
    quiet = ("22:00", "07:00")
    six = settings("UTC", "06:00", quiet_hours=quiet)
    assert brief_due(utc(2026, 12, 22, 6, 30), six, None) is None
    assert brief_due(utc(2026, 12, 22, 7), six, None) == utc(2026, 12, 22, 7)
    late = settings("UTC", "23:00", quiet_hours=quiet)
    assert brief_due(utc(2026, 12, 22, 23, 30), late, None) is None
    sent = brief_due(utc(2026, 12, 23, 7), late, None)
    assert sent == utc(2026, 12, 23, 7)
    moved = settings("UTC", "08:00", quiet_hours=quiet)
    assert brief_due(utc(2026, 12, 23, 8, 30), moved, sent) is None


def test_nothing_goes_out_in_quiet_hours() -> None:
    s = settings("UTC", "08:00", quiet_hours=("09:00", "12:00"))
    assert brief_due(utc(2026, 12, 22, 9, 30), s, None) is None


def test_a_move_of_the_brief_time_is_judged_in_the_members_zone() -> None:
    # 08:00 and 14:00 on 22 Dec in Auckland are on two UTC dates.
    sent = utc(2026, 12, 21, 19)
    moved = settings("Pacific/Auckland", "14:00")
    assert brief_due(utc(2026, 12, 22, 1), moved, sent) is None
    assert brief_missed(utc(2026, 12, 22, 5), moved, sent) is None


def test_a_time_a_jump_over_midnight_swallows_has_no_brief() -> None:
    nuuk = ZoneInfo("America/Nuuk")
    assert due_at(date(2027, 3, 27), "23:00", nuuk) is None
    assert due_at(date(2027, 3, 27), "21:59", nuuk) is not None


def test_a_brief_is_missed_once_three_hours_have_passed() -> None:
    s, at = settings(), utc(2026, 12, 22, 7)
    served = utc(2026, 12, 21, 7)
    assert brief_missed(at + timedelta(hours=3), s, served) is None
    assert brief_missed(at + timedelta(hours=3, minutes=1), s, served) == at
    assert brief_missed(at + timedelta(hours=4), s, at) is None
