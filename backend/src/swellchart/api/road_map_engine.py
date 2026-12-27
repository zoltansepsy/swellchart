"""What the engine's stored analysis says about a road map (#105): /road-maps/{id}/agreement and
/zone-measure.

The agreement is about one member's road map (another's id answers 404); the zone measure reads
shared market data only. Both read what is stored now and change nothing: no count, plan,
likelihood or backtest reads any of it, and neither is a trade signal.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from swellchart.api.analysis import PriceOut
from swellchart.api.auth import UserDep
from swellchart.api.calibrated import CalibratorDep
from swellchart.api.gaps import NowDep
from swellchart.api.road_maps import RoadMapStoreDep
from swellchart.contract import CalibratedLikelihood
from swellchart.data.frame import Instrument
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.data.timeframes import DURATION, ORDER, bucket_start
from swellchart.db import AnalysisSettingsStore, get_analysis_settings_store
from swellchart.domain import (
    Direction,
    GapKind,
    GapStatus,
    GapTier,
    InstrumentKind,
    Pattern,
    RoadMapStatus,
    Sensitivity,
    Timeframe,
)
from swellchart.gaps.ledger import PriceNow, current_basis, latest_price
from swellchart.gaps.read_store import GapFilter, GapReader, get_gap_reader
from swellchart.gaps.session_gaps import BASIS_LOOKBACK, spot_key_for
from swellchart.roadmap import agreement, measure
from swellchart.settings import AnalysisSettings
from swellchart.swings.levels import level_specs
from swellchart.swings.store import PivotStore, get_pivot_store
from swellchart.waves import notation
from swellchart.waves.nest_store import NestReader, get_nest_reader
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.store import ScenarioStore, get_scenario_store

router = APIRouter(tags=["road maps"])

MarketReaderDep = Annotated[MarketReader, Depends(get_market_reader)]
AnalysisStoreDep = Annotated[AnalysisSettingsStore, Depends(get_analysis_settings_store)]
ScenarioStoreDep = Annotated[ScenarioStore, Depends(get_scenario_store)]
NestReaderDep = Annotated[NestReader, Depends(get_nest_reader)]
PivotStoreDep = Annotated[PivotStore, Depends(get_pivot_store)]
GapReaderDep = Annotated[GapReader, Depends(get_gap_reader)]
ZonePrice = Annotated[float | None, Query(gt=0, le=1e12, allow_inf_nan=False)]

# The swing levels whose legs are measured.
SWING_LEVELS: tuple[tuple[Timeframe, Sensitivity], ...] = (
    (Timeframe.W1, Sensitivity.COARSE),
    (Timeframe.W1, Sensitivity.MEDIUM),
    (Timeframe.D1, Sensitivity.COARSE),
)
_MIN = timedelta(minutes=1)
UNTRACKED = "An open CME gap in this zone is left out: its fill state is not tracked yet"


class TargetOut(BaseModel):
    low: float
    high: float
    basis: list[str]  # in the count's degree notation
    log_scale: bool


class CountOut(BaseModel):
    scenario_id: str
    rank: int
    pattern: Pattern
    direction: Direction
    position: str  # in the degree's notation
    next_move: Direction
    relative_confidence: float  # ranks counts on one timeframe; not a probability
    calibrated: CalibratedLikelihood | None
    verdict: agreement.Verdict
    target: TargetOut | None  # the nearest one still ahead


class TimeframeViewOut(BaseModel):
    timeframe: Timeframe
    as_of: datetime | None  # the waves step's last run; None: never analysed
    stale: bool  # a bar or more behind
    counts: int  # how many were compared
    agreeing: list[CountOut]
    agreeing_likelihood: float  # a sum of relative likelihoods: not the road map's probability
    same_direction_likelihood: float
    leading: CountOut | None  # the leading count, when it does not agree


class StageZoneOut(BaseModel):
    number: int
    direction: Direction
    low: float | None
    high: float | None


class AgreementOut(BaseModel):
    road_map_id: int
    status: RoadMapStatus
    stage: StageZoneOut | None  # None: the map is done or cancelled, so nothing is compared
    instrument: str  # the road map's
    counts_instrument: str | None  # whose counts were read; None: it is not analysed
    price: PriceOut | None  # the counts instrument's newest closed minute
    timeframes: list[TimeframeViewOut]  # highest first; empty when nothing is compared


class LevelFoundOut(BaseModel):
    low: float
    high: float  # equal to `low` for a single price
    source: measure.Source
    text: str


class NearestOut(LevelFoundOut):
    distance_pct: float  # beyond the zone's edge, a fraction of the edge


class StaleOut(BaseModel):
    timeframe: Timeframe
    as_of: datetime


class ZoneMeasureOut(BaseModel):
    instrument: str
    series: str  # whose counts and swings were read
    low: float | None
    high: float | None
    inside: list[LevelFoundOut]  # nearest to the zone's middle first
    left_out: int
    below: NearestOut | None
    above: NearestOut | None
    notes: list[str]  # what could not be read
    stale: list[StaleOut]  # counts read that are behind


@dataclass(frozen=True, slots=True)
class _Series:
    """The instrument whose stored analysis answers for another one."""

    instrument: Instrument
    analysed: bool  # it has counts: in waves.instruments


def _series(
    instrument: Instrument, instruments: list[Instrument], settings: AnalysisSettings
) -> _Series:
    """Itself when analysed. The plan instrument is read through the BTC wave series."""
    wanted = settings.waves.instruments
    if instrument.key in wanted:
        return _Series(instrument, True)
    if instrument.key == settings.data.plan_instrument:
        found = next((i for i in instruments if i.key == settings.data.wave_series_btc), None)
        if found is not None and found.key in wanted:
            return _Series(found, True)
    return _Series(instrument, False)


def _price(market: MarketReader, instrument_id: int) -> PriceNow | None:
    return latest_price(
        market.read_candles(instrument_id, Timeframe.M1, start=None, end=None, limit=10)
    )


def _timeframes(settings: AnalysisSettings) -> list[Timeframe]:
    return sorted(
        (t for t in settings.data.timeframes if t is not Timeframe.M1),
        key=ORDER.index,
        reverse=True,
    )


def _clock(instrument: Instrument, price: PriceNow | None, now: datetime) -> datetime:
    """The time analysis is measured against. A market with sessions (CME) is closed at times, so
    its last closed minute; one that always trades, the present, so a stopped feed shows too."""
    if instrument.kind is InstrumentKind.CONTINUOUS and price is not None:
        return price.at
    return now


def _stale(as_of: datetime, tf: Timeframe, clock: datetime) -> bool:
    """More than one closed bar behind: a run that is just due does not count."""
    return as_of < bucket_start(clock, tf) - DURATION[tf]


@router.get("/road-maps/{road_map_id}/agreement")
def road_map_agreement(
    member: UserDep,
    road_maps: RoadMapStoreDep,
    market: MarketReaderDep,
    scenarios: ScenarioStoreDep,
    nest: NestReaderDep,
    analysis: AnalysisStoreDep,
    calibrator: CalibratorDep,
    now: NowDep,
    road_map_id: int,
) -> AgreementOut:
    """The shown counts of each timeframe against the active stage: which move its way with a
    nearest target in its zone, and the leading count when it does not."""
    road_map = road_maps.get(member.user_id, road_map_id)
    if road_map is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Road map not found")
    instruments = market.instruments()
    instrument = next(i for i in instruments if i.id == road_map.instrument_id)
    settings = AnalysisSettings.from_overrides(analysis.load_overrides())
    series = _series(instrument, instruments, settings)
    state = road_map.state
    stage = road_map.stages[state.active] if state.status is RoadMapStatus.ACTIVE else None
    found = _price(market, series.instrument.id)
    out = AgreementOut(
        road_map_id=road_map.id,
        status=state.status,
        stage=None
        if stage is None
        else StageZoneOut(
            number=state.active + 1, direction=stage.direction, low=stage.low, high=stage.high
        ),
        instrument=instrument.key,
        counts_instrument=series.instrument.key if series.analysed else None,
        price=None if found is None else PriceOut(price=found.price, at=found.at),
        timeframes=[],
    )
    if stage is None or not series.analysed:
        return out
    tfs = _timeframes(settings)
    clock = _clock(series.instrument, found, now)
    states = nest.states(series.instrument.id)
    current = scenarios.list_current(series.instrument.id, series.instrument.key, tfs)

    def count(v: agreement.View) -> CountOut:
        s = v.snapshot
        return CountOut(
            scenario_id=s.id,
            rank=s.rank or 0,
            pattern=s.pattern,
            direction=s.direction,
            position=notation.position(
                s.count(), s.subwave, s.degree, correcting=s.correction is not None
            ),
            next_move=v.move,
            relative_confidence=s.relative_confidence,
            calibrated=calibrator.for_snapshot(s),
            verdict=v.verdict,
            target=None
            if v.target is None
            else TargetOut(
                low=v.target.low,
                high=v.target.high,
                basis=[notation.basis(b, s.degree) for b in v.target.basis],
                log_scale=s.scale == "log",
            ),
        )

    for tf in tfs:
        view = agreement.agreement(
            [s for s in current if s.timeframe is tf],
            stage,
            None if found is None else found.price,
            settings.waves.shown_per_timeframe,
        )
        at = states.get(tf)
        out.timeframes.append(
            TimeframeViewOut(
                timeframe=tf,
                as_of=None if at is None else at.as_of,
                stale=at is not None and _stale(at.as_of, tf, clock),
                counts=view.counts,
                agreeing=[count(v) for v in view.agreeing],
                agreeing_likelihood=view.agreeing_likelihood,
                same_direction_likelihood=view.same_direction_likelihood,
                leading=None if view.leading is None else count(view.leading),
            )
        )
    return out


def _gap_levels(
    instrument: Instrument,
    instruments: list[Instrument],
    settings: AnalysisSettings,
    market: MarketReader,
    gaps: GapReader,
    low: float | None,
    high: float | None,
) -> tuple[list[measure.Found], list[str]]:
    """The open primary CME gaps' fill targets: in CME prices on the CME instrument itself, else
    as the spot equivalent at the current basis (approximate). A gap whose fill state is not
    tracked may be filled already: it is left out, and said so when it lies in low..high."""
    own = instrument.kind is InstrumentKind.CONTINUOUS
    cme = (
        [instrument]
        if own
        else [
            i
            for i in instruments
            if i.kind is InstrumentKind.CONTINUOUS
            and spot_key_for(i, settings) is not None  # Bitcoin and ether have a spot series
            and instrument.symbol.startswith(i.symbol)
        ]
    )
    levels: list[measure.Found] = []
    notes: list[str] = []
    for contract in cme:
        page = gaps.list_gaps(
            GapFilter(
                instrument_ids=(contract.id,),
                kinds=(GapKind.CME_SESSION, GapKind.MAINTENANCE),
                tiers=(GapTier.PRIMARY,),
                statuses=(GapStatus.OPEN, GapStatus.PARTIAL),
            ),
            limit=2000,
            offset=0,
        )
        rows = [r for r in page.rows if r.filled_at is None]
        if not rows:
            continue
        basis = 0.0
        if not own:
            found = _basis_now(contract, instruments, settings, market)
            if found is None:
                notes.append(
                    "Open CME gaps are left out: there is no current basis to convert them"
                )
                continue
            basis = found
        for r in rows:
            level = r.fill_target - basis
            if level <= 0:
                continue
            if not r.tracked:
                inside = (low is None or level >= low) and (high is None or level <= high)
                if inside and UNTRACKED not in notes:
                    notes.append(UNTRACKED)
                continue
            said = f"open CME gap of {r.formed_at:%d %b %Y}"
            if not own:
                said += f", at {r.fill_target:,.10g} on CME, as a spot price (approximate)"
            levels.append(measure.Found(level, level, "gap", said))
    return levels, notes


def _basis_now(
    contract: Instrument,
    instruments: list[Instrument],
    settings: AnalysisSettings,
    market: MarketReader,
) -> float | None:
    price = _price(market, contract.id)
    spot_key = spot_key_for(contract, settings)
    spot = next((i for i in instruments if i.key == spot_key), None)
    if price is None or spot is None or spot_key is None:
        return None
    frame = market.read_candles(
        spot.id,
        Timeframe.M1,
        start=price.at - BASIS_LOOKBACK,
        end=price.at + _MIN,
        limit=10,
    )
    found = current_basis(price, frame, spot_key)
    return None if found is None else found.basis


def _swings(
    instrument: Instrument, settings: AnalysisSettings, pivots: PivotStore, now: datetime
) -> list[measure.Swings]:
    out: list[measure.Swings] = []
    for tf, sensitivity in SWING_LEVELS:
        spec = next(s for s in level_specs(tf, settings) if s.sensitivity is sensitivity)
        got = pivots.read(
            instrument.id,
            tf,
            sensitivities=[sensitivity],
            start=None,
            end=None,
            confirmed_by=now,  # never the provisional extreme
            limit=measure.LEGS + 1,
        )[sensitivity]
        out.append(measure.Swings(tf, got.scale or spec.scale, tuple(got.pivots)))
    return out


def _nearest(found: measure.Found | None, edge: float | None, level: float) -> NearestOut | None:
    if found is None or edge is None:
        return None
    return NearestOut(
        low=found.low,
        high=found.high,
        source=found.source,
        text=found.text,
        distance_pct=(level - edge) / edge,
    )


@router.get("/zone-measure")
def zone_measure(
    _: UserDep,
    market: MarketReaderDep,
    scenarios: ScenarioStoreDep,
    nest: NestReaderDep,
    analysis: AnalysisStoreDep,
    pivots: PivotStoreDep,
    gaps: GapReaderDep,
    now: NowDep,
    instrument: Annotated[str, Query(max_length=100)],
    low: ZonePrice = None,
    high: ZonePrice = None,
) -> ZoneMeasureOut:
    """The stored levels inside a price zone (one end may be left open), each with its source,
    and the nearest ones outside it."""
    if low is None and high is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Give the zone a price")
    if low is not None and high is not None and low >= high:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "The lower price must be below the upper price"
        )
    instruments = market.instruments()
    found = next((i for i in instruments if i.key == instrument), None)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown instrument")
    settings = AnalysisSettings.from_overrides(analysis.load_overrides())
    series = _series(found, instruments, settings)
    notes: list[str] = []
    stale: list[StaleOut] = []
    shown: list[Snapshot] = []
    at = _price(market, series.instrument.id)
    if series.analysed:
        tfs = _timeframes(settings)
        current = scenarios.list_current(series.instrument.id, series.instrument.key, tfs)
        for tf in tfs:
            shown += agreement.compared(
                [s for s in current if s.timeframe is tf], settings.waves.shown_per_timeframe
            )
        states = nest.states(series.instrument.id)
        clock = _clock(series.instrument, at, now)
        stale = [
            StaleOut(timeframe=tf, as_of=states[tf].as_of)
            for tf in tfs
            if tf in states and _stale(states[tf].as_of, tf, clock)
        ]
    else:
        notes.append("No wave targets: this instrument is not analysed")
    swings = _swings(series.instrument, settings, pivots, now)
    if not any(len(s.pivots) > 1 for s in swings):
        notes.append("No weekly or daily swings are stored for this instrument")
    gap_levels, gap_notes = _gap_levels(found, instruments, settings, market, gaps, low, high)
    result = measure.measure(
        low,
        high,
        [
            *measure.target_levels(shown, None if at is None else at.price),
            *gap_levels,
            *measure.leg_levels(swings),
        ],
    )
    below, above = result.below, result.above
    return ZoneMeasureOut(
        instrument=found.key,
        series=series.instrument.key,
        low=low,
        high=high,
        inside=[
            LevelFoundOut(low=f.low, high=f.high, source=f.source, text=f.text)
            for f in result.inside
        ],
        left_out=result.left_out,
        below=None if below is None else _nearest(below, low, below.high),
        above=None if above is None else _nearest(above, high, above.low),
        notes=notes + gap_notes,
        stale=stale,
    )
