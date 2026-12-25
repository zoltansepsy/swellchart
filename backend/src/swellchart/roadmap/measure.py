"""What the engine's stored levels fall inside a price zone (#105). Pure.

Three sources, each named in the level's text: the unreached target zones of the shown counts, open
CME gaps, and retracements of the last confirmed swing legs. Nothing is computed beyond that.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from typing import Literal

from swellchart.data.timeframes import ORDER
from swellchart.domain import PivotKind, Timeframe
from swellchart.roadmap.agreement import open_targets
from swellchart.settings import PriceScale
from swellchart.swings.model import Pivot
from swellchart.waves import notation
from swellchart.waves.snapshot import Snapshot

RATIOS = (0.236, 0.382, 0.5, 0.618, 0.786)
LEGS = 4  # the last confirmed legs of each swing level
MAX_INSIDE = 20

Source = Literal["target", "gap", "retracement"]


@dataclass(frozen=True, slots=True)
class Found:
    """A stored level: a price, or a zone."""

    low: float
    high: float
    source: Source
    text: str


@dataclass(frozen=True, slots=True)
class Swings:
    """One swing level's confirmed pivots, oldest first."""

    timeframe: Timeframe
    scale: PriceScale
    pivots: tuple[Pivot, ...]


@dataclass(frozen=True, slots=True)
class Measurement:
    inside: tuple[Found, ...]  # nearest to the zone's middle first, in log price
    left_out: int  # inside too, beyond MAX_INSIDE
    below: Found | None  # the nearest level under the zone
    above: Found | None  # and over it


def target_levels(snapshots: Sequence[Snapshot], price: float | None) -> list[Found]:
    """The open target zones of counts (already those the app shows): not reached, or holding
    `price`."""
    out: list[Found] = []
    for s in snapshots:
        name = f"{s.pattern.value.replace('_', ' ')} {s.direction.value}"
        where = f"{s.timeframe.value} count {s.rank}, {name}"
        for z in open_targets(s, price):
            basis = "; ".join(notation.basis(b, s.degree) for b in z.basis)
            scale = " on a log scale" if s.scale == "log" else ""
            out.append(Found(z.low, z.high, "target", f"{basis}{scale} ({where})"))
    return out


def _month(at: datetime) -> str:
    return at.strftime("%b %Y")


def retracement(start: float, end: float, ratio: float, scale: PriceScale) -> float:
    """The price `ratio` of the way back from `end` to `start`, on the scale."""
    if scale == "log":
        return math.exp(math.log(end) - ratio * (math.log(end) - math.log(start)))
    return end - ratio * (end - start)


def _end(pivot: Pivot) -> str:
    return "high" if pivot.kind is PivotKind.HIGH else "low"


def leg_levels(swings: Sequence[Swings]) -> list[Found]:
    """Retracements of each level's last legs. A leg between the same prices on the same scale is
    one level on several swing levels: it names their timeframes and takes its dates from the
    finest (a weekly pivot carries its week's Monday, which can be in the month before)."""
    found: dict[tuple[float, float, float, PriceScale], tuple[str, list[str]]] = {}
    for level in sorted(swings, key=lambda s: ORDER.index(s.timeframe)):  # finest first
        pivots = level.pivots[-(LEGS + 1) :]
        for a, b in pairwise(pivots):
            if a.price <= 0 or b.price <= 0 or a.kind is b.kind:
                continue
            rise = b.kind is PivotKind.HIGH
            leg = (
                f"the {'rise' if rise else 'fall'} from the {_end(a)} of {_month(a.ts)} "
                f"to the {_end(b)} of {_month(b.ts)}"
            )
            log = " on a log scale" if level.scale == "log" else ""
            for ratio in RATIOS:
                key = (round(a.price, 6), round(b.price, 6), ratio, level.scale)
                _, names = found.setdefault(key, (f"{ratio:g} of {leg}{log}", []))
                if level.timeframe.value not in names:
                    names.insert(0, level.timeframe.value)  # coarsest first in the text
    out: list[Found] = []
    for (start, end, ratio, scale), (text, names) in found.items():
        price = retracement(start, end, ratio, scale)
        out.append(Found(price, price, "retracement", f"{text} ({' and '.join(names)} swings)"))
    return out


def measure(low: float | None, high: float | None, levels: Sequence[Found]) -> Measurement:
    """The levels in the zone low..high (one end may be open), and the nearest outside it."""
    bottom = -math.inf if low is None else low
    top = math.inf if high is None else high
    ends = [math.log(v) for v in (low, high) if v is not None]
    middle = sum(ends) / len(ends)  # in log price, as the far zones of a road map are wide
    unique = list({(f.low, f.high, f.text): f for f in levels}.values())
    inside = sorted(
        (f for f in unique if f.high >= bottom and f.low <= top),
        key=lambda f: (abs((math.log(f.low) + math.log(f.high)) / 2 - middle), f.low, f.text),
    )
    under = [f for f in unique if f.high < bottom]
    over = [f for f in unique if f.low > top]
    return Measurement(
        inside=tuple(inside[:MAX_INSIDE]),
        left_out=max(0, len(inside) - MAX_INSIDE),
        below=max(under, key=lambda f: (f.high, f.text), default=None),
        above=min(over, key=lambda f: (f.low, f.text), default=None),
    )
