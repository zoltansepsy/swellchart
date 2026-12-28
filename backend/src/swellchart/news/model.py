"""What the news code passes around: feed items, stored rows, and a headline with its versions."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from swellchart.domain import (
    ContextSourceError,
    NewsAbout,
    NewsHeldBack,
    NewsKind,
    NewsSource,
    NewsTopic,
)

# The topics that can put a mark on the chart.
IMPORTANT = (NewsTopic.HACK_OUTAGE, NewsTopic.ETF, NewsTopic.REGULATION, NewsTopic.MACRO)


@dataclass(frozen=True, slots=True)
class FeedItem:
    """One cleaned item of one feed."""

    key: str
    title: str
    link: str
    published_at: datetime | None
    summary: str | None


@dataclass(frozen=True, slots=True)
class Labels:
    about: tuple[NewsAbout, ...]  # empty: not relevant here
    topic: NewsTopic


@dataclass(frozen=True, slots=True)
class NewRow:
    """A version of a headline that is about to be stored."""

    source: NewsSource
    item: FeedItem
    version: int
    received_at: datetime
    seen_after: datetime | None
    live: bool
    listed_at: datetime
    labels: Labels


@dataclass(frozen=True, slots=True)
class PushedItem:
    """An item of `tree` that is about to be stored; the store gives it its version."""

    key: str
    kind: NewsKind
    # A post's handle, from its link. Of another item, what Tree called it, where the name shown
    # needs it (`news.sources.name_of`).
    author: str | None
    title: str
    link: str | None
    published_at: datetime | None
    relayed_at: datetime | None
    received_at: datetime
    seen_after: datetime | None
    live: bool
    held_back: NewsHeldBack | None
    labels: Labels  # no subject when held back
    note: str | None = None  # stored as the summary: "Quotes a post by @x"
    repeats: str | None = None  # the key of the item Tree says this one repeats

    @property
    def listed_at(self) -> datetime:
        """Its place in lists: when it arrived if live, else the source's own time."""
        if self.live:
            return self.received_at
        own = self.published_at or self.relayed_at or self.received_at
        return min(own, self.received_at)


@dataclass(frozen=True, slots=True)
class Row:
    """A stored version of a headline (`news_headline`)."""

    id: int
    source: NewsSource
    key: str
    version: int
    title: str
    summary: str | None
    link: str | None  # None: only for `tree`, which may have no address that is safe to open
    published_at: datetime | None
    received_at: datetime
    seen_after: datetime | None
    live: bool
    listed_at: datetime
    about: tuple[NewsAbout, ...]
    topic: NewsTopic
    author: str | None = None  # `tree` only: see `PushedItem.author`
    kind: NewsKind | None = None  # `tree` only; see `news.sources.kind_of`


@dataclass(frozen=True, slots=True)
class SourceState:
    """How reading a source goes (`news_source`)."""

    source: NewsSource
    tried_at: datetime
    read_at: datetime | None
    next_try_at: datetime
    error: ContextSourceError | None = None
    error_note: str | None = None
    failures: int = 0
    etag: str | None = None
    last_modified: str | None = None
    switched_off: bool = False  # `tree` only: the worker runs without the connection


@dataclass(frozen=True, slots=True)
class Headline:
    """One item of one source, all its versions, oldest first. Its place in lists, when it arrived
    and whether it arrived live are the first version's; what it says now is the latest one's."""

    versions: tuple[Row, ...]

    @property
    def first(self) -> Row:
        return self.versions[0]

    @property
    def latest(self) -> Row:
        return self.versions[-1]


@dataclass(frozen=True, slots=True)
class Marked:
    """A headline that gets a chart mark, and its marking version: the first that is relevant and
    on an important topic. The mark's time and topic are that version's."""

    headline: Headline
    version: Row


def marking_version(headline: Headline, topics: Sequence[NewsTopic] = IMPORTANT) -> Row | None:
    """The version that makes an item count, for marks, alerts and the daily brief: the first that
    is relevant and on one of `topics`. None: no version is, or that first one was not received
    live."""
    for row in headline.versions:
        if row.about and row.topic in topics:
            return row if row.live else None
    return None


def build_headlines(rows: Iterable[Row]) -> list[Headline]:
    """The rows by item, newest listed first, then highest id. An item whose first version is
    gone is left out."""
    items: dict[tuple[NewsSource, str], list[Row]] = {}
    for row in sorted(rows, key=lambda r: r.version):
        items.setdefault((row.source, row.key), []).append(row)
    found = [Headline(tuple(v)) for v in items.values() if v[0].version == 1]
    return sorted(found, key=lambda h: (h.first.listed_at, h.first.id), reverse=True)
