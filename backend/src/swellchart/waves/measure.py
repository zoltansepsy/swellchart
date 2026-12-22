"""One scale per count, oriented upward: every rule is written once, for an upward pattern."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from swellchart.domain import Degree, Direction
from swellchart.settings import PriceScale, WaveSettings
from swellchart.waves.model import WaveCount


def scale_for(degree: Degree, settings: WaveSettings) -> PriceScale:
    return settings.price_scale.get(degree, "linear")


def to_scale(price: float, scale: PriceScale) -> float:
    return math.log(price) if scale == "log" else price


def from_scale(y: float, scale: PriceScale) -> float:
    return math.exp(y) if scale == "log" else y


def orient(y: float, direction: Direction) -> float:
    """y for an upward pattern, -y for a downward one (self-inverse)."""
    return y if direction is Direction.UP else -y


def seconds(ts: datetime) -> float:
    return ts.timestamp()


_last: tuple[WaveCount, Geometry] | None = None  # Geometry.of's last answer


@dataclass(frozen=True, slots=True)
class Geometry:
    """A count's points in the oriented scale. On a log scale a downward pattern's y is ln(1/p):
    mirroring is the reciprocal price."""

    y: tuple[float, ...]
    t: tuple[float, ...]
    direction: Direction
    scale: PriceScale

    @classmethod
    def of(cls, count: WaveCount) -> Geometry:
        # The search asks twice in a row for each count (the rules, then the scores).
        global _last
        last = _last  # read once: the worker's threads share it
        if last is not None and last[0] is count:
            return last[1]
        g = cls(
            y=tuple(orient(to_scale(p.price, count.scale), count.direction) for p in count.points),
            t=tuple(seconds(p.ts) for p in count.points),
            direction=count.direction,
            scale=count.scale,
        )
        _last = (count, g)
        return g

    def length(self, wave: int) -> float:
        return abs(self.y[wave] - self.y[wave - 1])

    def duration(self, wave: int) -> float:
        return self.t[wave] - self.t[wave - 1]

    def price(self, y: float) -> float:
        """An oriented value back to a raw price."""
        return from_scale(orient(y, self.direction), self.scale)
