"""Nesting: which count of a timeframe lies inside which wave of the next higher timeframe
(spec: Elliott Wave engine › Degrees and timeframes). Pure functions over `Node`s, which are
stored snapshots and fresh candidates seen the same way."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from swellchart.data.timeframes import DURATION, bucket_start
from swellchart.domain import Degree, Direction, Pattern, Timeframe
from swellchart.waves import notation
from swellchart.waves.model import (
    COMPLETE_AT,
    PATTERN_STRUCTURE,
    PivotLike,
    WaveCount,
    wave_contents,
)
from swellchart.waves.progress import Correction
from swellchart.waves.snapshot import Snapshot

PARENT_TIMEFRAME: dict[Timeframe, Timeframe] = {
    Timeframe.M15: Timeframe.H1,
    Timeframe.H1: Timeframe.H4,
    Timeframe.H4: Timeframe.D1,
    Timeframe.D1: Timeframe.W1,
}
CHILD_TIMEFRAME: dict[Timeframe, Timeframe] = {v: k for k, v in PARENT_TIMEFRAME.items()}
# The structure of each pattern's own waves, as the parent's wave must have it.
STRUCTURE_OF = PATTERN_STRUCTURE


@dataclass(frozen=True, slots=True)
class Node:
    """A stored snapshot or a new candidate (id None: ids come later, in reconcile)."""

    id: str | None
    timeframe: Timeframe
    degree: Degree
    count: WaveCount
    rank: int | None
    correction: Correction | None = None  # a finished pattern whose correction runs (#104)

    @classmethod
    def of_snapshot(cls, s: Snapshot) -> Node:
        return cls(s.id, s.timeframe, s.degree, s.count(), s.rank, s.correction)


@dataclass(frozen=True, slots=True)
class Fit:
    wave: int  # the parent's wave (1-based) the child lies in
    aligned: bool  # the child starts at that wave's start


def allowed_children(parent: WaveCount, wave: int) -> frozenset[Pattern]:
    """The patterns wave `wave` of the parent may hold (`model.wave_contents`: the parent, the
    wave, and whether it is the last of a count that ends there)."""
    if wave < parent.waves:
        last: bool | None = False
    else:
        last = None if parent.last_in_progress else True
    return wave_contents(parent.pattern, wave, last=last)


def in_last_wave(count: WaveCount) -> bool:
    """In progress in the last wave of a count that may end there (5, C, E, Z, or a combination's
    Y)."""
    return count.last_in_progress and count.waves in COMPLETE_AT[count.pattern]


def nest_in(child: Node, parent: Node, tick: float) -> Fit | None:
    """The wave of `parent` that `child` lies in, or None. Checked from the parent's last wave
    back, the first match wins."""
    if notation.lower_degree(parent.degree) is not child.degree:
        return None
    pc, cc = parent.count, child.count
    pts, kids = pc.points, cc.points
    for i in range(pc.waves, 0, -1):
        if cc.pattern not in allowed_children(pc, i) or cc.direction is not pc.wave_direction(i):
            continue
        start, end = pts[i - 1], pts[i]
        # The stored end of a wave in progress lags the market: it has no far bound.
        open_end = pc.last_in_progress and i == pc.waves
        if kids[0].ts < start.ts:
            continue
        if not open_end and kids[-1].ts >= end.ts + DURATION[parent.timeframe]:
            continue
        up = pc.wave_direction(i) is Direction.UP
        if not _inside(kids, start.price, None if open_end else end.price, up, tick):
            continue
        aligned = (
            abs(kids[0].price - start.price) <= tick
            and bucket_start(kids[0].ts, parent.timeframe) == start.ts
        )
        return Fit(i, aligned)
    return None


def _inside(
    kids: Sequence[PivotLike], near: float, far: float | None, up: bool, tick: float
) -> bool:
    for p in kids:
        price = p.price
        if up:
            if price < near - tick or (far is not None and price > far + tick):
                return False
        elif price > near + tick or (far is not None and price < far - tick):
            return False
    return True


def standing(parent: Node, shown: int) -> float:
    """1.0 for a parent ranked within the shown counts, else 0.5."""
    return 1.0 if parent.rank is not None and parent.rank <= shown else 0.5


def best_parent(
    child: Node, parents: Sequence[Node], tick: float, shown: int
) -> tuple[Node | None, Fit | None, float | None]:
    """(parent, fit, fit_with_parent). The value is None (the guideline is absent) when there is no
    parent at the degree above; 0.0 with no parent when none of those admits the child."""
    above = notation.higher_degree(child.degree)
    candidates = [p for p in parents if p.degree is above]
    if above is None or not candidates:
        return None, None, None
    best: tuple[tuple[float, float, str], Node, Fit] | None = None
    for p in candidates:
        fit = nest_in(child, p, tick)
        if fit is None:
            continue
        value = (1.0 if fit.aligned else 0.5) * standing(p, shown)
        key = (-value, float(p.rank) if p.rank is not None else float("inf"), p.id or "")
        if best is None or key < best[0]:
            best = (key, p, fit)
    if best is None:
        return None, None, 0.0
    return best[1], best[2], -best[0][0]


def best_child(parent: Node, children: Sequence[Node], tick: float) -> Node | None:
    """The child timeframe's best-ranked count in its last wave, inside the parent's wave in
    progress."""
    found: list[Node] = []
    for k in children:
        fit = nest_in(k, parent, tick)
        if fit is not None and fit.wave == parent.count.waves and in_last_wave(k.count):
            found.append(k)
    if not found:
        return None
    return min(found, key=lambda k: (k.rank if k.rank is not None else 1 << 30, k.id or ""))
