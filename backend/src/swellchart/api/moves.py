"""Sudden price moves (#140): /price-moves, the same answer for every member. The headlines of a
move are what was published around that time, not its cause. Context, never a signal."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import AwareDatetime, BaseModel

from swellchart.api.auth import UserDep
from swellchart.api.gaps import NowDep
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.domain import NewsSource, NewsTopic
from swellchart.moves import headlines
from swellchart.moves.headlines import Told
from swellchart.moves.rule import Direction
from swellchart.moves.store import MoveStore, StoredMove, get_move_store
from swellchart.news.sources import POST_HOSTS, link_host, name_of
from swellchart.news.store import NewsStore, get_news_store

router = APIRouter(tags=["price moves"])

MoveStoreDep = Annotated[MoveStore, Depends(get_move_store)]
MoveNewsDep = Annotated[NewsStore, Depends(get_news_store)]
MoveMarketDep = Annotated[MarketReader, Depends(get_market_reader)]


class MoveHeadlineOut(BaseModel):
    id: int
    source: NewsSource
    name: str
    author: str | None  # of a post: the handle
    title: str  # this, link and topic: as when the move was found, or first, if it came later
    link: str | None
    published_at: datetime | None  # as the source says; after the move: published after it
    listed_at: datetime  # its place in the news list
    live: bool  # whether it arrived as it came out
    edited_at: datetime | None  # when a newer version than the one shown arrived
    topic: NewsTopic
    at_detection: bool  # it, or one with the same title, was there when the move was found
    similar: int  # further headlines with the same title, left out


class PriceMoveOut(BaseModel):
    id: int
    instrument: str
    direction: Direction
    window_minutes: int
    started_at: datetime
    # `ended_at`, `to_price` and `size` are the state when the move was found: the price may have
    # gone on.
    ended_at: datetime
    detected_at: datetime
    from_price: float
    to_price: float
    size: float  # a fraction: 0.015 is 1.5%
    usual_size: float
    threshold: float
    # False: not connected all the time, so a headline may be missing; None: not in use, or never
    # connected. True
    # does not mean that nothing is missing.
    tree_connected: bool | None
    headlines: list[MoveHeadlineOut]  # published around that time, the newest first
    headlines_left_out: int  # beyond the limit; those nearest the start of the move are given


class PriceMovesOut(BaseModel):
    as_of: datetime
    moves: list[PriceMoveOut]  # the newest first
    # Older moves of the asked range are left out: ask again with `before`, the last id here.
    more: bool


def _headline(told: Told, links: dict[int, bool]) -> MoveHeadlineOut:
    first, shown, latest = told.headline.first, told.shown, told.headline.latest
    post = shown.source is NewsSource.TREE and link_host(shown.link) in POST_HOSTS
    return MoveHeadlineOut(
        id=first.id,
        source=first.source,
        name=name_of(shown.source, shown.link, shown.author),
        author=shown.author if post else None,
        title=shown.title,
        link=shown.link,
        published_at=first.published_at,
        listed_at=first.listed_at,
        live=first.live,
        edited_at=latest.received_at if latest.version > shown.version else None,
        topic=shown.topic,
        at_detection=any(links[i] for i in told.ids),
        similar=len(told.others),
    )


def _move(stored: StoredMove, key: str, told: list[Told], links: dict[int, bool]) -> PriceMoveOut:
    move = stored.move
    given = headlines.nearest(told, move.started_at)
    return PriceMoveOut(
        id=stored.id,
        instrument=key,
        direction=move.direction,
        window_minutes=move.window_minutes,
        started_at=move.started_at,
        ended_at=move.ended_at,
        detected_at=stored.detected_at,
        from_price=move.from_price,
        to_price=move.to_price,
        size=move.size,
        usual_size=move.usual,
        threshold=move.threshold,
        tree_connected=stored.tree_connected,
        headlines=[_headline(t, links) for t in given],
        headlines_left_out=len(told) - len(given),
    )


@router.get("/price-moves")
def list_price_moves(
    _: UserDep,
    store: MoveStoreDep,
    news: MoveNewsDep,
    market: MoveMarketDep,
    now: NowDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    before: Annotated[int | None, Query(ge=1, le=2**62, description="id of the last one")] = None,
    since: Annotated[AwareDatetime | None, Query(description="ended then or later")] = None,
    until: Annotated[AwareDatetime | None, Query(description="ended then or earlier")] = None,
) -> PriceMovesOut:
    if since is not None and until is not None and since >= until:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "`since` must be before `until`")
    asked = store.moves(limit=limit + 1, before=before, since=since, until=until)
    found = asked[:limit]
    links = store.links([m.id for m in found])
    wanted = sorted({i for of in links.values() for i in of})
    shown = {h.first.id: h for h in news.items(wanted)}
    keys = {i.id: i.key for i in market.instruments()} if found else {}
    return PriceMovesOut(
        as_of=now,
        more=len(asked) > limit,
        moves=[
            _move(
                m,
                keys[m.instrument_id],
                headlines.distinct((shown[i] for i in links[m.id] if i in shown), m.detected_at),
                links[m.id],
            )
            for m in found
        ],
    )
