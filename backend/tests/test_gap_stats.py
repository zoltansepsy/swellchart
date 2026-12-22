from __future__ import annotations

import pytest

from swellchart.domain import Direction, GapKind, GapTier, Timeframe
from swellchart.gaps.stats import (
    DAY,
    FillRate,
    Observation,
    StatsRow,
    fill_rates,
    group_stats,
    kaplan_meier,
    size_bucket,
    size_buckets,
)

H = 3600
BOUNDS = [0.001, 0.0025, 0.005, 0.01, 0.02, 0.05]


def obs(filled: list[int], open_: list[int]) -> list[Observation]:
    return [Observation(h * H, True) for h in filled] + [Observation(h * H, False) for h in open_]


def rate(rates: list[FillRate], key: str) -> FillRate:
    return next(r for r in rates if r.horizon == key)


def test_hand_computed_kaplan_meier() -> None:
    s = kaplan_meier(obs([0, 2, 2, 12, 48], [2, 20, 200]))
    by_t = {st.seconds // H: st for st in s.steps}
    assert (by_t[0].at_risk, by_t[0].filled, by_t[0].survival) == (8, 1, 0.875)
    assert (by_t[2].at_risk, by_t[2].filled, by_t[2].censored, by_t[2].survival) == (7, 2, 1, 0.625)
    assert (by_t[12].at_risk, by_t[12].filled, by_t[12].survival) == (4, 1, 0.46875)
    assert (by_t[20].at_risk, by_t[20].censored) == (3, 1)
    assert (by_t[48].at_risk, by_t[48].filled, by_t[48].survival) == (2, 1, 0.234375)
    assert by_t[200].censored == 1
    rates = fill_rates(s)
    r24 = rate(rates, "24h")
    assert (r24.rate, r24.filled, r24.censored, r24.beyond) == (0.53125, 4, 2, 2)
    r7 = rate(rates, "7d")
    assert (r7.rate, r7.filled, r7.censored, r7.beyond) == (0.765625, 5, 2, 1)
    for key in ("30d", "90d"):
        r = rate(rates, key)
        assert (r.rate, r.filled, r.censored, r.beyond) == (None, 5, 3, 0)
    td = rate(rates, "to_date")
    assert (td.seconds, td.rate, td.filled, td.censored, td.beyond) == (720000, 0.765625, 5, 3, 0)
    assert s.median_seconds() == 12 * H
    # Dropping the open gaps would say 100% filled.
    assert fill_rates(kaplan_meier(obs([0, 2, 2, 12, 48], [])))[-1].rate == 1.0


def test_a_censoring_tied_with_fills_stays_at_risk() -> None:
    s = kaplan_meier(obs([2, 2], [2]))
    assert s.steps[0].at_risk == 3
    assert s.steps[0].survival == pytest.approx(1 / 3)


def test_curve_ending_in_a_fill_reaches_zero() -> None:
    rates = fill_rates(kaplan_meier(obs([1, 3], [])))
    assert rate(rates, "30d").rate == 1.0
    assert rate(rates, "90d").rate == 1.0
    assert kaplan_meier(obs([1, 3], [])).survival_at(2 * H) == 0.5


def test_all_censored() -> None:
    s = kaplan_meier(obs([], [5, 50]))
    rates = fill_rates(s)
    assert rate(rates, "24h").rate == 0.0
    assert rate(rates, "7d").rate is None
    assert s.median_seconds() is None


def test_empty() -> None:
    rates = fill_rates(kaplan_meier([]))
    assert all(r.rate is None and (r.filled, r.censored, r.beyond) == (0, 0, 0) for r in rates)
    assert rate(rates, "to_date").seconds is None


def test_curve_holds_fill_times_only_and_is_thinned() -> None:
    s = kaplan_meier(obs([1, 2], [3, 4]))
    assert [p.seconds for p in s.curve()] == [H, 2 * H]
    big = kaplan_meier([Observation(i, True) for i in range(1000)])
    curve = big.curve()
    assert len(curve) <= 301
    assert curve[-1].seconds == 999
    assert fill_rates(big)[0].rate == 1.0


@pytest.mark.parametrize(
    ("size", "bucket"),
    [
        (0.0, 0),
        (0.000999, 0),
        (0.001, 1),
        (0.001 * (1 - 1e-12), 1),
        (0.0049999, 2),
        (0.005, 3),
        (0.05, 6),
        (3.0, 6),
    ],
)
def test_size_bucket_boundaries(size: float, bucket: int) -> None:
    assert size_bucket(size, BOUNDS) == bucket


def test_size_bucket_labels() -> None:
    labels = [b.label for b in size_buckets(BOUNDS)]
    assert labels == ["<0.1%", "0.1–0.25%", "0.25–0.5%", "0.5–1%", "1–2%", "2–5%", "≥5%"]
    assert size_buckets(BOUNDS)[0].low == 0.0
    assert size_buckets(BOUNDS)[-1].high is None


def row(
    *,
    inst: int = 1,
    kind: GapKind = GapKind.FVG,
    tier: GapTier = GapTier.MINOR,
    tf: Timeframe | None = Timeframe.H1,
    direction: Direction = Direction.UP,
    size: float = 0.003,
    tracked: bool = True,
    filled: bool = True,
    seconds: int = 100,
) -> StatsRow:
    return StatsRow(inst, kind, tier, tf, direction, size, tracked, filled, seconds)


def test_group_stats_default_dimensions_and_order() -> None:
    rows = [
        row(inst=2),
        row(inst=1, kind=GapKind.MAINTENANCE, tf=None),
        row(inst=1, tf=Timeframe.D1),
        row(inst=1, tf=Timeframe.M15),
        row(inst=1, direction=Direction.DOWN),
        row(inst=1),
    ]
    g = group_stats(rows, ["instrument", "kind", "tier", "tf"], BOUNDS)
    keys = [(x.key.instrument_id, x.key.kind, x.key.tf) for x in g.groups]
    assert keys == [
        (1, GapKind.MAINTENANCE, None),
        (1, GapKind.FVG, Timeframe.M15),
        (1, GapKind.FVG, Timeframe.H1),
        (1, GapKind.FVG, Timeframe.D1),
        (2, GapKind.FVG, Timeframe.H1),
    ]
    assert g.groups[2].survival.n == 2  # both directions pool when direction is not a dimension
    assert g.groups[2].key.direction is None


def test_group_by_direction_and_size_bucket_filter_and_untracked() -> None:
    rows = [
        row(size=0.0001),
        row(size=0.003, direction=Direction.DOWN),
        row(size=0.003, tracked=False),
        row(size=0.03, tracked=False),
        row(size=0.03),
    ]
    g = group_stats(rows, ["direction", "size_bucket"], BOUNDS)
    assert g.untracked == 2
    assert [(x.key.direction, x.key.size_bucket) for x in g.groups] == [
        (Direction.UP, 0),
        (Direction.UP, 2),  # only untracked gaps
        (Direction.UP, 5),
        (Direction.DOWN, 2),
    ]
    only = group_stats(rows, ["size_bucket"], BOUNDS, size_buckets={5})
    assert [x.key.size_bucket for x in only.groups] == [5]
    assert only.untracked == 1  # counted after the bucket filter
    assert group_stats([], ["kind"], BOUNDS).groups == []


def test_group_stats_curve_is_opt_in() -> None:
    rows = [row(seconds=DAY), row(seconds=2 * DAY, filled=False)]
    assert group_stats(rows, [], BOUNDS).groups[0].curve is None
    curve = group_stats(rows, [], BOUNDS, with_curve=True).groups[0].curve
    assert curve is not None
    assert [p.seconds for p in curve] == [DAY]


def test_median_when_survival_lands_exactly_on_a_half() -> None:
    # S(7 d) = 15/22 * 14/15 * 11/14 = 1/2 exactly; the float product is 0.5000000000000001.
    d = 24
    s = kaplan_meier(obs([18] * 7 + [6 * d] + [7 * d] * 3, [30 * d] * 11))
    assert s.median_seconds() == 7 * DAY


def test_untracked_gaps_are_counted_per_group() -> None:
    rows = [
        row(),
        row(tracked=False),
        row(tracked=False),
        row(inst=2, tracked=False),
        row(inst=3, tf=Timeframe.D1),
    ]
    g = group_stats(rows, ["instrument", "tf"], BOUNDS)
    got = {x.key.instrument_id: (x.survival.n, x.untracked) for x in g.groups}
    assert got == {1: (1, 2), 2: (0, 1), 3: (1, 0)}
    assert g.untracked == 3
    only = next(x for x in g.groups if x.key.instrument_id == 2)
    assert all(r.rate is None for r in only.rates)
    assert only.median_seconds is None
