"""Market data endpoints (spec: UI, alerts and API › API): /instruments and /candles."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import AwareDatetime, BaseModel

from swellchart.api.auth import UserDep
from swellchart.data.health import delay_seconds
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.domain import FeedState, InstrumentKind, Timeframe

router = APIRouter(tags=["data"])

MarketReaderDep = Annotated[MarketReader, Depends(get_market_reader)]
DEFAULT_CANDLE_LIMIT = 1000
MAX_CANDLE_LIMIT = 5000


class InstrumentOut(BaseModel):
    key: str
    symbol: str
    venue: str
    kind: InstrumentKind
    tick_size: float
    multiplier: float
    # None: no live feed has been recorded yet.
    feed_status: FeedState | None
    last_bar_close: datetime | None
    delay_seconds: int | None  # how late the source is; None: an exchange feed or no feed


class CandleOut(BaseModel):
    ts_open: datetime
    o: float
    h: float
    l: float  # noqa: E741
    c: float
    v: float
    contract_symbol: str | None
    is_spike: bool


class CandlesOut(BaseModel):
    instrument: str
    tf: Timeframe
    candles: list[CandleOut]  # oldest first
    has_more: bool  # older bars exist before the first one returned


@router.get("/instruments")
def list_instruments(_: UserDep, reader: MarketReaderDep) -> list[InstrumentOut]:
    feeds = reader.feed_states()
    out = []
    for i in reader.instruments():
        if not i.watched:
            continue
        feed = feeds.get(i.id)
        out.append(
            InstrumentOut(
                key=i.key,
                symbol=i.symbol,
                venue=i.venue,
                kind=i.kind,
                tick_size=i.tick_size,
                multiplier=i.multiplier,
                feed_status=None if feed is None else feed.status,
                delay_seconds=delay_seconds(feed.source_delay) if feed else None,
                last_bar_close=None if feed is None else feed.last_bar_close,
            )
        )
    return out


@router.get("/candles")
def list_candles(
    _: UserDep,
    reader: MarketReaderDep,
    instrument: str,
    tf: Timeframe,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_CANDLE_LIMIT)] = DEFAULT_CANDLE_LIMIT,
) -> CandlesOut:
    """The latest `limit` bars with start <= ts_open < end, oldest first. Page back by passing
    `end` = the oldest ts_open loaded; `end` is exclusive, so pages never overlap."""
    if start is not None and end is not None and start >= end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "start must be before end")
    found = next((i for i in reader.instruments() if i.key == instrument), None)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown instrument")
    rows = reader.read_candles(found.id, tf, start=start, end=end, limit=limit + 1)
    return CandlesOut(
        instrument=found.key,
        tf=tf,
        candles=[CandleOut(**row) for row in rows.head(limit).reverse().iter_rows(named=True)],
        has_more=rows.height > limit,
    )
