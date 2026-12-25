"""What a read of a feed adds to what is stored: new headlines and new versions, with their times,
labels and story. Pure; both stores use it."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

from swellchart.domain import NewsSource
from swellchart.news.grouping import Member, find_story
from swellchart.news.model import FeedItem, NewRow, Row
from swellchart.news.sources import MIN_UNREAD, not_reading_after, spec_of
from swellchart.news.topics import label

log = logging.getLogger("swellchart.worker")

MAX_VERSIONS = 20
OLD_AFTER = timedelta(hours=24)  # published longer before it was received: not live


def first_of_each(items: Sequence[FeedItem]) -> list[FeedItem]:
    """Of items with the same key, the first counts."""
    found: dict[str, FeedItem] = {}
    for item in items:
        found.setdefault(item.key, item)
    return list(found.values())


def listed_when_not_live(item: FeedItem, received_at: datetime) -> datetime:
    return min(item.published_at or received_at, received_at)


def read_shortly_before(
    source: NewsSource, seen_after: datetime | None, received_at: datetime
) -> bool:
    """Whether what this read found came out just now: not so for a first read, nor after a
    pause long enough to count as not reading."""
    if seen_after is None:
        return False
    spec = spec_of(source)
    limit = MIN_UNREAD if spec is None else not_reading_after(spec.every)
    return received_at - seen_after <= limit


def new_rows(
    source: NewsSource,
    items: Sequence[FeedItem],
    *,
    known: Mapping[str, Sequence[Row]],
    members: Sequence[Member],
    seen_after: datetime | None,
    received_at: datetime,
) -> list[NewRow]:
    """`known` holds the stored versions by key; `members` the headlines of the stories near the
    new items; `seen_after` is the good read before this one, None for the first."""
    if seen_after is not None:
        seen_after = min(seen_after, received_at)  # a clock set back must not refuse the write
    awaited = read_shortly_before(source, seen_after, received_at)
    members = list(members)
    rows: list[NewRow] = []
    # A feed puts the newest first: oldest first here, so a story starts with its first headline.
    ordered = sorted(reversed(first_of_each(items)), key=lambda i: i.published_at or received_at)
    for item in ordered:
        stored = sorted(known.get(item.key, ()), key=lambda r: r.version)
        # Against the latest version only: a title changed back is another change.
        if stored and (stored[-1].title == item.title or len(stored) >= MAX_VERSIONS):
            continue
        # An edit came out when it was seen, however old the article is.
        fresh = stored or item.published_at is None or item.published_at > received_at - OLD_AFTER
        live = bool(awaited and fresh)
        listed_at = received_at if live else listed_when_not_live(item, received_at)
        if stored:
            version = stored[-1].version + 1
            story_id: int | None = stored[0].story_id or stored[0].id
            if version == MAX_VERSIONS:  # so this is logged once
                log.warning(
                    "news: %s: an item has %d versions; later titles of it are not stored",
                    source.value,
                    version,
                )
        else:
            version = 1
            story_id = find_story(source, item.title, listed_at, members)
        if story_id is not None:
            at = next((m.story_at for m in members if m.story_id == story_id), listed_at)
            members.append(Member(story_id, at, source, item.title))
        rows.append(
            NewRow(
                source,
                item,
                version,
                received_at,
                seen_after,
                live,
                listed_at,
                label(source, item.title),
                story_id,
            )
        )
    return rows
