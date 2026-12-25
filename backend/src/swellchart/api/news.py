"""/news (#114): the stored headlines grouped into stories, and how reading each source goes.
Shared data, read only. Titles, summaries and names are plain text, links http(s) only."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from swellchart.api.auth import UserDep
from swellchart.api.gaps import NowDep
from swellchart.domain import ContextSourceError, NewsAbout, NewsSource, NewsTopic
from swellchart.news.model import Headline, Story
from swellchart.news.sources import NAMES, SOURCES, Trouble, trouble
from swellchart.news.store import NewsStore, get_news_store

router = APIRouter(tags=["news"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
_MAX_ID = 2**63 - 1

NewsStoreDep = Annotated[NewsStore, Depends(get_news_store)]


class EarlierOut(BaseModel):
    title: str
    received_at: datetime


class HeadlineOut(BaseModel):
    source: NewsSource
    name: str
    title: str
    summary: str | None
    link: str
    published_at: datetime | None
    received_at: datetime  # when the first version arrived
    edited_at: datetime | None  # when the latest version arrived; null: never edited
    earlier: list[EarlierOut]  # the titles before the latest one, oldest first


class StoryOut(BaseModel):
    id: int
    listed_at: datetime
    live: bool
    topics: list[NewsTopic]
    about: list[NewsAbout]
    headlines: list[HeadlineOut]


class SourceOut(BaseModel):
    source: NewsSource
    name: str
    trouble: Trouble | None
    error: ContextSourceError | None
    read_at: datetime | None
    newest_at: datetime | None


class NewsOut(BaseModel):
    as_of: datetime
    stories: list[StoryOut]
    sources: list[SourceOut]
    next: str | None


def _headline(h: Headline) -> HeadlineOut:
    latest = h.latest
    return HeadlineOut(
        source=latest.source,
        name=NAMES[latest.source],
        title=latest.title,
        summary=latest.summary,
        link=latest.link,
        published_at=latest.published_at,
        received_at=h.first.received_at,
        edited_at=latest.received_at if h.edited else None,
        earlier=[EarlierOut(title=r.title, received_at=r.received_at) for r in h.versions[:-1]],
    )


def _story(s: Story) -> StoryOut:
    return StoryOut(
        id=s.id,
        listed_at=s.listed_at,
        live=s.known_at is not None,
        topics=list(s.topics),
        about=list(s.about),
        headlines=[_headline(h) for h in s.headlines],
    )


def _cursor(s: Story) -> str:
    # "Z", not "+00:00": a "+" in a query string reads as a space.
    return f"{s.listed_at.astimezone(UTC).isoformat().replace('+00:00', 'Z')}~{s.id}"


def _before(cursor: str) -> tuple[datetime, int]:
    time, separator, story = cursor.partition("~")
    try:
        when = datetime.fromisoformat(time)
    except ValueError:
        when = None
    if (
        not separator
        or when is None
        or when.tzinfo is None
        or not (story.isascii() and story.isdigit() and len(story) <= 19)
        or int(story) > _MAX_ID
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Not a cursor of this list")
    return when, int(story)


@router.get("/news")
def news(
    _: UserDep,
    store: NewsStoreDep,
    now: NowDep,
    topic: Annotated[list[NewsTopic] | None, Query()] = None,
    source: Annotated[list[NewsSource] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    before: Annotated[str | None, Query(max_length=100)] = None,
) -> NewsOut:
    found = store.stories(
        limit=limit + 1,
        topics=topic or (),
        sources=source or (),
        before=None if before is None else _before(before),
    )
    shown = found[:limit]
    states, newest = store.states(), store.newest()
    return NewsOut(
        as_of=now,
        stories=[_story(s) for s in shown],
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
    )
