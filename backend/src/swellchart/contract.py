"""The scenario output contract (spec: Elliott Wave engine, Output contract).

The UI, alerts, trade planner and copilot all read this shape. Change it only together with the
web app's types in web/src/lib/contract.ts.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from swellchart.domain import (
    CalibrationBasis,
    CalibrationMethod,
    Degree,
    Direction,
    GapKind,
    InvalidationTrigger,
    Pattern,
    ScenarioStatus,
    Timeframe,
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WavePoint(_Model):
    ts: datetime | None = None
    price: float | None = None
    provisional: bool = False


class Wave(_Model):
    label: str
    start: WavePoint
    end: WavePoint
    confirmed: bool = False
    # `label` in the degree's notation (Intermediate "(3)", Primary "③"); `label` stays plain.
    notation: str | None = None


class InvalidationGap(_Model):
    """An open gap whose fill target lies just beyond the invalidation price."""

    gap_id: int
    kind: GapKind
    name: str
    price: float  # the fill target; spot equivalent for CME gaps (approximate)
    distance_pct: float  # beyond the invalidation price, a fraction of it


# A linear count's invalidation can be at or below zero (wave B of an upward flat or triangle):
# price cannot break that count, so wherever the level would be shown these words stand instead.
NO_LEVEL = "no level above zero"


def has_level(price: float) -> bool:
    """Whether an invalidation at `price` is a price at all."""
    return price > 0


class Invalidation(_Model):
    price: float
    rule: str
    trigger: InvalidationTrigger
    gaps_beyond: list[InvalidationGap] = Field(default_factory=list)


class TimeWindow(_Model):
    """When the targets might be reached: an estimate from the time the count's own waves took."""

    start: datetime
    likely: datetime
    end: datetime
    basis: str  # the bare label of the related wave: "1", "A"


class TargetZone(_Model):
    zone: tuple[float, float]
    basis: list[str]
    strength: float
    confluence: list[str] = Field(default_factory=list)
    window: TimeWindow | None = None  # one per count, so the same on each of its targets


class CalibratedLikelihood(_Model):
    """Of `sample_size` past counts that price decided (or closed plans), with a similar relative
    likelihood when first shown (or made), the share that reached the first target before price
    broke the count (or hit the stop). A count breaks through its hard level or its superseding
    one; one that price had not decided when the backtest ended is in no sample."""

    probability: float = Field(ge=0.01, le=0.99)
    sample_size: int = Field(ge=1)
    low: float  # 95% Wilson interval
    high: float
    basis: CalibrationBasis
    pooled: bool  # fitted on several timeframes together
    timeframes: list[Timeframe]  # the ones that gave it data
    method: CalibrationMethod


class ScenarioOut(_Model):
    scenario_id: str
    instrument: str
    timeframe: Timeframe
    degree: Degree
    pattern: Pattern
    direction: Direction
    position: str
    position_notation: str | None = None  # e.g. "wave 3 of (3) in progress"
    waves: list[Wave]
    invalidation: Invalidation
    targets: list[TargetZone] = Field(max_length=3)
    # Time windows are on: a target without one has no finished wave to compare with.
    time_windows: bool = False
    score: float
    # A ranking among current counts on one timeframe, not a probability, until calibrated.
    relative_confidence: float = Field(ge=0, le=1)
    score_breakdown: dict[str, float]
    parent_id: str | None = None
    children: list[str] = Field(default_factory=list)
    as_of: datetime
    status: ScenarioStatus | None = None
    # 1 = the best stored count of its timeframe; None once it left the stored set.
    rank: int | None = Field(default=None, ge=1)
    # In the stored set (the top 20 of its timeframe). False for a scenario that left it without
    # ending (it keeps its last status) and for an ended one; neither has a rank on its latest row.
    current: bool = True
    # When a departed scenario left the stored set; null while it is in it and on history rows.
    left_as_of: datetime | None = None
    # Only while a calibration is valid for this count; never on history rows or replays.
    calibrated: CalibratedLikelihood | None = None

    @field_validator("timeframe")
    @classmethod
    def _analysis_timeframe(cls, value: Timeframe) -> Timeframe:
        if value is Timeframe.M1:
            raise ValueError("scenarios run on 15m and above; 1m is the base data series only")
        return value
