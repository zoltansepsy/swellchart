"""/news (#114): the stored headlines, one entry per feed item, and how reading each source goes.
Shared data, read only. Titles, summaries and names are plain text, links http(s) only."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from swellchart.api.auth import UserDep
from swellchart.api.gaps import NowDep
from swellchart.domain import ContextSourceError, NewsAbout, NewsSource, NewsTopic
from swellchart.news.model import Headline
from swellchart.news.sources import NAMES, SOURCES, Trouble, trouble
from swellchart.news.store import NewsStore, get_news_store

router = APIRouter(tags=["news"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
_MAX_ID = 2**63 - 1

NewsStoreDep = Annotated[NewsStore, Depends(get_news_store)]


class HeadlineOut(BaseModel):
    id: int
    source: NewsSource
    name: str
    title: str  # this, summary, link, about and topic: the latest version
    summary: str | None
    link: str
    published_at: datetime | None  # the first version's, like the three times below it
    about: list[NewsAbout]
    topic: NewsTopic
    received_at: datetime  # when the first version arrived
    listed_at: datetime
    live: bool  # whether the first version arrived as it came out
    edited_at: datetime | None  # when the latest version arrived; null: never edited
    versions: int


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


def _headline(h: Headline) -> HeadlineOut:
    first, latest = h.first, h.latest
    return HeadlineOut(
        id=first.id,
        source=first.source,
        name=NAMES[first.source],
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
) -> NewsOut:
    found = store.headlines(
        limit=limit + 1,
        topics=topic or (),
        sources=source or (),
        before=None if before is None else _before(before),
    )
    shown = found[:limit]
    states, newest = store.states(), store.newest()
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
    )
