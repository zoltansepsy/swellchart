"""Subwave check: do the finer pivots inside a wave group into the structure it needs?

Spec: Hard rules ("subwave structure must match; a penalty instead of a rejection when finer
pivots do not exist"). Which finer level checks which wave is #20's choice; the checker is given
one finer pivot sequence. Fives group into impulses or contracting diagonals, threes into
zigzags, flats, contracting triangles or combinations (#23); what v2 cannot fit (expanding
diagonals, other triangles) stays unresolved.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from itertools import pairwise

from swellchart.domain import Direction, Pattern, PivotKind
from swellchart.settings import PriceScale, WaveSettings
from swellchart.waves.measure import orient, seconds, to_scale
from swellchart.waves.model import PivotLike, Structure

# Inclusive ratio bounds allow this much relative float noise (as the swings' REVERSAL_RTOL).
RULE_RTOL = 1e-9
# Spec: Invalidation by position, "Flat, in wave B": past 138.2% of A, recount as a new trend.
FLAT_MAX_B_RETRACEMENT = 1.382
# Spec: Triangle, each leg against the previous one.
TRIANGLE_LEG_BAND = (0.618, 0.8)
# Assumption: a combination's Y against W and Z against Y.
COMBINATION_PREFERRED = (0.618, 1.0, 1.618)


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
    # MATCH: the fit that matched (a diagonal fit reports LEADING_DIAGONAL: the position tells
    # leading from ending); None for a fit the checker cannot name (injected in tests).
    fit: Pattern | None = None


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
    diagonal, which only v2 can confirm (`diagonal_five`)."""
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


# Above this many finer legs the contracting-diagonal, triangle and combination fits give up (they
# enumerate groupings): the wave stays unresolved.
MAX_FIT_LEGS = 25

# A fit that also reads the leg times (a diagonal's lines converge in time).
TimedFit = Callable[[Sequence[float], Sequence[float], WaveSettings], tuple[int, ...] | None]


def _ends_high(y: Sequence[float], a: int, b: int) -> bool:
    """No leg point strictly between a and b rises above y[b]: b is the extreme of the group."""
    return all(y[j] <= y[b] for j in range(a + 1, b))


def _ends_low(y: Sequence[float], a: int, b: int) -> bool:
    return all(y[j] >= y[b] for j in range(a + 1, b))


def diagonal_five(
    t: Sequence[float], y: Sequence[float], settings: WaveSettings
) -> tuple[int, ...] | None:
    """Contracting diagonal: indices i1 < i2 < i3 < i4 (odd, even, odd, even) such that
    (y[0], y[i1], ..., y[i4], y[n]) meet the diagonal rules (see `rules._diagonal_rules`) and each
    group's end is the extreme of its group. The first fit in index order."""
    n = len(y) - 1
    y0, y5 = y[0], y[n]
    for i1 in range(1, n - 3, 2):
        y1 = y[i1]
        if y1 <= y0 or not _ends_high(y, 0, i1):
            continue
        for i2 in range(i1 + 1, n - 2, 2):
            y2 = y[i2]
            if not y0 < y2 < y1 or not _ends_low(y, i1, i2):
                continue
            l1, l2 = y1 - y0, y1 - y2
            for i3 in range(i2 + 1, n - 1, 2):
                y3 = y[i3]
                if y3 <= y1 or not y3 - y2 < l1 or not _ends_high(y, i2, i3):
                    continue
                for i4 in range(i3 + 1, n, 2):
                    y4 = y[i4]
                    if y4 > y1 or not y3 - y4 < l2 or not _ends_low(y, i3, i4):
                        continue
                    if not (y3 - y1) / (t[i3] - t[i1]) < (y4 - y2) / (t[i4] - t[i2]):
                        continue
                    if y5 > y3 and y5 - y4 < y3 - y2 and _ends_high(y, i4, n):
                        return (i1, i2, i3, i4)
    return None


def triangle_three(y: Sequence[float], settings: WaveSettings) -> tuple[int, ...] | None:
    """Contracting triangle A-B-C-D-E over the legs (n >= 5): four inner ends meeting the
    triangle rules (see `rules._triangle_rules`), each group's end the extreme of its group."""
    n = len(y) - 1
    y0, y5 = y[0], y[n]
    cap = FLAT_MAX_B_RETRACEMENT * (1 + RULE_RTOL)
    for i1 in range(1, n - 3, 2):
        y1 = y[i1]
        if y1 <= y0 or not _ends_high(y, 0, i1):
            continue
        for i2 in range(i1 + 1, n - 2, 2):
            y2 = y[i2]
            if y2 >= y1 or y1 - y2 > cap * (y1 - y0) or not _ends_low(y, i1, i2):
                continue
            for i3 in range(i2 + 1, n - 1, 2):
                y3 = y[i3]
                if y3 <= y2 or y3 > y1 or not _ends_high(y, i2, i3):
                    continue
                for i4 in range(i3 + 1, n, 2):
                    y4 = y[i4]
                    if y4 >= y3 or y4 < y2 or not _ends_low(y, i3, i4):
                        continue
                    if y3 >= y1 and y4 <= y2:
                        continue  # the lines would not converge
                    if y5 > y4 and y5 <= y3 and _ends_high(y, i4, n):
                        return (i1, i2, i3, i4)
    return None


def _zigzag_or_flat(y: Sequence[float], settings: WaveSettings) -> bool:
    return zigzag_three(y, settings) is not None or flat_three(y, settings) is not None


def combination_three(y: Sequence[float], settings: WaveSettings) -> tuple[int, ...] | None:
    """Double (2 inner ends: W, X; n >= 7) or, failing that, triple (4 inner ends; n >= 11) three.

    W, Y and Z are zigzags or flats of at least three legs on their slice of the legs (never a
    triangle: a combination read as a subwave does not end in one), X groups take one leg or
    more. The X rules are `rules._combination_rules`; each group's end is the extreme of its
    group."""
    n = len(y) - 1
    memo: dict[tuple[int, int], bool] = {}

    def fits(a: int, b: int) -> bool:
        got = memo.get((a, b))
        if got is None:
            got = memo[a, b] = _ends_high(y, a, b) and _zigzag_or_flat(y[a : b + 1], settings)
        return got

    def x_ends(a: int, b: int) -> bool:
        return _ends_low(y, a, b)

    y0 = y[0]
    for iw in range(3, n - 3, 2):  # double three
        if not fits(0, iw):
            continue
        for ix in range(iw + 1, n - 2, 2):
            if y[ix] > y0 and y[ix] < y[iw] and x_ends(iw, ix) and fits(ix, n):
                return (iw, ix)
    for iw in range(3, n - 7, 2):  # triple three
        if not fits(0, iw):
            continue
        for ix in range(iw + 1, n - 6, 2):
            if not (y0 < y[ix] < y[iw]) or not x_ends(iw, ix):
                continue
            for iy in range(ix + 3, n - 3, 2):
                if not fits(ix, iy):
                    continue
                for ix2 in range(iy + 1, n - 2, 2):
                    if not (y[ix] < y[ix2] <= y[iw]) or y[ix2] >= y[iy] or not x_ends(iy, ix2):
                        continue
                    if not (y[iy] > y[iw] or y[n] > y[iy]) or not fits(ix2, n):
                        continue
                    return (iw, ix, iy, ix2)
    return None


FIVE_FITS: tuple[Fit, ...] = (impulse_five,)
# A five that fits only with the overlap allowed might be a diagonal: unresolved, not rejected.
FIVE_HINTS: tuple[Fit, ...] = (overlapping_five,)
# A three of five legs or more that no fit explains (an expanding or barrier triangle, a
# triangle or combination with the family off) stays unresolved.
THREE_HINT_MIN_LEGS = 5
THREE_FITS: tuple[Fit, ...] = (zigzag_three, flat_three)
_NAMED: dict[Fit, Pattern] = {
    impulse_five: Pattern.IMPULSE,
    zigzag_three: Pattern.ZIGZAG,
    flat_three: Pattern.FLAT,
}

# Of the later checking-level pivots a wave's extreme may be followed by, how many `corrective_ends`
# fits as the real end of a triangle or combination (earliest first), and how many of the fits it
# keeps (the best by their wave ratios).
CORRECTIVE_CANDIDATES = 8
CORRECTIVE_KEPT = 2

_Key = tuple[datetime, float, datetime, float, Structure, PriceScale, bool, bool, bool]
_CorrKey = tuple[datetime, float, datetime, float, PriceScale, bool, bool]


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
        self._leg_counts: dict[tuple[datetime, float, datetime, float], int] = {}
        self._corrective: dict[_CorrKey, SubwaveCheck | None] = {}
        self._ends: dict[
            tuple[datetime, float, datetime, datetime, PriceScale, bool, bool],
            tuple[tuple[PivotLike, Pattern], ...],
        ] = {}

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
        triangle_ok: bool = False,
        combination_ok: bool = False,
    ) -> SubwaveCheck:
        """The flags say what the wave may hold (`model.wave_contents`): `diagonal_ok` a diagonal
        (so a five that fits only with an overlap, and no diagonal fit, is unresolved, not
        rejected), `triangle_ok` a contracting triangle, `combination_ok` a combination. The
        settings toggles switch the fits on or off."""
        key: _Key = (
            start.ts,
            start.price,
            end.ts,
            end.price,
            structure,
            scale,
            diagonal_ok,
            triangle_ok,
            combination_ok,
        )
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        result = self._check(start, end, structure, scale, diagonal_ok, triangle_ok, combination_ok)
        self._cache[key] = result
        return result

    def legs(self, start: PivotLike, end: PivotLike) -> int:
        """Finer legs from `start` to `end` (odd, >= 1): the size of a wave in progress, which
        `check` is not asked about."""
        key = (start.ts, start.price, end.ts, end.price)
        n = self._leg_counts.get(key)
        if n is None:
            lo = bisect_right(self._ts, start.ts)
            hi = bisect_left(self._ts, end.ts)
            n = self._leg_counts[key] = len(leg_points(start, end, self._pivots[lo:hi])) - 1
        return n

    def _legs(
        self, start: PivotLike, end: PivotLike, scale: PriceScale
    ) -> tuple[list[PivotLike], list[float]]:
        lo = bisect_right(self._ts, start.ts)
        hi = bisect_left(self._ts, end.ts)
        pts = leg_points(start, end, self._pivots[lo:hi])
        direction = Direction.UP if end.kind is PivotKind.HIGH else Direction.DOWN
        return pts, [orient(to_scale(p.price, scale), direction) for p in pts]

    def _check(
        self,
        start: PivotLike,
        end: PivotLike,
        structure: Structure,
        scale: PriceScale,
        diagonal_ok: bool,
        triangle_ok: bool,
        combination_ok: bool,
    ) -> SubwaveCheck:
        pts, y = self._legs(start, end, scale)
        n = len(pts) - 1
        if n == 1 or (structure is Structure.FIVE and n == 3):
            # No finer pivots, or a level too coarse to show five legs: missing evidence.
            return SubwaveCheck(structure, n, SubwaveStatus.UNRESOLVED, None)
        settings = self._settings

        def match(idx: tuple[int, ...], fit: Pattern | None) -> SubwaveCheck:
            chosen = (pts[0], *(pts[i] for i in idx), pts[n])
            return SubwaveCheck(structure, n, SubwaveStatus.MATCH, chosen, fit)

        fits = self._five if structure is Structure.FIVE else self._three
        for fit in fits:
            idx = fit(y, settings)
            if idx is not None:
                return match(idx, _NAMED.get(fit))
        fittable = n <= MAX_FIT_LEGS
        if structure is Structure.FIVE:
            if diagonal_ok and settings.diagonals and fittable:
                t = [seconds(p.ts) for p in pts]
                idx = diagonal_five(t, y, settings)
                if idx is not None:
                    return match(idx, Pattern.LEADING_DIAGONAL)
            if diagonal_ok and any(hint(y, settings) is not None for hint in FIVE_HINTS):
                return SubwaveCheck(structure, n, SubwaveStatus.UNRESOLVED, None)
        elif n >= THREE_HINT_MIN_LEGS:
            if triangle_ok and settings.triangles and fittable:
                idx = triangle_three(y, settings)
                if idx is not None:
                    return match(idx, Pattern.CONTRACTING_TRIANGLE)
            if combination_ok and settings.combinations and 7 <= n <= MAX_FIT_LEGS:
                idx = combination_three(y, settings)
                if idx is not None:
                    return match(idx, Pattern.COMBINATION)
            return SubwaveCheck(structure, n, SubwaveStatus.UNRESOLVED, None)
        return SubwaveCheck(structure, n, SubwaveStatus.MISMATCH, None)

    def corrective(
        self,
        start: PivotLike,
        end: PivotLike,
        scale: PriceScale,
        *,
        triangle_ok: bool,
        combination_ok: bool,
    ) -> SubwaveCheck | None:
        """MATCH with fit CONTRACTING_TRIANGLE or COMBINATION when the legs start..end fit one
        (the triangle first; both gated by the settings toggles, as in `check`), else None."""
        key: _CorrKey = (
            start.ts,
            start.price,
            end.ts,
            end.price,
            scale,
            triangle_ok,
            combination_ok,
        )
        if key in self._corrective:
            return self._corrective[key]
        found: SubwaveCheck | None = None
        settings = self._settings
        pts, y = self._legs(start, end, scale)
        n = len(pts) - 1
        if 5 <= n <= MAX_FIT_LEGS:
            idx: tuple[int, ...] | None = None
            fit: Pattern | None = None
            if triangle_ok and settings.triangles:
                idx = triangle_three(y, settings)
                fit = Pattern.CONTRACTING_TRIANGLE
            if idx is None and combination_ok and settings.combinations and n >= 7:
                idx = combination_three(y, settings)
                fit = Pattern.COMBINATION
            if idx is not None:
                chosen = (pts[0], *(pts[i] for i in idx), pts[n])
                found = SubwaveCheck(Structure.THREE, n, SubwaveStatus.MATCH, chosen, fit)
        self._corrective[key] = found
        return found

    def corrective_ends(
        self,
        start: PivotLike,
        extreme: PivotLike,
        before: datetime,
        scale: PriceScale,
        *,
        triangle_ok: bool,
        combination_ok: bool,
    ) -> tuple[tuple[PivotLike, Pattern], ...]:
        """Where a wave from `start` whose extreme is `extreme` may really end, if it is a
        triangle or a combination: checking-level pivots q of the extreme's kind with
        extreme.ts < q.ts < before, not beyond `extreme`, each the most extreme of its kind among
        the window's pivots after it (a suffix extreme). The CORRECTIVE_CANDIDATES nearest the
        extreme are fitted (later ones belong to the next wave) and the CORRECTIVE_KEPT whose
        wave ratios are closest to the guidelines' are returned, earliest first."""
        key = (start.ts, start.price, extreme.ts, before, scale, triangle_ok, combination_ok)
        hit = self._ends.get(key)
        if hit is not None:
            return hit
        lo = bisect_right(self._ts, extreme.ts)
        hi = bisect_left(self._ts, before)
        high = extreme.kind is PivotKind.HIGH
        best: float | None = None  # the most extreme price of its kind after the pivot looked at
        ends: list[PivotLike] = []
        for q in reversed(self._pivots[lo:hi]):
            if q.kind is not extreme.kind:
                continue
            beyond = q.price > extreme.price if high else q.price < extreme.price
            suffix = best is None or (q.price >= best if high else q.price <= best)
            if best is None or (q.price > best if high else q.price < best):
                best = q.price
            if not beyond and suffix:
                ends.append(q)
        fitted: list[tuple[float, int, PivotLike, Pattern]] = []
        for i, q in enumerate(list(reversed(ends))[:CORRECTIVE_CANDIDATES]):
            c = self.corrective(
                start, q, scale, triangle_ok=triangle_ok, combination_ok=combination_ok
            )
            if c is not None and c.fit is not None:
                # (a fit without its points, only from a test's checker, counts as on the mark)
                miss = 0.0 if c.points is None else _ratio_miss(c.points, c.fit, scale)
                fitted.append((miss, i, q, c.fit))
        kept = sorted(sorted(fitted, key=lambda f: f[:2])[:CORRECTIVE_KEPT], key=lambda f: f[1])
        out = [(q, fit) for _, _, q, fit in kept]
        got = tuple(out)
        self._ends[key] = got
        return got


def _ratio_miss(points: Sequence[PivotLike], fit: Pattern, scale: PriceScale) -> float:
    """How far a fitted triangle's or combination's waves are from the guideline ratios, on
    average (0: all of them on the mark)."""
    y = [to_scale(p.price, scale) for p in points]
    lengths = [abs(b - a) for a, b in pairwise(y)]
    if fit is Pattern.CONTRACTING_TRIANGLE:
        lo, hi = TRIANGLE_LEG_BAND
        misses = [max(lo - b / a, 0.0, b / a - hi) for a, b in pairwise(lengths)]
    else:
        misses = [
            min(abs(lengths[i + 2] / lengths[i] - r) for r in COMBINATION_PREFERRED)
            for i in range(0, len(lengths) - 2, 2)
        ]
    return sum(misses) / len(misses)
