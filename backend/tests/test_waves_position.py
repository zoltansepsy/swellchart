from __future__ import annotations

from datetime import timedelta
from typing import Any

import polars as pl
import pytest

from swellchart.domain import Direction, InvalidationTrigger, Pattern
from swellchart.settings import PriceScale, WaveSettings
from swellchart.waves import WaveRule, validate
from swellchart.waves.model import Point, WaveCount
from swellchart.waves.position import (
    Level,
    crossed,
    hard_level,
    position_text,
    projections,
    soft_level,
    subwave_position,
    target_zones,
    targets_reached,
)
from tests.wave_fakes import DOWN, T0, UP, finer, mirror_linear, points, wave_count

S = WaveSettings()
IMP = Pattern.IMPULSE
ZZ = Pattern.ZIGZAG
FL = Pattern.FLAT

# One impulse, up, prices of P0..P5; prefixes of it are the counts "in wave k".
IMPULSE = [100.0, 110.0, 104.0, 130.0, 120.0, 140.0]


def count_in(
    pattern: Pattern,
    prices: list[float],
    direction: Direction = UP,
    scale: PriceScale = "linear",
) -> WaveCount:
    return wave_count(pattern, prices, direction, scale, in_progress=True)


@pytest.mark.parametrize("direction", [UP, DOWN])
def test_hard_levels_by_position(direction: Direction) -> None:
    def build(pattern: Pattern, prices: list[float]) -> WaveCount:
        c = count_in(pattern, prices)
        return c if direction is UP else mirror_linear(c, 300.0)

    def p(x: float) -> float:
        return x if direction is UP else 300.0 - x

    side = "below" if direction is UP else "above"
    w2 = hard_level(build(IMP, IMPULSE[:3]))
    assert (w2.price, w2.side, w2.inclusive, w2.outcome) == (p(100), side, True, "invalidated")
    assert w2.since == points(IMPULSE[:3])[1].ts
    assert w2.fallback is None
    w3 = hard_level(build(IMP, IMPULSE[:4]))
    assert (w3.price, w3.inclusive, w3.outcome, w3.since) == (
        p(104),
        False,
        "superseded",
        points(IMPULSE[:4])[2].ts,
    )
    assert w3.fallback is not None
    assert (w3.fallback.price, w3.fallback.inclusive, w3.fallback.outcome) == (
        p(100),
        True,
        "invalidated",
    )
    assert w3.fallback.rule == f"wave 2 {side} the start of wave 1"
    w4 = hard_level(build(IMP, IMPULSE[:5]))
    assert (w4.price, w4.inclusive, w4.outcome, w4.rule) == (
        p(110),
        True,
        "invalidated",
        "wave 4 overlaps wave 1",
    )
    w5 = hard_level(build(IMP, IMPULSE))
    assert (w5.price, w5.inclusive, w5.outcome) == (p(120), False, "superseded")
    assert w5.fallback is not None
    assert w5.fallback.price == p(110)

    zb = hard_level(build(ZZ, [100.0, 120.0, 108.0]))
    assert (zb.price, zb.inclusive, zb.outcome) == (p(100), True, "invalidated")
    zc = hard_level(build(ZZ, [100.0, 120.0, 108.0, 125.0]))
    assert (zc.price, zc.inclusive) == (p(108), False)
    fc = hard_level(build(FL, [100.0, 120.0, 108.0, 125.0]))
    assert (fc.price, fc.inclusive, fc.rule) == (p(108), False, "wave C beyond the end of wave B")


def test_flat_b_level_is_138_percent_of_a_in_the_count_scale() -> None:
    lin = hard_level(count_in(FL, [100.0, 120.0, 110.0]))
    assert lin.price == pytest.approx(120 - 1.382 * 20)
    assert lin.rule == "wave B beyond 138.2% of wave A"
    log = hard_level(count_in(FL, [100.0, 120.0, 110.0], scale="log"))
    import math

    assert math.log(log.price) == pytest.approx(math.log(120) - 1.382 * math.log(1.2))
    mirrored = hard_level(count_in(FL, [300 - 100.0, 300 - 120.0, 300 - 110.0], DOWN))
    assert mirrored.side == "above"
    assert mirrored.price == pytest.approx(300 - lin.price)


def test_a_complete_count_is_superseded_beyond_its_end() -> None:
    done = wave_count(IMP, IMPULSE)
    lv = hard_level(done)
    assert (lv.price, lv.side, lv.outcome, lv.inclusive) == (140.0, "above", "superseded", False)
    assert lv.since == done.points[-1].ts
    down = hard_level(mirror_linear(done, 300.0))
    assert (down.price, down.side) == (160.0, "below")


def test_hard_prices_match_the_rule_boundaries() -> None:
    def boundary(count: WaveCount, rule: WaveRule) -> float:
        v = validate(count, S)
        return next(r.boundary for r in v.results if r.rule is rule and r.boundary is not None)

    c2 = count_in(IMP, IMPULSE[:3])
    assert hard_level(c2).price == boundary(c2, WaveRule.IMPULSE_W2_START)
    c4 = count_in(IMP, IMPULSE[:5])
    assert hard_level(c4).price == boundary(c4, WaveRule.IMPULSE_W4_OVERLAP)
    zb = count_in(ZZ, [100.0, 120.0, 108.0])
    assert hard_level(zb).price == boundary(zb, WaveRule.ZIGZAG_B_RETRACE)
    fb = count_in(FL, [100.0, 120.0, 110.0])
    assert hard_level(fb).price == pytest.approx(boundary(fb, WaveRule.FLAT_B_MAX))


def test_soft_levels() -> None:
    w2 = soft_level(count_in(IMP, IMPULSE[:3]), S)
    assert w2 is not None
    assert w2.price == pytest.approx(110 - 0.786 * 10)
    assert w2.after_exceeding is None
    assert not w2.inclusive
    w3 = soft_level(count_in(IMP, IMPULSE[:4]), S)
    assert w3 is not None
    assert (w3.price, w3.after_exceeding) == (110.0, 110.0)
    w4 = soft_level(count_in(IMP, IMPULSE[:5]), S)
    assert w4 is not None
    assert w4.price == pytest.approx(130 - 0.5 * 26)
    w5 = soft_level(count_in(IMP, IMPULSE), S)
    assert w5 is not None
    assert (w5.price, w5.after_exceeding) == (130.0, 130.0)
    zb = soft_level(count_in(ZZ, [100.0, 120.0, 108.0]), S)
    assert zb is not None
    assert zb.price == pytest.approx(120 - 0.786 * 20)
    zc = soft_level(count_in(ZZ, [100.0, 120.0, 108.0, 125.0]), S)
    assert zc is not None
    assert zc.price == 120.0
    fb = soft_level(count_in(FL, [100.0, 120.0, 110.0]), S)
    assert fb is not None
    assert fb.price == pytest.approx(120 - 1.236 * 20)
    assert soft_level(count_in(FL, [100.0, 120.0, 108.0, 125.0]), S) is None
    assert soft_level(wave_count(IMP, IMPULSE), S) is None
    down = soft_level(count_in(IMP, [300 - x for x in IMPULSE[:4]], DOWN), S)
    assert down is not None
    assert down.side == "above"
    assert down.price == 190.0


def test_projections_have_exact_prices() -> None:
    w3 = projections(count_in(IMP, IMPULSE[:4]), S)
    assert [p.price for p in w3] == pytest.approx([104 + 10, 104 + 16.18, 104 + 26.18])
    assert w3[1].basis == "3 = 1.618 × 1"
    w5 = projections(count_in(IMP, IMPULSE), S)
    assert w5[0].basis == "5 = 0.618 × 1"
    assert w5[3].price == pytest.approx(120 + 0.382 * 30)
    assert w5[3].basis == "5 = 0.382 × (0→3)"
    c = projections(count_in(ZZ, [100.0, 120.0, 108.0, 125.0]), S)
    assert [p.price for p in c] == pytest.approx([108 + 12.36, 128, 108 + 32.36])
    assert c[1].basis == "C = 1 × A"
    log = projections(count_in(IMP, IMPULSE[:4], scale="log"), S)
    import math

    assert math.log(log[0].price) == pytest.approx(math.log(104) + math.log(1.1))


def test_corrective_waves_project_bands() -> None:
    (w2,) = projections(count_in(IMP, IMPULSE[:3]), S)
    assert w2.price == pytest.approx(105.0)
    assert w2.end == pytest.approx(110 - 7.86)
    assert w2.basis == "2 = 0.5–0.786 × 1"
    assert len(projections(count_in(FL, [100.0, 120.0, 110.0]), S)) == 2
    assert projections(wave_count(IMP, IMPULSE), S) == ()


def test_target_zones_nearest_first_at_most_three() -> None:
    zones = target_zones(count_in(IMP, IMPULSE[:4]), S)
    assert [z.low for z in zones] == sorted(z.low for z in zones)
    assert len(zones) == 3
    assert all(z.strength == 1.0 for z in zones)
    five = target_zones(count_in(IMP, IMPULSE), S)
    assert len(five) == 3
    assert [z.low for z in five] == sorted(z.low for z in five)
    (band,) = target_zones(count_in(IMP, IMPULSE[:3]), S)
    assert band.low == pytest.approx(110 - 7.86)
    assert band.high == pytest.approx(105.0)
    down = target_zones(count_in(IMP, [300 - x for x in IMPULSE[:4]], DOWN), S)
    assert [z.high for z in down] == sorted((z.high for z in down), reverse=True)
    assert target_zones(wave_count(IMP, IMPULSE), S) == ()


def test_zones_behind_the_start_are_dropped() -> None:
    # Wave 5 from 120 with a tiny wave 1: the small projections are still above the start.
    zones = target_zones(count_in(IMP, IMPULSE), S)
    assert all(z.low > 120 for z in zones)


def test_targets_reached_counts_zones_from_the_nearest() -> None:
    count = count_in(IMP, IMPULSE[:4])
    zones = target_zones(count, S)
    assert targets_reached(zones, count, 100.0) == 0
    assert targets_reached(zones, count, zones[0].low) == 1
    assert targets_reached(zones, count, zones[1].low - 0.01) == 1
    assert targets_reached(zones, count, zones[2].low + 5) == 3
    down = count_in(IMP, [300 - x for x in IMPULSE[:4]], DOWN)
    dz = target_zones(down, S)
    assert targets_reached(dz, down, dz[0].high) == 1


def bars(rows: list[tuple[float, float, float]], spike: set[int] | None = None) -> pl.DataFrame:
    """(h, l, c) per hourly bar from T0 + 1h."""
    return pl.DataFrame(
        {
            "ts_open": [T0 + timedelta(hours=i + 1) for i in range(len(rows))],
            "h": [r[0] for r in rows],
            "l": [r[1] for r in rows],
            "c": [r[2] for r in rows],
            "is_spike": [i in (spike or set()) for i in range(len(rows))],
        }
    ).with_columns(pl.col("ts_open").dt.cast_time_unit("us").dt.replace_time_zone("UTC"))


def level(price: float, side: str = "below", **kw: Any) -> Level:
    base = {
        "inclusive": False,
        "rule": "r",
        "outcome": "invalidated",
        "since": T0,
    }
    return Level(price, side, **{**base, **kw})  # type: ignore[arg-type]


def test_crossed_trade_through_versus_close_beyond() -> None:
    data = bars([(105, 101, 103), (104, 99, 102), (103, 101, 102)])
    lv = level(100.0)
    assert crossed(lv, data, InvalidationTrigger.TRADE_THROUGH) == T0 + timedelta(hours=2)
    assert crossed(lv, data, InvalidationTrigger.CLOSE_BEYOND) is None
    closes = bars([(105, 101, 103), (104, 97, 98)])
    assert crossed(lv, closes, InvalidationTrigger.CLOSE_BEYOND) == T0 + timedelta(hours=2)
    above = level(110.0, "above")
    assert crossed(above, bars([(111, 100, 105)]), InvalidationTrigger.TRADE_THROUGH) is not None
    assert crossed(above, bars([(111, 100, 105)]), InvalidationTrigger.CLOSE_BEYOND) is None


def test_crossed_equality_follows_inclusive() -> None:
    touch = bars([(105, 100, 102)])
    assert crossed(level(100.0, inclusive=True), touch, InvalidationTrigger.TRADE_THROUGH)
    assert crossed(level(100.0), touch, InvalidationTrigger.TRADE_THROUGH) is None


def test_crossed_ignores_spikes_and_bars_up_to_since() -> None:
    data = bars([(105, 50, 103), (104, 101, 102)], spike={0})
    assert crossed(level(100.0), data, InvalidationTrigger.TRADE_THROUGH) is None
    late = level(100.0, since=T0 + timedelta(hours=1))
    assert crossed(late, bars([(105, 50, 103)]), InvalidationTrigger.TRADE_THROUGH) is None
    assert crossed(level(100.0), pl.DataFrame(), InvalidationTrigger.TRADE_THROUGH) is None


def test_crossed_after_exceeding_needs_the_excursion_first() -> None:
    lv = level(110.0, after_exceeding=110.0)
    never = bars([(109, 100, 105), (109, 100, 108)])
    assert crossed(lv, never, InvalidationTrigger.CLOSE_BEYOND) is None
    went = bars([(109, 100, 105), (115, 105, 114), (112, 105, 108), (109, 100, 105)])
    # The excursion bar itself does not count; the first close below 110 after it does.
    assert crossed(lv, went, InvalidationTrigger.CLOSE_BEYOND) == T0 + timedelta(hours=3)


def test_subwave_position_counts_the_finer_legs() -> None:
    count = count_in(IMP, IMPULSE[:4])
    fine = finer(count, {3: [112.0, 108.0, 120.0]})
    # Wave 3 runs P2..P3 with inner pivots: legs 104 -> 112 -> 108 -> 120 (P3 replaces it).
    full = subwave_position(count, fine, None)
    assert full == (3, 5)
    assert subwave_position(count, fine[:3], None) is None  # no leg after the start yet
    assert position_text(count, (3, 5)) == "wave 3 in progress, subwave 3 of 5"
    assert position_text(count, None) == "wave 3 in progress"
    assert position_text(wave_count(IMP, IMPULSE), None) == "impulse complete"


def test_subwave_position_uses_the_finer_provisional() -> None:
    count = count_in(ZZ, [100.0, 120.0, 108.0])
    start = count.points[1]
    provisional = Point(start.ts + timedelta(days=2), 110.0, count.points[2].kind, None)
    sub = subwave_position(count, [start], provisional)
    assert sub == (1, 3)


def _rules(direction: Direction) -> list[str]:
    """Every hard and soft rule text a count in each position can carry, for one direction."""
    flat = [9000.0, 10000.0, 8950.0, 10100.0]
    zigzag = [100.0, 130.0, 110.0, 150.0]
    shapes: list[tuple[Pattern, list[float]]] = [(IMP, IMPULSE[: k + 1]) for k in range(2, 6)]
    shapes += [(ZZ, zigzag[: k + 1]) for k in range(1, 4)]
    shapes += [(FL, flat[: k + 1]) for k in range(1, 4)]
    out: list[str] = []
    for pattern, prices in shapes:
        c = count_in(pattern, prices)
        c = c if direction is UP else mirror_linear(c, 20000.0)
        out.append(hard_level(c).rule)
        fallback = hard_level(c).fallback
        if fallback is not None:
            out.append(fallback.rule)
        soft = soft_level(c, S)
        if soft is not None:
            out.append(soft.rule)
    return out


def test_rule_texts_say_above_for_a_downward_count() -> None:
    up, down = _rules(UP), _rules(DOWN)
    assert len(up) == len(down) > 10
    assert any("below" in r for r in up)
    assert not any("above" in r for r in up)
    # The same rules, mirrored: "below" becomes "above" and nothing else changes.
    assert [r.replace("below", "above") for r in up] == down
    assert not any("below" in r for r in down)
