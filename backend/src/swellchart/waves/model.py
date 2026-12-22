"""The wave and pattern model: a labelled count over pivots (spec: Pattern catalogue)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from swellchart.domain import Direction, Pattern, PivotKind
from swellchart.settings import PriceScale


class PivotLike(Protocol):
    """What the engine reads from a pivot. `swellchart.swings.model.Pivot` (#12) satisfies it."""

    @property
    def ts(self) -> datetime:
        """ts_open of the bar holding the extreme (UTC)."""
        ...

    @property
    def price(self) -> float: ...

    @property
    def kind(self) -> PivotKind: ...

    @property
    def confirmed_at(self) -> datetime | None:
        """None = the provisional extreme."""
        ...


@dataclass(frozen=True, slots=True)
class Point:
    """A concrete pivot, for tests and the synthetic generator."""

    ts: datetime
    price: float
    kind: PivotKind
    confirmed_at: datetime | None = None


class Structure(StrEnum):
    FIVE = "5"  # motive: impulse (v1); diagonals from #23
    THREE = "3"  # corrective: zigzag, flat (v1); triangles, combinations from #23


class FlatVariant(StrEnum):
    REGULAR = "regular"
    EXPANDED = "expanded"
    RUNNING = "running"


# Spec: Pattern catalogue, Structure column. #23 adds its patterns.
PATTERN_WAVES: dict[Pattern, tuple[tuple[str, Structure], ...]] = {
    Pattern.IMPULSE: (
        ("1", Structure.FIVE),
        ("2", Structure.THREE),
        ("3", Structure.FIVE),
        ("4", Structure.THREE),
        ("5", Structure.FIVE),
    ),
    Pattern.ZIGZAG: (("A", Structure.FIVE), ("B", Structure.THREE), ("C", Structure.FIVE)),
    Pattern.FLAT: (("A", Structure.THREE), ("B", Structure.THREE), ("C", Structure.FIVE)),
}

# Spec: Pattern catalogue, Allowed position column (#20's grammar reads it). A parent's wave
# decides the actual structure: a motive wave takes a FIVE child, a corrective one a THREE.
ALLOWED_POSITIONS: dict[Pattern, frozenset[str]] = {
    Pattern.IMPULSE: frozenset({"1", "3", "5", "A", "C"}),
    Pattern.ZIGZAG: frozenset({"2", "4", "A", "B", "X", "W", "Y"}),
    Pattern.FLAT: frozenset({"2", "4", "B", "X", "W", "Y"}),
}


@dataclass(frozen=True, slots=True)
class WaveCount:
    """A labelled pattern: points P0 (start) ... Pk; wave i runs from P(i-1) to Pi.

    Written for an upward pattern; a downward one is its mirror. `scale` is the degree's scale
    (`settings.waves.price_scale[degree]`). With `last_in_progress`, wave k is unfinished and Pk
    is its extreme so far.
    """

    pattern: Pattern
    direction: Direction
    points: tuple[PivotLike, ...]
    scale: PriceScale
    last_in_progress: bool = False

    def __post_init__(self) -> None:
        if self.pattern not in PATTERN_WAVES:
            raise ValueError(f"pattern {self.pattern.value} is not supported until #23")
        most = len(PATTERN_WAVES[self.pattern]) + 1
        if not 2 <= len(self.points) <= most:
            raise ValueError(
                f"a {self.pattern.value} has 2 to {most} points, got {len(self.points)}"
            )
        for p in self.points:
            if not math.isfinite(p.price) or p.price <= 0:
                raise ValueError(f"price must be finite and positive, got {p.price}")
        for a, b in zip(self.points, self.points[1:], strict=False):
            if b.ts <= a.ts:
                raise ValueError("point timestamps must be strictly increasing")
        first = PivotKind.LOW if self.direction is Direction.UP else PivotKind.HIGH
        for i, p in enumerate(self.points):
            want = first if i % 2 == 0 else _opposite(first)
            if p.kind is not want:
                raise ValueError(f"point P{i} must be a {want.value}, got {p.kind.value}")
        for p in self.points[:-1]:
            if p.confirmed_at is None:
                raise ValueError("only the last point may be unconfirmed")
        if self.points[-1].confirmed_at is None and not self.last_in_progress:
            raise ValueError("an unconfirmed last point needs last_in_progress")

    @property
    def waves(self) -> int:
        return len(self.points) - 1

    @property
    def labels(self) -> tuple[str, ...]:
        return tuple(label for label, _ in PATTERN_WAVES[self.pattern][: self.waves])

    def structure(self, wave: int) -> Structure:
        """Structure of wave `wave` (1-based)."""
        return PATTERN_WAVES[self.pattern][wave - 1][1]

    def complete_waves(self) -> range:
        return range(1, self.waves + (0 if self.last_in_progress else 1))

    def wave_direction(self, wave: int) -> Direction:
        """Odd waves go with `direction`, even waves against it."""
        if wave % 2 == 1:
            return self.direction
        return Direction.DOWN if self.direction is Direction.UP else Direction.UP

    def check_as_of(self, as_of: datetime) -> None:
        """ValueError unless every point is known at `as_of` (no look-ahead)."""
        for i, p in enumerate(self.points):
            if p.ts >= as_of:
                raise ValueError(f"point P{i} is not before {as_of}")
            if p.confirmed_at is None:
                continue  # the provisional last point; __post_init__ allows it only in progress
            if p.confirmed_at > as_of:
                raise ValueError(f"point P{i} is confirmed after {as_of}")


def _opposite(kind: PivotKind) -> PivotKind:
    return PivotKind.LOW if kind is PivotKind.HIGH else PivotKind.HIGH
