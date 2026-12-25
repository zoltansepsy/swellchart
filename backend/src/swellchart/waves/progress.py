"""Whether a count has moved on (#104): how far price took back a wave after its end, and what a
finished pattern's correction, or a wave 2 or 4 in progress, has done so far.

Legs are those of the count's own swing level (confirmed pivots and the provisional extreme), and
every length is measured in the count's scale. Pure functions.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

from swellchart.domain import Pattern, PivotKind
from swellchart.settings import PriceScale
from swellchart.swings.model import Pivot
from swellchart.waves.measure import to_scale
from swellchart.waves.model import PATTERN_STRUCTURE, PivotLike, Structure, WaveCount
from swellchart.waves.position import SOFT_ZIGZAG_B, ZIGZAG_B_BAND, legs_from
from swellchart.waves.rules import RULE_RTOL, Validation
from swellchart.waves.subwaves import SubwaveStatus

# How much of a corrective wave may be taken back before it counts as ended, and how much of the
# move against a wave may be recovered before that move counts as over.
CORRECTIVE_ALLOWANCE = SOFT_ZIGZAG_B
ENDING_LEGS = 3  # this many legs without a new extreme end a wave, whatever its size
_FIVES = (Pattern.IMPULSE, Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL)


@dataclass(frozen=True, slots=True)
class Reaction:
    """What price did after a wave's end."""

    legs: tuple[Pivot, ...]  # leg ends after the wave's end; the first runs against the wave
    extreme: Pivot  # the farthest of them against the wave (earliest on a tie)
    after: int  # legs after `extreme`
    returned: float  # the share of end -> extreme recovered at the latest leg's end


@dataclass(frozen=True, slots=True)
class Correction:
    """What follows a finished motive pattern."""

    extreme: Pivot
    a: Pivot | None = None  # ends of its waves A and B, when a bounce fits
    b: Pivot | None = None


@dataclass(frozen=True, slots=True)
class Inner:
    """Inside an impulse's wave 2 or 4 in progress."""

    fourth: tuple[Pivot, Pivot] | None  # start and end of subwave 4 of the finished wave 3
    a: Pivot | None = None
    b: Pivot | None = None


def reaction(
    end: PivotLike, pivots: Sequence[Pivot], provisional: Pivot | None, scale: PriceScale
) -> Reaction | None:
    """What price did after the wave ending at `end`; None when nothing ran against it."""
    legs = cast(list[Pivot], legs_from(end, pivots, provisional)[1:])
    against = [i for i, p in enumerate(legs) if p.kind is not end.kind]
    if not against:
        return None
    up = end.kind is PivotKind.HIGH  # the wave that ended at `end` went up
    # min and max both keep the earliest on a tie.
    i = (min if up else max)(against, key=lambda j: legs[j].price)
    extreme = legs[i]
    if not (extreme.price < end.price if up else extreme.price > end.price):
        return None
    top, bottom = to_scale(end.price, scale), to_scale(extreme.price, scale)
    latest = (to_scale(legs[-1].price, scale) - bottom) / (top - bottom)
    return Reaction(tuple(legs), extreme, len(legs) - 1 - i, max(0.0, latest))


def can_end(count: WaveCount) -> bool:
    """False for an impulse's or a diagonal's wave 3 or 5, or a zigzag's or a flat's
    wave C, that has not passed the end of wave 1, 3 or A: such a wave is still young, whatever
    price took back of it."""
    k = count.waves
    if not (
        (count.pattern in _FIVES and k in (3, 5))
        or (count.pattern in (Pattern.ZIGZAG, Pattern.FLAT) and k == 3)
    ):
        return True
    extreme, mark = count.points[-1], count.points[k - 2]
    if extreme.kind is PivotKind.HIGH:
        return extreme.price > mark.price
    return extreme.price < mark.price


def wave_ended(count: WaveCount, r: Reaction | None, share: float) -> bool:
    """Whether the wave in progress has ended: `share` of a motive wave was taken back (78.6% of
    a corrective one), or three legs went by without a new extreme, and what ran against it has
    not been recovered."""
    if r is None or not count.last_in_progress or not can_end(count):
        return False
    if _at_least(r.returned, CORRECTIVE_ALLOWANCE):
        return False
    if len(r.legs) >= ENDING_LEGS:
        return True
    start, end, extreme = (
        to_scale(p.price, count.scale) for p in (count.points[-2], count.points[-1], r.extreme)
    )
    if end == start:
        return False
    motive = count.structure(count.waves) is Structure.FIVE
    return _at_least(
        abs(end - extreme) / abs(end - start), share if motive else CORRECTIVE_ALLOWANCE
    )


def reaction_over(r: Reaction) -> bool:
    """The move against a finished pattern is done: mostly recovered, or three legs old."""
    return _at_least(r.returned, CORRECTIVE_ALLOWANCE) or r.after >= ENDING_LEGS


def find_ab(end: PivotLike, legs: Sequence[Pivot], scale: PriceScale) -> tuple[Pivot, Pivot] | None:
    """Waves A and B of a correction that starts at `end`: the latest confirmed bounce that takes
    back 38.2-78.6% of the move from `end` to the farthest point before it."""
    up = end.kind is PivotKind.HIGH
    low, high = ZIGZAG_B_BAND
    top = to_scale(end.price, scale)
    for j in range(len(legs) - 1, 0, -1):
        b = legs[j]
        if b.kind is not end.kind or b.confirmed_at is None:
            continue
        before = [p for p in legs[:j] if p.kind is not end.kind]
        if not before:
            continue
        a = (min if up else max)(before, key=lambda p: p.price)
        bottom = to_scale(a.price, scale)
        if top == bottom:
            continue
        ratio = (to_scale(b.price, scale) - bottom) / (top - bottom)
        if _at_least(ratio, low) and ratio <= high * (1 + RULE_RTOL):
            return a, b
    return None


def read_correction(count: WaveCount, r: Reaction | None) -> Correction | None:
    """The correction of a finished motive pattern; `r` is what followed its end."""
    if count.last_in_progress or PATTERN_STRUCTURE[count.pattern] is not Structure.FIVE:
        return None
    if r is None:
        return None
    ab = find_ab(count.points[-1], r.legs, count.scale)
    return Correction(r.extreme) if ab is None else Correction(r.extreme, *ab)


def read_inner(count: WaveCount, validation: Validation, r: Reaction | None) -> Inner | None:
    """What an impulse's wave 2 or 4 in progress holds; `r` is what followed the end of the wave
    before it (`points[-2]`), where this one starts."""
    k = count.waves
    if count.pattern is not Pattern.IMPULSE or not count.last_in_progress or k not in (2, 4):
        return None
    fourth = None
    check = validation.subwaves[2] if k == 4 else None
    if (
        check is not None
        and check.status is SubwaveStatus.MATCH
        and check.fit is Pattern.IMPULSE
        and check.points is not None
        and len(check.points) == 6
    ):
        fourth = cast(tuple[Pivot, Pivot], (check.points[3], check.points[4]))
    ab = None if r is None else find_ab(count.points[-2], r.legs, count.scale)
    if ab is None:
        return None if fourth is None else Inner(fourth)
    return Inner(fourth, *ab)


def _at_least(value: float, floor: float) -> bool:
    return value >= floor * (1 - RULE_RTOL)


__all__ = [
    "CORRECTIVE_ALLOWANCE",
    "ENDING_LEGS",
    "Correction",
    "Inner",
    "Reaction",
    "can_end",
    "find_ab",
    "reaction",
    "reaction_over",
    "read_correction",
    "read_inner",
    "wave_ended",
]
