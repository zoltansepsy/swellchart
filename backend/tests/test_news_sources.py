"""The source list, when one is in trouble, and when it is asked again."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from urllib.parse import urlsplit

from swellchart.domain import ContextSourceError, NewsSource
from swellchart.news.model import SourceState
from swellchart.news.sources import (
    FEEDS,
    NAMES,
    OFFICIAL,
    SOURCES,
    Trouble,
    next_try,
    spec_of,
    trouble,
)
from tests.news_fakes import NOW, spec

FED = spec(NewsSource.FED)
HOUR, DAY = timedelta(hours=1), timedelta(days=1)


def test_the_list_and_the_enum_agree() -> None:
    assert [s.key for s in SOURCES] == list(FEEDS)
    # Tree News is named, and is no feed that is read.
    assert list(NAMES) == list(NewsSource) == [*FEEDS, NewsSource.TREE]
    assert {s.key for s in SOURCES if s.official} == OFFICIAL
    assert all(s.official != s.crypto_site for s in SOURCES)
    for s in SOURCES:
        host = urlsplit(s.url).hostname or ""
        assert s.url.startswith("https://")
        assert host == s.link_host or host.endswith("." + s.link_host)
    assert spec_of(NewsSource.SEC) is not None


def state(read_at: timedelta | None = timedelta()) -> SourceState:
    at = None if read_at is None else NOW - read_at
    return SourceState(NewsSource.FED, NOW, at, NOW)


def test_trouble() -> None:
    assert trouble(FED, None, None, NOW) is Trouble.NEVER_READ
    assert trouble(FED, state(None), None, NOW) is Trouble.NEVER_READ
    assert trouble(FED, state(2 * HOUR), NOW, NOW) is Trouble.NOT_READING  # a stopped worker
    assert trouble(FED, state(), None, NOW) is Trouble.SILENT
    assert trouble(FED, state(), NOW - 90 * DAY, NOW) is Trouble.SILENT  # a frozen feed
    assert trouble(FED, state(), NOW - 20 * DAY, NOW) is None  # a slow source, not early
    # A read dated in the future: the clock was ahead, and the next try is as far ahead.
    assert trouble(FED, state(-timedelta(minutes=5)), NOW, NOW) is None
    assert trouble(FED, state(-timedelta(minutes=6)), NOW, NOW) is Trouble.NOT_READING
    assert trouble(FED, state(-3 * DAY), NOW, NOW) is Trouble.NOT_READING
    cftc = spec(NewsSource.CFTC)  # every 30 minutes: an hour and a half before it counts
    assert trouble(cftc, state(HOUR), NOW, NOW) is None


def test_next_try() -> None:
    def wait(
        error: ContextSourceError | None, failures: int = 0, retry: timedelta | None = None
    ) -> timedelta:
        return next_try(FED, NOW, error=error, failures=failures, retry_after=retry) - NOW

    minute = timedelta(minutes=1)
    unreachable, refused = ContextSourceError.UNREACHABLE, ContextSourceError.REFUSED
    assert wait(None) == 5 * minute
    assert [wait(unreachable, n) / minute for n in range(1, 7)] == [5, 10, 20, 40, 60, 60]
    assert [wait(refused, n) / HOUR for n in range(1, 8)] == [1, 2, 4, 8, 16, 24, 24]
    assert wait(ContextSourceError.CHANGED, 1000) == HOUR
    assert wait(unreachable, 1, 3 * HOUR) == 3 * HOUR
    assert wait(unreachable, 1, minute) == 5 * minute  # a shorter one does not win
    assert wait(unreachable, 1, 9 * DAY) == 24 * HOUR
    hourly = replace(FED, every=2 * HOUR)
    assert next_try(hourly, NOW) == NOW + 2 * HOUR
