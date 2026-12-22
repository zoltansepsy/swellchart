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
    FIVE = "5"  # motive: impulse; the leading diagonal's nominal structure
    THREE = "3"  # corrective: zigzag, flat, ending diagonal, triangle, combination


class FlatVariant(StrEnum):
    REGULAR = "regular"
    EXPANDED = "expanded"
    RUNNING = "running"


# Spec: Pattern catalogue, Structure column. A leading diagonal's nominal structure is 5-3-5-3-5;
# `validate` also reads its 3-3-3-3-3 variant.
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
    Pattern.LEADING_DIAGONAL: (
        ("1", Structure.FIVE),
        ("2", Structure.THREE),
        ("3", Structure.FIVE),
        ("4", Structure.THREE),
        ("5", Structure.FIVE),
    ),
    Pattern.ENDING_DIAGONAL: tuple((str(i), Structure.THREE) for i in range(1, 6)),
    Pattern.CONTRACTING_TRIANGLE: tuple((label, Structure.THREE) for label in "ABCDE"),
    Pattern.COMBINATION: tuple((label, Structure.THREE) for label in "WXYXZ"),
}

# The structure of a pattern's own waves, as the wave that holds it must have it.
PATTERN_STRUCTURE: dict[Pattern, Structure] = {
    Pattern.IMPULSE: Structure.FIVE,
    Pattern.LEADING_DIAGONAL: Structure.FIVE,
    Pattern.ENDING_DIAGONAL: Structure.FIVE,
    Pattern.ZIGZAG: Structure.THREE,
    Pattern.FLAT: Structure.THREE,
    Pattern.CONTRACTING_TRIANGLE: Structure.THREE,
    Pattern.COMBINATION: Structure.THREE,
}

# The wave counts at which a pattern may end: its last wave, and for a combination after Y (a
# double) or after Z (a triple).
COMPLETE_AT: dict[Pattern, frozenset[int]] = {
    p: frozenset({len(waves)}) for p, waves in PATTERN_WAVES.items()
}
COMPLETE_AT[Pattern.COMBINATION] = frozenset({3, 5})

_I, _LD, _ED = Pattern.IMPULSE, Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL
_ZZ, _FL, _TRI, _CMB = (
    Pattern.ZIGZAG,
    Pattern.FLAT,
    Pattern.CONTRACTING_TRIANGLE,
    Pattern.COMBINATION,
)


def _row(*patterns: Pattern) -> frozenset[Pattern]:
    return frozenset(patterns)


# What each wave (1-based, in order) of a pattern may hold (spec: Pattern catalogue, Allowed
# position). Not in v2 (spec "Later"): expanding diagonals, expanding and barrier triangles, a
# triangle as a triangle's E, a combination as an X or a triangle leg.
_WAVE_CONTENTS: dict[Pattern, tuple[frozenset[Pattern], ...]] = {
    _I: (
        _row(_I, _LD),
        _row(_ZZ, _FL, _CMB),
        _row(_I),
        _row(_ZZ, _FL, _TRI, _CMB),
        _row(_I, _ED),
    ),
    _ZZ: (_row(_I, _LD), _row(_ZZ, _FL, _TRI, _CMB), _row(_I, _ED)),
    _FL: (_row(_ZZ), _row(_ZZ, _FL, _TRI, _CMB), _row(_I, _ED)),
    _LD: (_row(_I, _ZZ), _row(_ZZ), _row(_I, _ZZ), _row(_ZZ), _row(_I, _ZZ)),
    _ED: tuple(_row(_ZZ) for _ in range(5)),
    _TRI: tuple(_row(_ZZ, _FL) for _ in range(5)),
    # W, X, Y, X, Z: a triangle may close a combination (X, Z, and Y when it is the last wave).
    _CMB: (
        _row(_ZZ, _FL),
        _row(_ZZ, _FL, _TRI),
        _row(_ZZ, _FL, _TRI),
        _row(_ZZ, _FL, _TRI),
        _row(_ZZ, _FL, _TRI),
    ),
}


def wave_contents(pattern: Pattern, wave: int, *, last: bool | None = None) -> frozenset[Pattern]:
    """The patterns wave `wave` (1-based) of `pattern` may hold. `last`: whether this wave ends
    the count (True), more waves follow (False), or unknown (None, permissive)."""
    held = _WAVE_CONTENTS[pattern][wave - 1]
    if pattern is _CMB and wave == 3 and last is False:
        return held - {_TRI}  # a triangle only closes a combination: Y before an X cannot be one
    return held


def _positions() -> dict[Pattern, frozenset[str]]:
    found: dict[Pattern, set[str]] = {p: set() for p in PATTERN_WAVES}
    for parent, waves in PATTERN_WAVES.items():
        for i, (label, _) in enumerate(waves, start=1):
            for child in wave_contents(parent, i):
                found[child].add(label)
    return {p: frozenset(labels) for p, labels in found.items()}


# Spec: Pattern catalogue, Allowed position column, as the labels of the waves that may hold each
# pattern. `wave_contents` is the authority (it knows the parent, the wave and whether it is
# last); this is its label view.
ALLOWED_POSITIONS: dict[Pattern, frozenset[str]] = _positions()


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
            raise ValueError(f"pattern {self.pattern.value} is not supported")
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
