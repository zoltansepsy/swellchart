"""The news stores, the same cases on the memory one and (test_news_store_pg.py) on Postgres."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

import pytest

from swellchart.domain import ContextSourceError, NewsSource, NewsTopic
from swellchart.news.model import FeedItem, Row
from swellchart.news.store import MemoryNewsStore, NewsStore
from tests.news_fakes import NOW, item

CD, DF, SEC = NewsSource.COINDESK, NewsSource.DEFIANT, NewsSource.SEC
MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)
TELLING = "Norvik bank Alphabank rolls out bitcoin trading"
AGAIN = "Alphabank, a Norvik bank, rolls out bitcoin trading desk"


def save(
    store: NewsStore, source: NewsSource, *items: FeedItem, after: timedelta = timedelta()
) -> int:
    at = NOW + after
    return store.save_read(
        source,
        items,
        received_at=at,
        etag='"e1"',
        last_modified="Fri, 25 Dec 2026 12:00:00 GMT",
        next_try_at=at + 5 * MINUTE,
    )


def everything(store: NewsStore) -> list[Row]:
    return store.rows(None, None)


def check_received_at_never_changes(store: NewsStore) -> None:
    assert save(store, CD, item("a", "Bitcoin one")) == 1
    [first] = everything(store)
    assert (first.received_at, first.seen_after, first.live) == (NOW, None, False)
    assert save(store, CD, item("a", "Bitcoin one"), after=HOUR) == 0
    assert save(store, CD, item("a", "Bitcoin two"), after=2 * HOUR) == 1
    store.save_unchanged(CD, at=NOW + 3 * HOUR, next_try_at=NOW + 4 * HOUR)
    store.save_failure(
        CD, ContextSourceError.REFUSED, "HTTP 403", at=NOW + 5 * HOUR, next_try_at=NOW + 6 * HOUR
    )
    kept, edited = everything(store)
    assert kept == first
    assert (edited.version, edited.story_id, edited.received_at) == (2, first.id, NOW + 2 * HOUR)
    assert edited.seen_after == NOW + HOUR


def check_a_later_read_is_live(store: NewsStore) -> None:
    save(store, CD, item("a"))
    save(store, CD, item("a"), item("b", "Bitcoin other", published=NOW + HOUR), after=HOUR)
    b = everything(store)[1]
    assert (b.live, b.seen_after, b.listed_at, b.published_at) == (
        True,
        NOW,
        NOW + HOUR,
        NOW + HOUR,
    )
    assert store.newest() == {CD: NOW + HOUR}


def check_states(store: NewsStore) -> None:
    assert store.states() == {}
    store.save_failure(
        CD, ContextSourceError.UNREACHABLE, "ConnectTimeout", at=NOW, next_try_at=NOW + MINUTE
    )
    state = store.states()[CD]
    assert (state.read_at, state.failures, state.etag) == (None, 1, None)
    save(store, CD, item("a"), after=HOUR)
    state = store.states()[CD]
    assert (state.error, state.error_note, state.failures, state.etag) == (None, None, 0, '"e1"')
    for n in (1, 2):
        store.save_failure(
            CD, ContextSourceError.CHANGED, "HTTP 404", at=NOW + 2 * HOUR, next_try_at=NOW
        )
        assert store.states()[CD].failures == n
    state = store.states()[CD]
    assert (state.read_at, state.etag, state.last_modified) == (
        NOW + HOUR,
        '"e1"',
        "Fri, 25 Dec 2026 12:00:00 GMT",
    )
    assert (state.error, state.error_note, state.tried_at) == (
        ContextSourceError.CHANGED,
        "HTTP 404",
        NOW + 2 * HOUR,
    )
    store.save_unchanged(CD, at=NOW + 3 * HOUR, next_try_at=NOW + 4 * HOUR)
    state = store.states()[CD]
    assert (state.read_at, state.failures, state.error, state.etag) == (
        NOW + 3 * HOUR,
        0,
        None,
        '"e1"',
    )


def check_stories_group_and_filter(store: NewsStore) -> None:
    save(store, DF, item("y", "Nothing else"))  # so that its next read is live
    save(store, CD, item("a", TELLING), item("x", "Nothing to see here"))
    save(store, DF, item("b", AGAIN), item("c", "Ether ETF inflows rise"), after=HOUR)
    save(store, SEC, item("d", "SEC Charges Example Adviser"), after=2 * HOUR)
    stories = store.stories(limit=10)
    # The irrelevant one is stored but not listed; SEC's title alone is not about crypto.
    assert len(everything(store)) == 6
    titles = [[h.latest.title for h in s.headlines] for s in stories]
    assert titles == [["Ether ETF inflows rise"], [TELLING, AGAIN]]
    joined = stories[1]
    # Listed where its first headline is; known since the first one that arrived live.
    assert (joined.listed_at, joined.known_at, joined.main) == (NOW, NOW + HOUR, False)

    def listed(**filters: list[NewsTopic] | list[NewsSource]) -> list[int]:
        return [s.id for s in store.stories(limit=10, **filters)]  # type: ignore[arg-type]

    etf, both = stories[0].id, stories[1].id
    assert listed(topics=[NewsTopic.ETF]) == [etf]
    assert listed(topics=[NewsTopic.ETF, NewsTopic.OTHER]) == [etf, both]
    assert listed(topics=[NewsTopic.EXCHANGE]) == []
    assert listed(sources=[CD]) == [both]
    assert listed(sources=[DF]) == [etf, both]
    assert listed(sources=[CD], topics=[NewsTopic.ETF]) == []
    assert listed(sources=[DF], topics=[NewsTopic.ETF]) == [etf]
    assert listed(sources=[SEC]) == []


def check_paging_with_equal_times(store: NewsStore) -> None:
    save(store, CD, *[item(str(n), f"Bitcoin story {n}") for n in range(5)])
    seen: list[int] = []
    before = None
    while page := store.stories(limit=2, before=before):
        seen += [s.id for s in page]
        before = (page[-1].listed_at, page[-1].id)
    assert seen == sorted(seen, reverse=True)
    assert len(seen) == len(set(seen)) == 5


def check_rows_by_received_range(store: NewsStore) -> None:
    for n in range(3):
        save(store, CD, item(str(n), f"Bitcoin {n}"), after=n * HOUR)

    def keys(start: timedelta | None, end: timedelta | None) -> list[str]:
        found = store.rows(
            None if start is None else NOW + start, None if end is None else NOW + end
        )
        return [r.key for r in found]

    assert keys(HOUR, None) == ["1", "2"]
    assert keys(None, HOUR) == ["0"]
    assert keys(HOUR, 2 * HOUR) == ["1"]


CHECKS = (
    check_received_at_never_changes,
    check_a_later_read_is_live,
    check_states,
    check_stories_group_and_filter,
    check_paging_with_equal_times,
    check_rows_by_received_range,
)


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_memory_store(check: Callable[[NewsStore], None]) -> None:
    check(MemoryNewsStore())
