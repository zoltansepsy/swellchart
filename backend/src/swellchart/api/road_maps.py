"""Road maps of the signed-in user (#105): /road-maps, /road-maps/{id} and its active stage.

Road maps are personal. Every store call passes the caller's user id, and another user's road map
id answers 404 exactly as an unknown id does. A road map is not a trade signal.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from swellchart.api.analysis import PriceOut
from swellchart.api.auth import UserDep
from swellchart.api.gaps import NowDep
from swellchart.api.plans import NO_NUL
from swellchart.data.frame import Instrument
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.domain import Direction, RoadMapDoneBy, RoadMapStatus, Timeframe
from swellchart.gaps.ledger import latest_price
from swellchart.roadmap import rules
from swellchart.roadmap.model import (
    MAX_ROAD_MAPS,
    MAX_STAGES,
    Level,
    RoadMap,
    RoadMapDraft,
    Stage,
)
from swellchart.roadmap.store import (
    KeyReusedError,
    RevisionConflictError,
    RoadMapStore,
    TooManyRoadMapsError,
    get_road_map_store,
)
from swellchart.settings import ROAD_MAP_REVERSAL

router = APIRouter(tags=["road maps"])

MarketReaderDep = Annotated[MarketReader, Depends(get_market_reader)]
RoadMapStoreDep = Annotated[RoadMapStore, Depends(get_road_map_store)]

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80, pattern=NO_NUL)
]
Note = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=NO_NUL)
]
InstrumentKey = Annotated[str, StringConstraints(max_length=100, pattern=NO_NUL)]
Price = Annotated[float, Field(gt=0, le=1e12)]
Reversal = Annotated[float, Field(ge=0.01, le=0.5)]


class StageIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    direction: Direction
    low: Price | None = None
    high: Price | None = None
    window_from: date | None = None
    window_to: date | None = None  # inclusive
    note: Note | None = None
    cancel_below: Price | None = None
    cancel_above: Price | None = None
    was: int | None = Field(
        default=None,
        ge=1,
        le=MAX_STAGES,
        description="The stage's number before this edit, so that its progress follows it. "
        "Ignored on create.",
    )

    def stage(self) -> Stage:
        return Stage(
            self.direction,
            self.low,
            self.high,
            self.window_from,
            self.window_to,
            self.note,
            self.cancel_below,
            self.cancel_above,
        )


Stages = Annotated[list[StageIn], Field(min_length=1, max_length=MAX_STAGES)]


class RoadMapIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: Name
    instrument: InstrumentKey
    reversal: Reversal = ROAD_MAP_REVERSAL
    stages: Stages


class RoadMapEdit(BaseModel):
    """The instrument is fixed once the road map exists."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: Name
    reversal: Reversal
    stages: Stages
    revision: int = Field(ge=1, le=2**31 - 1)


class StageNumberIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: int = Field(ge=1, le=MAX_STAGES + 1, description="One past the last: all done.")


class LevelOut(BaseModel):
    price: float
    own: bool  # typed by the member, not taken from the previous stage


class StageOut(BaseModel):
    number: int
    direction: Direction
    low: float | None
    high: float | None
    window_from: date | None
    window_to: date | None
    note: str | None
    cancel_below: float | None  # as typed
    cancel_above: float | None
    entered_at: datetime | None
    extreme: float | None
    extreme_at: datetime | None
    done_at: datetime | None
    done_by: RoadMapDoneBy | None


class ActiveOut(BaseModel):
    number: int
    entered: bool
    entry_price: float
    done_level: float | None  # only once reached
    cancel_below: LevelOut | None  # the levels in force
    cancel_above: LevelOut | None


class CancelledOut(BaseModel):
    price: float
    side: Literal["below", "above"]
    own: bool


class RoadMapOut(BaseModel):
    id: int
    name: str
    instrument: str
    reversal: float
    revision: int
    status: RoadMapStatus
    status_at: datetime
    stages: list[StageOut]
    active: ActiveOut | None  # only while active
    cancelled: CancelledOut | None
    price: PriceOut | None  # the instrument's newest closed minute
    evaluated_through: datetime
    created_at: datetime
    updated_at: datetime


class DefaultsOut(BaseModel):
    reversal: float
    max_stages: int
    max_road_maps: int


class RoadMapListOut(BaseModel):
    road_maps: list[RoadMapOut]
    defaults: DefaultsOut


def _level(level: Level | None) -> LevelOut | None:
    return None if level is None else LevelOut(price=level.price, own=level.own)


def _active(road_map: RoadMap) -> ActiveOut | None:
    state = road_map.state
    if state.status is not RoadMapStatus.ACTIVE:
        return None
    stage, progress = road_map.stages[state.active], state.progress[state.active]
    levels = rules.cancel_levels(road_map.stages, state.progress, state.active)
    done_level = None
    if progress.extreme is not None:
        done_level = rules.done_level(stage, progress.extreme, road_map.reversal)
    return ActiveOut(
        number=state.active + 1,
        entered=progress.entered_at is not None,
        entry_price=rules.entry_price(stage),
        done_level=done_level,
        cancel_below=_level(levels.below),
        cancel_above=_level(levels.above),
    )


def _out(road_map: RoadMap, instrument: str, price: PriceOut | None) -> RoadMapOut:
    state = road_map.state
    crossed = state.cancelled
    return RoadMapOut(
        id=road_map.id,
        name=road_map.name,
        instrument=instrument,
        reversal=road_map.reversal,
        revision=road_map.revision,
        status=state.status,
        status_at=state.status_at,
        stages=[
            StageOut(
                number=number,
                direction=s.direction,
                low=s.low,
                high=s.high,
                window_from=s.window_from,
                window_to=s.window_to,
                note=s.note,
                cancel_below=s.cancel_below,
                cancel_above=s.cancel_above,
                entered_at=p.entered_at,
                extreme=p.extreme,
                extreme_at=p.extreme_at,
                done_at=p.done_at,
                done_by=p.done_by,
            )
            for number, (s, p) in enumerate(zip(road_map.stages, state.progress, strict=True), 1)
        ],
        active=_active(road_map),
        cancelled=None
        if crossed is None
        else CancelledOut(price=crossed.price, side=crossed.side, own=crossed.own),
        price=price,
        evaluated_through=state.evaluated_through,
        created_at=road_map.created_at,
        updated_at=road_map.updated_at,
    )


def _price(market: MarketReader, instrument_id: int) -> PriceOut | None:
    found = latest_price(
        market.read_candles(instrument_id, Timeframe.M1, start=None, end=None, limit=10)
    )
    return None if found is None else PriceOut(price=found.price, at=found.at)


def _outs(market: MarketReader, road_maps: list[RoadMap]) -> list[RoadMapOut]:
    keys = {i.id: i.key for i in market.instruments()}
    prices = {i: _price(market, i) for i in {m.instrument_id for m in road_maps}}
    return [_out(m, keys[m.instrument_id], prices[m.instrument_id]) for m in road_maps]


def _one(market: MarketReader, road_map: RoadMap | None) -> RoadMapOut:
    if road_map is None:
        raise _not_found()
    return _outs(market, [road_map])[0]


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Road map not found")


def _refused(code: str, message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"code": code, "message": message})


def _draft(
    name: str, reversal: float, stages: list[StageIn], was: tuple[int | None, ...]
) -> RoadMapDraft:
    made = tuple(s.stage() for s in stages)
    wrong = rules.problem(made)
    if wrong is not None:
        raise _refused("stages", wrong)
    return RoadMapDraft(name, reversal, made, was)


def _instrument(market: MarketReader, key: str) -> Instrument | None:
    return next((i for i in market.instruments() if i.key == key), None)


@router.get("/road-maps")
def list_road_maps(
    member: UserDep,
    store: RoadMapStoreDep,
    market: MarketReaderDep,
    instrument: InstrumentKey | None = None,
) -> RoadMapListOut:
    """The caller's road maps, newest first."""
    instrument_id = None
    if instrument is not None:
        found = _instrument(market, instrument)
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown instrument")
        instrument_id = found.id
    return RoadMapListOut(
        road_maps=_outs(market, store.list_maps(member.user_id, instrument_id)),
        defaults=DefaultsOut(
            reversal=ROAD_MAP_REVERSAL, max_stages=MAX_STAGES, max_road_maps=MAX_ROAD_MAPS
        ),
    )


@router.get("/road-maps/{road_map_id}")
def get_road_map(
    member: UserDep, store: RoadMapStoreDep, market: MarketReaderDep, road_map_id: int
) -> RoadMapOut:
    return _one(market, store.get(member.user_id, road_map_id))


@router.post("/road-maps", status_code=status.HTTP_201_CREATED)
def create_road_map(
    member: UserDep,
    store: RoadMapStoreDep,
    market: MarketReaderDep,
    now: NowDep,
    body: RoadMapIn,
    key: UUID,
) -> RoadMapOut:
    """`key` is made by the browser, one per new road map: a repeat returns the stored one. The
    same key with other content is 409 with the stored map's `id`: change that one instead."""
    instrument = _instrument(market, body.instrument)
    if instrument is None or not instrument.watched:
        raise _refused("not_watched", f"Not a watched instrument: {body.instrument}")
    draft = _draft(body.name, body.reversal, body.stages, (None,) * len(body.stages))
    try:
        made = store.create(member.user_id, instrument.id, draft, now, key)
    except KeyReusedError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "code": "key",
                "message": "This road map was already saved. Save again to apply your changes.",
                "id": exc.road_map_id,
            },
        ) from exc
    except TooManyRoadMapsError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "limit", "message": f"You can keep {MAX_ROAD_MAPS} road maps: delete one"},
        ) from exc
    return _one(market, made)


def _changed_elsewhere() -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT,
        {"code": "revision", "message": "This road map was changed elsewhere"},
    )


@router.put("/road-maps/{road_map_id}")
def update_road_map(
    member: UserDep,
    store: RoadMapStoreDep,
    market: MarketReaderDep,
    now: NowDep,
    road_map_id: int,
    body: RoadMapEdit,
) -> RoadMapOut:
    stored = store.get(member.user_id, road_map_id)
    if stored is None:
        raise _not_found()
    if body.revision != stored.revision:
        raise _changed_elsewhere()
    was = tuple(s.was for s in body.stages)
    named = [w for w in was if w is not None]
    if named != sorted(set(named)) or any(w > len(stored.stages) for w in named):
        raise _refused("stages", "Each stage can be kept once, in the order it was")
    draft = _draft(body.name, body.reversal, body.stages, was)
    try:
        made = store.update(member.user_id, road_map_id, draft, body.revision, now)
    except RevisionConflictError as exc:
        raise _changed_elsewhere() from exc
    return _one(market, made)


@router.put("/road-maps/{road_map_id}/stage")
def set_road_map_stage(
    member: UserDep,
    store: RoadMapStoreDep,
    market: MarketReaderDep,
    now: NowDep,
    road_map_id: int,
    body: StageNumberIn,
) -> RoadMapOut:
    """Make a stage the active one by hand: mark done, step back or follow again."""
    try:
        made = store.set_stage(member.user_id, road_map_id, body.stage - 1, now)
    except ValueError as exc:
        raise _refused("stage", str(exc)) from exc
    return _one(market, made)


@router.delete("/road-maps/{road_map_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_road_map(member: UserDep, store: RoadMapStoreDep, road_map_id: int) -> Response:
    if not store.delete(member.user_id, road_map_id):
        raise _not_found()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
