"""What a read adds: times, versions, live or not."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

import pytest

from swellchart.domain import NewsSource
from swellchart.news.intake import MAX_VERSIONS, new_rows
from swellchart.news.model import FeedItem, NewRow, Row
from tests.news_fakes import NOW, item

SOURCE = NewsSource.COINDESK
SECOND, MINUTE = timedelta(seconds=1), timedelta(minutes=1)
HOUR, DAY = timedelta(hours=1), timedelta(days=1)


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
    )


def read(
    items: Sequence[FeedItem],
    *known: Row,
    first: bool = False,
    at: timedelta = timedelta(),
    since: timedelta = timedelta(minutes=5),
) -> list[NewRow]:
    by_key: dict[str, list[Row]] = {}
    for row in known:
        by_key.setdefault(row.key, []).append(row)
    return new_rows(
        SOURCE,
        items,
        known=by_key,
        seen_after=None if first else NOW + at - since,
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
    assert (row.live, row.seen_after, row.listed_at, row.version) == (
        True,
        NOW - timedelta(minutes=5),
        NOW,
        1,
    )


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
    assert (second.version, second.live, second.listed_at) == (2, True, NOW + HOUR)
    two = stored(second, 8)
    assert read([item("a", "Second words", summary="New", link="https://x")], one, two) == []
    [third] = read([item("a", "First words")], one, two, at=2 * HOUR)  # changed back
    assert (third.version, third.live) == (3, True)


def test_an_edit_seen_between_two_reads_is_live_however_old_the_article() -> None:
    [first] = read([item("a", "First words", published=NOW - 100 * HOUR)], first=True)
    assert not first.live
    [second] = read(
        [item("a", "Second words", published=NOW - 100 * HOUR)], stored(first, 7), at=HOUR
    )
    assert (second.live, second.listed_at) == (True, NOW + HOUR)


@pytest.mark.parametrize("pause", [2 * HOUR, 23 * HOUR, 5 * DAY])
@pytest.mark.parametrize("published", [-HOUR, None, 100 * HOUR], ids=["recent", "none", "future"])
def test_nothing_found_after_an_outage_is_live(
    pause: timedelta, published: timedelta | None
) -> None:
    [first] = read([item("old", "Old words")], first=True)
    at = None if published is None else NOW + published
    rows = read(
        [item("a", published=at), item("old", "Edited words", published=at)],
        stored(first, 7),
        at=pause,
        since=pause,
    )
    assert [(r.live, r.listed_at <= r.received_at) for r in rows] == [(False, True)] * 2


def test_live_needs_a_read_within_three_intervals() -> None:
    [just] = read([item("a")], since=15 * MINUTE)  # CoinDesk: every 5 minutes
    assert just.live
    [late] = read([item("a")], since=15 * MINUTE + SECOND)
    assert not late.live


def test_live_needs_a_time_within_an_hour_before_the_read_before() -> None:
    before = NOW - 5 * MINUTE - HOUR
    [old] = read([item("a", published=before)])
    assert (old.live, old.listed_at) == (False, before)
    [young] = read([item("a", published=before + SECOND)])
    assert young.live


def test_an_edit_is_listed_when_it_was_received() -> None:
    [first] = read([item("a", "Title A", published=NOW - MINUTE)])
    [edit] = read(
        [item("a", "Title B", published=NOW - MINUTE)],
        stored(first, 7),
        at=8 * HOUR,
        since=8 * HOUR,
    )
    assert (edit.live, edit.listed_at) == (False, NOW + 8 * HOUR)


def test_versions_stop_at_the_limit(caplog: pytest.LogCaptureFixture) -> None:
    [first] = read([item("a", "Title 1")])
    versions = [stored(first, 1)]
    for n in range(2, MAX_VERSIONS + 1):
        [new] = read([item("a", f"Title {n}")], *versions)
        versions.append(stored(new, n))
    assert read([item("a", "One more")], *versions) == []
    # With a version deleted by hand, the next number would still be one too many.
    assert read([item("a", "One more")], *versions[:6], *versions[7:]) == []
    assert caplog.text.count("an item has 20 versions") == 1
    assert "Title 20" not in caplog.text


def test_the_same_key_twice_counts_once() -> None:
    [row] = read([item("a", "The first"), item("a", "The second")])
    assert row.item.title == "The first"


def test_the_oldest_comes_first() -> None:
    rows = read([item("b", published=NOW), item("a", published=NOW - HOUR)])
    assert [r.item.key for r in rows] == ["a", "b"]
