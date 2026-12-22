"""The data for a triangle thrust setup (spec: Trade planner › Setup types, "Triangle thrust").

Trigger: wave E has completed. Entry: the first close beyond the B-D line. Stop: the extreme of
wave E. Target: the triangle's widest part, projected from the break. #66 adds the setup to the
planner; here is only the geometry, in the count's scale (log or linear). Pure functions.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from swellchart.domain import Direction, Pattern
from swellchart.settings import PriceScale
from swellchart.waves.measure import from_scale, seconds, to_scale
from swellchart.waves.model import PivotLike, WaveCount


@dataclass(frozen=True, slots=True)
class TriangleThrust:
    """The setup after a contracting triangle (spec: Setups, "Triangle thrust | Wave E completed
    | Break of the B-D line | Extreme of wave E | Widest part of the triangle, projected from the
    break"). Raw prices; lines and lengths in `scale`."""

    direction: Direction  # the thrust's way: against the triangle's wave A
    scale: PriceScale
    b_end: PivotLike
    d_end: PivotLike
    e_end: PivotLike
    widest: float  # max(length of A, length of B) in the scale: the triangle's widest part
    e_complete: bool  # trigger condition: wave E has completed

    @property
    def stop(self) -> float:
        """The extreme of wave E."""
        return self.e_end.price

    def line_at(self, ts: datetime) -> float:
        """The B-D line at `ts` (interpolated or extrapolated in the scale), as a price."""
        b, d = self.b_end, self.d_end
        yb, yd = to_scale(b.price, self.scale), to_scale(d.price, self.scale)
        slope = (yd - yb) / (seconds(d.ts) - seconds(b.ts))
        return from_scale(yb + slope * (seconds(ts) - seconds(b.ts)), self.scale)

    def broken(self, price: float, ts: datetime) -> bool:
        """Whether `price` at `ts` is strictly beyond the B-D line, the thrust's way."""
        line = self.line_at(ts)
        return price > line if self.direction is Direction.UP else price < line

    def target_from(self, price: float, ratio: float = 1.0) -> float | None:
        """`ratio` times the widest part from `price`, the thrust's way; None when that is not a
        positive price (a linear scale running below zero)."""
        sign = 1.0 if self.direction is Direction.UP else -1.0
        out = from_scale(to_scale(price, self.scale) + sign * ratio * self.widest, self.scale)
        return out if math.isfinite(out) and out > 0 else None

    def projection(self) -> float | None:
        """The target taken from the B-D line at wave E's end: where the zone sits before the
        break is known."""
        return self.target_from(self.line_at(self.e_end.ts))


def thrust_of(
    points: Sequence[PivotLike], scale: PriceScale, *, e_complete: bool = True
) -> TriangleThrust | None:
    """From a triangle's six points Q0..Q5 (a subwave fit's points); None unless there are six."""
    if len(points) != 6:
        return None
    q = points
    s = [to_scale(p.price, scale) for p in q]
    a_up = s[1] > s[0]
    return TriangleThrust(
        direction=Direction.DOWN if a_up else Direction.UP,
        scale=scale,
        b_end=q[2],
        d_end=q[4],
        e_end=q[5],
        widest=max(abs(s[1] - s[0]), abs(s[1] - s[2])),
        e_complete=e_complete,
    )


def triangle_thrust(count: WaveCount) -> TriangleThrust | None:
    """For a CONTRACTING_TRIANGLE count with 5 waves (E complete or in progress), else None."""
    if count.pattern is not Pattern.CONTRACTING_TRIANGLE or count.waves != 5:
        return None
    return thrust_of(count.points, count.scale, e_complete=not count.last_in_progress)


__all__ = ["TriangleThrust", "thrust_of", "triangle_thrust"]
