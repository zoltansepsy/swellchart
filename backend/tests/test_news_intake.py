"""What a read adds: times, versions, live or not."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

from swellchart.domain import NewsSource
from swellchart.news.intake import MAX_VERSIONS, new_rows
from swellchart.news.model import FeedItem, NewRow, Row
from tests.news_fakes import NOW, item

SOURCE = NewsSource.COINDESK
HOUR = timedelta(hours=1)


def stored(new: NewRow, id_: int) -> Row:
    return Row(
        id_,
        new.source,
        new.item.key,
        new.version,
        new.item.title,
        new.item.summary,
        new.item.link,
        new.item.published_at,
        new.received_at,
        new.seen_after,
        new.live,
        new.listed_at,
        new.labels.about,
        new.labels.topic,
        new.story_id,
    )


def read(
    items: Sequence[FeedItem], *known: Row, first: bool = False, at: timedelta = timedelta()
) -> list[NewRow]:
    by_key: dict[str, list[Row]] = {}
    for row in known:
        by_key.setdefault(row.key, []).append(row)
    return new_rows(
        SOURCE,
        items,
        known=by_key,
        members=[],
        seen_after=None if first else NOW + at - HOUR,
        received_at=NOW + at,
    )


def test_the_first_read_is_not_live() -> None:
    rows = read([item("new", published=NOW + HOUR), item("a", published=NOW - HOUR)], first=True)
    assert [(r.live, r.seen_after, r.listed_at) for r in rows] == [
        (False, None, NOW - HOUR),
        (False, None, NOW),  # never listed after it was received
    ]


def test_a_later_read_is_live() -> None:
    [row] = read([item("a", published=NOW - HOUR)])
    assert (row.live, row.seen_after, row.listed_at, row.version) == (True, NOW - HOUR, NOW, 1)


def test_missing_and_future_times() -> None:
    [missing] = read([item("a", published=None)])
    assert (missing.live, missing.listed_at, missing.item.published_at) == (True, NOW, None)
    [future] = read([item("a", published=NOW + 100 * HOUR)])
    assert (future.live, future.listed_at) == (True, NOW)
    assert future.item.published_at == NOW + 100 * HOUR


def test_a_very_old_item_is_not_live() -> None:
    [row] = read([item("a", published=NOW - 25 * HOUR)])
    assert (row.live, row.listed_at) == (False, NOW - 25 * HOUR)


def test_an_edited_title_is_a_new_version() -> None:
    [first] = read([item("a", "First words")])
    one = stored(first, 7)
    [second] = read([item("a", "Second words")], one, at=HOUR)
    assert (second.version, second.story_id, second.live, second.listed_at) == (
        2,
        7,
        True,
        NOW + HOUR,
    )
    two = stored(second, 8)
    assert read([item("a", "First words")], one, two, at=2 * HOUR) == []  # changed back
    assert read([item("a", "Second words", summary="New", link="https://x")], one, two) == []


def test_an_edit_of_a_first_read_item_is_not_live() -> None:
    [first] = read([item("a", "First words")], first=True)
    [second] = read([item("a", "Second words")], stored(first, 7), at=HOUR)
    assert (second.live, second.listed_at) == (False, NOW)


def test_versions_stop_at_the_limit() -> None:
    [first] = read([item("a", "Title 1")])
    versions = [stored(first, 1)]
    for n in range(2, MAX_VERSIONS + 1):
        [new] = read([item("a", f"Title {n}")], *versions)
        versions.append(stored(new, n))
    assert read([item("a", "One more")], *versions) == []


def test_the_same_key_twice_counts_once() -> None:
    [row] = read([item("a", "The first"), item("a", "The second")])
    assert row.item.title == "The first"


def test_the_oldest_comes_first() -> None:
    rows = read([item("b", published=NOW), item("a", published=NOW - HOUR)])
    assert [r.item.key for r in rows] == ["a", "b"]
