"""The market readings (#113): /market-context, the same answer for every member. Context beside
the analysis, never a signal."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from swellchart.api.auth import UserDep
from swellchart.api.gaps import AnalysisStoreDep, NowDep
from swellchart.domain import ContextSourceError
from swellchart.market_context.model import VOLATILITY, Point, SeriesKey, ratio_series
from swellchart.market_context.readings import (
    WINDOW,
    CrowdWord,
    Missing,
    VolatilityWord,
    crowd_reading,
    history,
    volatility_reading,
)
from swellchart.market_context.store import MarketStore, get_market_store
from swellchart.settings import AnalysisSettings

router = APIRouter(tags=["market context"])

MarketContextStoreDep = Annotated[MarketStore, Depends(get_market_store)]


class PointOut(BaseModel):
    ts: datetime
    value: float


class CrowdOut(BaseModel):
    source: Literal["binance", "bybit"]
    value: float | None  # accounts long for each account short
    long_share: float | None
    at: datetime | None
    reading: CrowdWord | None
    missing: Missing | None  # why there is no reading
    error: ContextSourceError | None  # why the last try to read the source failed
    mean: float | None  # of the last 30 days
    history: list[PointOut]  # the last value of each 4 hours of those 30 days


class VolatilityOut(BaseModel):
    value: float | None
    at: datetime | None
    reading: VolatilityWord | None
    missing: Missing | None
    error: ContextSourceError | None
    mean: float | None
    history: list[PointOut]


class MarketContextOut(BaseModel):
    as_of: datetime
    crowd: CrowdOut
    volatility: VolatilityOut


def _points(store: MarketStore, key: SeriesKey, now: datetime) -> list[Point]:
    latest = store.latest(key, now)
    return [] if latest is None else store.points(key, latest.ts - WINDOW)


def _error(store: MarketStore, key: SeriesKey) -> ContextSourceError | None:
    state = store.state(key)
    return None if state is None else state.error


def _history(points: list[Point], now: datetime) -> list[PointOut]:
    return [PointOut(ts=p.ts, value=p.value) for p in history(points, now)]


@router.get("/market-context")
def market_context(
    _: UserDep, store: MarketContextStoreDep, settings: AnalysisStoreDep, now: NowDep
) -> MarketContextOut:
    context = AnalysisSettings.from_overrides(settings.load_overrides()).context
    ratio = ratio_series(context.ratio_source)
    ratios, levels = _points(store, ratio, now), _points(store, VOLATILITY, now)
    crowd = crowd_reading(ratios, now, context)
    volatility = volatility_reading(levels, now, context)
    return MarketContextOut(
        as_of=now,
        crowd=CrowdOut(
            source=context.ratio_source,
            value=crowd.value,
            long_share=None if crowd.value is None else crowd.value / (1 + crowd.value),
            at=crowd.at,
            reading=crowd.word,
            missing=crowd.missing,
            error=_error(store, ratio),
            mean=crowd.mean,
            history=_history(ratios, now),
        ),
        volatility=VolatilityOut(
            value=volatility.value,
            at=volatility.at,
            reading=volatility.word,
            missing=volatility.missing,
            error=_error(store, VOLATILITY),
            mean=volatility.mean,
            history=_history(levels, now),
        ),
    )
