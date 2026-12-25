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
from swellchart.waves.rules import FLAT_MAX_B_RETRACEMENT, RULE_RTOL
from swellchart.waves.subwaves import TRIANGLE_LEG_BAND
from swellchart.waves.thrust import TriangleThrust

Side = Literal["below", "above"]
Outcome = Literal["invalidated", "superseded"]

# Soft invalidation levels (calibrate in M7): fractions of the named wave, from its end.
SOFT_W2 = 0.786  # past the accepted wave 2 band (0.5-0.786)
SOFT_W4 = 0.5  # deeper than the wave 4 band (0.236-0.382)
SOFT_ZIGZAG_B = 0.786
SOFT_FLAT_B = 1.236  # a deep expanded B
SOFT_DIAGONAL_RETRACE = 0.81  # a diagonal's wave 2 or 4 deeper than the top of the guideline band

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
# Wave B's hard level, with the rule's own tolerance: without it float noise puts a B at exactly
# 138.2% past the level the rule let it reach.
_DEEPEST_B = FLAT_MAX_B_RETRACEMENT * (1 + RULE_RTOL)
DIAGONAL_RETRACE_BAND = (0.66, 0.81)  # waves 2 and 4 of a diagonal, as a share of the wave before
DIAGONAL_THIRD_RATIOS = (0.618, 0.786)  # waves 3 and 5 of a diagonal, as a share of wave 1 / 3
COMBINATION_X_BAND = (0.382, 0.786)  # an X against the wave before
COMBINATION_RATIOS = (0.618, 1.0, 1.618)  # Y against W, Z against Y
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


def _opposite(side: Side) -> Side:
    return "above" if side == "below" else "below"


def _diagonal_level(count: WaveCount, g: Geometry, side: Side) -> Level:
    """Leading and ending diagonals (spec: Invalidation by position). Wave 4 is killed where it
    becomes as long as wave 2 (the spec's row says the end of wave 2, but the rule "wave 4 shorter
    than wave 2" always bites first). Wave 3 or 5 growing as long as the wave before fails the
    count on the other side: it leaves silently through its rules."""
    pts, k = count.points, count.waves
    since = pts[k - 1].ts

    def start_of_1(at: datetime, inclusive: bool, label: str) -> Level:
        text = (
            f"wave {label} {side} the start of wave 1" if inclusive else "wave 1 beyond its start"
        )
        return Level(pts[0].price, side, inclusive, text, "invalidated", at)

    def w4(at: datetime) -> Level:
        price = g.price(g.y[3] - (g.y[1] - g.y[2]))
        return Level(price, side, True, "wave 4 as long as wave 2", "invalidated", at)

    if k == 1:
        return start_of_1(since, False, "1")
    if k == 2:
        return start_of_1(since, True, "2")
    if k == 3:
        return Level(
            pts[2].price,
            side,
            False,
            f"wave 3 {side} the end of wave 2",
            "superseded",
            since,
            start_of_1(pts[1].ts, True, "2"),
        )
    if k == 4:
        return w4(since)
    return Level(
        pts[4].price,
        side,
        False,
        f"wave 5 {side} the end of wave 4",
        "superseded",
        since,
        w4(pts[3].ts),
    )


def _triangle_level(count: WaveCount, g: Geometry, side: Side) -> Level:
    pts, k = count.points, count.waves
    since = pts[k - 1].ts
    opp = _opposite(side)
    if k == 1:
        return Level(pts[0].price, side, False, "wave A beyond its start", "invalidated", since)
    if k == 2:
        price = g.price(g.y[1] - _DEEPEST_B * g.length(1))
        return Level(price, side, False, "wave B beyond 138.2% of wave A", "invalidated", since)
    if k == 3:
        return Level(
            pts[1].price, opp, False, "wave C beyond the end of wave A", "invalidated", since
        )
    if k == 4:
        # Touching B's end kills only when C ended level with A: then the lines would not converge.
        return Level(
            pts[2].price,
            side,
            g.y[3] >= g.y[1],
            "wave D beyond the end of wave B",
            "invalidated",
            since,
        )
    return Level(pts[3].price, opp, False, "wave E beyond the end of wave C", "invalidated", since)


def _combination_level(count: WaveCount, side: Side) -> Level:
    pts, k = count.points, count.waves
    since = pts[k - 1].ts

    def x_of_w(at: datetime) -> Level:
        return Level(
            pts[0].price, side, True, "wave X beyond the start of wave W", "invalidated", at
        )

    def second_x(at: datetime) -> Level:
        return Level(
            pts[2].price, side, True, "wave X beyond the end of the first X", "invalidated", at
        )

    if k == 1:
        return Level(pts[0].price, side, False, "wave W beyond its start", "invalidated", since)
    if k == 2:
        return x_of_w(since)
    if k == 3:
        return Level(
            pts[2].price,
            side,
            False,
            "wave Y beyond the end of wave X",
            "superseded",
            since,
            x_of_w(pts[1].ts),
        )
    if k == 4:
        return second_x(since)
    return Level(
        pts[4].price,
        side,
        False,
        "wave Z beyond the end of the second X",
        "superseded",
        since,
        second_x(pts[3].ts),
    )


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
    if count.pattern in (Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL):
        return _diagonal_level(count, g, side)
    if count.pattern is Pattern.CONTRACTING_TRIANGLE:
        return _triangle_level(count, g, side)
    if count.pattern is Pattern.COMBINATION:
        return _combination_level(count, side)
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
        price = g.price(g.y[1] - _DEEPEST_B * g.length(1))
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
    if count.pattern in (Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL) and k in (2, 4):
        # Deeper than the guideline band's far end; no soft level when it would lie past the hard
        # one (wave 4 cannot be as long as wave 2 and as deep as 81% of a shorter wave 3).
        soft_y = g.y[k - 1] - SOFT_DIAGONAL_RETRACE * g.length(k - 1)
        hard_y = g.y[0] if k == 2 else g.y[3] - g.length(2)
        if soft_y <= hard_y:
            return None
        return level(g.price(soft_y), f"wave {k} deeper than 81% of wave {k - 1}")
    return None


# The window a v2 pattern's wave in progress must end in (oriented values, each bound with
# whether it is inclusive): the rules' limits and levels it must still reach.
Bound = tuple[float, bool]
Window = tuple[Bound | None, Bound | None]


def pattern_window(count: WaveCount, g: Geometry) -> Window | None:
    """The hard window of the wave in progress of a diagonal, triangle or combination, in the
    count's oriented scale; None when it has none (or the pattern is a v1 one)."""
    y, k = g.y, count.waves
    if count.pattern in (Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL):
        if k == 2:
            return (y[0], False), None
        if k == 3:
            return (y[1], False), (y[2] + (y[1] - y[0]), False)
        if k == 4:
            return (y[3] - (y[1] - y[2]), False), (y[1], True)
        if k == 5:
            return (y[3], False), (y[4] + (y[3] - y[2]), False)
    elif count.pattern is Pattern.CONTRACTING_TRIANGLE:
        if k == 2:
            return (y[1] - FLAT_MAX_B_RETRACEMENT * (y[1] - y[0]), True), (y[1], False)
        if k == 3:
            return (y[2], False), (y[1], True)
        if k == 4:
            return (y[2], True), (y[3], False)
        if k == 5:
            return (y[4], False), (y[3], True)
    elif count.pattern is Pattern.COMBINATION:
        if k == 2:
            return (y[0], False), (y[1], False)
        if k == 4:
            return (y[2], False), (y[1], True)
    return None


def in_window(value: float, window: Window | None) -> bool:
    if window is None:
        return True
    lo, hi = window
    if lo is not None and (value < lo[0] or (value == lo[0] and not lo[1])):
        return False
    return not (hi is not None and (value > hi[0] or (value == hi[0] and not hi[1])))


def clip_band(a: float, b: float, window: Window | None) -> tuple[float, float] | None:
    """The band a..b cut to the window (its far edge at the rule boundary), or None when nothing
    of it is inside."""
    if window is None:
        return a, b
    lo, hi = window
    low, high = min(a, b), max(a, b)
    if lo is not None and (high < lo[0] or (high == lo[0] and not lo[1])):
        return None
    if hi is not None and (low > hi[0] or (low == hi[0] and not hi[1])):
        return None

    def clamp(v: float) -> float:
        if lo is not None:
            v = max(v, lo[0])
        if hi is not None:
            v = min(v, hi[0])
        return v

    return clamp(a), clamp(b)


def projections(
    count: WaveCount, settings: WaveSettings, *, thrust: TriangleThrust | None = None
) -> tuple[Projection, ...]:
    """Single-timeframe projections for the wave in progress, in the count's scale. A diagonal's,
    triangle's or combination's are clipped to the window its rules leave (and dropped when
    nothing is left); `thrust` adds the wave after a triangle: its widest part from the B-D line
    at E's end. One that reaches zero or below (a linear scale) is dropped, a band as a whole."""
    if not count.last_in_progress:
        return ()
    k = count.waves
    g = Geometry.of(count)
    y = g.y
    out: list[Projection] = []
    window = pattern_window(count, g)

    def point(base: float, ratio: float, length: float, basis: str) -> None:
        if in_window(base + ratio * length, window):
            out.append(Projection(g.price(base + ratio * length), basis))

    def band(base: float, lo: float, hi: float, length: float, basis: str) -> None:
        cut = clip_band(base - lo * length, base - hi * length, window)
        if cut is not None:
            out.append(Projection(g.price(cut[0]), basis, g.price(cut[1])))

    def forward_band(base: float, lo: float, hi: float, length: float, basis: str) -> None:
        cut = clip_band(base + lo * length, base + hi * length, window)
        if cut is not None:
            out.append(Projection(g.price(cut[0]), basis, g.price(cut[1])))

    def add_thrust() -> None:
        # A triangle's own thrust is for the wave after it, not a target of its own wave E.
        if thrust is not None and k >= 2 and count.pattern is not Pattern.CONTRACTING_TRIANGLE:
            price = thrust.projection()
            if price is not None:
                label, before = count.labels[-1], count.labels[-2]
                out.append(Projection(price, f"{label} = 1 × widest of {before}"))

    def finish() -> tuple[Projection, ...]:
        return tuple(p for p in out if p.price > 0 and (p.end is None or p.end > 0))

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
        add_thrust()
        return finish()
    if count.pattern in (Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL):
        lo, hi = DIAGONAL_RETRACE_BAND
        if k == 2:
            band(y[1], lo, hi, g.length(1), "2 = 0.66–0.81 × 1")
        elif k == 3:
            for r in DIAGONAL_THIRD_RATIOS:
                point(y[2], r, g.length(1), f"3 = {r:g} × 1")
        elif k == 4:
            band(y[3], lo, hi, g.length(3), "4 = 0.66–0.81 × 3")
        elif k == 5:
            for r in DIAGONAL_THIRD_RATIOS:
                point(y[4], r, g.length(3), f"5 = {r:g} × 3")
        add_thrust()
        return finish()
    if count.pattern is Pattern.CONTRACTING_TRIANGLE:
        lo, hi = TRIANGLE_LEG_BAND
        before = "ABCD"
        if k in (2, 4):
            band(
                y[k - 1],
                lo,
                hi,
                g.length(k - 1),
                f"{count.labels[-1]} = 0.618–0.8 × {before[k - 2]}",
            )
        elif k in (3, 5):
            forward_band(
                y[k - 1],
                lo,
                hi,
                g.length(k - 1),
                f"{count.labels[-1]} = 0.618–0.8 × {before[k - 2]}",
            )
        add_thrust()
        return finish()
    if count.pattern is Pattern.COMBINATION:
        lo, hi = COMBINATION_X_BAND
        if k == 2:
            band(y[1], lo, hi, g.length(1), "X = 0.382–0.786 × W")
        elif k == 4:
            band(y[3], lo, hi, g.length(3), "X = 0.382–0.786 × Y")
        elif k == 3:
            for r in COMBINATION_RATIOS:
                point(y[2], r, g.length(1), f"Y = {r:g} × W")
        elif k == 5:
            for r in COMBINATION_RATIOS:
                point(y[4], r, g.length(3), f"Z = {r:g} × Y")
        add_thrust()
        return finish()
    if k == 3:
        for r in WAVE_C_RATIOS:
            point(y[2], r, g.length(1), f"C = {r:g} × A")
    elif k == 2 and count.pattern is Pattern.ZIGZAG:
        band(y[1], *ZIGZAG_B_BAND, g.length(1), "B = 0.382–0.786 × A")
    elif k == 2:
        lo = settings.flat_min_b_retracement
        band(y[1], lo, FLAT_B_REGULAR_MAX, g.length(1), f"B = {lo:g}–{FLAT_B_REGULAR_MAX:g} × A")
        band(y[1], *FLAT_B_EXPANDED_BAND, g.length(1), "B = 1.236–1.382 × A")
    add_thrust()
    return finish()


def target_zones(
    count: WaveCount, settings: WaveSettings, *, thrust: TriangleThrust | None = None
) -> tuple[Zone, ...]:
    """At most three zones, nearest first from the wave's start in the wave's direction; zones
    whose near edge lies behind the start are dropped."""
    if not count.last_in_progress:
        return ()
    k = count.waves
    start = count.points[k - 1].price
    up = count.wave_direction(k) is Direction.UP
    zones: list[Zone] = []
    for p in projections(count, settings, thrust=thrust):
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
    return zones_reached(zones, extreme, count.wave_direction(count.waves) is Direction.UP)


def zones_reached(zones: Sequence[Zone], extreme: float, up: bool) -> int:
    """How many zones, nearest first, a move running up (or down) has reached with `extreme`."""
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
    n = len(legs_from(count.points[k - 1], finer, finer_provisional)) - 1
    size = int(count.structure(k).value)
    if 1 <= n <= size:
        return n, size
    return None


def legs_from(
    start: PivotLike, pivots: Sequence[PivotLike], provisional: PivotLike | None
) -> list[PivotLike]:
    """`start` and the ends of the alternating legs after it, from the confirmed pivots and the
    provisional extreme: same-kind neighbours collapse to the more extreme one."""
    inner = [p for p in pivots if p.ts > start.ts and p.confirmed_at is not None]
    last_ts = inner[-1].ts if inner else start.ts
    if provisional is not None and provisional.ts > last_ts:
        inner.append(provisional)
    legs: list[PivotLike] = [start]
    for p in inner:
        if p.kind is legs[-1].kind:
            if len(legs) > 1 and _more_extreme(p, legs[-1]):
                legs[-1] = p
        else:
            legs.append(p)
    return legs


def _more_extreme(p: PivotLike, than: PivotLike) -> bool:
    return p.price > than.price if p.kind is PivotKind.HIGH else p.price < than.price


def position_text(
    count: WaveCount, sub: tuple[int, int] | None, *, correcting: bool = False
) -> str:
    """`correcting`: a finished motive pattern whose correction is running (#104)."""
    if not count.last_in_progress:
        text = f"{count.pattern.value.replace('_', ' ')} complete"
        return f"{text}, correction in progress" if correcting else text
    text = f"wave {count.labels[-1]} in progress"
    if sub is not None:
        text += f", subwave {sub[0]} of {sub[1]}"
    return text


__all__ = [
    "Bound",
    "Level",
    "Outcome",
    "Projection",
    "Side",
    "Window",
    "Zone",
    "clip_band",
    "crossed",
    "hard_level",
    "in_window",
    "legs_from",
    "pattern_window",
    "position_text",
    "projections",
    "soft_crossed",
    "soft_level",
    "subwave_position",
    "target_zones",
    "targets_reached",
    "zones_reached",
]
