"""Target zones: every projection of the wave in progress (the count's own, its parent's and its
child's) clustered into zones, with named confluence (spec: Targets, invalidation and confluence).
Pure functions; prices are written once for an upward wave and mirrored by `up`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from swellchart.data.sessions import CT
from swellchart.domain import Degree, Direction, GapKind, Pattern, Timeframe
from swellchart.settings import WaveSettings
from swellchart.waves import notation
from swellchart.waves.measure import Geometry, orient, to_scale
from swellchart.waves.model import WaveCount
from swellchart.waves.position import (
    COMBINATION_RATIOS,
    DIAGONAL_THIRD_RATIOS,
    IMPULSE_W3_RATIOS,
    IMPULSE_W5_FROM_03,
    IMPULSE_W5_RATIOS,
    MAX_ZONES,
    WAVE_C_RATIOS,
    Level,
    Zone,
    in_window,
    pattern_window,
)
from swellchart.waves.progress import Correction, Inner
from swellchart.waves.refs import ConfluenceKind, ConfluenceRef, GapLevel, GapRef, RawGap
from swellchart.waves.thrust import TriangleThrust

MemberSource = Literal["own", "parent", "child"]
_SOURCE_ORDER: dict[MemberSource, int] = {"own": 0, "parent": 1, "child": 2}
_KIND_ORDER: dict[ConfluenceKind, int] = {"cme_gap": 0, "fvg": 1, "higher_tf": 2}
_REL = 1e-9

# Retracement projections as (ratio, preference weight) (spec: Target zones, step 1: "0.236 to
# 0.786 retracements"). The diagonal, triangle and combination bands are sampled at their ends and
# in between.
_DIAGONAL_RETRACE = ((0.66, 1.0), (0.786, 1.0), (0.81, 0.5))
_TRIANGLE_LEGS = ((0.618, 1.0), (0.7, 1.0), (0.8, 1.0))
_COMBINATION_X = ((0.382, 1.0), (0.5, 1.0), (0.618, 1.0), (0.786, 1.0))
RETRACEMENTS: dict[tuple[Pattern, int], tuple[tuple[float, float], ...]] = {
    (Pattern.IMPULSE, 2): ((0.382, 0.5), (0.5, 1.0), (0.618, 1.0), (0.786, 0.5)),
    (Pattern.IMPULSE, 4): ((0.236, 1.0), (0.382, 1.0), (0.5, 0.5)),
    (Pattern.ZIGZAG, 2): ((0.382, 1.0), (0.5, 1.0), (0.618, 1.0), (0.786, 1.0)),
    **{
        (p, k): _DIAGONAL_RETRACE
        for p in (Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL)
        for k in (2, 4)
    },
    (Pattern.COMBINATION, 2): _COMBINATION_X,
    (Pattern.COMBINATION, 4): _COMBINATION_X,
    (Pattern.CONTRACTING_TRIANGLE, 2): _TRIANGLE_LEGS,
    (Pattern.CONTRACTING_TRIANGLE, 4): _TRIANGLE_LEGS,
}
FLAT_B_EXTRA = ((1.0, 1.0), (1.236, 0.5), (1.382, 0.5))
# Retracements of a whole finished motive pattern, as (ratio, preference weight) (#104).
CORRECTION_RETRACES = ((0.236, 0.5), (0.382, 1.0), (0.5, 1.0), (0.618, 1.0), (0.786, 0.5))


@dataclass(frozen=True, slots=True)
class Member:
    """One projected price with its weight."""

    price: float
    weight: float
    basis: str
    source: MemberSource


@dataclass(frozen=True, slots=True)
class Item:
    """A confluence candidate: a gap level or a higher timeframe's projection."""

    kind: ConfluenceKind
    ref: str
    name: str
    weight: float
    price: float | None
    low: float | None
    high: float | None
    raw_price: float | None
    tf: Timeframe | None = None  # an FVG's timeframe
    gap_kind: GapKind | None = None


def own_members(
    count: WaveCount,
    settings: WaveSettings,
    source: MemberSource = "own",
    *,
    thrust: TriangleThrust | None = None,
) -> list[Member]:
    """The projections of the wave in progress, with their preference weights. Prices follow
    the count's scale like `position.projections`; a diagonal's, triangle's or combination's are
    clipped to the window its rules leave. `thrust` adds the wave after a triangle."""
    if not count.last_in_progress:
        return []
    k = count.waves
    g = Geometry.of(count)
    y = g.y
    out: list[Member] = []
    window = pattern_window(count, g)

    def add(value: float, weight: float, basis: str) -> None:
        if in_window(value, window):
            out.append(Member(g.price(value), weight, basis, source))

    def forward(base: float, ratio: float, length: float, basis: str) -> None:
        add(base + ratio * length, 1.0, basis)

    def retrace(
        base: float, length: float, label: str, ref: str, ratios: Sequence[tuple[float, float]]
    ) -> None:
        for ratio, weight in ratios:
            add(base - ratio * length, weight, f"{label} = {ratio:g} × {ref}")

    def finish() -> list[Member]:
        # A triangle's own thrust is for the wave after it, not a target of its own wave E.
        if thrust is not None and k >= 2 and count.pattern is not Pattern.CONTRACTING_TRIANGLE:
            price = thrust.projection()
            if price is not None:
                basis = f"{count.labels[-1]} = 1 × widest of {count.labels[-2]}"
                out.append(Member(price, 1.0, basis, source))
        return within_rules(count, out)

    pattern = count.pattern
    if pattern is Pattern.IMPULSE:
        if k == 3:
            for r in IMPULSE_W3_RATIOS:
                forward(y[2], r, g.length(1), f"3 = {r:g} × 1")
        elif k == 5:
            for r in IMPULSE_W5_RATIOS:
                forward(y[4], r, g.length(1), f"5 = {r:g} × 1")
            for r in IMPULSE_W5_FROM_03:
                forward(y[4], r, y[3] - y[0], f"5 = {r:g} × (0→3)")
        elif k == 2:
            retrace(y[1], g.length(1), "2", "1", RETRACEMENTS[(Pattern.IMPULSE, 2)])
        elif k == 4:
            retrace(y[3], g.length(3), "4", "3", RETRACEMENTS[(Pattern.IMPULSE, 4)])
        return finish()
    if pattern in (Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL):
        if k in (2, 4):
            retrace(y[k - 1], g.length(k - 1), str(k), str(k - 1), RETRACEMENTS[(pattern, k)])
        elif k in (3, 5):
            for r in DIAGONAL_THIRD_RATIOS:
                forward(y[k - 1], r, g.length(k - 2), f"{k} = {r:g} × {k - 2}")
        return finish()
    if pattern is Pattern.CONTRACTING_TRIANGLE:
        label, ref = count.labels[-1], count.labels[-2]
        if k in (2, 4):
            retrace(y[k - 1], g.length(k - 1), label, ref, RETRACEMENTS[(pattern, k)])
        elif k in (3, 5):
            for r, _ in _TRIANGLE_LEGS:
                forward(y[k - 1], r, g.length(k - 1), f"{label} = {r:g} × {ref}")
        return finish()
    if pattern is Pattern.COMBINATION:
        if k == 2:
            retrace(y[1], g.length(1), "X", "W", RETRACEMENTS[(pattern, 2)])
        elif k == 4:
            retrace(y[3], g.length(3), "X", "Y", RETRACEMENTS[(pattern, 4)])
        elif k == 3:
            for r in COMBINATION_RATIOS:
                forward(y[2], r, g.length(1), f"Y = {r:g} × W")
        elif k == 5:
            for r in COMBINATION_RATIOS:
                forward(y[4], r, g.length(3), f"Z = {r:g} × Y")
        return finish()
    if k == 3:
        for r in WAVE_C_RATIOS:
            forward(y[2], r, g.length(1), f"C = {r:g} × A")
    elif k == 2 and pattern is Pattern.ZIGZAG:
        retrace(y[1], g.length(1), "B", "A", RETRACEMENTS[(Pattern.ZIGZAG, 2)])
    elif k == 2 and pattern is Pattern.FLAT:
        low = settings.flat_min_b_retracement
        ratios = [(low, 1.0), *(r for r in FLAT_B_EXTRA if not math.isclose(r[0], low))]
        retrace(y[1], g.length(1), "B", "A", ratios)
    return finish()


def correction_members(count: WaveCount, correction: Correction) -> list[Member]:
    """Where the correction of a finished motive pattern may end (#104): retracements of the whole
    pattern, the span of its wave 4 (the previous fourth of one lesser degree) and, once a bounce
    gave waves A and B, C against A. Nothing beyond the pattern's start."""
    if count.last_in_progress:
        return []
    k = count.waves
    g = Geometry.of(count)
    y = g.y
    found: list[tuple[float, float, str]] = [
        (y[k] - ratio * (y[k] - y[0]), weight, f"Correction = {ratio:g} × (0→{k})")
        for ratio, weight in CORRECTION_RETRACES
    ]
    if k >= 4:
        found.append((y[4], 1.0, "Correction at the end of 4"))
        found.append((y[3], 0.5, "Correction at the start of 4"))
    if correction.a is not None and correction.b is not None:
        a, b = _oriented(count, correction.a.price), _oriented(count, correction.b.price)
        found += [(b - r * (y[k] - a), 1.0, f"C = {r:g} × A") for r in WAVE_C_RATIOS]
    return [Member(g.price(v), w, text, "own") for v, w, text in found if v >= y[0]]


def inner_members(count: WaveCount, inner: Inner) -> list[Member]:
    """Two more target families for an impulse's wave 2 or 4 in progress (#104): the span of
    subwave 4 of the finished wave 3, and the wave's own C against its A. Nothing beyond the start
    of wave 1 (wave 2) or into wave 1 (wave 4)."""
    k = count.waves
    if count.pattern is not Pattern.IMPULSE or not count.last_in_progress or k not in (2, 4):
        return []
    g = Geometry.of(count)
    y = g.y
    found: list[tuple[float, float, str]] = []
    if k == 4 and inner.fourth is not None:
        start, end = inner.fourth
        found.append((_oriented(count, end.price), 1.0, "4 at the end of 4 of 3"))
        found.append((_oriented(count, start.price), 0.5, "4 at the start of 4 of 3"))
    if inner.a is not None and inner.b is not None:
        a, b = _oriented(count, inner.a.price), _oriented(count, inner.b.price)
        found += [
            (b - r * (y[k - 1] - a), 1.0, f"C of {k} = {r:g} × A of {k}") for r in WAVE_C_RATIOS
        ]
    floor = y[0] if k == 2 else y[1]
    return [Member(g.price(v), w, text, "own") for v, w, text in found if v > floor]


def _oriented(count: WaveCount, price: float) -> float:
    return orient(to_scale(price, count.scale), count.direction)


def correction_zones(
    count: WaveCount,
    correction: Correction,
    items: Sequence[Item],
    *,
    atr: float | None,
    settings: WaveSettings,
) -> tuple[Zone, ...]:
    """The zones of a finished pattern's correction. Once a bounce is read, only those beyond A's
    end. They hang on fixed pivots only, so they stay put while price moves."""
    start = count.points[-1].price
    if correction.a is not None and correction.b is not None:
        start = correction.a.price
    return cluster_targets(
        correction_members(count, correction),
        items,
        start=start,
        up=count.direction is Direction.DOWN,
        atr=atr,
        settings=settings,
    )


def within_rules(count: WaveCount, members: Sequence[Member]) -> list[Member]:
    """The members the count's own wave in progress can still reach. A projection at or below
    zero (a linear scale running on downwards) is no price on either scale; and another
    timeframe's projection (or a triangle's thrust) may lie beyond a diagonal's, triangle's or
    combination's limit."""
    window = pattern_window(count, Geometry.of(count))
    return [
        m
        for m in members
        if m.price > 0
        and in_window(orient(to_scale(m.price, count.scale), count.direction), window)
    ]


def foreign_members(
    count: WaveCount,
    degree: Degree,
    tf: Timeframe,
    source: MemberSource,
    weight: float,
    settings: WaveSettings,
) -> list[Member]:
    """Another timeframe's projections: notated in their own degree and prefixed with their
    timeframe (so the web's own-basis formatter leaves them as written)."""
    return [
        Member(m.price, m.weight * weight, f"{tf.value}: {notation.basis(m.basis, degree)}", source)
        for m in own_members(count, settings, source)
    ]


def cluster_width(price: float, atr: float | None, settings: WaveSettings) -> float:
    """max(min_pct × price, atr_multiple × ATR); the percent term alone without an ATR."""
    width = settings.target_cluster_min_pct * price
    if atr is not None:
        width = max(width, settings.target_cluster_atr_multiple * atr)
    return width


def _within(span: float, width: float) -> bool:
    return span <= width * (1 + _REL) + 1e-12


@dataclass(frozen=True, slots=True)
class _Cluster:
    low: float
    high: float
    members: tuple[Member, ...]


def _windows(
    members: Sequence[Member], atr: float | None, settings: WaveSettings
) -> list[list[Member]]:
    return [
        [
            m
            for m in members
            if m.price >= a.price
            and _within(m.price - a.price, cluster_width(a.price, atr, settings))
        ]
        for a in members
    ]


def _clusters(
    members: Sequence[Member], start: float, up: bool, atr: float | None, settings: WaveSettings
) -> list[_Cluster]:
    """Strongest window first; every cluster spans at most the cluster width."""
    remaining = sorted(members, key=lambda m: (m.price, m.basis))
    out: list[_Cluster] = []

    def near(window: Sequence[Member]) -> float:
        edge = window[0].price if up else window[-1].price
        return abs(edge - start)

    while remaining:
        best = min(
            _windows(remaining, atr, settings),
            key=lambda w: (-round(sum(m.weight for m in w), 9), -len(w), near(w), w[0].price),
        )
        out.append(_Cluster(best[0].price, best[-1].price, tuple(best)))
        gone = {id(m) for m in best}
        remaining = [m for m in remaining if id(m) not in gone]
    return out


def _matches(item: Item, c: _Cluster, atr: float | None, settings: WaveSettings) -> bool:
    if item.kind == "fvg":
        if item.low is None or item.high is None:
            return False
        width = cluster_width(c.low, atr, settings)
        return item.low <= c.low + width * (1 + _REL) and item.high >= c.high - width * (1 + _REL)
    if item.price is None:
        return False
    low = min(c.low, item.price)
    return _within(max(c.high, item.price) - low, cluster_width(low, atr, settings))


def _ref(item: Item) -> ConfluenceRef:
    return ConfluenceRef(
        item.kind,
        item.ref,
        item.name,
        item.weight,
        item.price,
        item.low,
        item.high,
        item.raw_price,
        item.tf,
        item.gap_kind,
    )


def _confluence_key(r: ConfluenceRef) -> tuple[int, float, str]:
    price = r.price if r.price is not None else (r.low if r.low is not None else 0.0)
    return (_KIND_ORDER[r.kind], price, r.ref)


def cluster_targets(
    members: Sequence[Member],
    items: Sequence[Item],
    *,
    start: float,
    up: bool,
    atr: float | None,
    settings: WaveSettings,
) -> tuple[Zone, ...]:
    """Up to `MAX_ZONES` zones, the strongest chosen first and then ordered nearest first.
    Members at or below zero are dropped."""
    ahead = [m for m in members if m.price > 0 and (m.price > start if up else m.price < start)]
    scored: list[tuple[float, int, float, float, Zone]] = []
    for c in _clusters(ahead, start, up, atr, settings):
        refs = sorted(
            (_ref(i) for i in items if _matches(i, c, atr, settings)), key=_confluence_key
        )
        strength = round(sum(m.weight for m in c.members) + sum(r.weight for r in refs), 6)
        ordered = sorted(c.members, key=lambda m: (_SOURCE_ORDER[m.source], m.price, m.basis))
        zone = Zone(c.low, c.high, tuple(m.basis for m in ordered), strength, tuple(refs))
        distance = abs((c.low if up else c.high) - start)
        scored.append((strength, len(c.members), distance, c.low, zone))
    top = sorted(scored, key=lambda t: (-t[0], -t[1], t[2], t[3]))[:MAX_ZONES]
    top.sort(key=lambda t: (t[2], t[3]))
    return tuple(t[4] for t in top)


# Names and gaps -------------------------------------------------------------------------------


def cme_trade_date(formed_at: datetime) -> str:
    """The CME trade date of a gap's formation: Sunday's 17:00 CT reopen belongs to Monday."""
    return (formed_at.astimezone(ZoneInfo(CT)) + timedelta(hours=7)).date().isoformat()


def gap_name(gap: RawGap) -> str:
    """ "CME gap fill target, 2025-10-13 (gap 12)", "1h FVG 2025-10-13 08:00 UTC (gap 12)". No
    price in it: the basis drifts, the name must not."""
    if gap.kind.value == "fvg":
        tf = gap.tf.value if gap.tf is not None else "?"
        stamp = gap.formed_at.strftime("%Y-%m-%d %H:%M")
        return f"{tf} FVG {stamp} UTC (gap {gap.gap_id})"
    return f"CME gap fill target, {cme_trade_date(gap.formed_at)} (gap {gap.gap_id})"


def higher_name(tf: Timeframe, degree: Degree, basis: str, scenario_id: str) -> str:
    return f"{tf.value} target {notation.basis(basis, degree)} ({scenario_id})"


def gaps_beyond(level: Level, gaps: Sequence[GapLevel], pct: float) -> tuple[GapRef, ...]:
    """Open gaps whose fill target lies beyond the hard invalidation level, within `pct` of it
    (spec: Gap module › Links to the wave engine). Nearest first."""
    out: list[GapRef] = []
    for g in gaps:
        gap = g.gap
        if level.side == "below":
            beyond = g.price < level.price
            inside = g.price >= level.price * (1 - pct) * (1 - _REL)
        else:
            beyond = g.price > level.price
            inside = g.price <= level.price * (1 + pct) * (1 + _REL)
        if beyond and inside:
            out.append(
                GapRef(
                    gap.gap_id, gap.kind, g.name, g.price, abs(g.price - level.price) / level.price
                )
            )
    out.sort(key=lambda r: (r.distance_pct, r.gap_id))
    return tuple(out)


def wave_goes_up(count: WaveCount) -> bool:
    return count.wave_direction(count.waves) is Direction.UP
