"""The news stores, the same cases on the memory one and (test_news_store_pg.py) on Postgres."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from swellchart.domain import (
    ContextSourceError,
    NewsAbout,
    NewsHeldBack,
    NewsKind,
    NewsSource,
    NewsTopic,
)
from swellchart.news import intake as news_intake
from swellchart.news import store as news_store
from swellchart.news.intake import MAX_VERSIONS, new_rows
from swellchart.news.model import FeedItem, Labels, NewRow, PushedItem, Row
from swellchart.news.store import MemoryNewsStore, NewsStore
from tests.news_fakes import NOW, item, spec

CD, DF, SEC = NewsSource.COINDESK, NewsSource.DEFIANT, NewsSource.SEC
MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)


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
    assert (edited.version, edited.received_at, edited.listed_at) == (2, *[NOW + 2 * HOUR] * 2)
    assert edited.seen_after == NOW + HOUR


def check_a_later_read_is_live(store: NewsStore) -> None:
    save(store, CD, item("a"))
    at = NOW + 5 * MINUTE
    save(store, CD, item("a"), item("b", "Bitcoin other", published=at), after=5 * MINUTE)
    b = everything(store)[1]
    assert (b.live, b.seen_after, b.listed_at, b.published_at) == (True, NOW, at, at)
    assert store.newest() == {CD: at}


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


def check_headlines_and_filters(store: NewsStore) -> None:
    title = "Norvik bank Alphabank rolls out bitcoin trading"
    save(store, CD, item("a", "Nothing to see here yet"), item("x", "Nothing to see here"))
    save(store, DF, item("y", "Nothing else"))  # so that its next read is live
    save(store, CD, item("a", title), after=5 * MINUTE)
    # The same news from another source is its own entry.
    later = NOW + 10 * MINUTE
    save(store, DF, item("b", title, published=later), after=10 * MINUTE)
    save(store, DF, item("c", "Ether ETF inflows rise", published=later), after=10 * MINUTE)
    save(store, SEC, item("d", "SEC Charges Example Adviser"), after=2 * HOUR)
    found = store.headlines(limit=10)
    # The irrelevant ones are stored but not listed; SEC's title alone is not about crypto.
    assert len(everything(store)) == 7
    assert [h.first.key for h in found] == ["c", "b", "a"]
    edited = found[-1]
    # Relevant since its latest version; listed where its first one is.
    assert [r.version for r in edited.versions] == [1, 2]
    assert (edited.latest.title, edited.first.listed_at) == (title, NOW)

    def listed(**filters: list[NewsTopic] | list[NewsSource]) -> list[str]:
        return [h.first.key for h in store.headlines(limit=10, **filters)]  # type: ignore[arg-type]

    assert listed(topics=[NewsTopic.ETF]) == ["c"]
    assert listed(topics=[NewsTopic.ETF, NewsTopic.OTHER]) == ["c", "b", "a"]
    assert listed(topics=[NewsTopic.EXCHANGE]) == []
    assert listed(sources=[CD]) == ["a"]
    assert listed(sources=[DF]) == ["c", "b"]
    assert listed(sources=[CD], topics=[NewsTopic.ETF]) == []
    assert listed(sources=[SEC]) == []
    # An edit that says nothing relevant takes the entry out of the list.
    save(store, CD, item("a", "Nothing after all"), after=15 * MINUTE)
    assert listed(sources=[CD]) == []


def check_paging_with_equal_times(store: NewsStore) -> None:
    save(store, CD, *[item(str(n), f"Bitcoin story {n}") for n in range(5)])
    seen: list[int] = []
    before = None
    while page := store.headlines(limit=2, before=before):
        seen += [h.first.id for h in page]
        before = (page[-1].first.listed_at, page[-1].first.id)
    assert seen == sorted(seen, reverse=True)
    assert len(seen) == len(set(seen)) == 5


def check_an_older_answer_saved_later_stores_nothing(store: NewsStore) -> None:
    save(store, CD, item("a", "Bitcoin A"))
    assert save(store, CD, item("a", "Bitcoin B"), after=5 * MINUTE) == 1
    # A second worker that had read the feed two seconds earlier.
    assert save(store, CD, item("a", "Bitcoin A"), after=5 * MINUTE - timedelta(seconds=2)) == 0
    store.save_unchanged(CD, at=NOW + MINUTE, next_try_at=NOW + 2 * HOUR)
    assert [r.title for r in everything(store)] == ["Bitcoin A", "Bitcoin B"]
    state = store.states()[CD]
    assert (state.read_at, state.next_try_at) == (NOW + 5 * MINUTE, NOW + 10 * MINUTE)


def check_read_at_never_goes_back(store: NewsStore) -> None:
    """A "not modified" answer, which takes no lock, is saved while a read is being saved."""
    save(store, CD, item("a", "Bitcoin A"))
    later = NOW + 5 * MINUTE + timedelta(seconds=2)
    real = new_rows

    def meanwhile(*args: Any, **kwargs: Any) -> list[NewRow]:
        store.save_unchanged(CD, at=later, next_try_at=later + 5 * MINUTE)
        return real(*args, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(news_store, "new_rows", meanwhile)
        save(store, CD, item("a", "Bitcoin B"), after=5 * MINUTE)
    assert store.states()[CD].read_at == later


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


def check_a_title_changed_back_is_a_third_version(store: NewsStore) -> None:
    for n, title in enumerate(["Bitcoin A", "Bitcoin B", "Bitcoin A"]):
        assert save(store, CD, item("a", title), after=n * MINUTE) == 1
    assert [(r.version, r.title) for r in everything(store)] == [
        (1, "Bitcoin A"),
        (2, "Bitcoin B"),
        (3, "Bitcoin A"),
    ]
    for n in range(30):  # a site that serves two cached copies in turn
        save(store, CD, item("a", "Bitcoin AB"[: 9 + n % 2]), after=(3 + n) * MINUTE)
    assert len(everything(store)) == MAX_VERSIONS


def check_after_an_outage_nothing_is_live(store: NewsStore) -> None:
    save(store, CD, item("a", "Bitcoin one"))
    save(store, CD, item("b", "Bitcoin two"), after=2 * HOUR)
    store.save_unchanged(CD, at=NOW + 2 * HOUR + 5 * MINUTE, next_try_at=NOW)
    three = item("c", "Bitcoin three", published=NOW + 2 * HOUR)
    save(store, CD, three, after=2 * HOUR + 10 * MINUTE)
    assert [r.live for r in everything(store)] == [False, False, True]


def check_relabel_changes_labels_only(store: NewsStore) -> None:
    save(store, CD, item("a", "Bitcoin one"), item("b", "Bitcoin two"))

    def by_title() -> list[Row]:
        return sorted(everything(store), key=lambda r: r.title)

    before = by_title()

    def labeller(source: NewsSource, title: str) -> Labels | None:
        if title == "Bitcoin two":
            return None
        return Labels((NewsAbout.ETHER,), NewsTopic.ETF)

    [(old, new)] = store.relabel(labeller, dry_run=True)
    assert (old, new.about, new.topic) == (before[0], (NewsAbout.ETHER,), NewsTopic.ETF)
    assert by_title() == before
    assert len(store.relabel(labeller, dry_run=False)) == 1
    one, two = by_title()
    assert (one.about, one.topic) == ((NewsAbout.ETHER,), NewsTopic.ETF)
    assert replace(one, about=before[0].about, topic=before[0].topic) == before[0]
    assert two == before[1]
    assert store.relabel(labeller, dry_run=False) == []


def check_marks(store: NewsStore) -> None:
    assert store.collecting_since() is None
    assert store.marks(limit=10) == []
    # First reads: nothing in them is live, however important.
    save(store, CD, item("old", "Bitcoin ETF inflows rise"))
    save(store, SEC, item("z", "Nothing to see here"), after=MINUTE)
    assert store.collecting_since() == store.collecting_since([CD, SEC]) == NOW
    assert store.collecting_since([SEC]) == NOW + MINUTE
    assert store.collecting_since([DF]) is None

    at = 5 * MINUTE
    later = NOW + at
    save(
        store,
        CD,
        item("etf", "Ether ETF inflows rise", published=later),
        item("other", "Bitcoin does something", published=later),  # topic not important
        item("irrelevant", "Senate passes a farm bill", published=later),
        item("edited", "Bitcoin does something else", published=later),
        item("undone", "Exchange hack drains bitcoin", published=later),
        after=at,
    )
    save(store, SEC, item("sec", "SEC Sues Example Crypto Firm", published=later), after=2 * at)
    # "edited" becomes important; "undone" stops being so; "old" is edited live, but the first
    # important version of it was not.
    save(
        store,
        CD,
        item("edited", "Bitcoin exchange hack reported"),
        item("undone", "Bitcoin does nothing"),
        item("old", "Bitcoin ETF inflows fall"),
        after=3 * at,
    )
    save(store, CD, item("edited", "Bitcoin exchange hack confirmed"), after=4 * at)

    def marked(**kwargs: Any) -> list[str]:
        return [m.headline.first.key for m in store.marks(limit=10, **kwargs)]

    # By when the marking version arrived, the newest first.
    assert marked() == ["edited", "sec", "etf", "undone"]
    of = {m.headline.first.key: m for m in store.marks(limit=10)}
    edited, undone = of["edited"], of["undone"]
    assert (edited.version.version, edited.version.received_at) == (2, NOW + 3 * at)
    assert edited.headline.latest.title == "Bitcoin exchange hack confirmed"
    assert (undone.version.version, undone.version.topic) == (1, NewsTopic.HACK_OUTAGE)
    assert undone.version.received_at == later
    assert marked(sources=[SEC]) == ["sec"]
    assert marked(since=NOW + 3 * at) == ["edited"]
    assert marked(since=NOW + 3 * at + timedelta(seconds=1)) == []
    assert [m.headline.first.key for m in store.marks(limit=1)] == ["edited"]
    # Other topics, the same rule: the first version on them, which must have been live.
    assert marked(topics=[NewsTopic.EXCHANGE]) == []
    assert marked(topics=[NewsTopic.ETF]) == ["etf"]


def check_tree_only_when_named(store: NewsStore) -> None:
    tree = NewsSource.TREE
    save(store, tree, item("t", "Bitcoin from Tree"))
    save(store, CD, item("a", "Bitcoin from a feed"), after=MINUTE)

    def listed(*sources: NewsSource) -> list[str]:
        return [h.first.key for h in store.headlines(limit=10, sources=sources)]

    assert listed() == ["a"]
    assert listed(tree) == ["t"]
    assert listed(tree, CD) == ["a", "t"]
    assert store.collecting_since() == NOW + MINUTE
    assert store.collecting_since([tree]) == NOW
    assert [r.key for r in everything(store)] == ["a"]
    assert [r.key for r in store.rows(None, None, sources=[tree])] == ["t"]
    assert set(store.newest()) == {CD}


def check_tree_marks_only_when_named(store: NewsStore) -> None:
    tree = NewsSource.TREE
    with pytest.MonkeyPatch.context() as patch:
        # Without a feed's interval nothing of Tree's would be live, and so never a mark.
        patch.setattr(news_intake, "spec_of", lambda _source: spec(CD))
        for source, key in ((tree, "t"), (CD, "a")):
            save(store, source, item("z", "Nothing to see here"))
            later = NOW + 5 * MINUTE
            save(store, source, item(key, "Bitcoin ETF inflows rise", published=later),
                 after=5 * MINUTE)  # fmt: skip

    def marked(*sources: NewsSource) -> set[str]:
        return {m.headline.first.key for m in store.marks(limit=10, sources=sources)}

    assert marked() == {"a"}
    assert marked(tree) == {"t"}
    assert marked(tree, CD) == {"a", "t"}


def pushed(
    key: str,
    title: str = "Bitcoin from Tree",
    *,
    after: timedelta = timedelta(),
    held: NewsHeldBack | None = None,
    live: bool = True,
    author: str | None = "example",
) -> PushedItem:
    at = NOW + after
    about = () if held else (NewsAbout.BITCOIN,)
    return PushedItem(
        key, NewsKind.POST, author, title, None, at - MINUTE, at, at, at - MINUTE, live, held,
        Labels(about, NewsTopic.ETF),
    )  # fmt: skip


def tree_rows(store: NewsStore) -> list[tuple[str, int, str]]:
    found = store.rows(None, None, sources=[NewsSource.TREE])
    return sorted((r.key, r.version, ",".join(r.about)) for r in found)


def check_pushed_versions_and_places(store: NewsStore) -> None:
    assert store.save_pushed([pushed("a"), pushed("a")]) == 1
    assert store.save_pushed([pushed("a", "Bitcoin changed", after=MINUTE)]) == 1
    assert store.save_pushed([pushed("b", "Ether", after=HOUR, live=False)]) == 1
    rows = {(r.key, r.version): r for r in store.rows(None, None, sources=[NewsSource.TREE])}
    assert rows["a", 2].listed_at == rows["a", 2].received_at == NOW + MINUTE
    # Not live: at the source's own time.
    assert rows["b", 1].listed_at == NOW + HOUR - MINUTE
    assert [h.first.key for h in store.headlines(limit=10, sources=[NewsSource.TREE])] == [
        "b",
        "a",
    ]
    assert store.newest([NewsSource.TREE]) == {NewsSource.TREE: NOW + HOUR - MINUTE}
    assert store.newest() == {}
    for n in range(30):
        store.save_pushed([pushed("a", f"Bitcoin {n % 2}", after=2 * HOUR)])
    assert max(version for key, version, _ in tree_rows(store) if key == "a") == MAX_VERSIONS


def check_the_same_text_is_shown_once_a_day(store: NewsStore) -> None:
    store.save_pushed([pushed("first", held=NewsHeldBack.ACCOUNT)])
    # A held back one is nothing to repeat: the listed account's post shows.
    store.save_pushed([pushed("second"), pushed("third")])
    store.save_pushed([pushed("fourth", after=23 * HOUR)])
    store.save_pushed([pushed("fifth", after=25 * HOUR)])
    assert tree_rows(store) == [
        ("fifth", 1, "bitcoin"),
        ("first", 1, ""),
        ("fourth", 1, ""),
        ("second", 1, "bitcoin"),
        ("third", 1, ""),
    ]
    # A feed's headline with the same words is its own.
    save(store, CD, item("cd", "Bitcoin from Tree"))
    assert [h.first.key for h in store.headlines(limit=10)] == ["cd"]


def check_held_back_items_are_deleted_whole(store: NewsStore) -> None:
    old, words = -40 * 24 * HOUR, NewsHeldBack.WORDS
    store.save_pushed(
        [
            pushed("gone", "one", after=old, held=words),
            pushed("gone", "one edited", after=old, held=words),
            pushed("gone too", "two", after=old, held=words),
            # Shown in its second version, and in its first: both items stay whole.
            pushed("later shown", "three", after=old, held=words),
            pushed("later shown", "Bitcoin three", after=old),
            pushed("first shown", "Bitcoin four", after=old),
            pushed("first shown", "four", after=old, held=words),
            # A held back version of late keeps the item.
            pushed("young", "five", after=old, held=words),
            pushed("young", "five edited", held=words),
            pushed("shown", "Bitcoin six", after=old),
        ]
    )
    save(store, CD, item("cd", "Nothing to see here"), after=old)
    before = NOW - 30 * 24 * HOUR
    assert store.prune_held_back(before, limit=1) == 1
    assert store.prune_held_back(before, limit=10) == 1
    assert store.prune_held_back(before, limit=10) == 0
    assert {key for key, _, _ in tree_rows(store)} == {
        "later shown",
        "first shown",
        "young",
        "shown",
    }
    assert len(tree_rows(store)) == 7
    assert len(everything(store)) == 1  # a feed's rows are never touched


def check_everything_of_tree_can_be_deleted(store: NewsStore) -> None:
    store.save_pushed([pushed("a"), pushed("b", held=NewsHeldBack.WORDS, author="other")])
    store.save_unchanged(NewsSource.TREE, at=NOW, next_try_at=NOW)
    save(store, CD, item("cd"))
    assert store.authors(NOW - HOUR) == {"example", "other"}
    assert store.authors(NOW + HOUR) == set()
    assert store.forget() == 2
    assert (tree_rows(store), set(store.states()), len(everything(store))) == ([], {CD}, 1)
    assert store.forget() == 0


def check_the_posts_filter_and_the_switch(store: NewsStore) -> None:
    save(store, CD, item("a", "Bitcoin from a feed"))
    store.save_pushed(
        [pushed("p"), replace(pushed("q", "Ether", after=MINUTE), kind=NewsKind.ARTICLE)]
    )
    named = [NewsSource.TREE, NewsSource.COINDESK]
    for posts, keys in ((None, {"a", "p", "q"}), (True, {"p"}), (False, {"a", "q"})):
        found = store.headlines(limit=10, sources=named, posts=posts)
        assert {h.first.key for h in found} == keys, posts
    assert store.headlines(limit=10, posts=True) == []
    assert [h.first.kind for h in store.headlines(limit=10, sources=[NewsSource.TREE])] == [
        NewsKind.ARTICLE,
        NewsKind.POST,
    ]
    store.switch_tree(off=True, at=NOW)
    state = store.states()[NewsSource.TREE]
    assert (state.switched_off, state.read_at, state.error) == (True, None, None)
    store.switch_tree(off=False, at=NOW)
    assert NewsSource.TREE not in store.states()
    # A row that says more stays, and deleting everything keeps that it is switched off.
    store.save_read(
        NewsSource.TREE, [], received_at=NOW, etag="x", last_modified=None, next_try_at=NOW
    )
    store.switch_tree(off=True, at=NOW + HOUR)
    state = store.states()[NewsSource.TREE]
    assert (state.switched_off, state.read_at, state.etag) == (True, NOW, "x")
    assert store.forget() == 2
    state = store.states()[NewsSource.TREE]
    assert (state.switched_off, state.read_at, state.etag) == (True, None, None)
    store.switch_tree(off=False, at=NOW)
    assert NewsSource.TREE not in store.states()


def check_the_posts_filter_with_a_cursor(store: NewsStore) -> None:
    """Posts and articles listed at the same time: the id decides, and none is lost or twice."""
    made = [pushed(str(n), f"Bitcoin {n}") for n in range(6)]
    store.save_pushed(
        [replace(p, kind=NewsKind.ARTICLE) if n % 2 else p for n, p in enumerate(made)]
    )
    for posts, keys in ((True, ["4", "2", "0"]), (False, ["5", "3", "1"])):
        seen, before = [], None
        for _ in range(4):
            found = store.headlines(limit=1, sources=[NewsSource.TREE], posts=posts, before=before)
            if not found:
                break
            seen.append(found[0].first.key)
            before = (found[0].first.listed_at, found[0].first.id)
        assert seen == keys, posts


CHECKS = (
    check_pushed_versions_and_places,
    check_the_same_text_is_shown_once_a_day,
    check_held_back_items_are_deleted_whole,
    check_everything_of_tree_can_be_deleted,
    check_tree_only_when_named,
    check_the_posts_filter_and_the_switch,
    check_the_posts_filter_with_a_cursor,
    check_tree_marks_only_when_named,
    check_marks,
    check_a_title_changed_back_is_a_third_version,
    check_after_an_outage_nothing_is_live,
    check_relabel_changes_labels_only,
    check_received_at_never_changes,
    check_a_later_read_is_live,
    check_states,
    check_headlines_and_filters,
    check_an_older_answer_saved_later_stores_nothing,
    check_read_at_never_goes_back,
    check_paging_with_equal_times,
    check_rows_by_received_range,
)


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_memory_store(check: Callable[[NewsStore], None]) -> None:
    check(MemoryNewsStore())


def test_a_dropped_answer_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    store = MemoryNewsStore()
    save(store, CD, item("a", "Bitcoin A"), after=HOUR)
    with caplog.at_level(logging.INFO, logger="swellchart.worker"):
        assert save(store, CD, item("a", "Bitcoin B")) == 0
    assert "older than the last saved read" in caplog.text
    assert "Bitcoin" not in caplog.text
