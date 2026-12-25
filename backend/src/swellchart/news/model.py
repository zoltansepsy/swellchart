"""What the news code passes around: feed items, stored rows, and stories grouped from rows."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from swellchart.domain import ContextSourceError, NewsAbout, NewsSource, NewsTopic

# Publishers that speak for themselves: one such source is enough to make a story a main one.
OFFICIAL = frozenset(
    {
        NewsSource.FED,
        NewsSource.BEA,
        NewsSource.SEC,
        NewsSource.CFTC,
        NewsSource.COINBASE_STATUS,
    }
)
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
    story_id: int | None


@dataclass(frozen=True, slots=True)
class Row:
    """A stored version of a headline (`news_headline`)."""

    id: int
    source: NewsSource
    key: str
    version: int
    title: str
    summary: str | None
    link: str
    published_at: datetime | None
    received_at: datetime
    seen_after: datetime | None
    live: bool
    listed_at: datetime
    about: tuple[NewsAbout, ...]
    topic: NewsTopic
    story_id: int | None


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


@dataclass(frozen=True, slots=True)
class Headline:
    """One item of one source, all its versions, oldest first."""

    versions: tuple[Row, ...]

    @property
    def first(self) -> Row:
        return self.versions[0]

    @property
    def latest(self) -> Row:
        return self.versions[-1]

    @property
    def edited(self) -> bool:
        return len(self.versions) > 1


@dataclass(frozen=True, slots=True)
class Story:
    """The same news from one or more sources."""

    id: int
    listed_at: datetime
    headlines: tuple[Headline, ...]  # first received first

    def _relevant(self) -> list[Row]:
        return [r for h in self.headlines for r in h.versions if r.about]

    @property
    def topics(self) -> tuple[NewsTopic, ...]:
        found = {r.topic for r in self._relevant()}
        return tuple(t for t in NewsTopic if t in found)

    @property
    def about(self) -> tuple[NewsAbout, ...]:
        found = {a for r in self._relevant() for a in r.about}
        return tuple(a for a in NewsAbout if a in found)

    @property
    def known_at(self) -> datetime | None:
        """When the first relevant headline of the story arrived live; None: none ever did.
        A stored time never changes; only new labels (`news relabel`) can move this."""
        return min((r.received_at for r in self._relevant() if r.live), default=None)

    @property
    def main(self) -> bool:
        sources = {h.first.source for h in self.headlines}
        return any(t in IMPORTANT for t in self.topics) and (
            len(sources) > 1 or bool(sources & OFFICIAL)
        )


def build_stories(rows: Iterable[Row]) -> list[Story]:
    """The rows grouped into stories, newest listed first, then highest id. The rows of a story
    must include its first headline."""
    stories: dict[int, dict[tuple[NewsSource, str], list[Row]]] = {}
    roots: dict[int, Row] = {}
    for row in sorted(rows, key=lambda r: (r.received_at, r.id)):
        story = row.story_id or row.id
        stories.setdefault(story, {}).setdefault((row.source, row.key), []).append(row)
        if row.id == story:
            roots[story] = row
    found = [
        Story(
            story,
            roots[story].listed_at,
            tuple(
                Headline(tuple(sorted(versions, key=lambda r: r.version)))
                for versions in items.values()
            ),
        )
        for story, items in stories.items()
    ]
    return sorted(found, key=lambda s: (s.listed_at, s.id), reverse=True)
