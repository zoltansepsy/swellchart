"""The trend filter (#112): /trend-filter and /trend-filter/history. Shared: every member gets the
same answer. It is risk control, a size limit for the long side, and changes no plan."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from swellchart.api.auth import UserDep
from swellchart.api.gaps import AnalysisStoreDep, NowDep
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.settings import AnalysisSettings
from swellchart.trend.model import SERIES_KEY
from swellchart.trend.rules import look_backs, warm_up
from swellchart.trend.store import TrendStore, get_trend_store

router = APIRouter(tags=["trend filter"])

MarketReaderDep = Annotated[MarketReader, Depends(get_market_reader)]
TrendStoreDep = Annotated[TrendStore, Depends(get_trend_store)]

# A day's row counts from 00:00 UTC of the next day; the one after it is due a day later.
STALE_AFTER = timedelta(days=1, hours=2)


class TrendStateOut(BaseModel):
    day: date
    known_at: datetime
    close: float
    score: float
    votes_up: int
    volatility: float
    size_limit: float


class TrendFilterOut(BaseModel):
    instrument: str
    look_back_days: list[int]
    volatility_days: int
    target_volatility: float
    change_band: float
    needed_candles: int
    state: TrendStateOut | None  # None: not enough history yet
    stale: bool


class TrendRunOut(BaseModel):
    known_from: datetime
    score: float
    size_limit: float


class TrendHistoryOut(BaseModel):
    instrument: str
    through: datetime | None
    runs: list[TrendRunOut]  # oldest first


def _instrument_id(market: MarketReader) -> int | None:
    return next((i.id for i in market.instruments() if i.key == SERIES_KEY), None)


@router.get("/trend-filter")
def trend_filter(
    _: UserDep,
    market: MarketReaderDep,
    store: TrendStoreDep,
    analysis: AnalysisStoreDep,
    now: NowDep,
) -> TrendFilterOut:
    settings = AnalysisSettings.from_overrides(analysis.load_overrides()).trend_filter
    instrument = _instrument_id(market)
    day = None if instrument is None else store.latest(instrument)
    state = None
    if day is not None:
        state = TrendStateOut(
            day=day.day,
            known_at=day.known_at,
            close=day.close,
            score=day.score,
            votes_up=day.votes_up,
            volatility=day.volatility,
            size_limit=day.size_limit,
        )
    return TrendFilterOut(
        instrument=SERIES_KEY,
        look_back_days=list(look_backs(settings)),
        volatility_days=settings.volatility_days,
        target_volatility=settings.target_volatility,
        change_band=settings.change_band,
        needed_candles=warm_up(settings) + 1,
        state=state,
        stale=state is not None and now >= state.known_at + STALE_AFTER,
    )


@router.get("/trend-filter/history")
def trend_filter_history(
    _: UserDep, market: MarketReaderDep, store: TrendStoreDep
) -> TrendHistoryOut:
    instrument = _instrument_id(market)
    if instrument is None:
        return TrendHistoryOut(instrument=SERIES_KEY, through=None, runs=[])
    history = store.history(instrument)
    return TrendHistoryOut(
        instrument=SERIES_KEY,
        through=history.through,
        runs=[
            TrendRunOut(known_from=r.known_from, score=r.score, size_limit=r.size_limit)
            for r in history.runs
        ],
    )
