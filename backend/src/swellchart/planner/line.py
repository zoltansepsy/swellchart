"""A triangle's B-D line as a plan's entry (spec: Trade planner › Setup types, "Triangle thrust").

The entry is a stop order one analysed-series tick beyond the line, at the line's value for the bar
the order waits in: its open time, so the level is known before the bar starts. D never passes B
in a contracting triangle, so the line only moves toward wave E's extreme, where the stop is.
Pure functions; analysed-series prices.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from swellchart.settings import PriceScale
from swellchart.waves.thrust import line_price, project


@dataclass(frozen=True, slots=True)
class BreakLine:
    """A triangle's B-D line as an entry; analysed-series prices."""

    scale: PriceScale
    up: bool  # the thrust's way: a long
    b_ts: datetime
    b_price: float
    d_ts: datetime
    d_price: float
    offset: float  # one analysed-series tick, positive
    widest: float  # the triangle's widest part, a length in `scale`

    def level(self, ts: datetime) -> float:
        """The entry for the bar that opens at `ts`."""
        line = line_price(self.b_ts, self.b_price, self.d_ts, self.d_price, self.scale, ts)
        return line + self.offset if self.up else line - self.offset

    def target(self, ts: datetime) -> float:
        """The widest part from the bar's level (can be zero or negative in a linear scale)."""
        return project(self.level(ts), self.widest, self.up, self.scale)

    def reached(self, high: float, low: float, ts: datetime) -> bool:
        """Whether the bar that opened at `ts` touched its own level."""
        return high >= self.level(ts) if self.up else low <= self.level(ts)


@dataclass(frozen=True, slots=True)
class MovingEntry:
    """What a plan keeps to move its entry: the line, and the costs and tick it was made with."""

    line: BreakLine
    tick: float  # the perpetual's price tick
    fee_per_side: float  # the user's costs when the plan was made: reward to risk is recomputed
    slippage: float


__all__ = ["BreakLine", "MovingEntry"]
