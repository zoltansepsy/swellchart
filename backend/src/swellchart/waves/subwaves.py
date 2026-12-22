"""Subwave check: do the finer pivots inside a wave group into the structure it needs?

Spec: Hard rules ("subwave structure must match; a penalty instead of a rejection when finer
pivots do not exist"). Which finer level checks which wave is #20's choice; the checker is given
one finer pivot sequence.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from swellchart.domain import Direction, PivotKind
from swellchart.settings import PriceScale, WaveSettings
from swellchart.waves.measure import orient, to_scale
from swellchart.waves.model import PivotLike, Structure

# Inclusive ratio bounds allow this much relative float noise (as the swings' REVERSAL_RTOL).
RULE_RTOL = 1e-9
# Spec: Invalidation by position, "Flat, in wave B": past 138.2% of A, recount as a new trend.
FLAT_MAX_B_RETRACEMENT = 1.382


class SubwaveStatus(StrEnum):
    MATCH = "match"  # the finer legs group into the required structure
    MISMATCH = "mismatch"  # enough finer legs, but no valid grouping: a hard-rule failure
    UNRESOLVED = "unresolved"  # finer pivots cannot check it: a penalty, not a rejection


@dataclass(frozen=True, slots=True)
class SubwaveCheck:
    structure: Structure
    legs: int  # finer legs inside the wave (odd, >= 1)
    status: SubwaveStatus
    points: tuple[PivotLike, ...] | None  # MATCH: the chosen subwave ends Q0..Q5 / Q0..Q3


# A fit gets the oriented scale values y[0..n] of the leg points (the wave reads upward: y[0] is
# its start low, y[n] its end high) and returns the indices of the inner subwave ends (4 for a
# five, 2 for a three) or None.
Fit = Callable[[Sequence[float], WaveSettings], tuple[int, ...] | None]


def leg_points(start: PivotLike, end: PivotLike, inner: Sequence[PivotLike]) -> list[PivotLike]:
    """Merge the finer pivots between `start` and `end` into alternating legs.

    Same-kind neighbours collapse to the more extreme one (ties keep the first); a pivot of the
    start's kind before any other never replaces the start; a trailing pivot of the end's kind is
    dropped. The result runs start ... end with an odd number of legs.
    """
    if start.kind is end.kind:
        raise ValueError("start and end of a wave must have opposite kinds")
    pts: list[PivotLike] = [start]
    for p in inner:
        if p.kind is pts[-1].kind:
            if len(pts) > 1 and _more_extreme(p, pts[-1]):
                pts[-1] = p
        else:
            pts.append(p)
    if pts[-1].kind is end.kind:
        pts.pop()
    pts.append(end)
    return pts


def _more_extreme(p: PivotLike, than: PivotLike) -> bool:
    return p.price > than.price if p.kind is PivotKind.HIGH else p.price < than.price


def impulse_five(y: Sequence[float], settings: WaveSettings) -> tuple[int, ...] | None:
    """Exact search for an impulse inside the legs: P2 above the start, wave 3 beyond wave 1, no
    overlap of wave 4 with wave 1, wave 3 not the shortest, no truncated wave 5 (P5 level with P3
    is not truncated, as at the top level)."""
    return _five(y, overlap=False)


def overlapping_five(y: Sequence[float], settings: WaveSettings) -> tuple[int, ...] | None:
    """Like `impulse_five` but wave 4 may overlap wave 1 (above the end of wave 2): a possible
    diagonal, which v1 cannot confirm. #23 adds the diagonal fits."""
    return _five(y, overlap=True)


def _five(y: Sequence[float], *, overlap: bool) -> tuple[int, ...] | None:
    n = len(y) - 1
    y0, y5 = y[0], y[n]
    for i2 in range(2, n - 2, 2):
        y2 = y[i2]
        if y2 <= y0:
            continue
        for i3 in range(i2 + 1, n - 1, 2):
            y3 = y[i3]
            if y3 <= y2 or y5 < y3:
                continue
            # The lowest wave-1 end and the highest wave-4 end loosen every other constraint.
            i1 = _pick(y, range(1, i2, 2), max(y0, y2), y3, lowest=True)
            if i1 is None:
                continue
            i4 = _pick(y, range(i3 + 1, n, 2), y2 if overlap else y[i1], min(y3, y5), lowest=False)
            if i4 is None:
                continue
            l1, l3, l5 = y[i1] - y0, y3 - y2, y5 - y[i4]
            if l3 < l1 and l3 < l5:
                continue
            return (i1, i2, i3, i4)
    return None


def _pick(y: Sequence[float], idx: range, lo: float, hi: float, *, lowest: bool) -> int | None:
    best: int | None = None
    for i in idx:
        if not lo < y[i] < hi:
            continue
        if best is None or (y[i] < y[best] if lowest else y[i] > y[best]):
            best = i
    return best


def zigzag_three(y: Sequence[float], settings: WaveSettings) -> tuple[int, ...] | None:
    """A, B, C of a zigzag: B under 100% of A, C beyond A's end."""
    n = len(y) - 1
    y0, y3 = y[0], y[n]
    for i1 in range(1, n - 1, 2):
        y1 = y[i1]
        if y1 <= y0 or y3 <= y1:
            continue
        for i2 in range(i1 + 1, n, 2):
            if y0 < y[i2] < y1:
                return (i1, i2)
    return None


def flat_three(y: Sequence[float], settings: WaveSettings) -> tuple[int, ...] | None:
    """A, B, C of a flat: B retraces the minimum to 138.2% of A; C may end short (running)."""
    n = len(y) - 1
    y0, y3 = y[0], y[n]
    min_b = settings.flat_min_b_retracement
    for i1 in range(1, n - 1, 2):
        y1 = y[i1]
        if y1 <= y0:
            continue
        for i2 in range(i1 + 1, n, 2):
            y2 = y[i2]
            if y2 >= y1 or y3 <= y2:
                continue
            b = (y1 - y2) / (y1 - y0)
            if min_b * (1 - RULE_RTOL) <= b <= FLAT_MAX_B_RETRACEMENT * (1 + RULE_RTOL):
                return (i1, i2)
    return None


FIVE_FITS: tuple[Fit, ...] = (impulse_five,)  # #23 adds diagonal fits
# A five that fits only with the overlap allowed might be a diagonal: unresolved, not rejected.
FIVE_HINTS: tuple[Fit, ...] = (overlapping_five,)
# A three of five legs or more that is no zigzag or flat might be a triangle (v1 has no fit).
THREE_HINT_MIN_LEGS = 5
THREE_FITS: tuple[Fit, ...] = (zigzag_three, flat_three)  # #23 adds triangles, combinations

_Key = tuple[datetime, float, datetime, float, Structure, PriceScale, bool]


class SubwaveChecker:
    """Checks waves against one finer pivot sequence, with a cache per wave."""

    def __init__(
        self,
        finer: Sequence[PivotLike],
        settings: WaveSettings,
        *,
        as_of: datetime | None = None,
        five_fits: tuple[Fit, ...] = FIVE_FITS,
        three_fits: tuple[Fit, ...] = THREE_FITS,
    ) -> None:
        # The finer provisional extreme is never used, nor anything confirmed after `as_of`.
        kept = [
            p
            for p in finer
            if p.confirmed_at is not None and (as_of is None or p.confirmed_at <= as_of)
        ]
        kept.sort(key=lambda p: p.ts)
        self._pivots = kept
        self._ts = [p.ts for p in kept]
        self._settings = settings
        self._as_of = as_of
        self._five = five_fits
        self._three = three_fits
        self._cache: dict[_Key, SubwaveCheck] = {}

    @classmethod
    def empty(cls, settings: WaveSettings) -> SubwaveChecker:
        """No finer level: every wave is unresolved."""
        return cls([], settings)

    @property
    def as_of(self) -> datetime | None:
        return self._as_of

    def check(
        self,
        start: PivotLike,
        end: PivotLike,
        structure: Structure,
        scale: PriceScale,
        *,
        diagonal_ok: bool = False,
    ) -> SubwaveCheck:
        """`diagonal_ok`: the wave may be a diagonal (every five except an impulse's wave 3), so a
        five that fits only with an overlap is unresolved, not rejected. #23's diagonal fits must
        use the same flag."""
        key: _Key = (start.ts, start.price, end.ts, end.price, structure, scale, diagonal_ok)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        result = self._check(start, end, structure, scale, diagonal_ok)
        self._cache[key] = result
        return result

    def _check(
        self,
        start: PivotLike,
        end: PivotLike,
        structure: Structure,
        scale: PriceScale,
        diagonal_ok: bool,
    ) -> SubwaveCheck:
        lo = bisect_right(self._ts, start.ts)
        hi = bisect_left(self._ts, end.ts)
        pts = leg_points(start, end, self._pivots[lo:hi])
        n = len(pts) - 1
        if n == 1 or (structure is Structure.FIVE and n == 3):
            # No finer pivots, or a level too coarse to show five legs: missing evidence.
            return SubwaveCheck(structure, n, SubwaveStatus.UNRESOLVED, None)
        direction = Direction.UP if end.kind is PivotKind.HIGH else Direction.DOWN
        y = [orient(to_scale(p.price, scale), direction) for p in pts]
        fits = self._five if structure is Structure.FIVE else self._three
        for fit in fits:
            idx = fit(y, self._settings)
            if idx is not None:
                chosen = (pts[0], *(pts[i] for i in idx), pts[n])
                return SubwaveCheck(structure, n, SubwaveStatus.MATCH, chosen)
        if structure is Structure.FIVE:
            if diagonal_ok and any(hint(y, self._settings) is not None for hint in FIVE_HINTS):
                return SubwaveCheck(structure, n, SubwaveStatus.UNRESOLVED, None)
        elif n >= THREE_HINT_MIN_LEGS:
            return SubwaveCheck(structure, n, SubwaveStatus.UNRESOLVED, None)
        return SubwaveCheck(structure, n, SubwaveStatus.MISMATCH, None)
