from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from swellchart.domain import BreakKind, Direction, GapKind, GapStatus, GapTier
from swellchart.gaps.seed import SEED_GAPS, SeedGap
from swellchart.gaps.seed_match import (
    BreakInfo,
    CandidateGap,
    SeedInputs,
    inputs_range,
    match_seed,
    reconcile_seeds,
    seed_week,
)
from swellchart.settings import GapSettings

S = GapSettings()
LEVEL = 50_000.0
# Monday 2024-02-12 (CST). The weekend reopen is Sunday 17:00 CST = 23:00 UTC.
D = date(2024, 2, 12)
SEED = SeedGap(D, LEVEL, "open")
REOPEN = datetime(2024, 2, 11, 23, tzinfo=UTC)


def gap(
    id: int = 1,
    target: float = LEVEL,
    formed_at: datetime = REOPEN,
    *,
    kind: GapKind = GapKind.CME_SESSION,
    tier: GapTier = GapTier.PRIMARY,
    status: GapStatus = GapStatus.OPEN,
    tracked: bool = True,
    zone: tuple[float, float] | None = None,
    filled_at: datetime | None = None,
) -> CandidateGap:
    low, high = zone or (target, target + 500)
    return CandidateGap(
        id, kind, tier, formed_at, Direction.UP, low, high, target, "BTCH4", status,
        1.0 if status is GapStatus.FILLED else 0.0, filled_at, tracked,
    )  # fmt: skip


def inputs(
    *gaps: CandidateGap,
    breaks: tuple[BreakInfo, ...] = (),
    history: tuple[datetime, datetime] | None = (
        datetime(2018, 1, 1, tzinfo=UTC),
        datetime(2026, 12, 1, tzinfo=UTC),
    ),
) -> SeedInputs:
    return SeedInputs(gaps, breaks, history, {datetime(2024, 2, 12, tzinfo=UTC): 77}, None)


def brk(
    kind: BreakKind = BreakKind.WEEKEND,
    before: float | None = 50_000.0,
    after: float | None = 50_050.0,
    notes: str | None = None,
) -> BreakInfo:
    return BreakInfo(kind, datetime(2024, 2, 9, 22, tzinfo=UTC), REOPEN, before, after, notes)


def test_week_bounds_in_winter_and_summer() -> None:
    assert seed_week(D) == (
        datetime(2024, 2, 10, 6, tzinfo=UTC),
        datetime(2024, 2, 17, 6, tzinfo=UTC),
    )
    assert seed_week(date(2023, 10, 16)) == (
        datetime(2023, 10, 14, 5, tzinfo=UTC),
        datetime(2023, 10, 21, 5, tzinfo=UTC),
    )


def test_gaps_in_and_out_of_the_week() -> None:
    inside = datetime(2024, 2, 11, 23, 1, tzinfo=UTC)  # Sunday 17:01 CST
    assert match_seed(SEED, inputs(gap(formed_at=inside)), S).matched is not None
    sat_after = datetime(2024, 2, 17, 6, tzinfo=UTC)  # Saturday 00:00 CST: next week
    assert match_seed(SEED, inputs(gap(formed_at=sat_after)), S).matched is None
    thursday_before = datetime(2024, 2, 8, 23, tzinfo=UTC)
    assert match_seed(SEED, inputs(gap(formed_at=thursday_before)), S).matched is None


def test_nearest_within_tolerance_wins() -> None:
    near = gap(1, LEVEL + 100)
    far = gap(2, LEVEL + 200)
    m = match_seed(SEED, inputs(far, near), S)
    assert m.matched is near
    assert m.distance_pct == 100 / LEVEL
    assert m.seed_gap_id == 77


def test_tolerance_is_inclusive() -> None:
    exact = gap(1, LEVEL * 1.005)
    assert match_seed(SEED, inputs(exact), S).matched is exact
    over = gap(1, LEVEL * 1.005 + 0.05)
    m = match_seed(SEED, inputs(over), S)
    assert m.reason == "outside_tolerance"
    assert "Nearest computed gap that week: cme_session primary" in m.explanation
    assert "tolerance 0.5%" in m.explanation


def test_ties_prefer_primary_then_earlier() -> None:
    minor = gap(1, LEVEL + 50, tier=GapTier.MINOR, kind=GapKind.MAINTENANCE)
    primary = gap(2, LEVEL - 50)
    assert match_seed(SEED, inputs(minor, primary), S).matched is primary
    later = gap(3, LEVEL - 50, formed_at=datetime(2024, 2, 12, 23, tzinfo=UTC))
    assert match_seed(SEED, inputs(later, primary), S).matched is primary


def test_a_minor_match_is_flagged() -> None:
    minor = gap(1, tier=GapTier.MINOR, kind=GapKind.MAINTENANCE)
    m = match_seed(SEED, inputs(minor), S)
    assert m.matched is minor
    assert m.hints == ("matched a minor daily-break gap, not a weekend or holiday gap",)


def test_agreement() -> None:
    open_seed, filled_seed = SEED, SeedGap(D, LEVEL, "filled", marked_invalid=True)
    done = datetime(2024, 3, 1, 18, tzinfo=UTC)
    for status, seed, expected in [
        (GapStatus.OPEN, open_seed, True),
        (GapStatus.PARTIAL, open_seed, True),
        (GapStatus.FILLED, open_seed, False),
        (GapStatus.FILLED, filled_seed, True),
        (GapStatus.OPEN, filled_seed, False),
    ]:
        g = gap(status=status, filled_at=done if status is GapStatus.FILLED else None)
        assert match_seed(seed, inputs(g), S).agrees is expected
    m = match_seed(filled_seed, inputs(gap(status=GapStatus.FILLED, filled_at=done)), S)
    assert "filled 2024-03-01" in m.explanation
    assert "filled (marked no longer valid): agree." in m.explanation


def test_untracked_match_has_no_verdict() -> None:
    inp = inputs(gap(tracked=False))
    assert match_seed(SEED, inp, S).agrees is None
    r = reconcile_seeds([SEED], inp, S)
    assert (r.matched, r.agree, r.disagree, r.no_verdict, r.unmatched) == (1, 0, 0, 1, 0)
    assert "gaps fills" in r.rows[0].explanation


def test_no_history_no_break_no_gap() -> None:
    assert match_seed(SEED, inputs(history=None), S).reason == "no_history"
    before = (datetime(2024, 6, 1, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC))
    m = match_seed(SEED, inputs(history=before), S)
    assert m.reason == "no_history"
    assert "gaps history" in m.explanation
    assert match_seed(SEED, inputs(), S).reason == "no_break"
    assert match_seed(SEED, inputs(breaks=(brk(),)), S).reason == "no_gap"


def test_hint_for_a_break_below_the_minimum() -> None:
    quiet = brk(before=50_000.0, after=50_010.0)  # 0.02% move
    m = match_seed(SEED, inputs(breaks=(quiet,)), S)
    assert m.reason == "no_gap"
    assert m.hints == (
        "weekend break closing 2024-02-09 16:00 CT moved 0.02% (minimum 0.2%), so no gap was "
        "recorded; its prior close 50,000.00 is 0% from the seed level — within tolerance: a "
        "lower minimum would record it",
    )
    far = brk(before=45_000.0, after=45_010.0)
    (hint,) = match_seed(SEED, inputs(breaks=(far,)), S).hints
    assert "is 10% from the seed level" in hint
    assert "within tolerance" not in hint


def test_hint_for_a_break_without_a_price() -> None:
    m = match_seed(SEED, inputs(breaks=(brk(before=None, notes="roll skipped"),)), S)
    assert m.hints == (
        "weekend break closing 2024-02-09 16:00 CT has no prior close: roll skipped",
    )
    m = match_seed(SEED, inputs(breaks=(brk(after=None, notes="no trades"),)), S)
    assert "has no first trade after: no trades" in m.hints[0]


def test_hint_for_the_other_edge() -> None:
    # The fill target is the high edge, so the near edge is the low one, 6% away: no hint.
    far = gap(1, LEVEL + 3_100, zone=(LEVEL + 3_000, LEVEL + 3_100))
    assert match_seed(SEED, inputs(far), S).hints == ()
    # The list's level is the near edge (the low one) of a gap whose target is 1.2% above.
    other = gap(1, LEVEL + 600, zone=(LEVEL, LEVEL + 600))
    m = match_seed(SEED, inputs(other), S)
    assert m.reason == "outside_tolerance"
    assert m.hints == (
        "the seed level is 0% from the price after the cme_session gap of 2024-02-11 "
        "(50,000.00), not its prior close: the list may record the other edge",
    )


def test_hint_for_a_neighbour_week() -> None:
    next_week = gap(1, formed_at=datetime(2024, 2, 18, 23, tzinfo=UTC))
    m = match_seed(SEED, inputs(next_week), S)
    assert m.reason == "no_break"
    assert "(week of 2024-02-19)" in m.hints[0]
    assert "the list's date may be a week off" in m.hints[0]
    prior = gap(1, formed_at=datetime(2024, 2, 4, 23, tzinfo=UTC))
    assert "(week of 2024-02-05)" in match_seed(SEED, inputs(prior), S).hints[0]
    two_weeks = gap(1, formed_at=datetime(2024, 2, 25, 23, tzinfo=UTC))
    assert match_seed(SEED, inputs(two_weeks), S).hints == ()


def test_tolerance_comes_from_settings() -> None:
    g = gap(1, LEVEL * 1.02)
    assert match_seed(SEED, inputs(g), S).matched is None
    assert match_seed(SEED, inputs(g), GapSettings(seed_match_tolerance_pct=0.03)).matched is g


def test_inputs_range_covers_every_week_with_a_margin() -> None:
    start, end = inputs_range(SEED_GAPS)
    for s in SEED_GAPS:
        w0, w1 = seed_week(s.reopen_date)
        assert start <= w0 - timedelta(days=7)
        assert end >= w1 + timedelta(days=7)


def test_report_counts_follow_the_list_order() -> None:
    seeds = [SEED, SeedGap(date(2020, 1, 6), 7_000, "open")]
    r = reconcile_seeds(seeds, inputs(gap()), S)
    assert [x.seed for x in r.rows] == seeds
    assert (r.seeds, r.matched, r.agree, r.unmatched) == (2, 1, 1, 1)


def test_a_break_within_the_tolerance_below_the_minimum_is_not_called_unrecorded() -> None:
    # #15 records a gap whose size is within 1e-9 below the minimum, so there is no hint.
    just_below = brk(before=50_000.0, after=50_000.0 * (1 + S.min_session_gap_pct * (1 - 1e-12)))
    assert match_seed(SEED, inputs(breaks=(just_below,)), S).hints == ()
