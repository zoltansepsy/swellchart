"""What a read of a feed adds to what is stored: new headlines and new versions, with their times
and labels. Pure; both stores use it."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

from swellchart.domain import NewsSource
from swellchart.news.model import FeedItem, NewRow, Row
from swellchart.news.sources import spec_of
from swellchart.news.topics import label

log = logging.getLogger("swellchart.worker")

MAX_VERSIONS = 20
# A first version published this long before the read before it, or longer, is not live.
LATE = timedelta(hours=1)


def first_of_each(items: Sequence[FeedItem]) -> list[FeedItem]:
    """Of items with the same key, the first counts."""
    found: dict[str, FeedItem] = {}
    for item in items:
        found.setdefault(item.key, item)
    return list(found.values())


def new_rows(
    source: NewsSource,
    items: Sequence[FeedItem],
    *,
    known: Mapping[str, Sequence[Row]],
    seen_after: datetime | None,
    received_at: datetime,
) -> list[NewRow]:
    """`known` holds the stored versions by key; `seen_after` is the good read before this one,
    None for the first."""
    spec = spec_of(source)
    # What is found can have just come out only if the source was read within three intervals:
    # `since` is that read, None for a first read and after a pause.
    since = None
    if spec is not None and seen_after is not None and received_at - seen_after <= 3 * spec.every:
        since = seen_after
    rows: list[NewRow] = []
    # A feed puts the newest first: oldest first here, so that ids follow publication.
    ordered = sorted(reversed(first_of_each(items)), key=lambda i: i.published_at or received_at)
    for item in ordered:
        stored = sorted(known.get(item.key, ()), key=lambda r: r.version)
        published = item.published_at
        if stored:
            latest = stored[-1]
            # Against the latest version only: a title changed back is another change.
            if latest.title == item.title or latest.version >= MAX_VERSIONS:
                continue
            version = latest.version + 1
            live = since is not None
            listed_at = received_at  # an edit came out when it was seen
            if version == MAX_VERSIONS:  # so this is logged once
                log.warning(
                    "news: %s: an item has %d versions; later titles of it are not stored",
                    source.value,
                    version,
                )
        else:
            version = 1
            live = since is not None and (published is None or published > since - LATE)
            listed_at = received_at if live else min(published or received_at, received_at)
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
            )
        )
    return rows
