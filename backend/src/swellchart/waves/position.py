"""Invalidation by position, soft invalidation and single-timeframe targets (spec: Targets,
invalidation and confluence).

Everything is written once for an upward pattern in the count's oriented scale (`Geometry`) and
mirrored for a downward one: `side` is the crossing side in price terms. Pure functions.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import polars as pl

from swellchart.domain import Direction, InvalidationTrigger, Pattern, PivotKind
from swellchart.settings import WaveSettings
from swellchart.waves.measure import Geometry
from swellchart.waves.model import PivotLike, WaveCount
from swellchart.waves.refs import ConfluenceRef
from swellchart.waves.rules import FLAT_MAX_B_RETRACEMENT

Side = Literal["below", "above"]
Outcome = Literal["invalidated", "superseded"]

# Soft invalidation levels (calibrate in M7): fractions of the named wave, from its end.
SOFT_W2 = 0.786  # past the accepted wave 2 band (0.5-0.786)
SOFT_W4 = 0.5  # deeper than the wave 4 band (0.236-0.382)
SOFT_ZIGZAG_B = 0.786
SOFT_FLAT_B = 1.236  # a deep expanded B

# Projections of the wave in progress (spec: Target zones, step 1).
IMPULSE_W3_RATIOS = (1.0, 1.618, 2.618)  # x wave 1, from the end of wave 2
IMPULSE_W5_RATIOS = (0.618, 1.0, 1.618)  # x wave 1, from the end of wave 4
IMPULSE_W5_FROM_03 = (0.382, 0.618)  # x (start of 1 to end of 3), from the end of wave 4
WAVE_C_RATIOS = (0.618, 1.0, 1.618)  # x wave A, from the end of wave B
IMPULSE_W2_BAND = (0.5, 0.786)
IMPULSE_W4_BAND = (0.236, 0.382)
ZIGZAG_B_BAND = (0.382, 0.786)
FLAT_B_REGULAR_MAX = 1.05
FLAT_B_EXPANDED_BAND = (1.236, 1.382)
MAX_ZONES = 3


@dataclass(frozen=True, slots=True)
class Level:
    price: float
    side: Side
    inclusive: bool  # True: touching the price crosses
    rule: str  # plain words
    outcome: Outcome
    since: datetime  # only bars with ts_open > since count (the reference pivot's bar)
    fallback: Level | None = None  # superseding levels: the superseding count's hard limit
    after_exceeding: float | None = None  # soft levels: count only after price went beyond this


@dataclass(frozen=True, slots=True)
class Projection:
    price: float
    basis: str  # "3 = 1.618 × 1", "2 = 0.5–0.786 × 1"
    end: float | None = None  # a band: its other edge


@dataclass(frozen=True, slots=True)
class Zone:
    low: float
    high: float
    basis: tuple[str, ...]
    strength: float = 1.0  # the sum of the member and confluence weights (#22)
    confluence: tuple[ConfluenceRef, ...] = ()  # open gaps and higher-timeframe targets in it


def _side(count: WaveCount) -> Side:
    """The side a wave against the pattern's direction is invalidated on."""
    return "below" if count.direction is Direction.UP else "above"


def hard_level(count: WaveCount) -> Level:
    """The price that kills the count (or supersedes it), by position (spec: Invalidation by
    position). The count's last wave is the wave in progress, or a complete one."""
    pts = count.points
    k = count.waves
    side = _side(count)
    g = Geometry.of(count)
    if not count.last_in_progress:
        p = pts[-1]
        label = count.labels[-1]
        return Level(
            p.price,
            "above" if side == "below" else "below",
            False,
            f"wave {label} extends beyond its end",
            "superseded",
            p.ts,
        )
    label = count.labels[-1]
    start = pts[k - 1]
    if count.pattern is Pattern.IMPULSE:
        if k == 1:
            return Level(
                pts[0].price, side, False, "wave 1 beyond its start", "invalidated", start.ts
            )
        if k == 2:
            return Level(
                pts[0].price,
                side,
                True,
                f"wave 2 {side} the start of wave 1",
                "invalidated",
                start.ts,
            )
        if k == 3:
            fallback = Level(
                pts[0].price,
                side,
                True,
                f"wave 2 {side} the start of wave 1",
                "invalidated",
                pts[1].ts,
            )
            return Level(
                pts[2].price,
                side,
                False,
                f"wave 3 {side} the end of wave 2",
                "superseded",
                start.ts,
                fallback,
            )
        if k == 4:
            return Level(
                pts[1].price, side, True, "wave 4 overlaps wave 1", "invalidated", start.ts
            )
        fallback = Level(
            pts[1].price, side, True, "wave 4 overlaps wave 1", "invalidated", pts[3].ts
        )
        return Level(
            pts[4].price,
            side,
            False,
            f"wave 5 {side} the end of wave 4",
            "superseded",
            start.ts,
            fallback,
        )
    if k == 1:
        return Level(
            pts[0].price, side, False, f"wave {label} beyond its start", "invalidated", start.ts
        )
    if k == 2:
        if count.pattern is Pattern.ZIGZAG:
            return Level(
                pts[0].price,
                side,
                True,
                "wave B beyond the start of wave A",
                "invalidated",
                start.ts,
            )
        price = g.price(g.y[1] - FLAT_MAX_B_RETRACEMENT * g.length(1))
        return Level(price, side, False, "wave B beyond 138.2% of wave A", "invalidated", start.ts)
    return Level(
        pts[2].price, side, False, "wave C beyond the end of wave B", "invalidated", start.ts
    )


def soft_level(count: WaveCount, settings: WaveSettings) -> Level | None:
    """Where a count that survives the hard rules becomes unlikely (spec: Soft invalidation). A
    close beyond it counts; `settings` is unused until the levels are calibrated."""
    if not count.last_in_progress:
        return None
    pts = count.points
    k = count.waves
    side = _side(count)
    g = Geometry.of(count)
    start = pts[k - 1].ts

    def level(price: float, rule: str, after: float | None = None) -> Level:
        return Level(price, side, False, rule, "invalidated", start, None, after)

    if count.pattern is Pattern.IMPULSE:
        if k == 2:
            return level(
                g.price(g.y[1] - SOFT_W2 * g.length(1)), "wave 2 deeper than 78.6% of wave 1"
            )
        if k == 3:
            rule = f"wave 3 back {_side(count)} the end of wave 1"
            return level(pts[1].price, rule, pts[1].price)
        if k == 4:
            return level(
                g.price(g.y[3] - SOFT_W4 * g.length(3)), "wave 4 deeper than 50% of wave 3"
            )
        if k == 5:
            rule = f"wave 5 back {_side(count)} the end of wave 3"
            return level(pts[3].price, rule, pts[3].price)
        return None
    if count.pattern is Pattern.ZIGZAG:
        if k == 2:
            return level(
                g.price(g.y[1] - SOFT_ZIGZAG_B * g.length(1)), "wave B deeper than 78.6% of wave A"
            )
        if k == 3:
            return level(pts[1].price, "wave C back inside wave A", pts[1].price)
        return None
    if count.pattern is Pattern.FLAT and k == 2:
        return level(
            g.price(g.y[1] - SOFT_FLAT_B * g.length(1)), "wave B deeper than 123.6% of wave A"
        )
    return None


def projections(count: WaveCount, settings: WaveSettings) -> tuple[Projection, ...]:
    """Single-timeframe projections for the wave in progress, in the count's scale."""
    if not count.last_in_progress:
        return ()
    k = count.waves
    g = Geometry.of(count)
    y = g.y
    out: list[Projection] = []

    def point(base: float, ratio: float, length: float, basis: str) -> None:
        out.append(Projection(g.price(base + ratio * length), basis))

    def band(base: float, lo: float, hi: float, length: float, basis: str) -> None:
        out.append(Projection(g.price(base - lo * length), basis, g.price(base - hi * length)))

    if count.pattern is Pattern.IMPULSE:
        if k == 2:
            band(y[1], *IMPULSE_W2_BAND, g.length(1), "2 = 0.5–0.786 × 1")
        elif k == 3:
            for r in IMPULSE_W3_RATIOS:
                point(y[2], r, g.length(1), f"3 = {r:g} × 1")
        elif k == 4:
            band(y[3], *IMPULSE_W4_BAND, g.length(3), "4 = 0.236–0.382 × 3")
        elif k == 5:
            for r in IMPULSE_W5_RATIOS:
                point(y[4], r, g.length(1), f"5 = {r:g} × 1")
            for r in IMPULSE_W5_FROM_03:
                point(y[4], r, y[3] - y[0], f"5 = {r:g} × (0→3)")
        return tuple(out)
    if k == 3:
        for r in WAVE_C_RATIOS:
            point(y[2], r, g.length(1), f"C = {r:g} × A")
    elif k == 2 and count.pattern is Pattern.ZIGZAG:
        band(y[1], *ZIGZAG_B_BAND, g.length(1), "B = 0.382–0.786 × A")
    elif k == 2:
        lo = settings.flat_min_b_retracement
        band(y[1], lo, FLAT_B_REGULAR_MAX, g.length(1), f"B = {lo:g}–{FLAT_B_REGULAR_MAX:g} × A")
        band(y[1], *FLAT_B_EXPANDED_BAND, g.length(1), "B = 1.236–1.382 × A")
    return tuple(out)


def target_zones(count: WaveCount, settings: WaveSettings) -> tuple[Zone, ...]:
    """At most three zones, nearest first from the wave's start in the wave's direction; zones
    whose near edge lies behind the start are dropped."""
    if not count.last_in_progress:
        return ()
    k = count.waves
    start = count.points[k - 1].price
    up = count.wave_direction(k) is Direction.UP
    zones: list[Zone] = []
    for p in projections(count, settings):
        lo, hi = (p.price, p.price) if p.end is None else sorted((p.price, p.end))
        near = lo if up else hi
        if (near > start) if up else (near < start):
            zones.append(Zone(lo, hi, (p.basis,)))
    zones.sort(key=lambda z: (z.low - start) if up else (start - z.high))
    return tuple(zones[:MAX_ZONES])


def targets_reached(zones: Sequence[Zone], count: WaveCount, extreme: float) -> int:
    """How many zones, nearest first, the wave in progress has reached with `extreme`."""
    if not count.last_in_progress:
        return 0
    up = count.wave_direction(count.waves) is Direction.UP
    n = 0
    for z in zones:
        reached = extreme >= z.low if up else extreme <= z.high
        if not reached:
            break
        n += 1
    return n


def crossed(level: Level, bars: pl.DataFrame, trigger: InvalidationTrigger) -> datetime | None:
    """ts_open of the first bar after `level.since` that crosses it, or None. Spike bars never
    count. Trade-through reads the low (side below) or high (above), close-beyond the close. With
    `after_exceeding`, only bars after the first one that went beyond that price count."""
    if bars.is_empty():
        return None
    below = level.side == "below"
    frame = bars.filter(pl.col("ts_open") > level.since)
    if "is_spike" in frame.columns:
        frame = frame.filter(~pl.col("is_spike").fill_null(False))
    if level.after_exceeding is not None and not frame.is_empty():
        went = (
            (pl.col("h") > level.after_exceeding)
            if below
            else (pl.col("l") < level.after_exceeding)
        )
        hits = frame.select(went.arg_true().first()).item()
        if hits is None:
            return None
        frame = frame.slice(hits + 1)
    column = "c" if trigger is InvalidationTrigger.CLOSE_BEYOND else ("l" if below else "h")
    value = pl.col(column)
    if below:
        cond = value <= level.price if level.inclusive else value < level.price
    else:
        cond = value >= level.price if level.inclusive else value > level.price
    hit = frame.filter(cond).head(1)
    if hit.is_empty():
        return None
    ts: datetime = hit["ts_open"][0]
    return ts


def soft_crossed(level: Level, bars: pl.DataFrame) -> bool:
    """Whether the soft level stands crossed as of the last bar. A level with `after_exceeding`
    (stalling in wave 3, a failing fifth) holds while price went beyond that price and the latest
    close is back past the level: a pullback inside a healthy wave does not keep it. Other levels
    hold once any close went beyond them since the wave started."""
    if level.after_exceeding is None:
        return crossed(level, bars, InvalidationTrigger.CLOSE_BEYOND) is not None
    frame = bars.filter(pl.col("ts_open") > level.since)
    if "is_spike" in frame.columns:
        frame = frame.filter(~pl.col("is_spike").fill_null(False))
    if frame.is_empty():
        return False
    below = level.side == "below"
    exceeded = frame.select(
        (
            (pl.col("h") > level.after_exceeding)
            if below
            else (pl.col("l") < level.after_exceeding)
        ).any()
    ).item()
    last = frame["c"][-1]
    return bool(exceeded) and (last < level.price if below else last > level.price)


def subwave_position(
    count: WaveCount, finer: Sequence[PivotLike], finer_provisional: PivotLike | None
) -> tuple[int, int] | None:
    """(legs so far, legs the wave's structure takes): where the wave in progress is in its own
    subdivision, from the finer level. None when the finer legs cannot be read that way."""
    if not count.last_in_progress:
        return None
    k = count.waves
    start = count.points[k - 1]
    inner = [p for p in finer if p.ts > start.ts and p.confirmed_at is not None]
    last_ts = inner[-1].ts if inner else start.ts
    if finer_provisional is not None and finer_provisional.ts > last_ts:
        inner.append(finer_provisional)
    legs: list[PivotLike] = [start]
    for p in inner:
        if p.kind is legs[-1].kind:
            if len(legs) > 1 and _more_extreme(p, legs[-1]):
                legs[-1] = p
        else:
            legs.append(p)
    n = len(legs) - 1
    size = int(count.structure(k).value)
    if 1 <= n <= size:
        return n, size
    return None


def _more_extreme(p: PivotLike, than: PivotLike) -> bool:
    return p.price > than.price if p.kind is PivotKind.HIGH else p.price < than.price


def position_text(count: WaveCount, sub: tuple[int, int] | None) -> str:
    if not count.last_in_progress:
        return f"{count.pattern.value} complete"
    text = f"wave {count.labels[-1]} in progress"
    if sub is not None:
        text += f", subwave {sub[0]} of {sub[1]}"
    return text


__all__ = [
    "Level",
    "Outcome",
    "Projection",
    "Side",
    "Zone",
    "crossed",
    "hard_level",
    "position_text",
    "projections",
    "soft_crossed",
    "soft_level",
    "subwave_position",
    "target_zones",
    "targets_reached",
]
