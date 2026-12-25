"""The shapes of a road map and of where it stands. Frozen: the rules return new ones."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from swellchart.domain import Direction, RoadMapDoneBy, RoadMapStatus

MAX_STAGES, MAX_ROAD_MAPS = 12, 20


@dataclass(frozen=True, slots=True)
class Stage:
    """What the member typed. `low` is None only going down, `high` only going up (open-ended)."""

    direction: Direction
    low: float | None
    high: float | None
    window_from: date | None = None
    window_to: date | None = None  # inclusive
    note: str | None = None
    cancel_below: float | None = None
    cancel_above: float | None = None


@dataclass(frozen=True, slots=True)
class Progress:
    entered_at: datetime | None = None
    extreme: float | None = None  # the lowest (down) or highest (up) price since entered
    extreme_at: datetime | None = None
    done_at: datetime | None = None
    done_by: RoadMapDoneBy | None = None


@dataclass(frozen=True, slots=True)
class Crossed:
    """The cancel level price went past."""

    side: Literal["below", "above"]
    price: float
    own: bool  # typed by the member, not taken from the previous stage


@dataclass(frozen=True, slots=True)
class State:
    status: RoadMapStatus
    active: int  # 0-based; stays on the last stage when done
    progress: tuple[Progress, ...]  # one per stage
    evaluated_through: datetime
    visit: int  # grows each time a stage becomes the active one
    status_at: datetime
    cancelled: Crossed | None = None


@dataclass(frozen=True, slots=True)
class MinuteBar:
    close_at: datetime
    high: float
    low: float
    close: float


TransitionKind = Literal["entered", "stage_done", "completed", "cancelled"]


@dataclass(frozen=True, slots=True)
class Transition:
    kind: TransitionKind
    stage: int  # 0-based
    at: datetime  # the bar's close
    price: float  # the bar's low or high that crossed, or its close (done)
    visit: int
    level: float  # what was crossed: the zone's edge, the done level or the cancel level
    extreme: float | None = None
    crossed: Crossed | None = None


@dataclass(frozen=True, slots=True)
class Level:
    price: float
    own: bool


@dataclass(frozen=True, slots=True)
class CancelLevels:
    below: Level | None
    above: Level | None


@dataclass(frozen=True, slots=True)
class RoadMapDraft:
    name: str
    reversal: float
    stages: tuple[Stage, ...]
    was: tuple[int | None, ...]  # each stage's 1-based number before this edit; all None on create


@dataclass(frozen=True, slots=True)
class RoadMap:
    id: int
    user_id: UUID
    instrument_id: int
    name: str
    reversal: float
    stages: tuple[Stage, ...]
    state: State
    revision: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class Following:
    """An active road map the worker follows."""

    user_id: UUID
    road_map_id: int
    instrument_id: int
    evaluated_through: datetime
