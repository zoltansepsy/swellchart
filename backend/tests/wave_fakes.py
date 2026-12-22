"""Hand-built wave counts for the wave tests."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from itertools import combinations

from swellchart.domain import Direction, Pattern, PivotKind
from swellchart.settings import PriceScale
from swellchart.waves.model import Point, WaveCount

T0 = datetime(2025, 1, 6, tzinfo=UTC)
UP = Direction.UP
DOWN = Direction.DOWN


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
) -> tuple[Point, ...]:
    kind = first_kind(direction)
    out: list[Point] = []
    for i, price in enumerate(prices):
        ts = T0 + timedelta(days=gap_days * i)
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
) -> WaveCount:
    return WaveCount(
        pattern,
        direction,
        points(prices, direction, provisional_last=in_progress),
        scale,
        in_progress,
    )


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
