"""When a release is near, when the calendar may be old, and when a page is asked again."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from swellchart.domain import ContextSourceError, ReleaseEvent
from swellchart.releases import rules
from swellchart.releases.model import Release, SourceState

NOW = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
TICK = timedelta(seconds=1)
CPI, FED, JOBS = ReleaseEvent.CPI, ReleaseEvent.FOMC_STATEMENT, ReleaseEvent.JOBS_REPORT


def release(ahead: timedelta, event: ReleaseEvent = CPI) -> Release:
    return Release(NOW + ahead, event)


@pytest.mark.parametrize(
    ("ahead", "near"),
    [
        (2 * HOUR, True),
        (2 * HOUR + TICK, False),
        (timedelta(0), True),
        (-HOUR + TICK, True),
        (-HOUR, False),
    ],
)
def test_the_window_includes_its_start_and_not_its_end(ahead: timedelta, near: bool) -> None:
    assert bool(rules.in_window([release(ahead)], NOW, 2 * HOUR, HOUR)) is near


def test_the_coming_releases_come_first() -> None:
    past, coming, later = release(-HOUR / 2), release(HOUR / 2, FED), release(HOUR, JOBS)
    assert rules.in_window([past, later, coming], NOW, 2 * HOUR, HOUR) == [coming, later, past]


def test_a_window_of_nothing_holds_nothing() -> None:
    zero = timedelta(0)
    assert rules.in_window([release(zero), release(TICK)], NOW, zero, zero) == []


def test_the_next_release_of_each_event() -> None:
    releases = [release(2 * HOUR), release(HOUR), release(-HOUR, FED), release(3 * HOUR, FED)]
    assert rules.next_releases(releases, NOW) == {CPI: release(HOUR), FED: release(3 * HOUR, FED)}
    assert rules.next_releases([release(timedelta(0))], NOW) == {}


def state(
    read_at: datetime | None,
    error: ContextSourceError | None = None,
    tried_at: datetime | None = None,
) -> SourceState:
    return SourceState(CPI, tried_at or read_at or NOW, read_at, error)


def test_why_the_calendar_may_be_out_of_date() -> None:
    age = timedelta(days=45)
    ahead = [release(HOUR)]
    assert rules.out_of_date(CPI, ahead, None, NOW, age) == "never_read"
    refused = state(None, ContextSourceError.REFUSED)
    assert rules.out_of_date(CPI, ahead, refused, NOW, age) == "never_read"
    old = state(NOW - age - TICK)
    assert rules.out_of_date(CPI, [release(-HOUR), release(HOUR, FED)], old, NOW, age) == (
        "no_future"
    )
    assert rules.out_of_date(CPI, ahead, old, NOW, age) == "old"
    assert rules.out_of_date(CPI, ahead, state(NOW - age), NOW, age) is None


def test_dates_from_a_saved_page_have_their_own_limits() -> None:
    age, day = timedelta(days=45), timedelta(days=1)

    def reason(read_ago: timedelta, ahead: timedelta) -> str | None:
        read = NOW - read_ago
        by_hand = SourceState(CPI, NOW, read, ContextSourceError.REFUSED, True)
        return rules.out_of_date(CPI, [release(HOUR), release(ahead)], by_hand, NOW, age)

    assert reason(200 * day, 45 * day) is None
    assert reason(200 * day + TICK, 45 * day) == "old"
    assert reason(day, 45 * day - TICK) == "running_out"


def test_a_page_never_tried_is_read() -> None:
    assert rules.should_read(None, NOW)


@pytest.mark.parametrize(
    ("read", "error", "wait"),
    [
        (True, None, timedelta(days=6, hours=20)),
        (False, ContextSourceError.REFUSED, timedelta(days=6, hours=20)),
        (True, ContextSourceError.REFUSED, timedelta(days=6, hours=20)),
        (False, ContextSourceError.UNREACHABLE, timedelta(hours=20)),
        (True, ContextSourceError.CHANGED, timedelta(hours=20)),
    ],
)
def test_when_a_page_is_asked_again(
    read: bool, error: ContextSourceError | None, wait: timedelta
) -> None:
    for ago, again in ((wait - TICK, False), (wait, True)):
        tried = NOW - ago
        # A failure counts from the try, not from the older read.
        read_at = (tried if error is None else tried - 30 * HOUR) if read else None
        assert rules.should_read(state(read_at, error, tried), NOW) is again


def test_the_heads_up_is_due_before_the_release_only() -> None:
    releases = [release(HOUR), release(HOUR + TICK, FED), release(timedelta(0), JOBS)]
    assert rules.heads_up_due(releases, NOW, HOUR) == [release(HOUR)]
