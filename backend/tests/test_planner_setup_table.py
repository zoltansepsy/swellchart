"""Every row of the spec's setup table (Trade planner › Setup types), both ways and in both
scales: when its condition holds there is that setup, with that entry, stop and targets; when it
does not there is none. Prices are written for an upward pattern; `oriented` runs them the other
way."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import timedelta

import pytest

from swellchart.domain import Direction, EntryKind, Pattern, PivotKind, SetupType, Side
from swellchart.planner import setups as planner_setups
from swellchart.planner.setups import (
    SETUP_DETECTORS,
    Setup,
    detect_setups,
    new_trend_members,
    wave3_members,
    wave5_members,
)
from swellchart.settings import PriceScale, WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.measure import Geometry, from_scale, to_scale
from swellchart.waves.position import Zone
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.targets import cluster_targets
from tests.plan_fakes import HOUR, IMPULSE_W4, W4_LEGS, bars, finer, snapshot
from tests.wave_fakes import VARIANTS, oriented

SETTINGS = WaveSettings()
TICK = 0.01
ATR = 6.0  # wide enough that a last leg at a ratio hits its projection in both scales
W3_ZONE = (135.0, 138.0)


@dataclass(frozen=True)
class Row:
    name: str
    detector: str  # the function in `SETUP_DETECTORS`
    setup_type: SetupType
    kind: EntryKind
    pattern: Pattern
    met: tuple[float, ...]  # the count's points
    unmet: tuple[float, ...] | None  # points that miss the condition
    fine: tuple[float, ...] = ()  # finer pivots after `after`
    after: int = -1  # the point the finer pivots start at
    in_progress: bool = True
    stop: int | str = 0  # the point the stop goes beyond, or "extreme"
    stop_rule: str = ""
    step: timedelta = HOUR


ROWS = (
    Row(
        "wave 3, limit",
        "_wave_3_limit",
        SetupType.WAVE_3,
        EntryKind.LIMIT,
        Pattern.IMPULSE,
        (100, 110, 104),
        (100, 110, 108),
        stop=0,
        stop_rule="start of wave 1",
    ),
    Row(
        "wave 3, stop",
        "_wave_3_stop",
        SetupType.WAVE_3,
        EntryKind.STOP,
        Pattern.IMPULSE,
        (100, 110, 104, 107),
        (100, 110, 108, 109),
        fine=(106, 105),
        after=2,
        stop=0,
        stop_rule="start of wave 1",
    ),
    Row(
        "wave 5, limit",
        "_wave_5_limit",
        SetupType.WAVE_5,
        EntryKind.LIMIT,
        Pattern.IMPULSE,
        (100, 110, 104, 130, 121),
        (100, 110, 104, 130, 115),
        stop=1,
        stop_rule="end of wave 1",
    ),
    Row(
        "wave 5, stop",
        "_wave_5_stop",
        SetupType.WAVE_5,
        EntryKind.STOP,
        Pattern.IMPULSE,
        (100, 110, 104, 130, 121, 124),
        (100, 110, 104, 130, 115, 118),
        fine=(123, 122),
        after=4,
        stop=1,
        stop_rule="end of wave 1",
    ),
    Row(
        "wave C of a zigzag",
        "_wave_c_stop",
        SetupType.WAVE_C,
        EntryKind.STOP,
        Pattern.ZIGZAG,
        (100, 110, 105, 107),
        (100, 110, 101, 103),
        fine=(106, 105.5),
        after=2,
        stop=2,
        stop_rule="end of wave B",
    ),
    Row(
        "wave C of a flat",
        "_wave_c_stop",
        SetupType.WAVE_C,
        EntryKind.STOP,
        Pattern.FLAT,
        (100, 110, 100.5, 103),
        (100, 110, 105, 107),
        fine=(102, 101),
        after=2,
        stop=2,
        stop_rule="end of wave B",
    ),
    Row(
        "end of a correction after C",
        "_end_of_correction",
        SetupType.END_OF_CORRECTION,
        EntryKind.STOP,
        Pattern.ZIGZAG,
        (100, 120, 110, 122.36),
        (100, 120, 110, 138),
        fine=(120, 121.5),
        in_progress=False,
        stop=3,
        stop_rule="extreme of the correction",
    ),
    Row(
        "end of a correction after C, limit",
        "_end_of_correction_limit",
        SetupType.END_OF_CORRECTION,
        EntryKind.LIMIT,
        Pattern.ZIGZAG,
        (100, 120, 110, 122.36),
        (100, 120, 110, 138),
        fine=(120, 121.5),
        in_progress=False,
        stop=3,
        stop_rule="extreme of the correction",
    ),
    Row(
        "end of a correction after Y",
        "_end_of_correction",
        SetupType.END_OF_CORRECTION,
        EntryKind.STOP,
        Pattern.COMBINATION,
        (100, 120, 110, 130),
        (100, 120, 110, 155),
        fine=(128, 129),
        in_progress=False,
        stop="extreme",
        stop_rule="extreme of the correction",
    ),
    Row(
        "end of a correction after Y, limit",
        "_end_of_correction_limit",
        SetupType.END_OF_CORRECTION,
        EntryKind.LIMIT,
        Pattern.COMBINATION,
        (100, 120, 110, 130),
        (100, 120, 110, 155),
        fine=(128, 129.2),
        in_progress=False,
        stop="extreme",
        stop_rule="extreme of the correction",
    ),
    Row(
        "end of a correction after Z",
        "_end_of_correction",
        SetupType.END_OF_CORRECTION,
        EntryKind.STOP,
        Pattern.COMBINATION,
        (100, 120, 110, 130, 120, 140),
        (100, 120, 110, 130, 120, 200),
        fine=(138, 139),
        in_progress=False,
        stop="extreme",
        stop_rule="extreme of the correction",
    ),
    Row(
        "end of a correction after Z, limit",
        "_end_of_correction_limit",
        SetupType.END_OF_CORRECTION,
        EntryKind.LIMIT,
        Pattern.COMBINATION,
        (100, 120, 110, 130, 120, 140),
        (100, 120, 110, 130, 120, 200),
        fine=(138, 139.2),
        in_progress=False,
        stop="extreme",
        stop_rule="extreme of the correction",
    ),
    Row(
        "triangle thrust",
        "_triangle_thrust",
        SetupType.TRIANGLE_THRUST,
        EntryKind.STOP,
        Pattern.CONTRACTING_TRIANGLE,
        (100, 110, 103, 109, 105, 108),
        None,  # wave E still in progress
        in_progress=False,
        stop=5,
        stop_rule="end of wave E",
        step=10 * HOUR,
    ),
    Row(
        "triangle thrust out of wave 4",
        "_triangle_thrust",
        SetupType.TRIANGLE_THRUST,
        EntryKind.STOP,
        Pattern.IMPULSE,
        IMPULSE_W4,
        None,  # wave 4 is no triangle
        fine=W4_LEGS,
        after=3,
        stop=4,
        stop_rule="end of wave 4",
        step=10 * HOUR,
    ),
)


def _build(row: Row, met: bool, direction: Direction, scale: PriceScale) -> tuple[Snapshot, ...]:
    prices = row.met
    in_progress = row.in_progress
    if not met and row.unmet is not None:
        prices = row.unmet
    elif not met and row.pattern is Pattern.CONTRACTING_TRIANGLE:
        in_progress = True
    return (
        snapshot(
            row.pattern,
            direction,
            oriented(prices, direction, scale),
            scale=scale,
            in_progress=in_progress,
            step=row.step,
            targets=_stored_zones(direction, scale),
        ),
    )


def _stored_zones(direction: Direction, scale: PriceScale) -> list[Zone]:
    low, high = sorted(oriented(W3_ZONE, direction, scale))
    return [Zone(low, high, ("x",), 1.0)]


def _fine(row: Row, s: Snapshot, direction: Direction, scale: PriceScale) -> tuple[Pivot, ...]:
    if not row.fine:
        return ()
    start = s.points[row.after]
    other = PivotKind.LOW if start.kind is PivotKind.HIGH else PivotKind.HIGH
    legs = [
        (p, other if i % 2 == 0 else start.kind)
        for i, p in enumerate(oriented(row.fine, direction, scale))
    ]
    step = 2 * HOUR if row.step > HOUR else timedelta(minutes=10)
    pivots, _ = finer(start.ts, legs, step=step)
    return pivots


def _detect(row: Row, met: bool, direction: Direction, scale: PriceScale) -> list[Setup]:
    (s,) = _build(row, met, direction, scale)
    fine = _fine(row, s, direction, scale)
    if not met and row.pattern is Pattern.IMPULSE and row.setup_type is SetupType.TRIANGLE_THRUST:
        fine = ()
    close = row.fine[-1] if row.fine else row.met[-1]
    found = detect_setups(
        s,
        finer=fine,
        finer_provisional=None,
        bars=bars([]),
        last_close=oriented([close], direction, scale)[0],
        atr=ATR,
        tick=TICK,
        settings=SETTINGS,
        as_of=s.points[-1].ts + row.step,
    )
    return [x for x in found if x.setup_type is row.setup_type and x.entry_kind is row.kind]


def _expected_side(row: Row, direction: Direction) -> Side:
    """With the pattern, except an end of a correction and a triangle's thrust, which go
    against it. A wave 4 triangle thrusts the impulse's way."""
    against = row.setup_type is SetupType.END_OF_CORRECTION or (
        row.pattern is Pattern.CONTRACTING_TRIANGLE
    )
    up = (direction is Direction.UP) != against
    return Side.LONG if up else Side.SHORT


@pytest.mark.parametrize(("direction", "scale"), VARIANTS)
@pytest.mark.parametrize("row", ROWS, ids=[r.name for r in ROWS])
def test_a_row_of_the_setup_table(row: Row, direction: Direction, scale: PriceScale) -> None:
    assert _detect(row, False, direction, scale) == []
    (found,) = _detect(row, True, direction, scale)
    (s,) = _build(row, True, direction, scale)
    side = _expected_side(row, direction)
    long = side is Side.LONG
    sign = 1.0 if long else -1.0
    assert found.side is side
    prices = [p.price for p in s.points]
    ends = min(prices) if long else max(prices)
    stop = prices[row.stop] if isinstance(row.stop, int) else ends
    assert found.stop_level == pytest.approx(stop)
    assert found.stop_rule == row.stop_rule
    fine = _fine(row, s, direction, scale)
    if row.setup_type is SetupType.TRIANGLE_THRUST:
        entry, targets = _thrust_levels(row, s, fine, sign, scale)
    elif row.kind is EntryKind.LIMIT:
        entry, targets = _limit_levels(row, s, fine, long, scale)
    else:
        entry = fine[0].price + sign * TICK
        if row.setup_type is SetupType.END_OF_CORRECTION:
            members = new_trend_members(prices[-1], fine[0].price, fine[1].price, scale, long)
            targets = cluster_targets(members, (), start=entry, up=long, atr=ATR, settings=SETTINGS)
        else:
            targets = tuple(z for z in s.targets if (z.low > entry if long else z.high < entry))
    assert found.entry == pytest.approx(entry)
    assert found.targets
    assert [z.low for z in found.targets] == pytest.approx([z.low for z in targets])
    assert [z.high for z in found.targets] == pytest.approx([z.high for z in targets])


def _limit_levels(
    row: Row, s: Snapshot, fine: Sequence[Pivot], long: bool, scale: PriceScale
) -> tuple[float, tuple[Zone, ...]]:
    if row.setup_type is SetupType.END_OF_CORRECTION:
        end = s.points[-1].price
        y0, y1 = (to_scale(p, scale) for p in (end, fine[0].price))
        entry = from_scale(y1 - 0.618 * (y1 - y0), scale)
        members = new_trend_members(end, fine[0].price, entry, scale, long)
        return entry, cluster_targets(members, (), start=entry, up=long, atr=ATR, settings=SETTINGS)
    wave = 2 if row.setup_type is SetupType.WAVE_3 else 4
    ratio = 0.618 if wave == 2 else 0.382
    a, b = (to_scale(s.points[i].price, scale) for i in (wave - 2, wave - 1))
    entry = from_scale(b - ratio * (b - a), scale)
    geometry = Geometry.of(s.count())
    build = wave3_members if wave == 2 else wave5_members
    entry_y = geometry.y[wave - 1] - ratio * geometry.length(wave - 1)
    targets = cluster_targets(
        build(geometry, entry_y), (), start=entry, up=long, atr=ATR, settings=SETTINGS
    )
    return entry, targets


def _thrust_levels(
    row: Row, s: Snapshot, fine: Sequence[Pivot], sign: float, scale: PriceScale
) -> tuple[float, tuple[Zone, ...]]:
    own = row.pattern is Pattern.CONTRACTING_TRIANGLE
    q = list(s.points) if own else [s.points[row.after], *fine]
    y = [to_scale(p.price, scale) for p in q]
    at = s.points[-1].ts + row.step
    line = y[2] + (y[4] - y[2]) * ((at - q[2].ts) / (q[4].ts - q[2].ts))
    entry = from_scale(line, scale) + sign * TICK
    widest = max(abs(y[1] - y[0]), abs(y[1] - y[2]))
    target = from_scale(to_scale(entry, scale) + sign * widest, scale)
    return entry, (Zone(target, target, ("t",), 1.0),)


def test_the_rows_cover_every_setup_type_and_detector() -> None:
    assert {r.setup_type for r in ROWS} == set(SetupType)
    named = {getattr(planner_setups, r.detector) for r in ROWS}
    assert named == set(SETUP_DETECTORS)


def test_a_combination_whose_y_misses_every_ratio_gives_nothing() -> None:
    row = next(r for r in ROWS if r.name == "end of a correction after Y")
    missed = replace(row, met=(100, 120, 110, 155))
    assert _detect(missed, True, Direction.UP, "linear") == []


def test_the_stop_is_the_combinations_extreme_when_y_ends_short_of_w() -> None:
    # W to 120, X to 100, Y = 0.618 x W to 112.36: the correction's extreme is W's end.
    row = next(r for r in ROWS if r.name == "end of a correction after Y")
    short = replace(row, met=(100, 120, 100, 112.36), fine=(110, 111))
    (found,) = _detect(short, True, Direction.UP, "linear")
    assert found.stop_level == 120
    assert found.side is Side.SHORT
