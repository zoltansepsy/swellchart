"""The fill rules, case by case (pure)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest

from swellchart.domain import Direction, GapKind, GapStatus, GapTier
from swellchart.gaps.fills import (
    FillGap,
    FillState,
    MinuteArrays,
    advance,
    checkpoint_time,
    fill_action,
    result_of,
    scan_start,
)
from tests.data_fakes import minute_bars

MIN = timedelta(minutes=1)
T0 = datetime(2026, 12, 14, 0, 0, tzinfo=UTC)  # formation instant
FAR = T0 + timedelta(days=30)


def up_gap(kind: GapKind = GapKind.CME_SESSION, contract: str | None = "Z") -> FillGap:
    """Up gap: zone 100 to 110, target 100 (the price before the break), near 110."""
    return FillGap(1, kind, GapTier.PRIMARY, Direction.UP, 100.0, 110.0, 100.0, contract, T0)


def down_gap(kind: GapKind = GapKind.CME_SESSION, contract: str | None = "Z") -> FillGap:
    """Down gap: zone 100 to 110, target 110, near 100."""
    return FillGap(2, kind, GapTier.PRIMARY, Direction.DOWN, 100.0, 110.0, 110.0, contract, T0)


def rows(*hl: tuple[float, float]) -> list[tuple[float, ...]]:
    return [((h + low) / 2, h, low, (h + low) / 2) for h, low in hl]


def bars_from(start: datetime, hl: Sequence[tuple[float, float]], **kw: object) -> MinuteArrays:
    kw.setdefault("contract", "Z")
    return MinuteArrays.of(minute_bars(start, rows(*hl), **kw))  # type: ignore[arg-type]


def run(gap: FillGap, bars: MinuteArrays, stop: datetime = FAR) -> FillState:
    return advance(gap, FillState.start(gap), bars, gap.scan_from, stop)


START = T0 - MIN  # the first bar after the break


def test_up_gap_stays_open_and_counts_the_excursion() -> None:
    s = run(up_gap(), bars_from(START, [(112, 110), (115, 111), (113, 110.5)]))
    r = result_of(up_gap(), s)
    assert (r.status, r.fill_pct, r.filled_at) == (GapStatus.OPEN, 0.0, None)
    assert r.max_excursion == 5.0


def test_partial_fill_pct_is_the_deepest_penetration_over_the_height() -> None:
    s = run(up_gap(), bars_from(START, [(112, 109), (111, 104), (112, 106)]))
    r = result_of(up_gap(), s)
    assert r.status is GapStatus.PARTIAL
    assert r.fill_pct == pytest.approx(0.6)  # (110 - 104) / 10
    assert r.filled_at is None


@pytest.mark.parametrize("low", [100.0, 99.0])
def test_up_gap_fills_when_a_low_reaches_the_target(low: float) -> None:
    s = run(up_gap(), bars_from(START, [(112, 109), (111, 105), (110, low), (130, 120)]))
    r = result_of(up_gap(), s)
    assert (r.status, r.fill_pct) == (GapStatus.FILLED, 1.0)
    assert r.filled_at == START + 3 * MIN  # the close of the third bar
    # The 130 high after the fill never counts.
    assert r.max_excursion == 2.0


@pytest.mark.parametrize("high", [110.0, 111.0])
def test_down_gap_mirror(high: float) -> None:
    g = down_gap()
    partial = run(g, bars_from(START, [(101, 98), (106, 99)]))
    rp = result_of(g, partial)
    assert rp.status is GapStatus.PARTIAL
    assert rp.fill_pct == pytest.approx(0.6)
    assert rp.max_excursion == 2.0  # 100 - 98
    filled = run(g, bars_from(START, [(101, 98), (106, 99), (high, 105)]))
    rf = result_of(g, filled)
    assert (rf.status, rf.fill_pct, rf.filled_at) == (GapStatus.FILLED, 1.0, START + 3 * MIN)


def test_a_first_minute_fill_is_filled_at_the_formation_time() -> None:
    g = up_gap()
    bars = MinuteArrays.of(minute_bars(START, [(110, 111, 99, 105)], contract="Z"))
    r = result_of(g, run(g, bars))
    assert r.status is GapStatus.FILLED
    assert r.filled_at == g.formed_at
    assert r.max_excursion == 0.0


def test_an_fvg_is_scanned_from_its_formation_not_before() -> None:
    g = up_gap(GapKind.FVG)
    assert g.scan_from == T0
    bars = bars_from(T0 - 5 * MIN, [(112, 95)] * 5 + [(112, 110)])  # the early bars would fill
    r = result_of(g, run(g, bars))
    assert r.status is GapStatus.OPEN


def test_partial_then_full_across_two_advances() -> None:
    g = up_gap()
    bars = bars_from(START, [(112, 109), (111, 104), (112, 106), (108, 99)])
    mid = START + 3 * MIN
    s1 = advance(g, FillState.start(g), bars, START, mid)
    assert result_of(g, s1).status is GapStatus.PARTIAL
    s2 = advance(g, s1, bars, mid, FAR)
    assert result_of(g, s2).status is GapStatus.FILLED
    assert s2 == run(g, bars)
    assert result_of(g, FillState.start(g)).status is GapStatus.OPEN


def test_the_filling_bar_counts_only_by_its_open() -> None:
    g = up_gap()
    bars = MinuteArrays.of(
        minute_bars(START, [(110, 112, 109, 110), (111, 500, 99, 100)], contract="Z")
    )  # the second bar opens at 111 and runs to 500
    r = result_of(g, run(g, bars))
    assert r.status is GapStatus.FILLED
    assert r.max_excursion == 2.0  # highs before (112) and the open (111), not the 500


def test_spike_bars_are_ignored() -> None:
    g = up_gap()
    bars = bars_from(START, [(112, 109), (500, 1), (111, 107)], spikes=[1])
    r = result_of(g, run(g, bars))
    assert r.status is GapStatus.PARTIAL
    assert r.fill_pct == pytest.approx(0.3)
    assert r.max_excursion == 2.0


def contracts(*pairs: tuple[str, int]) -> list[str | None]:
    return [c for c, n in pairs for _ in range(n)]


def test_a_roll_that_jumps_across_the_target_is_not_a_fill() -> None:
    g = up_gap(contract="Z")
    hl = [(112, 106), (111, 106), (92, 90), (95, 91), (94, 90)]
    bars = bars_from(START, hl, contract=contracts(("Z", 2), ("F", 3)))
    s = run(g, bars)
    r = result_of(g, s)
    assert r.status is GapStatus.PARTIAL
    assert r.fill_pct == pytest.approx(0.4)  # the F bars below the target add no penetration
    # F later trades at the target: filled there.
    hl2 = [*hl, (101, 99)]
    bars2 = bars_from(START, hl2, contract=contracts(("Z", 2), ("F", 4)))
    r2 = result_of(g, run(g, bars2))
    assert r2.status is GapStatus.FILLED
    assert r2.filled_at == START + 6 * MIN


def test_a_roll_into_the_zone_counts_as_penetration_until_the_target() -> None:
    g = up_gap(contract="Z")
    bars = bars_from(
        START,
        [(112, 109), (108, 104), (107, 103), (103, 100)],
        contract=contracts(("Z", 1), ("F", 3)),
    )
    s = advance(g, FillState.start(g), bars, START, START + 3 * MIN)
    assert result_of(g, s).fill_pct == pytest.approx(0.7)
    assert result_of(g, run(g, bars)).status is GapStatus.FILLED


def test_a_new_contract_whose_first_trade_is_the_target_fills() -> None:
    g = up_gap(contract="Z")
    bars = bars_from(START, [(112, 109), (101, 100)], contract=contracts(("Z", 1), ("F", 1)))
    r = result_of(g, run(g, bars))
    assert r.status is GapStatus.FILLED
    assert r.filled_at == START + 2 * MIN


def test_a_roll_back_starts_a_new_segment() -> None:
    g = up_gap(contract="Z")
    # Z trades 105-112 (partial), F trades 90-95 (below), back to Z at 106-108: Z's earlier low
    # (105) must not combine with the new Z run to reach anything; the target 100 is never traded.
    hl = [(112, 105), (95, 90), (108, 106)]
    bars = bars_from(START, hl, contract=contracts(("Z", 1), ("F", 1), ("Z", 1)))
    r = result_of(g, run(g, bars))
    assert r.status is GapStatus.PARTIAL
    assert r.fill_pct == pytest.approx(0.5)  # 110 - 106 is shallower than the 105 already seen


def test_a_later_break_inside_one_contract_that_jumps_across_the_target_fills() -> None:
    g = up_gap(contract="Z")
    # Same contract all along: price jumps from 105 to 95 across the target at the next bar.
    bars = bars_from(START, [(112, 105), (96, 94)], contract="Z")
    r = result_of(g, run(g, bars))
    assert r.status is GapStatus.FILLED
    assert r.filled_at == START + 2 * MIN


def test_stop_excludes_the_filling_bar_and_a_chunk_boundary_fill_is_found() -> None:
    g = up_gap()
    bars = bars_from(START, [(112, 110), (111, 100), (112, 110)])
    before = advance(g, FillState.start(g), bars, START, START + MIN)
    assert result_of(g, before).status is GapStatus.OPEN
    upto = advance(g, before, bars, START + MIN, START + 2 * MIN)  # the filling bar, exactly
    assert result_of(g, upto).status is GapStatus.FILLED
    assert advance(g, upto, bars, START + 2 * MIN, FAR) is upto


def test_a_fill_pct_just_below_one_never_rounds_up() -> None:
    g = up_gap()
    s = FillState("Z", 100.0, 110.0, math.nextafter(100.0, 200.0), 110.0)
    r = result_of(g, s)
    assert r.status is GapStatus.PARTIAL
    assert 0.9999 < r.fill_pct < 1.0


@pytest.mark.parametrize(
    ("old", "new", "action"),
    [
        (GapStatus.OPEN, GapStatus.OPEN, None),
        (GapStatus.OPEN, GapStatus.PARTIAL, "partial"),
        (GapStatus.OPEN, GapStatus.FILLED, "filled"),
        (GapStatus.PARTIAL, GapStatus.OPEN, "reopened"),
        (GapStatus.PARTIAL, GapStatus.PARTIAL, None),
        (GapStatus.PARTIAL, GapStatus.FILLED, "filled"),
        (GapStatus.FILLED, GapStatus.OPEN, "reopened"),
        (GapStatus.FILLED, GapStatus.PARTIAL, "reopened"),
        (GapStatus.FILLED, GapStatus.FILLED, None),
    ],
)
def test_fill_action(old: GapStatus, new: GapStatus, action: str | None) -> None:
    assert fill_action(old, new) == action


def test_checkpoint_time_is_utc_midnight_at_or_before_end_minus_seven_days() -> None:
    assert checkpoint_time(datetime(2026, 12, 22, 13, 5, tzinfo=UTC)) == datetime(
        2026, 12, 15, tzinfo=UTC
    )
    assert checkpoint_time(datetime(2026, 12, 22, tzinfo=UTC)) == datetime(2026, 12, 15, tzinfo=UTC)
    assert checkpoint_time(datetime(2026, 12, 22, 0, 0, 1, tzinfo=UTC)) == datetime(
        2026, 12, 15, tzinfo=UTC
    )


def test_scan_start_per_kind() -> None:
    assert scan_start(GapKind.CME_SESSION, T0) == T0 - MIN
    assert scan_start(GapKind.MAINTENANCE, T0) == T0 - MIN
    assert scan_start(GapKind.FVG, T0) == T0


def test_problem_flags_a_bad_zone_or_target() -> None:
    assert up_gap().problem() is None
    assert down_gap().problem() is None
    flat = FillGap(3, GapKind.FVG, GapTier.MINOR, Direction.UP, 100, 100, 100, None, T0)
    wrong = FillGap(4, GapKind.FVG, GapTier.MINOR, Direction.UP, 100, 110, 110, None, T0)
    assert flat.problem()
    assert wrong.problem()


def test_empty_bars_leave_the_state_alone() -> None:
    g = up_gap()
    empty = MinuteArrays.of(minute_bars(START, []))
    assert run(g, empty) == FillState.start(g)
