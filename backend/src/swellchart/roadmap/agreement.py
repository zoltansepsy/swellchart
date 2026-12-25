"""What the engine's stored counts say about a road map's active stage (#105). Pure.

A count's move is `next_move`: its wave in progress, or, once its pattern is complete, the
correction that follows. Its targets are the stored zones, nearest first, of which `targets_hit`
were reached. Nothing here is a probability of the road map.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from swellchart.domain import Direction, ScenarioStatus
from swellchart.roadmap.model import Stage
from swellchart.waves.position import Zone
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.trees import next_move

# agrees: the stage's direction, and the nearest target overlaps its zone. short: that direction,
# the target ends before the zone. beyond: the target starts past it. no_target: that direction,
# no target ahead. disagrees: the other direction.
Verdict = Literal["agrees", "short", "beyond", "no_target", "disagrees"]


@dataclass(frozen=True, slots=True)
class View:
    """One count against one stage."""

    snapshot: Snapshot
    move: Direction
    verdict: Verdict
    target: Zone | None  # the nearest target still ahead


@dataclass(frozen=True, slots=True)
class Agreement:
    """One timeframe's shown counts against one stage."""

    counts: int  # how many were compared
    agreeing: tuple[View, ...]  # by rank
    agreeing_likelihood: float  # the sum of their relative likelihood: a share, not a probability
    same_direction_likelihood: float  # the same for every count that moves the stage's way
    leading: View | None  # the rank 1 count, when it is not among the agreeing ones


def compared(snapshots: Sequence[Snapshot], shown: int) -> list[Snapshot]:
    """The counts the app shows: ranked within `shown` and not ended, best first."""
    ended = (ScenarioStatus.INVALIDATED, ScenarioStatus.SUPERSEDED)
    return sorted(
        (
            s
            for s in snapshots
            if s.current and s.rank is not None and s.rank <= shown and s.status not in ended
        ),
        key=lambda s: s.rank or 0,
    )


def open_targets(s: Snapshot, price: float | None) -> list[Zone]:
    """The targets not reached yet, and a reached one `price` still stands in: the engine counts
    a zone as hit as soon as price touches its near edge."""
    held = (
        [] if price is None else [z for z in s.targets[: s.targets_hit] if z.low <= price <= z.high]
    )
    return [*held, *s.targets[s.targets_hit :]]


def nearest_target(s: Snapshot, price: float | None) -> Zone | None:
    """Of the open targets, the one closest to `price` that holds it or lies ahead in the
    direction of the count's move; without a price, the first not reached."""
    open_ = open_targets(s, price)
    if price is None:
        return open_[0] if open_ else None
    up = next_move(s) is Direction.UP
    ahead = [z for z in open_ if (z.high >= price if up else z.low <= price)]
    return min(ahead, key=lambda z: max(z.low - price, price - z.high, 0.0), default=None)


def view(s: Snapshot, stage: Stage, price: float | None) -> View:
    move = next_move(s)
    target = nearest_target(s, price)
    return View(s, move, _verdict(move, target, stage), target)


def _verdict(move: Direction, target: Zone | None, stage: Stage) -> Verdict:
    if move is not stage.direction:
        return "disagrees"
    if target is None:
        return "no_target"
    under = stage.low is not None and target.high < stage.low
    over = stage.high is not None and target.low > stage.high
    if not under and not over:
        return "agrees"
    # Going up, a target under the zone stops short of it; going down, one over it does.
    return "short" if (under if move is Direction.UP else over) else "beyond"


def agreement(
    snapshots: Sequence[Snapshot], stage: Stage, price: float | None, shown: int
) -> Agreement:
    """`snapshots`: one timeframe's stored counts."""
    views = [view(s, stage, price) for s in compared(snapshots, shown)]
    agreeing = tuple(v for v in views if v.verdict == "agrees")
    leading = next((v for v in views if v.snapshot.rank == 1), None)
    return Agreement(
        counts=len(views),
        agreeing=agreeing,
        agreeing_likelihood=sum(v.snapshot.relative_confidence for v in agreeing),
        same_direction_likelihood=sum(
            v.snapshot.relative_confidence for v in views if v.move is stage.direction
        ),
        leading=None if leading is None or leading.verdict == "agrees" else leading,
    )
