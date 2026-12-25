from __future__ import annotations

import math
import random
from datetime import UTC, datetime

import pytest

from swellchart.domain import (
    Degree,
    Direction,
    GapKind,
    GapTier,
    Pattern,
    PivotKind,
    Timeframe,
)
from swellchart.settings import PriceScale, WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.measure import to_scale
from swellchart.waves.position import Level, Zone
from swellchart.waves.progress import Correction, Inner
from swellchart.waves.refs import GapLevel, RawGap
from swellchart.waves.targets import (
    Item,
    Member,
    cluster_targets,
    cluster_width,
    correction_members,
    correction_zones,
    foreign_members,
    gap_name,
    gaps_beyond,
    higher_name,
    inner_members,
    own_members,
)
from tests.wave_fakes import DOWN, T0, VARIANTS, oriented, wave_count

S = WaveSettings()
ATR04 = 0.4


def m(price: float, weight: float = 1.0, basis: str = "") -> Member:
    return Member(price, weight, basis or f"p{price}", "own")


def cme(price: float, ref: str = "1", weight: float = 1.0) -> Item:
    return Item("cme_gap", ref, f"CME gap {ref}", weight, price, None, None, price + 1000)


def fvg(low: float, high: float, ref: str = "2", weight: float = 0.5) -> Item:
    return Item("fvg", ref, f"FVG {ref}", weight, None, low, high, None)


def run(
    members: list[Member],
    items: list[Item] | None = None,
    *,
    start: float = 90.0,
    up: bool = True,
    atr: float | None = ATR04,
) -> tuple[Zone, ...]:
    return cluster_targets(members, items or [], start=start, up=up, atr=atr, settings=S)


def test_cluster_width_is_the_wider_of_percent_and_atr() -> None:
    assert cluster_width(100, None, S) == pytest.approx(0.5)
    assert cluster_width(100, 0.4, S) == pytest.approx(0.5)
    assert cluster_width(100, 2.0, S) == pytest.approx(1.0)


MEMBERS_A = [m(100.0), m(100.3), m(100.45, 0.5), m(101.2), m(103.0)]


def test_clustering_numbers_with_confluence() -> None:
    zones = run(MEMBERS_A)
    assert [(z.low, z.high, z.strength) for z in zones] == [
        (100.0, 100.45, 2.5),
        (101.2, 101.2, 1.0),
        (103.0, 103.0, 1.0),
    ]
    zones = run(MEMBERS_A, [cme(100.8), fvg(102.6, 102.8)])
    assert [(z.low, z.high, z.strength) for z in zones] == [
        (100.0, 100.45, 2.5),  # 100.8 is 0.8 from 100.0: too far to cluster
        (101.2, 101.2, 2.0),
        (103.0, 103.0, 1.5),
    ]
    assert [r.name for r in zones[1].confluence] == ["CME gap 1"]
    assert [r.name for r in zones[2].confluence] == ["FVG 2"]
    assert zones[0].confluence == ()


def test_the_strongest_window_goes_first() -> None:
    zones = run([m(100.0), m(100.4), m(100.8), m(100.85)], atr=1.0, start=90)
    assert [(z.low, z.high, z.strength) for z in zones] == [
        (100.0, 100.0, 1.0),
        (100.4, 100.85, 3.0),
    ]  # nearest first, but the strongest window (3) was cut first, not two clusters of 2


def test_a_wider_atr_makes_one_cluster() -> None:
    zones = run([m(100.0), m(100.4), m(100.8), m(100.85)], atr=2.0)
    assert [(z.low, z.high, z.strength) for z in zones] == [(100.0, 100.85, 4.0)]


def test_members_behind_the_start_are_dropped() -> None:
    zones = run([m(95.0), m(100.0), m(105.0)], start=100.0)
    assert [z.low for z in zones] == [105.0]
    down = run([m(95.0), m(100.0), m(105.0)], start=100.0, up=False)
    assert [z.low for z in down] == [95.0]


def test_downward_waves_mirror() -> None:
    up = run([m(100.0), m(110.0), m(120.0)], start=90.0)
    down = run([m(80.0), m(70.0), m(60.0)], start=90.0, up=False)
    assert [z.low for z in up] == [100.0, 110.0, 120.0]
    assert [z.high for z in down] == [80.0, 70.0, 60.0]  # nearest first


def test_top_three_by_strength_then_nearest_first() -> None:
    members = [m(100, 1), m(110, 1), m(120, 3), m(130, 2), m(140, 0.5)]
    zones = run(members)
    # 120 (3) and 130 (2) win; 100 and 110 tie at 1 and the nearer stays. Nearest first.
    assert [(z.low, z.strength) for z in zones] == [(100.0, 1.0), (120.0, 3.0), (130.0, 2.0)]


def test_ties_are_deterministic() -> None:
    members = [m(100 + i * 3.3, 1.0, f"b{i}") for i in range(8)]
    first = run(members)
    for seed in range(5):
        shuffled = members[:]
        random.Random(seed).shuffle(shuffled)  # noqa: S311
        assert run(shuffled) == first


def test_a_point_item_far_from_a_cluster_does_not_match() -> None:
    zones = run([m(100.0)], [cme(100.4), cme(101.0, "9")])
    assert [r.ref for r in zones[0].confluence] == ["1"]


def test_an_item_may_match_more_than_one_cluster() -> None:
    zones = run([m(100.0), m(100.9)], [cme(100.45)], atr=0.4)
    assert [len(z.confluence) for z in zones] == [1, 1]


def test_confluence_is_listed_by_kind_then_price() -> None:
    higher = Item("higher_tf", "s1", "1d target", 0.5, 100.1, None, None, None)
    zones = run([m(100.0)], [higher, fvg(99.9, 100.1), cme(100.2, "7"), cme(100.1, "3")])
    assert [r.kind for r in zones[0].confluence] == ["cme_gap", "cme_gap", "fvg", "higher_tf"]
    assert [r.ref for r in zones[0].confluence][:2] == ["3", "7"]
    assert zones[0].strength == 1 + 1 + 1 + 0.5 + 0.5


def test_basis_lists_own_then_parent_then_child() -> None:
    members = [
        Member(100.0, 1, "child", "child"),
        Member(100.1, 1, "parent", "parent"),
        Member(100.2, 1, "own", "own"),
    ]
    assert run(members)[0].basis == ("own", "parent", "child")


# Own members ---------------------------------------------------------------------------------


def by_basis(members: list[Member]) -> dict[str, tuple[float, float]]:
    return {x.basis: (round(x.price, 6), x.weight) for x in members}


def test_impulse_wave_3_members() -> None:
    count = wave_count(Pattern.IMPULSE, [100, 120, 110, 125], in_progress=True)
    assert count.waves == 3
    assert by_basis(own_members(count, S)) == {
        "3 = 1 × 1": (130.0, 1.0),
        "3 = 1.618 × 1": (142.36, 1.0),
        "3 = 2.618 × 1": (162.36, 1.0),
    }


def test_impulse_wave_5_members_include_the_03_projections() -> None:
    count = wave_count(Pattern.IMPULSE, [100, 120, 110, 150, 135, 140], in_progress=True)
    got = by_basis(own_members(count, S))
    assert got["5 = 0.618 × 1"] == (round(135 + 0.618 * 20, 6), 1.0)
    assert got["5 = 1 × 1"] == (155.0, 1.0)
    assert got["5 = 0.382 × (0→3)"] == (round(135 + 0.382 * 50, 6), 1.0)
    assert got["5 = 0.618 × (0→3)"] == (round(135 + 0.618 * 50, 6), 1.0)
    assert len(got) == 5


def test_wave_c_members() -> None:
    count = wave_count(Pattern.ZIGZAG, [100, 120, 110, 115], in_progress=True)
    assert by_basis(own_members(count, S)) == {
        "C = 0.618 × A": (round(110 + 0.618 * 20, 6), 1.0),
        "C = 1 × A": (130.0, 1.0),
        "C = 1.618 × A": (round(110 + 1.618 * 20, 6), 1.0),
    }


def test_retracement_members_and_weights() -> None:
    w2 = wave_count(Pattern.IMPULSE, [100, 120, 112], in_progress=True)
    assert by_basis(own_members(w2, S)) == {
        "2 = 0.382 × 1": (round(120 - 0.382 * 20, 6), 0.5),
        "2 = 0.5 × 1": (110.0, 1.0),
        "2 = 0.618 × 1": (round(120 - 0.618 * 20, 6), 1.0),
        "2 = 0.786 × 1": (round(120 - 0.786 * 20, 6), 0.5),
    }
    w4 = wave_count(Pattern.IMPULSE, [100, 120, 110, 150, 140], in_progress=True)
    assert by_basis(own_members(w4, S)) == {
        "4 = 0.236 × 3": (round(150 - 0.236 * 40, 6), 1.0),
        "4 = 0.382 × 3": (round(150 - 0.382 * 40, 6), 1.0),
        "4 = 0.5 × 3": (130.0, 0.5),
    }
    zig = wave_count(Pattern.ZIGZAG, [100, 120, 112], in_progress=True)
    assert [x.weight for x in own_members(zig, S)] == [1.0, 1.0, 1.0, 1.0]
    assert "B = 0.5 × A" in by_basis(own_members(zig, S))
    flat = wave_count(Pattern.FLAT, [100, 120, 115], in_progress=True)
    assert by_basis(own_members(flat, S)) == {
        "B = 0.9 × A": (102.0, 1.0),
        "B = 1 × A": (100.0, 1.0),
        "B = 1.236 × A": (round(120 - 1.236 * 20, 6), 0.5),
        "B = 1.382 × A": (round(120 - 1.382 * 20, 6), 0.5),
    }


def test_flat_b_at_a_minimum_of_one_is_listed_once() -> None:
    flat = wave_count(Pattern.FLAT, [100, 120, 115], in_progress=True)
    members = own_members(flat, WaveSettings(flat_min_b_retracement=1.0))
    assert [x.basis for x in members].count("B = 1 × A") == 1


def test_complete_counts_have_no_members() -> None:
    assert own_members(wave_count(Pattern.ZIGZAG, [100, 120, 110, 130]), S) == []


def test_log_scale_members() -> None:
    count = wave_count(Pattern.IMPULSE, [100, 120, 110, 125], scale="log", in_progress=True)
    got = by_basis(own_members(count, S))
    assert got["3 = 1.618 × 1"][0] == pytest.approx(
        math.exp(math.log(110) + 1.618 * (math.log(120) - math.log(100))), abs=1e-5
    )


def test_downward_count_members_mirror() -> None:
    count = wave_count(Pattern.IMPULSE, [200, 180, 190, 175], DOWN, in_progress=True)
    got = by_basis(own_members(count, S))
    assert got["3 = 1 × 1"][0] == pytest.approx(170.0)


def test_foreign_members_are_prefixed_and_weighted() -> None:
    count = wave_count(Pattern.IMPULSE, [100, 120, 110, 125], in_progress=True)
    got = foreign_members(count, Degree.INTERMEDIATE, Timeframe.D1, "parent", 0.5, S)
    assert got[1].basis == "1d: (3) = 1.618 × (1)"
    assert {x.source for x in got} == {"parent"}
    assert {x.weight for x in got} == {0.5}
    five = wave_count(Pattern.IMPULSE, [100, 120, 110, 150, 135, 140], in_progress=True)
    texts = [
        x.basis for x in foreign_members(five, Degree.INTERMEDIATE, Timeframe.D1, "child", 1, S)
    ]
    assert "1d: (5) = 0.382 × (1)–(3)" in texts


# Gaps beyond the invalidation level ----------------------------------------------------------


def raw(
    gap_id: int = 1, kind: GapKind = GapKind.CME_SESSION, tf: Timeframe | None = None
) -> RawGap:
    return RawGap(gap_id, 1, kind, GapTier.PRIMARY, tf, T0, None, 100.0, None, None)


def level_at(price: float, side: str) -> Level:
    return Level(price, side, False, "r", "invalidated", T0)  # type: ignore[arg-type]


def glevel(price: float, gap_id: int = 1, kind: GapKind = GapKind.CME_SESSION) -> GapLevel:
    return GapLevel(raw(gap_id, kind), price, None, None, False, f"gap {gap_id}")


def test_gaps_beyond_below() -> None:
    lvl = level_at(100.0, "below")
    got = gaps_beyond(
        lvl, [glevel(99.4, 1), glevel(98.5, 2), glevel(100.0, 3), glevel(100.5, 4)], 0.01
    )
    assert [(g.gap_id, round(g.distance_pct, 6)) for g in got] == [(1, 0.006)]
    assert gaps_beyond(lvl, [glevel(99.0, 5)], 0.01)[0].gap_id == 5  # exactly 1%: inside


def test_gaps_beyond_above_mirrors_and_sorts() -> None:
    lvl = level_at(100.0, "above")
    got = gaps_beyond(
        lvl, [glevel(100.9, 2), glevel(100.3, 1), glevel(101.5, 3), glevel(99.9, 4)], 0.01
    )
    assert [g.gap_id for g in got] == [1, 2]


def test_an_fvg_counts_by_its_fill_target() -> None:
    lvl = level_at(100.0, "below")
    got = gaps_beyond(lvl, [glevel(99.6, 7, GapKind.FVG)], 0.01)
    assert got[0].kind is GapKind.FVG


# Names ----------------------------------------------------------------------------------------


def test_gap_names_carry_no_price() -> None:
    sunday_reopen = datetime(2025, 10, 12, 22, 0, tzinfo=UTC)  # Sunday 17:00 CT: Monday's session
    g = RawGap(
        12, 1, GapKind.CME_SESSION, GapTier.PRIMARY, None, sunday_reopen, None, 1.0, None, None
    )
    assert gap_name(g) == "CME gap fill target, 2025-10-13 (gap 12)"
    f = RawGap(
        13,
        1,
        GapKind.FVG,
        GapTier.PRIMARY,
        Timeframe.H1,
        datetime(2025, 10, 13, 8, 0, tzinfo=UTC),
        None,
        1.0,
        1.0,
        2.0,
    )
    assert gap_name(f) == "1h FVG 2025-10-13 08:00 UTC (gap 13)"
    assert higher_name(Timeframe.D1, Degree.INTERMEDIATE, "3 = 1.618 × 1", "btc-1d-000004") == (
        "1d target (3) = 1.618 × (1) (btc-1d-000004)"
    )


# ---- v2 patterns (#23) -------------------------------------------------------------------------


def test_diagonal_members() -> None:
    w2 = wave_count(Pattern.LEADING_DIAGONAL, [100, 110, 103], in_progress=True)
    assert by_basis(own_members(w2, S)) == {
        "2 = 0.66 × 1": (round(110 - 6.6, 6), 1.0),
        "2 = 0.786 × 1": (round(110 - 7.86, 6), 1.0),
        "2 = 0.81 × 1": (round(110 - 8.1, 6), 0.5),
    }
    # Wave 3 from 103: 0.618 x 10 stays short of wave 1's end (110) and is dropped.
    w3 = wave_count(Pattern.ENDING_DIAGONAL, [100, 110, 103, 111], in_progress=True)
    assert by_basis(own_members(w3, S)) == {"3 = 0.786 × 1": (round(103 + 7.86, 6), 1.0)}
    w4 = wave_count(Pattern.LEADING_DIAGONAL, [100, 110, 103, 111.5, 106], in_progress=True)
    assert set(by_basis(own_members(w4, S))) == {"4 = 0.66 × 3", "4 = 0.786 × 3", "4 = 0.81 × 3"}
    w5 = wave_count(Pattern.LEADING_DIAGONAL, [100, 110, 103, 111.5, 105.5, 110], in_progress=True)
    assert set(by_basis(own_members(w5, S))) == {"5 = 0.786 × 3"}


def test_a_diagonal_member_outside_its_window_is_dropped() -> None:
    # Wave 4 from 112 may not become as long as wave 2 (7): 0.81 x 9 = 7.29 would pass 105.
    w4 = wave_count(Pattern.LEADING_DIAGONAL, [100, 110, 103, 112, 106], in_progress=True)
    got = by_basis(own_members(w4, S))
    assert "4 = 0.81 × 3" not in got
    assert got["4 = 0.66 × 3"][0] == pytest.approx(112 - 0.66 * 9)


def test_triangle_members() -> None:
    tri = Pattern.CONTRACTING_TRIANGLE
    b = wave_count(tri, [100, 110, 103], in_progress=True)
    assert set(by_basis(own_members(b, S))) == {"B = 0.618 × A", "B = 0.7 × A", "B = 0.8 × A"}
    c = wave_count(tri, [100, 110, 103, 108], in_progress=True)
    assert by_basis(own_members(c, S)) == {
        "C = 0.618 × B": (round(103 + 0.618 * 7, 6), 1.0),
        "C = 0.7 × B": (round(103 + 4.9, 6), 1.0),
        "C = 0.8 × B": (round(103 + 5.6, 6), 1.0),
    }
    d = wave_count(tri, [100, 110, 103, 109, 106], in_progress=True)
    assert set(by_basis(own_members(d, S))) == {"D = 0.618 × C", "D = 0.7 × C", "D = 0.8 × C"}
    e = wave_count(tri, [100, 110, 103, 109, 105, 107], in_progress=True)
    assert by_basis(own_members(e, S))["E = 0.8 × D"] == (round(105 + 0.8 * 4, 6), 1.0)


def test_combination_members() -> None:
    cmb = Pattern.COMBINATION
    x = wave_count(cmb, [100, 110, 105], in_progress=True)
    assert set(by_basis(own_members(x, S))) == {
        "X = 0.382 × W",
        "X = 0.5 × W",
        "X = 0.618 × W",
        "X = 0.786 × W",
    }
    y = wave_count(cmb, [100, 110, 105, 112], in_progress=True)
    assert by_basis(own_members(y, S))["Y = 1 × W"] == (115.0, 1.0)
    x2 = wave_count(cmb, [100, 110, 105, 115, 111], in_progress=True)
    got = by_basis(own_members(x2, S))
    assert set(got) == {"X = 0.618 × Y", "X = 0.786 × Y", "X = 0.5 × Y"} | (
        {"X = 0.382 × Y"} if 115 - 3.82 <= 110 else set()
    )
    z = wave_count(cmb, [100, 110, 105, 115, 109, 112], in_progress=True)
    assert set(by_basis(own_members(z, S))) == {"Z = 0.618 × Y", "Z = 1 × Y", "Z = 1.618 × Y"}


def test_the_thrust_is_one_more_member() -> None:
    from swellchart.waves.thrust import triangle_thrust

    thrust = triangle_thrust(
        wave_count(Pattern.CONTRACTING_TRIANGLE, [135, 125, 132, 127, 130, 128], DOWN)
    )
    assert thrust is not None
    count = wave_count(Pattern.ZIGZAG, [100, 120, 108, 125], in_progress=True)
    got = by_basis(own_members(count, S, thrust=thrust))
    projection = thrust.projection()
    assert projection is not None
    assert got["C = 1 × widest of B"] == (round(projection, 6), 1.0)
    assert len(got) == 4
    assert "C = 1 × widest of B" not in by_basis(own_members(count, S))
    # A triangle's own thrust adds nothing to its own wave.
    tri = wave_count(Pattern.CONTRACTING_TRIANGLE, [100, 110, 103, 109, 105, 107], in_progress=True)
    own = triangle_thrust(tri)
    assert own is not None
    assert own_members(tri, S, thrust=own) == own_members(tri, S)


# ---- corrections and inner waves (#104) ----

MOTIVE = [100.0, 110, 104, 130, 120, 200]


def _correction(a_b: bool, direction: Direction, scale: PriceScale) -> Correction:
    extreme, a, b = (
        Pivot(T0, p, PivotKind.LOW, T0) for p in oriented([150, 150, 180], direction, scale)
    )
    return Correction(extreme, a, b) if a_b else Correction(extreme)


@pytest.mark.parametrize(("direction", "scale"), VARIANTS)
def test_the_members_of_a_correction(direction: Direction, scale: PriceScale) -> None:
    prices = oriented(MOTIVE, direction, scale)
    count = wave_count(Pattern.IMPULSE, prices, direction, scale)
    got = correction_members(count, _correction(True, direction, scale))

    def y(price: float) -> float:
        return to_scale(price, scale)

    start, end, third, fourth = (y(prices[i]) for i in (0, 5, 3, 4))
    a, b = (y(p) for p in oriented([150, 180], direction, scale))
    want = {
        "Correction = 0.236 × (0→5)": (end - 0.236 * (end - start), 0.5),
        "Correction = 0.382 × (0→5)": (end - 0.382 * (end - start), 1.0),
        "Correction = 0.5 × (0→5)": (end - 0.5 * (end - start), 1.0),
        "Correction = 0.618 × (0→5)": (end - 0.618 * (end - start), 1.0),
        "Correction = 0.786 × (0→5)": (end - 0.786 * (end - start), 0.5),
        "Correction at the end of 4": (fourth, 1.0),
        "Correction at the start of 4": (third, 0.5),
        "C = 0.618 × A": (b - 0.618 * (end - a), 1.0),
        "C = 1 × A": (b - 1.0 * (end - a), 1.0),
        "C = 1.618 × A": (b - 1.618 * (end - a), 1.0),
    }
    sign = 1 if direction is Direction.UP else -1
    # Nothing beyond the start of the pattern.
    inside = {k: v for k, v in want.items() if sign * (v[0] - start) >= 0}
    if scale == "linear":
        assert len(inside) < len(want)  # C = 1.618 × A passes the start
    assert {m.basis for m in got} == set(inside)
    for m_ in got:
        value, weight = inside[m_.basis]
        assert to_scale(m_.price, scale) == pytest.approx(value)
        assert m_.weight == weight


@pytest.mark.parametrize(("direction", "scale"), VARIANTS)
def test_correction_zones_start_beyond_a_once_it_is_known(
    direction: Direction, scale: PriceScale
) -> None:
    prices = oriented(MOTIVE, direction, scale)
    count = wave_count(Pattern.IMPULSE, prices, direction, scale)
    up = direction is Direction.DOWN
    for a_b in (False, True):
        correction = _correction(a_b, direction, scale)
        zones = correction_zones(count, correction, [], atr=None, settings=S)
        start = correction.a.price if correction.a is not None else prices[-1]
        assert zones
        assert all((z.low > start) if up else (z.high < start) for z in zones)


def test_a_wave_in_progress_has_no_correction() -> None:
    count = wave_count(Pattern.IMPULSE, MOTIVE, in_progress=True)
    assert correction_members(count, _correction(True, Direction.UP, "linear")) == []


def _inner(fourth: tuple[float, float] | None, a_b: tuple[float, float] | None) -> Inner:
    def pivot(price: float) -> Pivot:
        return Pivot(T0, price, PivotKind.LOW, T0)

    pair = (pivot(fourth[0]), pivot(fourth[1])) if fourth is not None else None
    if a_b is None:
        return Inner(pair)
    return Inner(pair, pivot(a_b[0]), pivot(a_b[1]))


def test_the_members_inside_a_wave_four() -> None:
    count = wave_count(Pattern.IMPULSE, [100, 150, 125, 225, 180], in_progress=True)
    got = inner_members(count, _inner((190, 170), (180, 205)))
    assert {(x.basis, round(x.price, 6), x.weight) for x in got} == {
        ("4 at the end of 4 of 3", 170, 1.0),
        ("4 at the start of 4 of 3", 190, 0.5),
        ("C of 4 = 0.618 × A of 4", 205 - 0.618 * 45, 1.0),
        ("C of 4 = 1 × A of 4", 160, 1.0),
    }  # 1.618 × A would reach into wave 1 (below 150)
    assert all(x.price > 150 for x in got)


def test_the_members_inside_a_wave_two() -> None:
    count = wave_count(Pattern.IMPULSE, [100, 150, 125], in_progress=True)
    got = inner_members(count, _inner(None, (130, 140)))
    assert [(x.basis, round(x.price, 6)) for x in got] == [
        ("C of 2 = 0.618 × A of 2", round(140 - 0.618 * 20, 6)),
        ("C of 2 = 1 × A of 2", 120),
        ("C of 2 = 1.618 × A of 2", round(140 - 1.618 * 20, 6)),
    ]
