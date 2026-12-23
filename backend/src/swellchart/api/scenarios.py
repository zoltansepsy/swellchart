"""Wave scenarios (spec: UI, alerts and API › API): /scenarios and /scenarios/{id}."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from swellchart.api.auth import UserDep
from swellchart.api.calibrated import CalibratorDep
from swellchart.api.open_gaps import drop_closed
from swellchart.contract import ScenarioOut
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.data.timeframes import ORDER
from swellchart.db import AnalysisSettingsStore, get_analysis_settings_store
from swellchart.domain import ScenarioEventType, ScenarioStatus, Timeframe
from swellchart.gaps.read_store import GapReader, get_gap_reader
from swellchart.settings import AnalysisSettings
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.store import ScenarioStore, get_scenario_store
from swellchart.waves.trees import best_tree_through, build_forest, children_index

router = APIRouter(tags=["scenarios"])

ScenarioStoreDep = Annotated[ScenarioStore, Depends(get_scenario_store)]
MarketReaderDep = Annotated[MarketReader, Depends(get_market_reader)]
AnalysisStoreDep = Annotated[AnalysisSettingsStore, Depends(get_analysis_settings_store)]
GapReaderDep = Annotated[GapReader, Depends(get_gap_reader)]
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


class ScenarioTreeOut(BaseModel):
    ancestors: list[ScenarioOut]  # root first, the parent last (at most 4 hops up)
    children: list[ScenarioOut]  # current children, by timeframe then rank
    score: float | None  # the best tree through it among current scenarios; None if not current


class ScenarioDetailOut(BaseModel):
    scenario: ScenarioOut  # the latest snapshot
    history: list[ScenarioOut]  # snapshots, oldest first (the latest `history_limit`)
    history_has_more: bool
    events: list[ScenarioEventOut]  # oldest first (the latest 200)
    tree: ScenarioTreeOut | None = None


@router.get("/scenarios")
def list_scenarios(
    _: UserDep,
    reader: MarketReaderDep,
    store: ScenarioStoreDep,
    gaps: GapReaderDep,
    calibrator: CalibratorDep,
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
    # `children` are the current counts that name a scenario as their parent.
    all_current = (
        snaps
        if not status_ and tf is None
        else store.list_current(found.id, found.key, list(ANALYSIS_TIMEFRAMES))
    )
    index = children_index(all_current)
    outs = [
        s.to_contract(children=index.get(s.id, []), calibrated=calibrator.for_snapshot(s))
        for s in snaps
    ]
    drop_closed(gaps, outs)
    return ScenarioListOut(instrument=found.key, scenarios=outs)


@router.get("/scenarios/{scenario_id}")
def get_scenario(
    _: UserDep,
    store: ScenarioStoreDep,
    analysis: AnalysisStoreDep,
    gaps: GapReaderDep,
    calibrator: CalibratorDep,
    scenario_id: str,
    history_limit: Annotated[int, Query(ge=1, le=MAX_HISTORY)] = DEFAULT_HISTORY,
) -> ScenarioDetailOut:
    """The latest snapshot of a scenario with its history and events, and its place in the tree
    of nested counts: ancestors, current children and the score of the best tree through it."""
    latest = store.get(scenario_id)
    if latest is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown scenario")
    history, more = store.history(scenario_id, history_limit)
    events = store.events(scenario_id, EVENT_LIMIT)
    current = store.list_current(latest.instrument_id, latest.instrument, list(ANALYSIS_TIMEFRAMES))
    index = children_index(current)
    settings = AnalysisSettings.from_overrides(analysis.load_overrides())

    def out(s: Snapshot) -> ScenarioOut:
        return s.to_contract(children=index.get(s.id, []), calibrated=calibrator.for_snapshot(s))

    tree = _tree(store, latest, current, index, settings, out)
    scenario = out(latest)
    drop_closed(gaps, [scenario, *tree.ancestors, *tree.children])
    # The history is what each snapshot said then: no children (they were not known then, and
    # today's are not its) and its gaps as stored.
    return ScenarioDetailOut(
        scenario=scenario,
        history=[s.to_contract() for s in history],
        history_has_more=more,
        events=[ScenarioEventOut(ts=e.ts, type=e.type, payload=e.payload) for e in events],
        tree=tree,
    )


MAX_ANCESTORS = 4


def _tree(
    store: ScenarioStore,
    latest: Snapshot,
    current: list[Snapshot],
    index: dict[str, list[str]],
    settings: AnalysisSettings,
    out: Callable[[Snapshot], ScenarioOut],
) -> ScenarioTreeOut:
    ancestors: list[Snapshot] = []
    seen = {latest.id}
    parent_id = latest.parent_id
    while parent_id is not None and parent_id not in seen and len(ancestors) < MAX_ANCESTORS:
        parent = store.get(parent_id)
        if parent is None:
            break
        ancestors.append(parent)
        seen.add(parent.id)
        parent_id = parent.parent_id
    by_id = {s.id: s for s in current}
    kids = [by_id[i] for i in index.get(latest.id, []) if i in by_id]
    tree = best_tree_through(build_forest(current), latest.id, settings.waves)
    return ScenarioTreeOut(
        ancestors=[out(s) for s in reversed(ancestors)],
        children=[out(s) for s in kids],
        score=tree.score if tree is not None else None,
    )
