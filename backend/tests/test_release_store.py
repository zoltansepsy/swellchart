"""The release calendar's store. The same cases run on Postgres in `test_release_store_pg.py`."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from swellchart.domain import ContextSourceError, ReleaseEvent
from swellchart.releases.model import Release, RemovalsRefusedError, SourceState
from swellchart.releases.store import MemoryReleaseStore, ReadResult, ReleaseStore

# Far from any real date, so that a Postgres database with a calendar in it is not in the way.
NOW = datetime(2131, 12, 21, 15, 0, tzinfo=UTC)
EVER = datetime(2130, 1, 1, tzinfo=UTC)
CPI, FED = ReleaseEvent.CPI, ReleaseEvent.FOMC_STATEMENT


def cpi(year: int, month: int, day: int) -> Release:
    return Release(datetime(year, month, day, 13, 30, tzinfo=UTC), CPI)


PAST = cpi(2131, 12, 11)
JANUARY, FEBRUARY, MARCH = cpi(2132, 1, 13), cpi(2132, 2, 10), cpi(2132, 3, 10)


def read_and_listed(store: ReleaseStore) -> None:
    assert store.sources() == {}
    result = store.save_read(CPI, [MARCH, PAST, JANUARY], NOW)
    assert result == ReadResult((PAST, JANUARY, MARCH), ())
    assert store.save_read(CPI, [MARCH, PAST, JANUARY], NOW) == ReadResult((), ())
    assert store.releases(EVER) == [PAST, JANUARY, MARCH]
    assert store.releases(JANUARY.ts, MARCH.ts) == [JANUARY]
    assert store.sources() == {CPI: SourceState(CPI, NOW, NOW, None)}


def a_moved_date_replaces_the_old_one_and_a_cancelled_one_goes(store: ReleaseStore) -> None:
    store.save_read(CPI, [JANUARY, FEBRUARY, MARCH], NOW)
    moved = cpi(2132, 2, 12)
    result = store.save_read(CPI, [JANUARY, moved], NOW + timedelta(days=7))
    assert result == ReadResult((moved,), (FEBRUARY, MARCH))
    assert store.releases(EVER) == [JANUARY, moved]


def past_dates_and_unlisted_years_stay(store: ReleaseStore) -> None:
    next_year = cpi(2133, 1, 13)
    store.save_read(CPI, [PAST, JANUARY, next_year], NOW)
    # A page that lists 2132 only says nothing about 2131 or 2133.
    assert store.save_read(CPI, [FEBRUARY], NOW).removed == (JANUARY,)
    assert store.releases(EVER) == [PAST, FEBRUARY, next_year]
    # A date of this year that has passed stays, though the page has dropped it.
    later = cpi(2131, 12, 30)
    assert store.save_read(CPI, [later], NOW).removed == ()
    assert PAST in store.releases(EVER)


def one_event_does_not_touch_another(store: ReleaseStore) -> None:
    statement = Release(JANUARY.ts, FED)
    store.save_read(FED, [statement], NOW)
    store.save_read(CPI, [JANUARY], NOW)
    store.save_read(CPI, [FEBRUARY], NOW)
    assert store.releases(EVER) == [statement, FEBRUARY]


def a_failure_keeps_the_dates_and_the_last_read(store: ReleaseStore) -> None:
    store.save_failure(FED, ContextSourceError.REFUSED, NOW)
    store.save_read(CPI, [JANUARY], NOW)
    later = NOW + timedelta(days=7)
    store.save_failure(CPI, ContextSourceError.UNREACHABLE, later)
    assert store.releases(EVER) == [JANUARY]
    assert store.sources() == {
        CPI: SourceState(CPI, later, NOW, ContextSourceError.UNREACHABLE),
        FED: SourceState(FED, NOW, None, ContextSourceError.REFUSED),
    }
    store.save_read(CPI, [JANUARY], later)
    assert store.sources()[CPI] == SourceState(CPI, later, later, None)


def a_read_that_removes_too_much_is_not_stored(store: ReleaseStore) -> None:
    store.save_read(CPI, [JANUARY, FEBRUARY, MARCH], NOW)
    later = NOW + timedelta(days=7)
    with pytest.raises(RemovalsRefusedError) as caught:
        store.save_read(CPI, [JANUARY], later)
    assert caught.value.removed == (FEBRUARY, MARCH)
    assert store.releases(EVER) == [JANUARY, FEBRUARY, MARCH]
    assert store.sources()[CPI].read_at == NOW
    # One date fewer is a cancelled release.
    assert store.save_read(CPI, [JANUARY, FEBRUARY], later).removed == (MARCH,)
    assert store.save_read(CPI, [PAST], later, allow_removals=True).removed == ()
    store.save_read(CPI, [JANUARY, FEBRUARY], later)
    moved = cpi(2132, 4, 13)
    assert store.save_read(CPI, [moved], later, allow_removals=True).removed == (JANUARY, FEBRUARY)


def a_new_year_does_not_hide_what_another_lost(store: ReleaseStore) -> None:
    store.save_read(CPI, [JANUARY, FEBRUARY, MARCH], NOW)
    next_year = [cpi(2133, month, 13) for month in range(1, 13)]
    with pytest.raises(RemovalsRefusedError) as caught:
        store.save_read(CPI, [JANUARY, *next_year], NOW)
    assert caught.value.removed == (FEBRUARY, MARCH)
    assert store.releases(EVER) == [JANUARY, FEBRUARY, MARCH]
    # A normal yearly update.
    result = store.save_read(CPI, [JANUARY, FEBRUARY, MARCH, *next_year], NOW)
    assert result == ReadResult(tuple(next_year), ())


def one_date_lost_in_each_of_two_years_is_too_much(store: ReleaseStore) -> None:
    stored = [cpi(year, month, 13) for year in (2132, 2133) for month in range(1, 13)]
    store.save_read(CPI, stored, NOW)
    lost = (cpi(2132, 12, 13), cpi(2133, 6, 13))
    with pytest.raises(RemovalsRefusedError) as caught:
        store.save_read(CPI, [r for r in stored if r not in lost], NOW)
    assert caught.value.removed == lost
    assert store.releases(EVER) == stored


def a_saved_page_is_remembered_until_the_site_is_read(store: ReleaseStore) -> None:
    store.save_read(CPI, [JANUARY], NOW, by_hand=True)
    store.save_failure(CPI, ContextSourceError.REFUSED, NOW)
    assert store.sources()[CPI] == SourceState(CPI, NOW, NOW, ContextSourceError.REFUSED, True)
    store.save_read(CPI, [JANUARY], NOW)
    assert not store.sources()[CPI].by_hand


CHECKS: tuple[Callable[[ReleaseStore], None], ...] = (
    a_read_that_removes_too_much_is_not_stored,
    a_saved_page_is_remembered_until_the_site_is_read,
    a_new_year_does_not_hide_what_another_lost,
    one_date_lost_in_each_of_two_years_is_too_much,
    read_and_listed,
    a_moved_date_replaces_the_old_one_and_a_cancelled_one_goes,
    past_dates_and_unlisted_years_stay,
    one_event_does_not_touch_another,
    a_failure_keeps_the_dates_and_the_last_read,
)


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_memory_store(check: Callable[[ReleaseStore], None]) -> None:
    check(MemoryReleaseStore())
