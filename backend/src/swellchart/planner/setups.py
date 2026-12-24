"""Setup detection: where a ranked count offers a trade (spec: Trade planner › Setup types).

Pure functions over one `Snapshot`, the finer pivot level the count's subwaves are read on, and
the analysed series' bars. Every price here is in the analysed series (spot); `plans.py` converts
them to the perpetual. Nothing is personal: the same setups serve every user.

Five setup types: wave 3 after wave 2, wave 5 after wave 4, wave C, the end of a correction (after
a zigzag, a flat or a combination) and the thrust out of a contracting triangle (from the
triangle's own count, or from one whose last complete wave is a triangle). Detectors are the
entries of `SETUP_DETECTORS`.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

import polars as pl

from swellchart.domain import Direction, EntryKind, Pattern, PivotKind, Sensitivity, SetupType, Side
from swellchart.planner.line import BreakLine
from swellchart.settings import PriceScale, WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.lifecycle import TERMINAL
from swellchart.waves.measure import Geometry, from_scale, orient, to_scale
from swellchart.waves.model import PivotLike, WaveCount
from swellchart.waves.position import (
    COMBINATION_RATIOS,
    FLAT_B_EXPANDED_BAND,
    FLAT_B_REGULAR_MAX,
    IMPULSE_W2_BAND,
    IMPULSE_W3_RATIOS,
    IMPULSE_W4_BAND,
    IMPULSE_W5_FROM_03,
    IMPULSE_W5_RATIOS,
    WAVE_C_RATIOS,
    ZIGZAG_B_BAND,
    Zone,
)
from swellchart.waves.search import count_thrust
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.subwaves import SubwaveChecker
from swellchart.waves.targets import Member, cluster_targets, cluster_width

W2_BAND = IMPULSE_W2_BAND  # spec: "Wave 2 inside its 0.5–0.786 zone"
W4_BAND = IMPULSE_W4_BAND  # spec: "Wave 4 at 0.236–0.382"
# The limit entry inside the band (a decision, see docs/decisions.md).
LIMIT_RETRACEMENT = {2: 0.618, 4: 0.382}
# The next finer pivot level, which a wave's own subwaves are read on.
FINER = {Sensitivity.COARSE: Sensitivity.MEDIUM, Sensitivity.MEDIUM: Sensitivity.FINE}
_TOL = 1e-9  # band edges are inclusive, within this relative tolerance


@dataclass(frozen=True, slots=True)
class Setup:
    scenario: Snapshot
    setup_type: SetupType
    side: Side
    entry_kind: EntryKind
    entry: float  # analysed-series price
    entry_zone: tuple[float, float] | None  # limit setups: the band's prices, low first
    entry_rule: str
    stop_level: float  # the level the stop goes beyond (the invalidation), analysed-series price
    stop_rule: str  # "start of wave 1", ...
    targets: tuple[Zone, ...]  # analysed-series prices, nearest first
    # Wave 3 and 5 limits: the wave the order waits in (2 or 4). None for an end of a correction.
    entry_wave: int | None
    traded_wave: int | None  # 3, 5, or 3 for C; None for an end of correction
    # The triangle thrust only: the entry and the target move along it (`entry` is the level of
    # the bar that opens when the setup is detected).
    line: BreakLine | None = None


# One count's one way into one trade: its scenario id, setup type and entry kind.
SetupKey = tuple[str, SetupType, EntryKind]


def setup_key(s: Setup) -> SetupKey:
    return s.scenario.id, s.setup_type, s.entry_kind


@dataclass(frozen=True, slots=True)
class SetupInput:
    """What a detector reads. `y` is the count's oriented scale with the wave in progress's end
    replaced by its live extreme."""

    s: Snapshot
    count: WaveCount
    geometry: Geometry
    y: tuple[float, ...]
    finer: tuple[Pivot, ...]
    finer_provisional: Pivot | None
    last_close: float
    atr: float | None
    tick: float
    settings: WaveSettings
    bars: pl.DataFrame | None = None
    as_of: datetime | None = None  # the close the setups are detected at

    def length(self, wave: int) -> float:
        return abs(self.y[wave] - self.y[wave - 1])

    def price(self, y: float) -> float:
        return self.geometry.price(y)


def eligible(s: Snapshot, shown: int) -> bool:
    """A current, ranked, not ended count among the shown ones."""
    return s.current and s.rank is not None and s.rank <= shown and s.status not in TERMINAL


def _more_extreme(p: PivotLike, than: PivotLike) -> bool:
    return p.price > than.price if p.kind is PivotKind.HIGH else p.price < than.price


def lower_legs(
    start: PivotLike, finer: Sequence[PivotLike], provisional: PivotLike | None
) -> list[PivotLike]:
    """The lower-degree legs after `start`, as `waves.position.subwave_position` reads them:
    confirmed finer pivots after `start`, then the provisional one if it is newer, with pivots of
    one kind merged into the more extreme. `legs[0]` is `start`; leg i ends at `legs[i]`."""
    inner = [p for p in finer if p.ts > start.ts and p.confirmed_at is not None]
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


def wave_extreme(s: Snapshot, bars: pl.DataFrame) -> float:
    """The live end of the wave in progress: the stored provisional end, or a more extreme price
    of the non-spike bars since the wave began (the stored end is stale in tracked runs)."""
    if not s.in_progress:
        return s.points[-1].price
    count = s.count()
    down = count.wave_direction(count.waves) is Direction.DOWN
    stored = s.points[-1].price
    rows = bars.filter(pl.col("ts_open") > s.points[-2].ts)
    if "is_spike" in rows.columns:
        rows = rows.filter(~pl.col("is_spike").fill_null(False))
    if rows.is_empty():
        return stored
    if down:
        return min(stored, float(rows["l"].min()))  # type: ignore[arg-type]
    return max(stored, float(rows["h"].max()))  # type: ignore[arg-type]


def _in_band(r: float, band: tuple[float, float]) -> bool:
    return band[0] * (1 - _TOL) <= r <= band[1] * (1 + _TOL)


def _beyond(a: float, b: float, up: bool) -> bool:
    """`a` lies further in the trade's direction than `b`."""
    return a > b if up else a < b


# Member builders ------------------------------------------------------------------------------


def wave3_members(g: Geometry, entry_y: float) -> list[Member]:
    """Wave 3 projections from an entry inside wave 2: r × wave 1."""
    return [
        Member(g.price(entry_y + r * g.length(1)), 1.0, f"3 = {r:g} × 1", "own")
        for r in IMPULSE_W3_RATIOS
    ]


def wave5_members(g: Geometry, entry_y: float) -> list[Member]:
    """Wave 5 projections from an entry inside wave 4: r × wave 1, and r × (0→3)."""
    out = [
        Member(g.price(entry_y + r * g.length(1)), 1.0, f"5 = {r:g} × 1", "own")
        for r in IMPULSE_W5_RATIOS
    ]
    out += [
        Member(g.price(entry_y + r * (g.y[3] - g.y[0])), 1.0, f"5 = {r:g} × (0→3)", "own")
        for r in IMPULSE_W5_FROM_03
    ]
    return out


def new_trend_members(
    start: float, first_end: float, base: float, scale: PriceScale, up: bool
) -> list[Member]:
    """Wave 3 projections of a new trend whose lower-degree wave 1 ran `start` → `first_end`,
    from the end of its lower-degree wave 2 (`base`), in the count's scale."""
    sign = 1.0 if up else -1.0
    ys, yf, yb = (to_scale(p, scale) for p in (start, first_end, base))
    length = abs(yf - ys)
    return [
        Member(
            from_scale(yb + sign * r * length, scale),
            1.0,
            f"3 = {r:g} × 1 (new trend)",
            "own",
        )
        for r in IMPULSE_W3_RATIOS
    ]


# Detectors ------------------------------------------------------------------------------------


def _side(up: bool) -> Side:
    return Side.LONG if up else Side.SHORT


def _stop_entry(
    inp: SetupInput, start: PivotLike, up: bool
) -> tuple[float, list[PivotLike]] | None:
    """The lower-degree entry rule shared by four setups: a stop order one tick beyond the end of
    the first lower-degree wave after `start`, while the structure is intact and the order is not
    yet triggered. Returns the entry and the legs."""
    legs = lower_legs(start, inp.finer, inp.finer_provisional)
    n = len(legs) - 1
    if n < 2 or n > 3:
        return None
    if n == 3 and _beyond(legs[3].price, legs[1].price, up):
        return None
    if not _beyond(legs[2].price, start.price, up):
        return None
    entry = legs[1].price + inp.tick if up else legs[1].price - inp.tick
    if (inp.last_close >= entry) if up else (inp.last_close <= entry):
        return None
    return entry, legs


def _zones_beyond(zones: Sequence[Zone], entry: float, up: bool) -> tuple[Zone, ...]:
    # z.low > 0: snapshots stored before 0.4.1 can hold zones at or below zero.
    return tuple(z for z in zones if z.low > 0 and (z.low > entry if up else z.high < entry))


def _limit(
    inp: SetupInput,
    setup_type: SetupType,
    wave: int,
    band: tuple[float, float],
    stop_level: float,
    stop_rule: str,
    members: Callable[[Geometry, float], list[Member]],
    traded_wave: int,
) -> Setup | None:
    """A limit inside wave 2 or 4 (`wave`), at `LIMIT_RETRACEMENT[wave]` of the wave before it."""
    count = inp.count
    up = count.direction is Direction.UP
    if inp.s.wave != wave:
        return None
    prior = inp.length(wave - 1)
    if prior <= 0 or not _in_band(inp.length(wave) / prior, band):
        return None
    base = inp.y[wave - 1]
    entry_y = base - LIMIT_RETRACEMENT[wave] * prior
    entry = inp.price(entry_y)
    zone_prices = sorted(inp.price(base - f * prior) for f in band)
    zone = (zone_prices[0], zone_prices[1])
    if wave == 4 and not (
        _beyond(entry, inp.s.points[1].price, up)
        and _beyond(inp.y[4], inp.y[1], True)  # live end: wave 4 may not overlap wave 1
    ):
        return None
    clustered = cluster_targets(
        members(inp.geometry, entry_y),
        (),
        start=entry,
        up=up,
        atr=inp.atr,
        settings=inp.settings,
    )
    verb = "Buy" if up else "Sell"
    rule = (
        f"{verb} limit at the {LIMIT_RETRACEMENT[wave]:g} retracement of wave {wave - 1} "
        f"(zone {band[0]:g}–{band[1]:g})"
    )
    return Setup(
        inp.s,
        setup_type,
        _side(up),
        EntryKind.LIMIT,
        entry,
        zone,
        rule,
        stop_level,
        stop_rule,
        clustered,
        wave,
        traded_wave,
    )


def _stop(
    inp: SetupInput,
    setup_type: SetupType,
    up: bool,
    start: PivotLike,
    stop_level: float,
    stop_rule: str,
    where: str,
    traded_wave: int | None,
    members: Callable[[float, list[PivotLike]], list[Member]] | None = None,
) -> Setup | None:
    found = _stop_entry(inp, start, up)
    if found is None:
        return None
    entry, legs = found
    if members is None:
        targets = _zones_beyond(inp.s.targets, entry, up)
    else:
        targets = cluster_targets(
            members(entry, legs), (), start=entry, up=up, atr=inp.atr, settings=inp.settings
        )
    verb = "Buy stop above the high" if up else "Sell stop below the low"
    return Setup(
        inp.s,
        setup_type,
        _side(up),
        EntryKind.STOP,
        entry,
        None,
        f"{verb} of {where}",
        stop_level,
        stop_rule,
        targets,
        None,
        traded_wave,
    )


def _wave_3_limit(inp: SetupInput) -> Setup | None:
    if inp.count.pattern is not Pattern.IMPULSE:
        return None
    p0 = inp.s.points[0].price
    return _limit(
        inp, SetupType.WAVE_3, 2, W2_BAND, p0, "start of wave 1", wave3_members, traded_wave=3
    )


def _wave_3_stop(inp: SetupInput) -> Setup | None:
    s, count = inp.s, inp.count
    if count.pattern is not Pattern.IMPULSE or s.wave != 3:
        return None
    if not _in_band(inp.length(2) / inp.length(1), W2_BAND):
        return None
    return _stop(
        inp,
        SetupType.WAVE_3,
        count.direction is Direction.UP,
        s.points[2],
        s.points[0].price,
        "start of wave 1",
        "lower-degree wave 1 of wave 3",
        3,
    )


def _wave_5_limit(inp: SetupInput) -> Setup | None:
    if inp.count.pattern is not Pattern.IMPULSE:
        return None
    p1 = inp.s.points[1].price
    return _limit(
        inp, SetupType.WAVE_5, 4, W4_BAND, p1, "end of wave 1", wave5_members, traded_wave=5
    )


def _wave_5_stop(inp: SetupInput) -> Setup | None:
    s, count = inp.s, inp.count
    if count.pattern is not Pattern.IMPULSE or s.wave != 5:
        return None
    up = count.direction is Direction.UP
    if not _in_band(inp.length(4) / inp.length(3), W4_BAND):
        return None
    if not _beyond(s.points[4].price, s.points[1].price, up):
        return None
    return _stop(
        inp,
        SetupType.WAVE_5,
        up,
        s.points[4],
        s.points[1].price,
        "end of wave 1",
        "lower-degree wave 1 of wave 5",
        5,
    )


def _b_ok(inp: SetupInput) -> bool:
    r = inp.length(2) / inp.length(1)
    if inp.count.pattern is Pattern.ZIGZAG:
        return _in_band(r, ZIGZAG_B_BAND)
    low = inp.settings.flat_min_b_retracement
    return _in_band(r, (low, FLAT_B_REGULAR_MAX)) or _in_band(r, FLAT_B_EXPANDED_BAND)


def _wave_c_stop(inp: SetupInput) -> Setup | None:
    s, count = inp.s, inp.count
    if count.pattern not in (Pattern.ZIGZAG, Pattern.FLAT) or s.wave != 3:
        return None
    if not _b_ok(inp):
        return None
    return _stop(
        inp,
        SetupType.WAVE_C,
        count.direction is Direction.UP,
        s.points[2],
        s.points[2].price,
        "end of wave B",
        "lower-degree wave 1 of wave C",
        3,
    )


def _last_leg_hit(inp: SetupInput) -> bool:
    """The last leg ended within a cluster width of a projection of the one before: C from the end
    of B against A, and in a combination Y against W or Z against Y."""
    n = len(inp.s.points) - 1
    combination = inp.count.pattern is Pattern.COMBINATION
    last = inp.s.points[n].price
    for r in COMBINATION_RATIOS if combination else WAVE_C_RATIOS:
        level = inp.price(inp.y[n - 1] + r * inp.length(n - 2))
        if level > 0 and abs(last - level) <= cluster_width(level, inp.atr, inp.settings) * (
            1 + _TOL
        ):
            return True
    return False


def _corrected(inp: SetupInput) -> tuple[PivotLike, bool, float] | None:
    """A correction whose last leg ended at a projection: its end, whether the new trend runs up,
    and the level the stop goes beyond."""
    s, count = inp.s, inp.count
    if s.wave is not None:
        return None
    if count.pattern is Pattern.COMBINATION:
        complete = len(s.points) in (4, 6)  # after Y or after Z
    else:
        complete = count.pattern in (Pattern.ZIGZAG, Pattern.FLAT) and len(s.points) == 4
    if not complete or not _last_leg_hit(inp):
        return None
    up = count.direction is Direction.DOWN  # the new trend runs against the correction
    end = s.points[-1]
    stop_level = end.price
    if count.pattern is Pattern.COMBINATION:  # a sideways Y can end short of W
        prices = [p.price for p in s.points]
        stop_level = min(prices) if up else max(prices)
    return end, up, stop_level


def _end_of_correction_limit(inp: SetupInput) -> Setup | None:
    """A limit inside lower-degree wave 2 of the new trend, as wave 3 has one inside wave 2. The
    stop order beyond lower-degree wave 1 risks more than its first target pays."""
    found = _corrected(inp)
    if found is None:
        return None
    end, up, stop_level = found
    legs = lower_legs(end, inp.finer, inp.finer_provisional)
    if len(legs) != 3 or not _beyond(legs[1].price, end.price, up):
        return None
    scale = inp.count.scale
    y0, y1, y2 = (to_scale(p.price, scale) for p in legs)
    length = y1 - y0  # signed
    if not _in_band((y1 - y2) / length, W2_BAND):
        return None
    entry = from_scale(y1 - LIMIT_RETRACEMENT[2] * length, scale)
    low, high = sorted(from_scale(y1 - f * length, scale) for f in W2_BAND)
    targets = cluster_targets(
        new_trend_members(end.price, legs[1].price, entry, scale, up),
        (),
        start=entry,
        up=up,
        atr=inp.atr,
        settings=inp.settings,
    )
    verb = "Buy" if up else "Sell"
    return Setup(
        inp.s,
        SetupType.END_OF_CORRECTION,
        _side(up),
        EntryKind.LIMIT,
        entry,
        (low, high),
        f"{verb} limit at the {LIMIT_RETRACEMENT[2]:g} retracement of lower-degree wave 1 after "
        f"the correction (zone {W2_BAND[0]:g}–{W2_BAND[1]:g})",
        stop_level,
        "extreme of the correction",
        targets,
        None,
        None,
    )


def _end_of_correction(inp: SetupInput) -> Setup | None:
    found = _corrected(inp)
    if found is None:
        return None
    end, up, stop_level = found
    count = inp.count

    def members(entry: float, legs: list[PivotLike]) -> list[Member]:
        return new_trend_members(end.price, legs[1].price, legs[2].price, count.scale, up)

    return _stop(
        inp,
        SetupType.END_OF_CORRECTION,
        up,
        end,
        stop_level,
        "extreme of the correction",
        "lower-degree wave 1 after the correction",
        None,
        members,
    )


def _thrust_bars(bars: pl.DataFrame, after: datetime, before: datetime) -> pl.DataFrame:
    """The non-spike bars that opened after `after` and before `before`."""
    rows = bars.filter((pl.col("ts_open") > after) & (pl.col("ts_open") < before))
    if "is_spike" in rows.columns:
        rows = rows.filter(~pl.col("is_spike").fill_null(False))
    return rows


def _triangle_thrust(inp: SetupInput) -> Setup | None:
    """A stop order on the B-D line once wave E of a contracting triangle is a confirmed pivot:
    of the triangle's own complete count, or of the triangle the last complete wave is made of."""
    s, count = inp.s, inp.count
    own = count.pattern is Pattern.CONTRACTING_TRIANGLE
    if inp.as_of is None or inp.bars is None or own == s.in_progress:
        return None  # a triangle still in progress, or another pattern that is complete
    checker = SubwaveChecker(inp.finer, inp.settings, as_of=inp.as_of)
    t = count_thrust(count, inp.settings, checker)
    if t is None or not t.e_complete:
        return None
    pivots = (t.b_end, t.d_end, t.e_end)
    if any(p.confirmed_at is None or p.confirmed_at > inp.as_of for p in pivots):
        return None
    up = t.direction is Direction.UP
    line = BreakLine(
        t.scale, up, t.b_end.ts, t.b_end.price, t.d_end.ts, t.d_end.price, inp.tick, t.widest
    )
    # No plan when the break is past, or when price has since gone beyond E (the stop's level).
    # E's own bar is left out: inside one bar the order of prices is unknown.
    since = _thrust_bars(inp.bars, t.e_end.ts, inp.as_of)
    for ts, high, low in since.select("ts_open", "h", "l").iter_rows():
        if line.reached(high, low, ts) or (low < t.stop if up else high > t.stop):
            return None
    entry, target = line.level(inp.as_of), line.target(inp.as_of)
    if (inp.last_close >= entry) if up else (inp.last_close <= entry):
        return None
    if not (math.isfinite(target) and target > 0):
        return None
    verb = "Buy" if up else "Sell"
    if own:
        rule = f"{verb} stop one tick beyond the triangle's B–D line, which moves every bar"
        stop_rule, basis = "end of wave E", "1 × widest part of the triangle"
        traded = None
    else:
        wave, triangle = count.labels[-1], count.labels[-2]
        rule = (
            f"{verb} stop one tick beyond the B–D line of the triangle in wave {triangle}, "
            "which moves every bar"
        )
        stop_rule, basis = f"end of wave {triangle}", f"{wave} = 1 × widest of {triangle}"
        traded = s.wave
    return Setup(
        s,
        SetupType.TRIANGLE_THRUST,
        _side(up),
        EntryKind.STOP,
        entry,
        None,
        rule,
        t.stop,
        stop_rule,
        (Zone(target, target, (basis,), 1.0),),
        None,
        traded,
        line,
    )


# One detector per setup type and entry kind, in output order.
SETUP_DETECTORS: tuple[Callable[[SetupInput], Setup | None], ...] = (
    _wave_3_limit,
    _wave_3_stop,
    _wave_5_limit,
    _wave_5_stop,
    _wave_c_stop,
    _end_of_correction_limit,
    _end_of_correction,
    _triangle_thrust,
)


def _valid(setup: Setup) -> bool:
    up = setup.side is Side.LONG
    if not all(math.isfinite(x) and x > 0 for x in (setup.entry, setup.stop_level)):
        return False
    if not _beyond(setup.entry, setup.stop_level, up):
        return False
    if not setup.targets:
        return False
    if setup.entry_zone is not None:
        lo, hi = setup.entry_zone
        if not lo * (1 - _TOL) <= setup.entry <= hi * (1 + _TOL):
            return False
    return True


def _live_y(s: Snapshot, geometry: Geometry, bars: pl.DataFrame) -> tuple[float, ...]:
    y = list(geometry.y)
    if s.in_progress:
        count = s.count()
        y[-1] = orient(to_scale(wave_extreme(s, bars), count.scale), count.direction)
    return tuple(y)


def detect_setups(
    s: Snapshot,
    *,
    finer: Sequence[Pivot],
    finer_provisional: Pivot | None,
    bars: pl.DataFrame,
    last_close: float,
    atr: float | None,
    tick: float | Decimal,
    settings: WaveSettings,
    as_of: datetime | None = None,
) -> list[Setup]:
    """The setups this count offers now, in `SETUP_DETECTORS` order. Without `as_of`, the close
    they are detected at, there is no triangle thrust: its entry depends on the time."""
    count = s.count()
    geometry = Geometry.of(count)
    inp = SetupInput(
        s,
        count,
        geometry,
        _live_y(s, geometry, bars),
        tuple(finer),
        finer_provisional,
        last_close,
        atr,
        float(tick),
        settings,
        bars,
        as_of,
    )
    out: list[Setup] = []
    for detect in SETUP_DETECTORS:
        found = detect(inp)
        if found is not None and _valid(found):
            out.append(found)
    return out
