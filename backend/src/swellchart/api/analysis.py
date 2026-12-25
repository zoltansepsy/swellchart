"""GET /analysis/summary: every timeframe of one instrument in one response, the copilot's main
input (spec: UI, alerts and API › API). Computed per request from the stored counts; trees,
conflicts and the gap and invalidation lists are read-time and pure. `*_pct` values are
fractions (0.01 = 1%)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from swellchart import ENGINE_VERSION
from swellchart.api.auth import UserDep
from swellchart.api.calibrated import CalibratorDep
from swellchart.api.open_gaps import drop_closed_in, open_ids, snapshot_gap_ids
from swellchart.contract import InvalidationGap, ScenarioOut, has_level
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.data.timeframes import ORDER, bucket_start
from swellchart.db import AnalysisSettingsStore, get_analysis_settings_store
from swellchart.domain import Degree, Direction, GapKind, Pattern, Timeframe
from swellchart.gaps.ledger import latest_price
from swellchart.gaps.read_store import GapReader, get_gap_reader
from swellchart.settings import AnalysisSettings
from swellchart.swings.levels import TIMEFRAME_DEGREES
from swellchart.waves import notation
from swellchart.waves.as_of import AsOfReader, get_as_of_reader
from swellchart.waves.nest_store import NestReader, StateInfo, get_nest_reader
from swellchart.waves.refs import ConfluenceRef
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.store import ScenarioStore, get_scenario_store
from swellchart.waves.trees import (
    Forest,
    Tree,
    best_tree_through,
    build_forest,
    children_index,
    degree_weight,
    find_conflicts,
    next_move,
    top_trees,
)

router = APIRouter(tags=["scenarios"])

ScenarioStoreDep = Annotated[ScenarioStore, Depends(get_scenario_store)]
MarketReaderDep = Annotated[MarketReader, Depends(get_market_reader)]
NestReaderDep = Annotated[NestReader, Depends(get_nest_reader)]
GapReaderDep = Annotated[GapReader, Depends(get_gap_reader)]
AnalysisStoreDep = Annotated[AnalysisSettingsStore, Depends(get_analysis_settings_store)]
# How far ahead of the server's clock an `as_of` may be: it is then read as now.
_CLOCK_SKEW = timedelta(seconds=60)

AsOfReaderDep = Annotated[AsOfReader, Depends(get_as_of_reader)]

NOTE = (
    "Scores and likelihoods rank the current counts; they are not probabilities until calibrated."
)
CALIBRATED_NOTE = (
    " A `calibrated` figure is measured on past counts: a probability, with its sample size."
)


class PriceOut(BaseModel):
    price: float
    at: datetime  # the close of the newest non-spike 1m bar


class TreeNodeOut(BaseModel):
    scenario_id: str
    timeframe: Timeframe
    degree: Degree
    pattern: Pattern
    direction: Direction
    position: str  # in the degree's notation, e.g. "wave 3 of (3) in progress"
    next_move: Direction
    score: float
    relative_confidence: float  # on its own timeframe (never a tree's)
    rank: int | None
    weight: float  # the degree weight used in the tree score


class TreeOut(BaseModel):
    score: float  # a weighted geometric mean of the nodes' scores: a ranking, not a probability
    next_move: Direction  # of the lowest node
    timeframes: list[Timeframe]  # covered, highest first
    nodes: list[TreeNodeOut]  # highest timeframe first


class TimeframeSummaryOut(BaseModel):
    timeframe: Timeframe
    as_of: datetime | None  # the waves step's last run
    timed_out: bool
    degrees: tuple[Degree, Degree]  # coarse (higher), medium (lower)
    stored: int  # counts in the stored set
    next_move: Direction | None  # of the top count
    scenarios: list[ScenarioOut]  # rank <= shown_per_timeframe, best first
    top_tree: TreeOut | None  # the best tree through the top count


class ConflictOut(BaseModel):
    higher_timeframe: Timeframe
    lower_timeframe: Timeframe
    higher_scenario_id: str
    lower_scenario_id: str
    higher_move: Direction
    lower_move: Direction
    via: Literal["tree", "top"]
    summary: str


class ZoneGapOut(BaseModel):
    """An open gap or FVG listed in a shown count's target zone."""

    gap_id: int
    name: str
    kind: GapKind  # cme_session | maintenance | fvg, as in `gaps_beyond`
    timeframe: Timeframe | None  # an FVG's timeframe
    level: float  # as matched: the spot equivalent for CME gaps (approximate); an FVG's middle
    cme_level: float | None  # a CME gap's fill target in CME prices
    zone: tuple[float, float] | None  # an FVG's zone
    distance_pct: float | None  # (level - price) / price
    scenario_ids: list[str]  # the shown counts whose zones list it, timeframe then rank


class LevelOut(BaseModel):
    price: float
    distance_pct: float | None  # (price - newest price) / newest price
    side: Literal["below", "above"]
    outcome: Literal["invalidated", "superseded"]
    rule: str
    scenario_id: str
    timeframe: Timeframe
    rank: int | None
    gaps_beyond: list[InvalidationGap]


class FocusOut(BaseModel):
    """The best tree through one count (UI·6: the selected count's tree on every chart)."""

    scenario_id: str | None  # the count the tree runs through
    requested: bool  # False: `focus` is not stored (at as_of), so focus_tf's top count stands in
    tree: TreeOut | None
    scenarios: list[ScenarioOut]  # the tree's counts (any rank), highest timeframe first; just
    # the count itself when it has no tree


class AnalysisSummaryOut(BaseModel):
    instrument: str
    analysed: bool  # in waves.instruments
    as_of: datetime | None  # the newest wave_state.as_of across timeframes
    price: PriceOut | None
    engine_version: str
    note: str = NOTE
    timeframes: list[TimeframeSummaryOut]  # the analysed timeframes, 1w first
    trees: list[TreeOut]  # the top trees, best first
    conflicts: list[ConflictOut]  # higher timeframe first
    zone_gaps: list[ZoneGapOut]  # nearest to the price first
    invalidations: list[LevelOut] = Field(default_factory=list)  # price descending
    focus: FocusOut | None = None  # only when `focus` or `focus_tf` is asked for


def _tree_out(tree: Tree, forest: Forest, settings: AnalysisSettings) -> TreeOut:
    nodes: list[TreeNodeOut] = []
    for sid in tree.ids:
        s = forest.nodes[sid]
        nodes.append(
            TreeNodeOut(
                scenario_id=s.id,
                timeframe=s.timeframe,
                degree=s.degree,
                pattern=s.pattern,
                direction=s.direction,
                position=notation.position(
                    s.count(), s.subwave, s.degree, correcting=s.correction is not None
                ),
                next_move=next_move(s),
                score=s.score,
                relative_confidence=s.relative_confidence,
                rank=s.rank,
                weight=degree_weight(s, settings.waves),
            )
        )
    return TreeOut(
        score=tree.score,
        next_move=tree.next_move,
        timeframes=[n.timeframe for n in nodes],
        nodes=nodes,
    )


def _focus(
    forest: Forest,
    current: list[Snapshot],
    focus: str | None,
    focus_tf: Timeframe | None,
    settings: AnalysisSettings,
    contract: Callable[[Snapshot], ScenarioOut],
) -> FocusOut | None:
    if focus is None and focus_tf is None:
        return None
    requested = focus is not None and focus in forest.nodes
    target = focus if requested else None
    if target is None and focus_tf is not None:
        top = next((s for s in current if s.timeframe is focus_tf and s.rank == 1), None)
        target = top.id if top is not None and top.id in forest.nodes else None
    if target is None:
        return FocusOut(scenario_id=None, requested=False, tree=None, scenarios=[])
    tree = best_tree_through(forest, target, settings.waves)
    ids = tree.ids if tree is not None else (target,)
    nodes = sorted((forest.nodes[i] for i in ids), key=lambda s: -ORDER.index(s.timeframe))
    return FocusOut(
        scenario_id=target,
        requested=requested,
        tree=_tree_out(tree, forest, settings) if tree is not None else None,
        scenarios=[contract(s) for s in nodes],
    )


def _distance(level: float, price: PriceOut | None) -> float | None:
    if price is None or price.price <= 0:
        return None
    return (level - price.price) / price.price


def _gap_kind(r: ConfluenceRef) -> GapKind:
    """Rows stored before the kind was kept fall back to a session gap for CME and to an FVG."""
    if r.gap_kind is not None:
        return r.gap_kind
    return GapKind.CME_SESSION if r.kind == "cme_gap" else GapKind.FVG


def _zone_gaps(
    shown: list[Snapshot], price: PriceOut | None, open_gaps: set[int]
) -> list[ZoneGapOut]:
    found: dict[int, tuple[ConfluenceRef, list[str]]] = {}
    for s in shown:
        for z in s.targets:
            for r in z.confluence:
                if r.kind == "higher_tf":
                    continue
                gap_id = int(r.ref)
                if gap_id not in open_gaps:
                    continue
                _, ids = found.setdefault(gap_id, (r, []))
                if s.id not in ids:
                    ids.append(s.id)
    out: list[ZoneGapOut] = []
    for gap_id, (r, ids) in found.items():
        zone = (r.low, r.high) if r.low is not None and r.high is not None else None
        level = r.price if r.price is not None else (zone[0] + zone[1]) / 2 if zone else 0.0
        out.append(
            ZoneGapOut(
                gap_id=gap_id,
                name=r.name,
                kind=_gap_kind(r),
                timeframe=r.tf,
                level=level,
                cme_level=r.raw_price,
                zone=zone,
                distance_pct=_distance(level, price),
                scenario_ids=ids,
            )
        )
    out.sort(key=lambda g: (abs(g.distance_pct) if g.distance_pct is not None else 0.0, g.gap_id))
    return out


def _levels(shown: list[Snapshot], price: PriceOut | None, open_gaps: set[int]) -> list[LevelOut]:
    out = [
        LevelOut(
            price=s.invalidation.price,
            distance_pct=_distance(s.invalidation.price, price),
            side=s.invalidation.side,
            outcome=s.invalidation.outcome,
            rule=s.invalidation.rule,
            scenario_id=s.id,
            timeframe=s.timeframe,
            rank=s.rank,
            gaps_beyond=[
                InvalidationGap(
                    gap_id=g.gap_id,
                    kind=g.kind,
                    name=g.name,
                    price=g.price,
                    distance_pct=g.distance_pct,
                )
                for g in s.gaps_beyond
                if g.gap_id in open_gaps
            ],
        )
        for s in shown
        if s.status.value not in ("invalidated", "superseded") and has_level(s.invalidation.price)
    ]
    out.sort(key=lambda lv: (-lv.price, lv.scenario_id))
    return out


@router.get("/analysis/summary")
def analysis_summary(
    _: UserDep,
    reader: MarketReaderDep,
    store: ScenarioStoreDep,
    nest: NestReaderDep,
    gap_reader: GapReaderDep,
    analysis: AnalysisStoreDep,
    as_of_reader: AsOfReaderDep,
    calibrator: CalibratorDep,
    instrument: str,
    as_of: Annotated[
        datetime | None,
        Query(description="Replay: the counts as stored at this time (UTC, with a time zone)"),
    ] = None,
    focus: Annotated[
        str | None,
        Query(max_length=200, description="A scenario id: return the best tree through it"),
    ] = None,
    focus_tf: Annotated[
        Timeframe | None,
        Query(description="Fallback for `focus`: the top count of this timeframe"),
    ] = None,
) -> AnalysisSummaryOut:
    """Every analysed timeframe of an instrument: the shown counts with their parents, children
    and notated positions, the best tree and next move per timeframe, the top trees across
    timeframes, conflicts between timeframes' top counts, open gaps in the shown counts' target
    zones, and the ladder of invalidation levels with the gaps just beyond them. Scores rank
    counts; they are not probabilities until calibrated.

    `as_of` replays: the counts, trees, conflicts and price as stored at that time (floored to the
    minute), each timeframe's `as_of` clamped to it. A time more than 60 s ahead of the server's
    clock is refused (422); one within that is read as now. `focus` / `focus_tf` add `focus`: the
    best tree through one count."""
    if as_of is not None and as_of.tzinfo is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "as_of needs a time zone")
    if focus_tf is Timeframe.M1:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "focus_tf must be an analysed timeframe"
        )
    at = None
    if as_of is not None:
        now = datetime.now(UTC)
        if as_of > now + _CLOCK_SKEW:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "as_of is in the future")
        at = min(as_of.astimezone(UTC), now).replace(second=0, microsecond=0)
    settings = AnalysisSettings.from_overrides(analysis.load_overrides())
    found = next((i for i in reader.instruments() if i.key == instrument), None)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown instrument")
    got = latest_price(
        reader.read_candles(found.id, Timeframe.M1, start=None, end=None, limit=10)
        if at is None
        else reader.read_candles(
            found.id, Timeframe.M1, start=at - timedelta(days=1), end=at, limit=10
        )
    )
    price = PriceOut(price=got.price, at=got.at) if got is not None else None
    if found.key not in settings.waves.instruments:
        return AnalysisSummaryOut(
            instrument=found.key,
            analysed=False,
            as_of=None,
            price=price,
            engine_version=ENGINE_VERSION,
            timeframes=[],
            trees=[],
            conflicts=[],
            zone_gaps=[],
            invalidations=[],
        )
    tfs = sorted(
        (t for t in settings.data.timeframes if t is not Timeframe.M1),
        key=ORDER.index,
        reverse=True,
    )
    states: dict[Timeframe, StateInfo] = nest.states(found.id)
    if at is None:
        current = store.list_current(found.id, found.key, tfs)
    else:
        current = as_of_reader.list_as_of(found.id, found.key, tfs, at)
        states = {
            tf: StateInfo(min(st.as_of, bucket_start(at, tf)), False) for tf, st in states.items()
        }
    waves = settings.waves
    forest = build_forest(current)
    index = children_index(current)

    def contract(s: Snapshot) -> ScenarioOut:
        # A replay shows what was said then: today's calibration was not known.
        figure = calibrator.for_snapshot(s) if at is None else None
        return s.to_contract(children=index.get(s.id, []), calibrated=figure)

    summaries: list[TimeframeSummaryOut] = []
    shown_all: list[Snapshot] = []
    for tf in tfs:
        mine = [s for s in current if s.timeframe is tf]
        shown = sorted(
            (s for s in mine if s.rank is not None and s.rank <= waves.shown_per_timeframe),
            key=lambda s: s.rank or 0,
        )
        shown_all.extend(shown)
        top = next((s for s in shown if s.rank == 1), None)
        best = best_tree_through(forest, top.id, waves) if top is not None else None
        state = states.get(tf)
        summaries.append(
            TimeframeSummaryOut(
                timeframe=tf,
                as_of=state.as_of if state is not None else None,
                timed_out=state.timed_out if state is not None else False,
                degrees=TIMEFRAME_DEGREES[tf],
                stored=len(mine),
                next_move=next_move(top) if top is not None else None,
                scenarios=[contract(s) for s in shown],
                top_tree=_tree_out(best, forest, settings) if best is not None else None,
            )
        )
    conflicts = [
        ConflictOut(
            higher_timeframe=c.higher,
            lower_timeframe=c.lower,
            higher_scenario_id=c.higher_id,
            lower_scenario_id=c.lower_id,
            higher_move=c.higher_move,
            lower_move=c.lower_move,
            via=c.via,
            summary=c.summary,
        )
        for c in find_conflicts(forest, waves, tfs)
    ]
    # A replay cannot ask which gaps are open now (a later fill would leak): it keeps what the
    # stored counts named.
    open_gaps = open_ids(gap_reader, shown_all) if at is None else snapshot_gap_ids(shown_all)
    for summary in summaries:
        drop_closed_in(summary.scenarios, open_gaps)
    newest = [states[t].as_of for t in tfs if t in states]
    focused = _focus(forest, current, focus, focus_tf, settings, contract)
    listed = [s for t in summaries for s in t.scenarios]
    if focused is not None:
        listed += focused.scenarios
    note = NOTE + CALIBRATED_NOTE if any(s.calibrated for s in listed) else NOTE
    return AnalysisSummaryOut(
        note=note,
        instrument=found.key,
        analysed=True,
        as_of=max(newest) if newest else None,
        price=price,
        engine_version=ENGINE_VERSION,
        timeframes=summaries,
        trees=[
            _tree_out(t, forest, settings)
            for t in top_trees(forest, waves, waves.shown_per_timeframe)
        ],
        conflicts=conflicts,
        zone_gaps=_zone_gaps(shown_all, price, open_gaps),
        invalidations=_levels(shown_all, price, open_gaps),
        focus=focused,
    )
