"""Wave scenarios (spec: UI, alerts and API › API): /scenarios and /scenarios/{id}."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from swellchart.api.auth import UserDep
from swellchart.contract import ScenarioOut
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.data.timeframes import ORDER
from swellchart.domain import ScenarioEventType, ScenarioStatus, Timeframe
from swellchart.waves.store import ScenarioStore, get_scenario_store

router = APIRouter(tags=["scenarios"])

ScenarioStoreDep = Annotated[ScenarioStore, Depends(get_scenario_store)]
MarketReaderDep = Annotated[MarketReader, Depends(get_market_reader)]
DEFAULT_LIMIT, MAX_LIMIT = 20, 200
DEFAULT_HISTORY, MAX_HISTORY = 200, 1000
EVENT_LIMIT = 200
ANALYSIS_TIMEFRAMES = tuple(t for t in ORDER if t is not Timeframe.M1)


class ScenarioListOut(BaseModel):
    instrument: str
    scenarios: list[ScenarioOut]


class ScenarioEventOut(BaseModel):
    ts: datetime
    type: ScenarioEventType
    payload: dict[str, Any]


class ScenarioDetailOut(BaseModel):
    scenario: ScenarioOut  # the latest snapshot
    history: list[ScenarioOut]  # snapshots, oldest first (the latest `history_limit`)
    history_has_more: bool
    events: list[ScenarioEventOut]  # oldest first (the latest 200)


@router.get("/scenarios")
def list_scenarios(
    _: UserDep,
    reader: MarketReaderDep,
    store: ScenarioStoreDep,
    instrument: str,
    tf: Timeframe | None = None,
    status_: Annotated[list[ScenarioStatus] | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
) -> ScenarioListOut:
    """Without `status`: the current stored set (the top counts per timeframe, best first). With
    it: the latest snapshots of scenarios in those statuses, newest first, at most `limit`. The
    non-terminal statuses (candidate, active, target_hit, completed) list only scenarios in the
    stored set; `invalidated` and `superseded` list ended ones. A scenario that left the top 20
    without ending keeps its last status, has `current: false`, no rank and a `left_as_of`, and
    shows only in `GET /scenarios/{id}`. It is followed for 100 bars after it left (it ends if its
    level is crossed, at the next search); after that it is frozen and never ends."""
    if tf is Timeframe.M1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Scenarios run on 15m and above")
    found = next((i for i in reader.instruments() if i.key == instrument), None)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown instrument")
    tfs = [tf] if tf is not None else list(ANALYSIS_TIMEFRAMES)
    if status_:
        snaps = store.list_by_status(found.id, found.key, tfs, status_, limit)
    else:
        snaps = store.list_current(found.id, found.key, tfs)
    return ScenarioListOut(instrument=found.key, scenarios=[s.to_contract() for s in snaps])


@router.get("/scenarios/{scenario_id}")
def get_scenario(
    _: UserDep,
    store: ScenarioStoreDep,
    scenario_id: str,
    history_limit: Annotated[int, Query(ge=1, le=MAX_HISTORY)] = DEFAULT_HISTORY,
) -> ScenarioDetailOut:
    """The latest snapshot of a scenario with its history and events. `parent_id` and `children`
    stay empty until the timeframes are nested."""
    latest = store.get(scenario_id)
    if latest is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown scenario")
    history, more = store.history(scenario_id, history_limit)
    events = store.events(scenario_id, EVENT_LIMIT)
    return ScenarioDetailOut(
        scenario=latest.to_contract(),
        history=[s.to_contract() for s in history],
        history_has_more=more,
        events=[ScenarioEventOut(ts=e.ts, type=e.type, payload=e.payload) for e in events],
    )
