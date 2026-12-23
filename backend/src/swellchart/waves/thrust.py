"""The data for a triangle thrust setup (spec: Trade planner › Setup types, "Triangle thrust").

Trigger: wave E has completed. Entry: a stop order one tick beyond the B-D line, whose value moves
with every bar (`planner.line`). Stop: the extreme of wave E. Target: the triangle's widest part,
projected from the break. The planner's `_triangle_thrust` uses it; here is only the geometry, in
the count's scale (log or linear). Pure functions.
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


def line_price(
    b_ts: datetime,
    b_price: float,
    d_ts: datetime,
    d_price: float,
    scale: PriceScale,
    ts: datetime,
) -> float:
    """The line through B and D at `ts` (interpolated or extrapolated in `scale`), as a price."""
    yb, yd = to_scale(b_price, scale), to_scale(d_price, scale)
    slope = (yd - yb) / (seconds(d_ts) - seconds(b_ts))
    return from_scale(yb + slope * (seconds(ts) - seconds(b_ts)), scale)


def project(price: float, widest: float, up: bool, scale: PriceScale) -> float:
    """`widest` (a length in `scale`) from `price`, up or down. In a linear scale the result can
    be zero or negative."""
    return from_scale(to_scale(price, scale) + (widest if up else -widest), scale)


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
        return line_price(b.ts, b.price, d.ts, d.price, self.scale, ts)

    def broken(self, price: float, ts: datetime) -> bool:
        """Whether `price` at `ts` is strictly beyond the B-D line, the thrust's way."""
        line = self.line_at(ts)
        return price > line if self.direction is Direction.UP else price < line

    def target_from(self, price: float, ratio: float = 1.0) -> float | None:
        """`ratio` times the widest part from `price`, the thrust's way; None when that is not a
        positive price (a linear scale running below zero), or `price` itself is none (the B-D line
        of a linear scale can run there too)."""
        if price <= 0:
            return None
        up = self.direction is Direction.UP
        out = project(price, ratio * self.widest, up, self.scale)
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


__all__ = ["TriangleThrust", "line_price", "project", "thrust_of", "triangle_thrust"]
