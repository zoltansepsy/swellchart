"""Hand-built wave counts for the wave tests."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from itertools import combinations

import polars as pl

from swellchart.domain import Direction, Pattern, PivotKind
from swellchart.settings import PriceScale, WaveSettings
from swellchart.waves.model import Point, WaveCount
from swellchart.waves.synthetic import (
    FlatShape,
    Shape,
    TriangleShape,
    ZigzagShape,
    default_child,
)

T0 = datetime(2025, 1, 6, tzinfo=UTC)
UP = Direction.UP
DOWN = Direction.DOWN
# Some families are off by default, so the tests of the engine switch every one of them on.
ALL_FAMILIES = WaveSettings(diagonals=True, triangles=True, combinations=True)


def first_kind(direction: Direction) -> PivotKind:
    return PivotKind.LOW if direction is UP else PivotKind.HIGH


def other(kind: PivotKind) -> PivotKind:
    return PivotKind.LOW if kind is PivotKind.HIGH else PivotKind.HIGH


def points(
    prices: Sequence[float],
    direction: Direction = UP,
    *,
    gap_days: float = 10,
    provisional_last: bool = False,
    hours: Sequence[float] | None = None,
) -> tuple[Point, ...]:
    """`hours`: hours after T0 of each point (default: `gap_days` apart), for counts that need
    uneven times (a diagonal's convergence)."""
    kind = first_kind(direction)
    out: list[Point] = []
    for i, price in enumerate(prices):
        ts = T0 + (timedelta(hours=hours[i]) if hours is not None else timedelta(days=gap_days * i))
        last = i == len(prices) - 1
        conf = None if (last and provisional_last) else ts + timedelta(days=1)
        out.append(Point(ts, float(price), kind, conf))
        kind = other(kind)
    return tuple(out)


def wave_count(
    pattern: Pattern,
    prices: Sequence[float],
    direction: Direction = UP,
    scale: PriceScale = "linear",
    *,
    in_progress: bool = False,
    hours: Sequence[float] | None = None,
) -> WaveCount:
    return WaveCount(
        pattern,
        direction,
        points(prices, direction, provisional_last=in_progress, hours=hours),
        scale,
        in_progress,
    )


# The four ways a hand-built (upward, linear) price list is run: up and down, linear and log.
VARIANTS: tuple[tuple[Direction, PriceScale], ...] = (
    (UP, "linear"),
    (DOWN, "linear"),
    (UP, "log"),
    (DOWN, "log"),
)


def oriented(prices: Sequence[float], direction: Direction, scale: PriceScale) -> list[float]:
    """The prices of the same pattern run the other way: linear 300 - p (exact for halves), log
    10000 / p (the reciprocal)."""
    if direction is UP:
        return [float(p) for p in prices]
    return [300 - p for p in prices] if scale == "linear" else [10000 / p for p in prices]


def finer(count: WaveCount, inner: dict[int, list[float]]) -> tuple[Point, ...]:
    """The count's points plus, for wave i, the given inner prices evenly spaced between P(i-1)
    and P(i), kinds alternating from the opposite of P(i-1)'s kind; confirmed a day after."""
    out: list[Point] = []
    for i, p in enumerate(count.points):
        out.append(Point(p.ts, p.price, p.kind, p.ts + timedelta(days=1)))
        prices = inner.get(i + 1)
        if prices and i + 1 < len(count.points):
            nxt = count.points[i + 1]
            step = (nxt.ts - p.ts) / (len(prices) + 1)
            kind = other(p.kind)
            for j, price in enumerate(prices, start=1):
                ts = p.ts + step * j
                out.append(Point(ts, float(price), kind, ts + timedelta(days=1)))
                kind = other(kind)
    return tuple(out)


def mirror_linear(count: WaveCount, c: float) -> WaveCount:
    """Prices c - p, direction flipped (kinds follow)."""
    direction = DOWN if count.direction is UP else UP
    pts = tuple(Point(p.ts, c - p.price, other(p.kind), p.confirmed_at) for p in count.points)
    return WaveCount(count.pattern, direction, pts, count.scale, count.last_in_progress)


# ---- brute-force oracles for the subwave fits (oriented legs, no cleverness) ----


def brute_five(y: Sequence[float], *, overlap: bool = False) -> bool:
    """Any impulse grouping of the legs; with `overlap`, wave 4 may overlap wave 1 (above the end
    of wave 2)."""
    n = len(y) - 1
    for i1, i2, i3, i4 in combinations(range(1, n), 4):
        if (i1 % 2, i2 % 2, i3 % 2, i4 % 2) != (1, 0, 1, 0):
            continue
        y0, y1, y2, y3, y4, y5 = y[0], y[i1], y[i2], y[i3], y[i4], y[n]
        if not (y2 > y0 and y1 > max(y0, y2) and y3 > y1 and y3 > y2):
            continue
        if not ((y4 > y2 if overlap else y4 > y1) and y4 < y3 and y5 > y4 and y5 >= y3):
            continue
        if y3 - y2 < y1 - y0 and y3 - y2 < y5 - y4:
            continue
        return True
    return False


def brute_three(y: Sequence[float], flat: bool, min_b: float = 0.9) -> bool:
    n = len(y) - 1
    for i1, i2 in combinations(range(1, n), 2):
        if i1 % 2 != 1 or i2 % 2 != 0:
            continue
        y0, y1, y2, y3 = y[0], y[i1], y[i2], y[n]
        if y1 <= y0:
            continue
        if flat:
            if y2 >= y1 or y3 <= y2:
                continue
            b = (y1 - y2) / (y1 - y0)
            if min_b * (1 - 1e-9) <= b <= 1.382 * (1 + 1e-9):
                return True
        elif y0 < y2 < y1 and y3 > y1:
            return True
    return False


# ---- brute-force oracles for the v2 fits (written from the rules, not from the fits) ----


def _extremes(y: Sequence[float], ends: Sequence[int]) -> bool:
    """Every group's end (ends[0] is the first group's end, y[0] its start) is the extreme of its
    group: the first group rises, the next falls, and so on."""
    a = 0
    for g, b in enumerate(ends):
        for j in range(a + 1, b):
            if (g % 2 == 0 and y[j] > y[b]) or (g % 2 == 1 and y[j] < y[b]):
                return False
        a = b
    return True


def diagonal_holds(t: Sequence[float], y: Sequence[float], idx: Sequence[int]) -> bool:
    """The contracting-diagonal rules on the five waves ending at idx and the last leg."""
    n = len(y) - 1
    p = [y[0], *(y[i] for i in idx), y[n]]
    ti = [t[0], *(t[i] for i in idx), t[n]]
    l1, l2, l3, l4, l5 = p[1] - p[0], p[1] - p[2], p[3] - p[2], p[3] - p[4], p[5] - p[4]
    return (
        l1 > 0
        and p[2] > p[0]
        and p[3] > p[1]
        and l3 < l1
        and p[4] <= p[1]
        and l4 < l2
        and (p[3] - p[1]) / (ti[3] - ti[1]) < (p[4] - p[2]) / (ti[4] - ti[2])
        and p[5] > p[3]
        and l5 < l3
        and l2 > 0
        and l4 > 0
        and l5 > 0
        and _extremes(y, [*idx, n])
    )


def brute_diagonal(t: Sequence[float], y: Sequence[float]) -> bool:
    n = len(y) - 1
    for idx in combinations(range(1, n), 4):
        if tuple(i % 2 for i in idx) == (1, 0, 1, 0) and diagonal_holds(t, y, idx):
            return True
    return False


def triangle_holds(y: Sequence[float], idx: Sequence[int]) -> bool:
    n = len(y) - 1
    p = [y[0], *(y[i] for i in idx), y[n]]
    a, b = p[1] - p[0], p[1] - p[2]
    return (
        a > 0
        and b > 0
        and b <= 1.382 * a * (1 + 1e-9)
        and p[3] > p[2]
        and p[3] <= p[1]
        and p[4] < p[3]
        and p[4] >= p[2]
        and not (p[3] >= p[1] and p[4] <= p[2])
        and p[5] > p[4]
        and p[5] <= p[3]
        and _extremes(y, [*idx, n])
    )


def brute_triangle(y: Sequence[float]) -> bool:
    n = len(y) - 1
    for idx in combinations(range(1, n), 4):
        if tuple(i % 2 for i in idx) == (1, 0, 1, 0) and triangle_holds(y, idx):
            return True
    return False


def _zigzag_or_flat(y: Sequence[float], min_b: float) -> bool:
    return brute_three(y, False, min_b) or brute_three(y, True, min_b)


def brute_combination(y: Sequence[float], min_b: float = 0.9) -> bool:
    """A double (W, X, Y) or triple (W, X, Y, X, Z) three over the legs."""
    n = len(y) - 1
    for iw, ix in combinations(range(1, n), 2):
        if (iw % 2, ix % 2) != (1, 0):
            continue
        if not (y[ix] > y[0] and y[ix] < y[iw]) or not _extremes(y, [iw, ix, n]):
            continue
        if _zigzag_or_flat(y[: iw + 1], min_b) and _zigzag_or_flat(y[ix:], min_b):
            return True
    for iw, ix, iy, ix2 in combinations(range(1, n), 4):
        if (iw % 2, ix % 2, iy % 2, ix2 % 2) != (1, 0, 1, 0):
            continue
        p = [y[0], y[iw], y[ix], y[iy], y[ix2], y[n]]
        if not (p[0] < p[2] < p[1] and p[2] < p[4] <= p[1] and p[4] < p[3]):
            continue
        if not (p[3] > p[1] or p[5] > p[3]) or not _extremes(y, [iw, ix, iy, ix2, n]):
            continue
        if (
            _zigzag_or_flat(y[: iw + 1], min_b)
            and _zigzag_or_flat(y[ix : iy + 1], min_b)
            and _zigzag_or_flat(y[ix2:], min_b)
        ):
            return True
    return False


# ---- child policies for the synthetic generator (a policy gets the parent pattern and wave) ----


def triangle_in_four(pattern: Pattern, wave: int) -> Shape:
    """An impulse whose wave 4 is a contracting triangle. Pair it with ImpulseShape(w4=0.236), so
    that the triangle's A end stays clear of wave 1."""
    if pattern is Pattern.IMPULSE and wave == 4:
        return TriangleShape()
    return default_child(pattern, wave)


def flat_in_y(pattern: Pattern, wave: int) -> Shape:
    """A combination whose wave Y is a flat (a double three)."""
    if pattern is Pattern.COMBINATION and wave == 3:
        return FlatShape()
    return default_child(pattern, wave)


def threes_in_diagonal(pattern: Pattern, wave: int) -> Shape:
    """A leading diagonal made of zigzags (3-3-3-3-3)."""
    if pattern is Pattern.LEADING_DIAGONAL:
        return ZigzagShape()
    return default_child(pattern, wave)


def moved_on(
    bars: pl.DataFrame, end: Point, before: Point, move: float, step: timedelta
) -> pl.DataFrame:
    """The bars up to the wave's end at `end`, then six bars against its last leg (the one from
    `before`), up to `move` of the end price: the pattern is over and price has turned."""
    kept = bars.filter(pl.col("ts_open") <= end.ts)
    last = kept.tail(1)
    target = end.price * (1 - move if end.price > before.price else 1 + move)
    previous = end.price
    rows = []
    for j in range(1, 7):
        close = end.price + (target - end.price) * j / 6
        rows.append(
            last.with_columns(
                ts_open=pl.col("ts_open") + step * j,
                o=pl.lit(previous),
                h=pl.lit(max(previous, close)),
                l=pl.lit(min(previous, close)),
                c=pl.lit(close),
            )
        )
        previous = close
    return pl.concat([kept, *(row.cast(kept.schema) for row in rows)])
