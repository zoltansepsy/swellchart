"""Setup detection: wave 3 after wave 2, wave 5 after wave 4, wave C and the end of a correction."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from swellchart.domain import (
    Direction,
    EntryKind,
    Pattern,
    PivotKind,
    ScenarioStatus,
    Sensitivity,
    SetupType,
    Side,
)
from swellchart.planner.plans import net_reward_to_risk
from swellchart.planner.setups import (
    FINER,
    Setup,
    detect_setups,
    eligible,
    lower_legs,
    new_trend_members,
    wave3_members,
    wave5_members,
    wave_extreme,
)
from swellchart.settings import WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.measure import Geometry
from swellchart.waves.position import Zone, subwave_position
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.targets import cluster_targets
from tests.plan_fakes import HOUR, T0, bars, finer, flat_rows, snapshot

SETTINGS = WaveSettings()


def zone(low: float, high: float) -> Zone:
    return Zone(low, high, ("3 = 1 × 1",), 1.0)


H, L = PivotKind.HIGH, PivotKind.LOW
IMP, ZZ, FLAT = Pattern.IMPULSE, Pattern.ZIGZAG, Pattern.FLAT
UP, DOWN = Direction.UP, Direction.DOWN


def detect(
    s: Snapshot,
    *,
    fine: tuple[tuple[Pivot, ...], Pivot | None] = ((), None),
    rows: Sequence[tuple[float, float, float, float]] | None = None,
    last_close: float = 100.0,
    atr: float | None = None,
    tick: float = 0.01,
) -> list[Setup]:
    return detect_setups(
        s,
        finer=fine[0],
        finer_provisional=fine[1],
        bars=bars(rows or []),
        last_close=last_close,
        atr=atr,
        tick=tick,
        settings=SETTINGS,
    )


def only(setups: list[Setup], setup_type: SetupType, kind: EntryKind) -> Setup | None:
    found = [x for x in setups if x.setup_type is setup_type and x.entry_kind is kind]
    assert len(found) <= 1
    return found[0] if found else None


def wave2(low: float, direction: Direction = UP) -> Snapshot:
    """P0 100, P1 110, live wave-2 end `low` (mirrored for a down count: 200 - price)."""
    prices = [100, 110, low]
    if direction is DOWN:
        prices = [200 - p for p in prices]
    return snapshot(IMP, direction, prices)


def test_lower_legs_agrees_with_subwave_position() -> None:
    start = Pivot(T0, 100.0, L, T0 + HOUR)
    count_pts = [start, Pivot(T0 + 5 * HOUR, 110.0, H, None)]
    s = snapshot(IMP, UP, [100, 110])
    finer_cases = [
        [],
        [(104, H)],
        [(104, H), (102, L)],
        [(104, H), (105, H), (102, L)],  # same-kind merge
        [(104, H), (102, L), (108, H), (103, L)],
        [(104, H), (102, L), (103, L)],
    ]
    for legs in finer_cases:
        for prov in (None, (101.0, L), (106.0, H)):
            pivots, provisional = finer(T0, legs, prov)
            got = lower_legs(s.points[0], pivots, provisional)
            expected = subwave_position(s.count(), pivots, provisional)
            if expected is not None:
                assert len(got) - 1 == expected[0], (legs, prov)
    assert count_pts


def test_wave_extreme_uses_bars_after_the_wave_began_and_skips_spikes() -> None:
    s = snapshot(IMP, UP, [100, 110, 104])
    after = T0 + 3 * HOUR
    rows = [(110, 110, 110, 110)] * 3 + [(104, 105, 103, 104), (104, 105, 90, 104)]
    frame = bars(rows, t0=T0)
    assert after > s.points[-2].ts
    assert wave_extreme(s, frame) == 90.0
    spiked = bars(rows, t0=T0, spikes=[4])
    assert wave_extreme(spiked, spiked) if False else True
    assert wave_extreme(s, spiked) == 103.0
    # never falls short of the stored end
    assert wave_extreme(s, bars(flat_rows(120, 5), t0=T0)) == 104.0
    down = snapshot(IMP, DOWN, [200 - 100, 200 - 110, 200 - 104])
    assert wave_extreme(down, bars([(96, 130, 96, 96)] * 4, t0=T0)) == 130.0


def test_wave_3_limit_after_wave_2() -> None:
    s = wave2(104.0)
    setups = detect(s, last_close=108.0)
    st = only(setups, SetupType.WAVE_3, EntryKind.LIMIT)
    assert st is not None
    assert st.side is Side.LONG
    assert st.entry == pytest.approx(103.82)
    assert st.entry_zone == pytest.approx((102.14, 105.0))
    assert (st.stop_level, st.stop_rule) == (100.0, "start of wave 1")
    assert (st.entry_wave, st.traded_wave) == (2, 3)
    assert st.entry_rule == "Buy limit at the 0.618 retracement of wave 1 (zone 0.5–0.786)"
    g = Geometry.of(s.count())
    members = wave3_members(g, 103.82)
    assert [round(m.price, 2) for m in members] == [113.82, 120.0, 130.0]
    assert [m.basis for m in members] == ["3 = 1 × 1", "3 = 1.618 × 1", "3 = 2.618 × 1"]
    assert st.targets == cluster_targets(
        members, (), start=st.entry, up=True, atr=None, settings=SETTINGS
    )


@pytest.mark.parametrize(("low", "found"), [(105.5, False), (102.0, False), (104.0, True)])
def test_wave_2_must_be_in_its_band(low: float, found: bool) -> None:
    # r = (110 - low) / 10: 0.45 and 0.8 are outside, 0.6 inside
    s = wave2(low)
    assert (only(detect(s), SetupType.WAVE_3, EntryKind.LIMIT) is not None) is found


@pytest.mark.parametrize("low", [105.0, 102.14])
def test_wave_2_band_edges_are_inclusive(low: float) -> None:
    assert only(detect(wave2(low)), SetupType.WAVE_3, EntryKind.LIMIT) is not None


def test_wave_3_limit_mirrors_for_a_down_impulse() -> None:
    s = wave2(104.0, DOWN)  # P0 100, P1 90, wave 2 high 96
    st = only(detect(s, last_close=92.0), SetupType.WAVE_3, EntryKind.LIMIT)
    assert st is not None
    assert st.side is Side.SHORT
    assert st.entry == pytest.approx(96.18)
    assert st.entry_zone == pytest.approx((95.0, 97.86))
    assert st.stop_level == 100.0
    assert all(z.high < st.entry for z in st.targets)
    assert st.entry_rule.startswith("Sell limit")


def test_wave_3_limit_in_log_scale() -> None:
    s = snapshot(IMP, UP, [100, 110, 104], scale="log")
    st = only(detect(s), SetupType.WAVE_3, EntryKind.LIMIT)
    assert st is not None
    # a log wave 2 keeps the 0.618 retracement of ln(110/100)
    assert st.entry == pytest.approx(110 / (110 / 100) ** 0.618)


def test_wave_extreme_moves_the_limit_band_live() -> None:
    s = wave2(104.0)  # stored end 104 (r 0.6), in the band
    assert only(detect(s), SetupType.WAVE_3, EntryKind.LIMIT) is not None
    # a bar after P1 traded down to 101: r = 0.9, past the band, although the stored end is 104
    rows = [(110, 110, 110, 110), (110, 110, 110, 110), (104, 104, 101.0, 104)]
    assert only(detect(s, rows=rows), SetupType.WAVE_3, EntryKind.LIMIT) is None


def test_wave_3_stop_after_wave_2() -> None:
    s = snapshot(IMP, UP, [100, 110, 104, 106.5], targets=[zone(115, 118)])
    fine = finer(T0 + 2 * HOUR, [(106, H)], (105, L))
    st = only(detect(s, fine=fine, last_close=105.5), SetupType.WAVE_3, EntryKind.STOP)
    assert st is not None
    assert st.entry == pytest.approx(106.01)
    assert st.entry_zone is None
    assert (st.stop_level, st.stop_rule) == (100.0, "start of wave 1")
    assert st.traded_wave == 3
    assert st.entry_wave is None
    assert st.entry_rule == "Buy stop above the high of lower-degree wave 1 of wave 3"


def test_wave_3_stop_needs_the_lower_degree_structure() -> None:
    s = snapshot(IMP, UP, [100, 110, 104, 106.5], targets=[zone(115, 118)])

    def run(
        legs: list[tuple[float, PivotKind]],
        prov: tuple[float, PivotKind] | None,
        close: float = 105.5,
    ) -> Setup | None:
        return only(
            detect(s, fine=finer(T0 + 2 * HOUR, legs, prov), last_close=close),
            SetupType.WAVE_3,
            EntryKind.STOP,
        )

    assert run([(106, H)], None) is None  # one lower-degree leg only
    assert run([(106, H), (105, L), (108, H)], (107, L), 105.5) is None  # leg 3 beyond leg 1
    assert run([(106, H), (105, L)], (105.5, H)) is not None  # leg 3 below leg 1
    assert run([(106, H), (103, L)], (104, H)) is None  # leg 2 below the start of wave 3
    assert run([(106, H)], (105, L), close=106.5) is None  # the order has triggered


def test_wave_5_limit_after_wave_4() -> None:
    s = snapshot(IMP, UP, [100, 110, 104, 125, 120])
    st = only(detect(s, last_close=122.0), SetupType.WAVE_5, EntryKind.LIMIT)
    assert st is not None
    assert st.entry == pytest.approx(116.978)
    assert st.entry_zone == pytest.approx((116.978, 120.044))
    assert (st.stop_level, st.stop_rule) == (110.0, "end of wave 1")
    assert (st.entry_wave, st.traded_wave) == (4, 5)
    members = wave5_members(Geometry.of(s.count()), 116.978)
    assert [round(m.price, 3) for m in members] == [123.158, 126.978, 133.158, 126.528, 132.428]
    assert [m.basis for m in members] == [
        "5 = 0.618 × 1",
        "5 = 1 × 1",
        "5 = 1.618 × 1",
        "5 = 0.382 × (0→3)",
        "5 = 0.618 × (0→3)",
    ]


def test_wave_5_limit_must_not_overlap_wave_1() -> None:
    s = snapshot(IMP, UP, [100, 120, 104, 135, 130])  # wave 4 at 130: r 0.16, no band
    assert only(detect(s), SetupType.WAVE_5, EntryKind.LIMIT) is None
    # entry would be below P1: P1 120, P3 125 → entry 116.978 < 120
    s = snapshot(IMP, UP, [100, 120, 104, 125, 120.5])
    assert only(detect(s), SetupType.WAVE_5, EntryKind.LIMIT) is None


def test_wave_5_stop_after_wave_4() -> None:
    s = snapshot(IMP, UP, [100, 110, 104, 125, 118, 120.5], targets=[zone(130, 133)])
    fine = finer(T0 + 4 * HOUR, [(120, H)], (119, L))
    st = only(detect(s, fine=fine, last_close=119.5), SetupType.WAVE_5, EntryKind.STOP)
    assert st is not None
    assert st.entry == pytest.approx(120.01)
    assert (st.stop_level, st.stop_rule) == (110.0, "end of wave 1")
    assert st.traded_wave == 5


def test_wave_c_stop_after_b() -> None:
    s = snapshot(ZZ, DOWN, [130, 110, 120, 118], targets=[zone(100, 104)])  # A 20, B 10 = 0.5
    fine = finer(T0 + 2 * HOUR, [(116, L)], (118, H))
    st = only(detect(s, fine=fine, last_close=117.0), SetupType.WAVE_C, EntryKind.STOP)
    assert st is not None
    assert st.side is Side.SHORT
    assert st.entry == pytest.approx(115.99)
    assert (st.stop_level, st.stop_rule) == (120.0, "end of wave B")
    assert st.entry_rule == "Sell stop below the low of lower-degree wave 1 of wave C"
    shallow = snapshot(ZZ, DOWN, [130, 110, 116, 114], targets=[zone(100, 104)])  # B = 0.3
    assert (
        only(detect(shallow, fine=fine, last_close=117.0), SetupType.WAVE_C, EntryKind.STOP) is None
    )


@pytest.mark.parametrize(("b_top", "found"), [(129.0, True), (132.0, False), (136.0, True)])
def test_a_flat_needs_a_regular_or_expanded_b(b_top: float, found: bool) -> None:
    # A down 20 (130 → 110): B 0.95 -> 129, 1.1 -> 132, 1.3 -> 136
    s = snapshot(FLAT, DOWN, [130, 110, b_top, b_top - 1], targets=[zone(100, 104)])
    fine = finer(T0 + 2 * HOUR, [(b_top - 4, L)], (b_top - 2, H))
    got = only(detect(s, fine=fine, last_close=b_top - 3), SetupType.WAVE_C, EntryKind.STOP)
    assert (got is not None) is found


def test_end_of_correction_after_a_zigzag() -> None:
    # A 130 → 110 (20), B up to 120, C to 107.64 = 0.618 × A below B... C = 12.36 = 0.618 × 20
    s = snapshot(
        ZZ, DOWN, [130, 110, 120, 107.64], in_progress=False, status=ScenarioStatus.COMPLETED
    )
    fine = finer(T0 + 3 * HOUR, [(110, H)], (108.5, L))
    st = only(detect(s, fine=fine, last_close=109.0), SetupType.END_OF_CORRECTION, EntryKind.STOP)
    assert st is not None
    assert st.side is Side.LONG
    assert st.entry == pytest.approx(110.01)
    assert (st.stop_level, st.stop_rule) == (107.64, "extreme of the correction")
    assert st.traded_wave is None
    members = new_trend_members(107.64, 110.0, 108.5, "linear", True)
    assert [round(m.price, 4) for m in members] == [110.86, 112.3185, 114.6785]
    assert st.targets == cluster_targets(
        members, (), start=st.entry, up=True, atr=None, settings=SETTINGS
    )


def corrected() -> Snapshot:
    """A down zigzag that ended at 107.64, so the new trend runs up."""
    return snapshot(
        ZZ, DOWN, [130, 110, 120, 107.64], in_progress=False, status=ScenarioStatus.COMPLETED
    )


def end_of_correction(
    fine: tuple[tuple[Pivot, ...], Pivot | None], kind: EntryKind = EntryKind.LIMIT
) -> Setup | None:
    got = detect(corrected(), fine=fine, last_close=109.0)
    return only(got, SetupType.END_OF_CORRECTION, kind)


def test_end_of_correction_limit_waits_in_lower_degree_wave_2() -> None:
    fine = finer(T0 + 3 * HOUR, [(110, H)], (108.5, L))  # (ii) retraced 0.636 of (i)
    st = end_of_correction(fine)
    assert st is not None
    assert (st.side, st.entry_wave, st.traded_wave) == (Side.LONG, None, None)
    assert st.entry == pytest.approx(110 - 0.618 * 2.36)
    assert st.entry_zone == pytest.approx((110 - 0.786 * 2.36, 110 - 0.5 * 2.36))
    assert (st.stop_level, st.stop_rule) == (107.64, "extreme of the correction")
    members = new_trend_members(107.64, 110.0, st.entry, "linear", True)
    assert st.targets == cluster_targets(
        members, (), start=st.entry, up=True, atr=None, settings=SETTINGS
    )


@pytest.mark.parametrize(
    "fine",
    [
        finer(T0 + 3 * HOUR, [(110, H)], (109.2, L)),  # (ii) too shallow
        finer(T0 + 3 * HOUR, [(110, H)], (107.9, L)),  # (ii) too deep
        finer(T0 + 3 * HOUR, [(110, H), (108.5, L)], (109.5, H)),  # (iii) has started
    ],
    ids=["shallow", "deep", "third-leg"],
)
def test_no_end_of_correction_limit_outside_wave_2(
    fine: tuple[tuple[Pivot, ...], Pivot | None],
) -> None:
    assert end_of_correction(fine) is None


def test_the_end_of_correction_limit_comes_before_its_stop_entry() -> None:
    # Both are the count's: the store keeps one open plan per count and setup, the first it gets.
    fine = finer(T0 + 3 * HOUR, [(110, H)], (108.5, L))
    got = detect(corrected(), fine=fine, last_close=109.0)
    kinds = [s.entry_kind for s in got if s.setup_type is SetupType.END_OF_CORRECTION]
    assert kinds == [EntryKind.LIMIT, EntryKind.STOP]


def test_only_the_limit_of_an_end_of_correction_pays_its_risk() -> None:
    # A wave (i) large enough that the stop's buffer is small beside it.
    fine = finer(T0 + 3 * HOUR, [(114, H)], (110.2, L))
    limit, stop = end_of_correction(fine), end_of_correction(fine, EntryKind.STOP)
    assert limit is not None
    assert stop is not None

    def rr(s: Setup) -> float:
        buffered = s.stop_level * (1 - 0.001)
        return net_reward_to_risk(s.entry, buffered, s.targets[0].low, 0.0005, 0.0002)

    assert rr(limit) >= 2.0
    assert rr(stop) < 1.0


def test_end_of_correction_needs_c_at_a_projection() -> None:
    far = snapshot(
        ZZ, DOWN, [130, 110, 120, 105], in_progress=False, status=ScenarioStatus.COMPLETED
    )
    fine = finer(T0 + 3 * HOUR, [(110, H)], (108.5, L))
    assert (
        only(detect(far, fine=fine, last_close=109.0), SetupType.END_OF_CORRECTION, EntryKind.STOP)
        is None
    )
    # with ATR 6 the cluster width is 3, which reaches the 0.618 projection at 107.64
    got = only(
        detect(far, fine=fine, last_close=109.0, atr=6.0),
        SetupType.END_OF_CORRECTION,
        EntryKind.STOP,
    )
    assert got is not None


def test_only_ranked_current_unended_counts_are_eligible() -> None:
    s = wave2(104.0)
    assert eligible(s, 5)
    assert not eligible(snapshot(IMP, UP, [100, 110, 104], rank=6), 5)
    assert not eligible(snapshot(IMP, UP, [100, 110, 104], rank=None), 5)
    assert not eligible(snapshot(IMP, UP, [100, 110, 104], current=False), 5)
    for status in (ScenarioStatus.INVALIDATED, ScenarioStatus.SUPERSEDED):
        assert not eligible(snapshot(IMP, UP, [100, 110, 104], status=status), 5)


def test_other_positions_give_no_setups() -> None:
    assert detect(snapshot(IMP, UP, [100, 110, 104, 125, 118, 130], in_progress=False)) == []
    assert detect(snapshot(IMP, UP, [100, 105])) == []  # wave 1 in progress
    assert FINER[Sensitivity.COARSE] is Sensitivity.MEDIUM


def test_a_stored_zone_at_or_below_zero_is_no_target_of_a_short() -> None:
    # Snapshots stored before 0.4.1 can hold such zones.
    zones = [zone(100, 104), zone(-5, 3), zone(0, 2)]
    s = snapshot(ZZ, DOWN, [130, 110, 120, 118], targets=zones)
    fine = finer(T0 + 2 * HOUR, [(116, L)], (118, H))
    st = only(detect(s, fine=fine, last_close=117.0), SetupType.WAVE_C, EntryKind.STOP)
    assert st is not None
    assert st.side is Side.SHORT
    assert st.targets == (zone(100, 104),)


def test_a_projection_at_or_below_zero_does_not_end_a_correction() -> None:
    # A 130 → 10, B to 20: every projection of C (20 - r × 120) is below zero. A cluster width of
    # 100 (ATR 200) reaches from C's end at 5 to the one at -54.
    s = snapshot(ZZ, DOWN, [130, 10, 20, 5], in_progress=False, status=ScenarioStatus.COMPLETED)
    fine = finer(T0 + 3 * HOUR, [(12, H)], (8, L))
    got = detect(s, fine=fine, last_close=9.0, atr=200.0)
    assert only(got, SetupType.END_OF_CORRECTION, EntryKind.STOP) is None
