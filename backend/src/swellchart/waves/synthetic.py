"""Synthetic waves: price paths built from known structures with adjustable noise (spec:
Backtesting > Tests, synthetic waves).

A shape is a set of price ratios and durations. `generate` lays one pattern out in time, optionally
subdivides each wave into a finer pattern (to any depth), and draws OHLCV bars through the finest
points so that every labelled point is the true extreme of its bar.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import accumulate, pairwise
from typing import Literal

import polars as pl

from swellchart.data.frame import conform
from swellchart.data.timeframes import DURATION, bucket_end, bucket_start
from swellchart.domain import Direction, Pattern, PivotKind, Timeframe
from swellchart.settings import PriceScale
from swellchart.waves.measure import from_scale, to_scale
from swellchart.waves.model import (
    PATTERN_STRUCTURE,
    PATTERN_WAVES,
    Point,
    Structure,
    WaveCount,
)

__all__ = [
    "ChildPolicy",
    "CombinationShape",
    "DiagonalShape",
    "FlatShape",
    "ImpulseShape",
    "Shape",
    "SyntheticSpec",
    "SyntheticWave",
    "TriangleShape",
    "ZigzagShape",
    "allocate",
    "default_child",
    "generate",
]


@dataclass(frozen=True, slots=True)
class ImpulseShape:
    """Price ratios in the path's scale (w2 of wave 1, w3 of wave 1, w4 of wave 3, w5 of wave 1);
    durations as multiples of wave 1's."""

    w2: float = 0.618
    w3: float = 1.618
    w4: float = 0.382
    w5: float = 1.0
    d2: float = 0.618
    d3: float = 1.0
    d4: float = 1.618
    d5: float = 1.0


@dataclass(frozen=True, slots=True)
class ZigzagShape:
    b: float = 0.5  # B retraces this much of A
    c: float = 1.0  # C is this multiple of A
    db: float = 0.618
    dc: float = 1.0


@dataclass(frozen=True, slots=True)
class FlatShape:
    """Regular by default. Expanded: b=1.3, c=1.618. Running: b=1.2, c=0.9."""

    b: float = 0.95
    c: float = 1.1
    db: float = 1.0
    dc: float = 1.0


@dataclass(frozen=True, slots=True)
class DiagonalShape:
    """A contracting diagonal. Ratios in the path's scale; durations as multiples of wave 1's.
    The unit points [0, 1, 0.3, 1.15, 0.589, 1.269] have the 1-3 line rising 0.1 against the 2-4
    line's 0.206, so they converge, and every diagonal rule holds under ratio_noise 0.05."""

    kind: Literal["leading", "ending"] = "leading"
    # An ending diagonal is 3-3-3-3-3 (a ValueError otherwise).
    subwaves: Literal["5-3-5-3-5", "3-3-3-3-3"] = "5-3-5-3-5"
    w2: float = 0.7  # wave 2 retraces this much of wave 1
    w3: float = 0.85  # wave 3 as a multiple of wave 1
    w4: float = 0.66  # wave 4 retraces this much of wave 3
    w5: float = 0.8  # wave 5 as a multiple of wave 3
    d2: float = 0.7
    d3: float = 0.8
    d4: float = 0.6
    d5: float = 0.6

    def __post_init__(self) -> None:
        if self.kind == "ending" and self.subwaves != "3-3-3-3-3":
            raise ValueError("an ending diagonal subdivides 3-3-3-3-3")


@dataclass(frozen=True, slots=True)
class TriangleShape:
    """A contracting triangle: each leg is this multiple of the one before. Unit points
    [0, 1, 0.3, 0.79, 0.447, 0.687]."""

    b: float = 0.7
    c: float = 0.7
    d: float = 0.7
    e: float = 0.7
    db: float = 0.8
    dc: float = 0.7
    dd: float = 0.6
    de: float = 0.5


@dataclass(frozen=True, slots=True)
class CombinationShape:
    """A double zigzag, double three or triple three (W-X-Y(-X-Z)). x and x2 retrace the leg
    before; y and z are multiples of W. Double: [0, 1, 1-x, 1-x+y]; triple adds
    [p3 - x2*y, p4 + z]. A triple three that overlaps and is no triangle: x=0.8, y=0.8, x2=0.8,
    z=0.8 gives [0, 1, .2, 1.0, .36, 1.16]."""

    kind: Literal["double_zigzag", "double_three", "triple_three"] = "double_zigzag"
    x: float = 0.5
    y: float = 1.0
    x2: float = 0.5
    z: float = 1.0
    dx: float = 0.618
    dy: float = 1.0
    dx2: float = 0.618
    dz: float = 1.0


Shape = ImpulseShape | ZigzagShape | FlatShape | DiagonalShape | TriangleShape | CombinationShape
ChildPolicy = Callable[[Pattern, int], Shape]


def default_child(pattern: Pattern, wave: int) -> Shape:
    """What a wave of `pattern` is made of: motive waves of an impulse, wave 2 a zigzag and wave 4
    a flat (alternation); a zigzag's A and C impulses, B a zigzag; a flat's A and B zigzags, C an
    impulse. A leading diagonal is 5-3-5-3-5 (the policy cannot see the variant: pass one for
    3-3-3-3-3); an ending diagonal, a triangle and a combination are made of zigzags (a double
    zigzag; pass a policy for a double three)."""
    if pattern is Pattern.LEADING_DIAGONAL:
        return ImpulseShape() if wave % 2 == 1 else ZigzagShape()
    if pattern in (Pattern.ENDING_DIAGONAL, Pattern.CONTRACTING_TRIANGLE, Pattern.COMBINATION):
        return ZigzagShape()
    if pattern is Pattern.IMPULSE:
        if wave == 2:
            return ZigzagShape()
        return FlatShape() if wave == 4 else ImpulseShape()
    if pattern is Pattern.ZIGZAG:
        return ZigzagShape() if wave == 2 else ImpulseShape()
    return ImpulseShape() if wave == 3 else ZigzagShape()


@dataclass(frozen=True, slots=True)
class SyntheticSpec:
    shape: Shape = ImpulseShape()
    direction: Direction = Direction.UP
    scale: PriceScale = "linear"
    depth: int = 2  # 1: the pattern only; 2: each wave subdivided once; ...
    start_price: float = 20_000.0
    # Wave 1 (A) as a share of start_price: linear length size * p0, log length ln(1 + size).
    size: float = 0.10
    timeframe: Timeframe = Timeframe.H4
    start: datetime = datetime(2025, 1, 6, tzinfo=UTC)  # P0's bar; must be on the timeframe grid
    bars: int = 400  # bars from P0's bar to the last point's bar
    lead_bars: int = 60  # before P0 (indicator warm-up): a leg into P0 of 0.5 x length 1
    tail_bars: int = 20  # after the end: a leg back by 0.382 x the last wave
    ratio_noise: float = 0.0  # each ratio and duration x (1 + U(-n, n)), at every level
    path_noise: float = 0.0  # bar noise as a share of the leg's per-bar step
    base_volume: float = 100.0
    seed: int = 0
    child: ChildPolicy = default_child


@dataclass(frozen=True, slots=True)
class SyntheticWave:
    spec: SyntheticSpec
    pattern: Pattern
    points: tuple[Point, ...]  # the pattern's P0..Pn
    # levels[0] = points; levels[d] = every pivot at subdivision depth d, alternating, oldest first
    levels: tuple[tuple[Point, ...], ...]
    bars: pl.DataFrame  # candle schema

    def count(self, waves: int | None = None, *, in_progress: bool = False) -> WaveCount:
        """The first `waves` waves as a count; with `in_progress` the last point is provisional."""
        n = len(self.points) - 1 if waves is None else waves
        pts = list(self.points[: n + 1])
        if in_progress:
            last = pts[-1]
            pts[-1] = Point(last.ts, last.price, last.kind, None)
        return WaveCount(
            self.pattern, self.spec.direction, tuple(pts), self.spec.scale, in_progress
        )

    def finer(self, level: int = 1) -> tuple[Point, ...]:
        if not 0 <= level < len(self.levels):
            raise ValueError(f"no level {level}: the spec's depth is {self.spec.depth}")
        return self.levels[level]


def allocate(total: int, weights: list[float]) -> list[int]:
    """Split `total` bars over waves in proportion to `weights` (largest remainder), at least one
    each."""
    n = len(weights)
    if total < n:
        raise ValueError(f"{total} bars are too few for {n} waves")
    spare = total - n
    wsum = sum(weights)
    raw = [spare * w / wsum for w in weights]
    out = [1 + math.floor(r) for r in raw]
    order = sorted(range(n), key=lambda i: (-(raw[i] - math.floor(raw[i])), i))
    for i in order[: total - sum(out)]:
        out[i] += 1
    return out


def _pattern_of(shape: Shape) -> Pattern:
    if isinstance(shape, ImpulseShape):
        return Pattern.IMPULSE
    if isinstance(shape, DiagonalShape):
        return Pattern.LEADING_DIAGONAL if shape.kind == "leading" else Pattern.ENDING_DIAGONAL
    if isinstance(shape, TriangleShape):
        return Pattern.CONTRACTING_TRIANGLE
    if isinstance(shape, CombinationShape):
        return Pattern.COMBINATION
    return Pattern.ZIGZAG if isinstance(shape, ZigzagShape) else Pattern.FLAT


def _structures(shape: Shape) -> tuple[Structure, ...]:
    """The structure each wave of the shape needs of what it is made of."""
    if isinstance(shape, DiagonalShape):
        if shape.subwaves == "5-3-5-3-5":
            return tuple(Structure.FIVE if i % 2 == 1 else Structure.THREE for i in range(1, 6))
        return (Structure.THREE,) * 5
    if isinstance(shape, CombinationShape):
        return (Structure.THREE,) * (5 if shape.kind == "triple_three" else 3)
    return tuple(structure for _, structure in PATTERN_WAVES[_pattern_of(shape)])


def _unit(shape: Shape, rng: random.Random, noise: float) -> tuple[list[float], list[float]]:
    """Oriented values of P0..Pn with wave 1 = 1, and the waves' relative durations."""

    def n(x: float) -> float:
        return x * (1 + rng.uniform(-noise, noise))

    if isinstance(shape, ImpulseShape):
        w2, w3, w4, w5 = n(shape.w2), n(shape.w3), n(shape.w4), n(shape.w5)
        d = [1.0, n(shape.d2), n(shape.d3), n(shape.d4), n(shape.d5)]
        p3 = 1 - w2 + w3
        p4 = p3 - w4 * w3
        return [0.0, 1.0, 1 - w2, p3, p4, p4 + w5], d
    if isinstance(shape, DiagonalShape):
        w2, w3, w4, w5 = n(shape.w2), n(shape.w3), n(shape.w4), n(shape.w5)
        p2 = 1 - w2
        p3 = p2 + w3
        p4 = p3 - w4 * w3
        return [0.0, 1.0, p2, p3, p4, p4 + w5 * w3], [
            1.0,
            n(shape.d2),
            n(shape.d3),
            n(shape.d4),
            n(shape.d5),
        ]
    if isinstance(shape, TriangleShape):
        legs = [1.0]
        for ratio in (shape.b, shape.c, shape.d, shape.e):
            legs.append(legs[-1] * n(ratio))
        ys = [0.0, legs[0]]
        for i, leg in enumerate(legs[1:], start=1):
            ys.append(ys[-1] + (-leg if i % 2 == 1 else leg))
        return ys, [1.0, n(shape.db), n(shape.dc), n(shape.dd), n(shape.de)]
    if isinstance(shape, CombinationShape):
        x, y = n(shape.x), n(shape.y)
        double = [0.0, 1.0, 1 - x, 1 - x + y]
        if shape.kind != "triple_three":
            return double, [1.0, n(shape.dx), n(shape.dy)]
        x2, z = n(shape.x2), n(shape.z)
        p4 = double[3] - x2 * y
        return [*double, p4, p4 + z], [
            1.0,
            n(shape.dx),
            n(shape.dy),
            n(shape.dx2),
            n(shape.dz),
        ]
    b, c = n(shape.b), n(shape.c)
    return [0.0, 1.0, 1 - b, 1 - b + c], [1.0, n(shape.db), n(shape.dc)]


_Level = list[tuple[int, float]]  # (bar index, scale value)


def _expand(
    shape: Shape,
    ys: list[float],
    bs: list[int],
    depth: int,
    child: ChildPolicy,
    rng: random.Random,
    noise: float,
) -> list[_Level]:
    levels: list[_Level] = [list(zip(bs, ys, strict=True))]
    if depth <= 1:
        return levels
    pattern = _pattern_of(shape)
    kids: list[list[_Level]] = []
    for i, structure in enumerate(_structures(shape), start=1):
        sub = child(pattern, i)
        if PATTERN_STRUCTURE[_pattern_of(sub)] is not structure:
            raise ValueError(f"wave {i} of a {pattern.value} needs {structure.value} subwaves")
        unit, durs = _unit(sub, rng, noise)
        net = unit[-1]
        if net <= 0:
            raise ValueError(f"the subwaves of wave {i} have no net move")
        span = ys[i] - ys[i - 1]
        cys = [ys[i - 1] + u / net * span for u in unit]
        cys[0], cys[-1] = ys[i - 1], ys[i]
        cbs = [bs[i - 1], *(bs[i - 1] + x for x in accumulate(allocate(bs[i] - bs[i - 1], durs)))]
        kids.append(_expand(sub, cys, cbs, depth - 1, child, rng, noise))
    for d in range(depth - 1):
        merged: _Level = []
        for w, k in enumerate(kids):
            merged.extend(k[d] if w == 0 else k[d][1:])
        levels.append(merged)
    return levels


def _volume_factor(pattern: Pattern, wave: int) -> float:
    if pattern is Pattern.IMPULSE:
        return {1: 1.0, 3: 1.5, 5: 1.0}.get(wave, 0.6)
    if pattern in (Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL):
        return {1: 1.0, 3: 1.2, 5: 0.9}.get(wave, 0.6)
    if pattern is Pattern.CONTRACTING_TRIANGLE:
        return {1: 1.0, 2: 0.85, 3: 0.7, 4: 0.6, 5: 0.5}.get(wave, 0.6)
    if pattern is Pattern.COMBINATION:
        return 1.0 if wave % 2 == 1 else 0.6
    return {1: 1.0, 2: 0.6, 3: 1.2}.get(wave, 0.6)


def generate(spec: SyntheticSpec) -> SyntheticWave:
    if spec.depth < 1:
        raise ValueError("depth must be at least 1")
    if spec.start_price <= 0 or spec.size <= 0:
        raise ValueError("start_price and size must be positive")
    if spec.lead_bars < 0 or spec.tail_bars < 0:
        raise ValueError("lead_bars and tail_bars cannot be negative")
    if bucket_start(spec.start, spec.timeframe) != spec.start:
        raise ValueError("start must be on the timeframe's grid")
    dur = DURATION[spec.timeframe]
    # Not cryptographic: seeded streams for reproducible test data.
    ratio_rng = random.Random(f"{spec.seed}:ratios")  # noqa: S311
    path_rng = random.Random(f"{spec.seed}:path")  # noqa: S311

    pattern = _pattern_of(spec.shape)
    sign = 1.0 if spec.direction is Direction.UP else -1.0
    y0 = to_scale(spec.start_price, spec.scale)
    len1 = spec.start_price * spec.size if spec.scale == "linear" else math.log(1 + spec.size)
    unit, durs = _unit(spec.shape, ratio_rng, spec.ratio_noise)
    ys = [y0 + sign * len1 * u for u in unit]
    top_bars = [
        spec.lead_bars,
        *(spec.lead_bars + x for x in accumulate(allocate(spec.bars, durs))),
    ]
    levels = _expand(spec.shape, ys, top_bars, spec.depth, spec.child, ratio_rng, spec.ratio_noise)

    n_bars = spec.lead_bars + spec.bars + spec.tail_bars + 1
    start_ts = spec.start - spec.lead_bars * dur
    ts_of = [start_ts + j * dur for j in range(n_bars)]
    last_bar = spec.lead_bars + spec.bars

    def to_points(level: _Level) -> tuple[Point, ...]:
        kind = PivotKind.LOW if spec.direction is Direction.UP else PivotKind.HIGH
        out: list[Point] = []
        for i, (bar, y) in enumerate(level):
            nxt = level[i + 1][0] if i + 1 < len(level) else last_bar + spec.tail_bars
            out.append(
                Point(
                    ts_of[bar],
                    from_scale(y, spec.scale),
                    kind,
                    bucket_end(ts_of[nxt], spec.timeframe),
                )
            )
            kind = PivotKind.HIGH if kind is PivotKind.LOW else PivotKind.LOW
        return tuple(out)

    point_levels = tuple(to_points(lv) for lv in levels)

    # Bars through the finest level's points, with a lead-in and a tail leg.
    way: _Level = list(levels[-1])
    if spec.lead_bars > 0:
        way.insert(0, (0, y0 + sign * 0.5 * len1))
    if spec.tail_bars > 0:
        y_last, y_prev = ys[-1], ys[-2]
        way.append((n_bars - 1, y_last - 0.382 * (y_last - y_prev)))
    c = [way[0][1]] * n_bars
    lo = list(c)
    hi = list(c)
    for (a, ya), (b, yb) in pairwise(way):
        lo_leg, hi_leg = min(ya, yb), max(ya, yb)
        move, n = abs(yb - ya), b - a
        # Interior bars stay strictly inside the leg's range, so each labelled point is the
        # unique extreme of its legs (a clamp at the end value would tie it and the ZigZag
        # would keep the first of the equal extremes, a few bars early).
        inner = 1e-3 * move
        sigma = spec.path_noise * move / math.sqrt(n)  # a Brownian bridge: zero at both ends
        walk = [0.0]
        for _ in range(n):
            walk.append(walk[-1] + path_rng.gauss(0.0, sigma))
        for j in range(a + 1, b + 1):
            frac = (j - a) / n
            value = ya + (yb - ya) * frac + walk[j - a] - frac * walk[n]
            c[j] = yb if j == b else min(max(value, lo_leg + inner), hi_leg - inner)
            wick = spec.path_noise * move / n * path_rng.random()
            o = c[j - 1]
            top = hi_leg if j == b else hi_leg - inner
            bottom = lo_leg if j == b else lo_leg + inner
            hi[j] = min(max(o, c[j]) + wick, top)
            lo[j] = max(min(o, c[j]) - wick, bottom)
    wave_of = [0] * n_bars
    for w in range(1, len(top_bars)):
        for j in range(top_bars[w - 1] + 1, top_bars[w] + 1):
            wave_of[j] = w
    rows = []
    for j in range(n_bars):
        o = c[j - 1] if j > 0 else c[0]
        high = max(hi[j], o, c[j])
        low = min(lo[j], o, c[j])
        m = _volume_factor(pattern, wave_of[j]) if wave_of[j] else 1.0
        vol = spec.base_volume * m * (1 + spec.path_noise * path_rng.uniform(-0.5, 0.5))
        rows.append(
            {
                "ts_open": ts_of[j],
                "o": from_scale(o, spec.scale),
                "h": from_scale(high, spec.scale),
                "l": from_scale(low, spec.scale),
                "c": from_scale(c[j], spec.scale),
                "v": vol,
            }
        )
    frame = conform(pl.DataFrame(rows))
    if (frame["l"] <= 0).any():
        raise ValueError("the path reaches a price of zero or below")
    return SyntheticWave(spec, pattern, point_levels[0], point_levels, frame)
