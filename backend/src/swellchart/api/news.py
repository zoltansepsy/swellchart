"""/news (#114): the stored headlines, one entry per feed item, how reading each source goes, and
the marks for a chart.
Shared data, read only. Titles, summaries and names are plain text, links http(s) only.
Without a `source` filter both hold the feeds; `/news` gives `tree` items only when asked, by
`source` or `all_sources`."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from swellchart.api.auth import UserDep
from swellchart.api.gaps import NowDep
from swellchart.domain import ContextSourceError, NewsAbout, NewsKind, NewsSource, NewsTopic
from swellchart.news.model import Headline, Marked
from swellchart.news.sources import (
    NAMES,
    OFFICIAL,
    SOURCES,
    Trouble,
    link_host,
    name_of,
    trouble,
)
from swellchart.news.store import NewsStore, get_news_store
from swellchart.news.tree.accounts import ACCOUNTS, Role
from swellchart.news.tree.state import FastNews, fast_news

router = APIRouter(tags=["news"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
_MAX_ID = 2**63 - 1
MAX_MARKS = 500
MARKS_15M = timedelta(days=14)  # how far back a 15m chart has marks

NewsStoreDep = Annotated[NewsStore, Depends(get_news_store)]


# The kind of what each feed holds; an item of `tree` has its own.
_FEED_KINDS = {
    NewsSource.COINDESK: NewsKind.ARTICLE,
    NewsSource.DEFIANT: NewsKind.ARTICLE,
    NewsSource.FED: NewsKind.GOVERNMENT,
    NewsSource.BEA: NewsKind.GOVERNMENT,
    NewsSource.SEC: NewsKind.GOVERNMENT,
    NewsSource.CFTC: NewsKind.GOVERNMENT,
    NewsSource.COINBASE_STATUS: NewsKind.NOTICE,
}
_OFFICIAL_HANDLES = frozenset(a.handle.lower() for a in ACCOUNTS if a.role is Role.OFFICIAL)


def kind_of(source: NewsSource, stored: NewsKind | None) -> NewsKind:
    """`stored`: a `tree` item's own kind. One of unknown kind is never shown."""
    if kind := _FEED_KINDS.get(source):
        return kind
    return NewsKind.ARTICLE if stored in (None, NewsKind.UNKNOWN) else stored


def official_account(link: str | None, handle: str) -> bool:
    """A listed official body's account on X. The same name elsewhere may be anybody's."""
    return link_host(link) == "x.com" and handle.lower() in _OFFICIAL_HANDLES


class HeadlineOut(BaseModel):
    id: int
    source: NewsSource
    name: str
    title: str  # this, summary, link, about and topic: the latest version
    summary: str | None
    link: str | None  # null: only for a `tree` item without a safe address
    published_at: datetime | None  # the first version's, like the three times below it
    about: list[NewsAbout]
    topic: NewsTopic
    received_at: datetime  # when the first version arrived
    listed_at: datetime
    live: bool  # whether the first version arrived as it came out
    edited_at: datetime | None  # when the latest version arrived; null: never edited
    versions: int
    kind: NewsKind  # never `unknown`
    handle: str | None  # of a post: the account
    official: bool  # that account is an official body's


class FastNewsOut(BaseModel):
    state: FastNews
    # connected: since when; lost: last heard; silent: the last item, or the connection's start;
    # not_allowed: last heard, null if never; else null. Null too for a time that lies ahead.
    since: datetime | None


class SourceOut(BaseModel):
    source: NewsSource
    name: str
    trouble: Trouble | None
    error: ContextSourceError | None
    read_at: datetime | None
    newest_at: datetime | None


class NewsOut(BaseModel):
    as_of: datetime
    headlines: list[HeadlineOut]
    sources: list[SourceOut]
    next: str | None
    continues_with_post: bool  # the first headline after this page is a post
    fast_news: FastNewsOut


class MarkOut(BaseModel):
    id: int
    source: NewsSource
    name: str
    topic: NewsTopic  # the marking version's: the first that is relevant and important
    title: str  # this and link: the latest version's
    link: str
    at: datetime  # when the marking version arrived: never before the app could know of it
    edited_at: datetime | None  # when the latest version arrived, if it is newer than that one


class MarksOut(BaseModel):
    as_of: datetime
    since: datetime | None  # the marks are complete from here on; null: nothing is stored yet
    official_only: bool
    marks: list[MarkOut]


def _headline(h: Headline) -> HeadlineOut:
    first, latest = h.first, h.latest
    kind = kind_of(first.source, first.kind)
    handle = latest.author if kind is NewsKind.POST else None
    return HeadlineOut(
        id=first.id,
        source=first.source,
        name=name_of(first.source, latest.link, latest.author),
        title=latest.title,
        summary=latest.summary,
        link=latest.link,
        published_at=first.published_at,
        about=list(latest.about),
        topic=latest.topic,
        received_at=first.received_at,
        listed_at=first.listed_at,
        live=first.live,
        edited_at=latest.received_at if latest.version > 1 else None,
        versions=len(h.versions),
        kind=kind,
        handle=handle,
        official=handle is not None and official_account(latest.link, handle),
    )


def _mark(marked: Marked) -> MarkOut:
    marking, latest = marked.version, marked.headline.latest
    return MarkOut(
        id=marked.headline.first.id,
        source=marking.source,
        name=NAMES[marking.source],
        topic=marking.topic,
        title=latest.title,
        link=cast(str, latest.link),  # marks are of the feeds, which always have one
        at=marking.received_at,
        edited_at=latest.received_at if latest.version > marking.version else None,
    )


def _cursor(h: Headline) -> str:
    # "Z", not "+00:00": a "+" in a query string reads as a space.
    listed = h.first.listed_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return f"{listed}~{h.first.id}"


def _before(cursor: str) -> tuple[datetime, int]:
    time, separator, number = cursor.partition("~")
    try:
        when = datetime.fromisoformat(time)
    except ValueError:
        when = None
    if (
        not separator
        or when is None
        or when.tzinfo is None
        or not (number.isascii() and number.isdigit() and len(number) <= 19)
        or int(number) > _MAX_ID
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Not a cursor of this list")
    return when, int(number)


@router.get("/news")
def news(
    _: UserDep,
    store: NewsStoreDep,
    now: NowDep,
    topic: Annotated[list[NewsTopic] | None, Query()] = None,
    source: Annotated[list[NewsSource] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    before: Annotated[str | None, Query(max_length=100)] = None,
    all_sources: Annotated[
        bool, Query(description="Without `source`: the feeds and Tree News")
    ] = False,
    posts: Annotated[
        Literal["all", "without", "only"], Query(description="Only Tree News has posts")
    ] = "all",
) -> NewsOut:
    found = store.headlines(
        limit=limit + 1,
        topics=topic or (),
        sources=source or (tuple(NewsSource) if all_sources else ()),
        before=None if before is None else _before(before),
        posts=None if posts == "all" else posts == "only",
    )
    shown = found[:limit]
    states, newest = store.states(), store.newest()
    fast, since = fast_news(
        states.get(NewsSource.TREE),
        store.newest([NewsSource.TREE]).get(NewsSource.TREE),
        now,
    )
    return NewsOut(
        as_of=now,
        headlines=[_headline(h) for h in shown],
        sources=[
            SourceOut(
                source=spec.key,
                name=spec.name,
                trouble=trouble(spec, states.get(spec.key), newest.get(spec.key), now),
                error=states[spec.key].error if spec.key in states else None,
                read_at=states[spec.key].read_at if spec.key in states else None,
                newest_at=newest.get(spec.key),
            )
            for spec in SOURCES
        ],
        next=_cursor(shown[-1]) if len(found) > limit else None,
        continues_with_post=len(found) > limit
        and kind_of(found[limit].first.source, found[limit].first.kind) is NewsKind.POST,
        fast_news=FastNewsOut(state=fast, since=since),
    )


@router.get("/news/marks")
def marks(
    _: UserDep,
    store: NewsStoreDep,
    now: NowDep,
    tf: Annotated[Literal["15m", "1h", "4h", "1d"], Query()],
) -> MarksOut:
    """The headlines that get a mark on a chart of timeframe `tf`. Media write about these topics
    every day, which would fill every bar of 4h and 1d: those show official sources only."""
    official_only = tf in ("4h", "1d")
    sources = [s for s in NewsSource if s in OFFICIAL] if official_only else []
    start = now - MARKS_15M if tf == "15m" else None
    found = store.marks(since=start, sources=sources, limit=MAX_MARKS + 1)
    since = store.collecting_since(sources)
    if len(found) > MAX_MARKS:
        # Those that arrived together with the first one cut go too: `since` is then complete.
        cut = found[MAX_MARKS].version.received_at
        found = [m for m in found[:MAX_MARKS] if m.version.received_at > cut]
        since = found[-1].version.received_at if found else cut + timedelta(microseconds=1)
    elif since is not None and start is not None:
        since = max(since, start)
    return MarksOut(
        as_of=now,
        since=since,
        official_only=official_only,
        marks=[_mark(m) for m in found],
    )
