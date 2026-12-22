"""Hand-built wave counts for the wave tests."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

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
