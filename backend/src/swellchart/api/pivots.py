"""Swing pivots for the chart (spec: UI, alerts and API › API): /pivots."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import AwareDatetime, BaseModel

from swellchart.api.auth import UserDep
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.db import AnalysisSettingsStore, get_analysis_settings_store
from swellchart.domain import Degree, PivotKind, Sensitivity, Timeframe
from swellchart.settings import AnalysisSettings, PriceScale
from swellchart.swings.levels import level_specs
from swellchart.swings.store import PivotStore, get_pivot_store

router = APIRouter(tags=["swings"])

MarketReaderDep = Annotated[MarketReader, Depends(get_market_reader)]
PivotStoreDep = Annotated[PivotStore, Depends(get_pivot_store)]
AnalysisStoreDep = Annotated[AnalysisSettingsStore, Depends(get_analysis_settings_store)]
DEFAULT_PIVOT_LIMIT = 1000
MAX_PIVOT_LIMIT = 5000


class PivotOut(BaseModel):
    ts: datetime
    price: float
    kind: PivotKind
    confirmed_at: datetime | None
    provisional: bool


class PivotLevelOut(BaseModel):
    sensitivity: Sensitivity
    threshold: str  # what the stored pivots were computed with; settings' value if never computed
    degree: Degree
    scale: PriceScale
    last_bar: datetime | None  # ts_open of the last bar analysed; None if never computed
    pivots: list[PivotOut]  # oldest first
    has_more: bool  # older pivots exist in the range


class PivotsOut(BaseModel):
    instrument: str
    tf: Timeframe
    as_of: datetime | None
    levels: list[PivotLevelOut]  # coarse, medium, fine (or the one asked for)


@router.get("/pivots")
def list_pivots(
    _: UserDep,
    reader: MarketReaderDep,
    store: PivotStoreDep,
    analysis: AnalysisStoreDep,
    instrument: str,
    tf: Timeframe,
    sensitivity: Sensitivity | None = None,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    as_of: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PIVOT_LIMIT)] = DEFAULT_PIVOT_LIMIT,
) -> PivotsOut:
    """Swing pivots for the chart. Per level, the latest `limit` pivots with start <= ts < end,
    oldest first. Without as_of, it returns every stored pivot, the provisional extreme included
    and flagged. With as_of, only pivots confirmed by then (what an analysis at that time saw), so
    never a provisional."""
    if tf is Timeframe.M1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Swings run on 15m and above")
    if start is not None and end is not None and start >= end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "start must be before end")
    found = next((i for i in reader.instruments() if i.key == instrument), None)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown instrument")
    config = AnalysisSettings.from_overrides(analysis.load_overrides())
    specs = [s for s in level_specs(tf, config) if sensitivity in (None, s.sensitivity)]
    read = store.read(
        found.id,
        tf,
        sensitivities=[s.sensitivity for s in specs],
        start=start,
        end=end,
        confirmed_by=as_of,
        limit=limit,
    )
    levels = []
    for spec in specs:
        got = read[spec.sensitivity]
        levels.append(
            PivotLevelOut(
                sensitivity=spec.sensitivity,
                threshold=got.threshold or spec.threshold.text,
                degree=spec.degree,
                scale=got.scale or spec.scale,
                last_bar=got.processed_through,
                pivots=[
                    PivotOut(
                        ts=p.ts,
                        price=p.price,
                        kind=p.kind,
                        confirmed_at=p.confirmed_at,
                        provisional=p.provisional,
                    )
                    for p in got.pivots
                ],
                has_more=got.has_more,
            )
        )
    return PivotsOut(instrument=found.key, tf=tf, as_of=as_of, levels=levels)
