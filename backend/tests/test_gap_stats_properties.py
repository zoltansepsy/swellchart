from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence

from hypothesis import given
from hypothesis import strategies as st

from swellchart.domain import Direction, GapKind, GapTier, Timeframe
from swellchart.gaps.stats import (
    DAY,
    GroupedStats,
    GroupStats,
    Observation,
    StatsDim,
    StatsKey,
    StatsRow,
    Step,
    Survival,
    _sort_key,
    fill_rates,
    group_stats,
    kaplan_meier,
    size_bucket,
)

observations = st.lists(
    st.builds(Observation, st.integers(0, 200 * DAY), st.booleans()), min_size=0, max_size=60
)


@given(st.lists(st.integers(0, 200 * DAY), min_size=1, max_size=60))
def test_without_censoring_the_rate_is_the_share_filled(times: list[int]) -> None:
    s = kaplan_meier(Observation(t, True) for t in times)
    tau = max(times)
    for r in fill_rates(s)[:-1]:
        assert r.seconds is not None
        if r.seconds <= tau:
            assert r.rate is not None
            assert abs(r.rate - sum(t <= r.seconds for t in times) / len(times)) < 1e-9
        else:
            assert r.rate == 1.0  # the curve reached 0


@given(observations)
def test_sample_sizes_partition_n_and_survival_is_monotone(obs: list[Observation]) -> None:
    s = kaplan_meier(obs)
    for r in fill_rates(s):
        assert r.filled + r.censored + r.beyond == s.n
    values = [step.survival for step in s.steps]
    assert all(0.0 <= v <= 1.0 for v in values)
    assert values == sorted(values, reverse=True)


@given(observations, st.randoms())
def test_input_order_does_not_matter(obs: list[Observation], rnd: random.Random) -> None:
    shuffled = list(obs)
    rnd.shuffle(shuffled)
    assert kaplan_meier(obs) == kaplan_meier(shuffled)


# `group_stats` counts as it reads the rows. The reference is the plain way it did before: one
# observation per gap, then a curve per group.

BOUNDS = [0.001, 0.0025, 0.005, 0.01, 0.02, 0.05]
DIMS: tuple[StatsDim, ...] = ("instrument", "kind", "tier", "tf", "direction", "size_bucket")


def _curve(observations: Iterable[Observation]) -> Survival:
    fills: dict[int, int] = defaultdict(int)
    cens: dict[int, int] = defaultdict(int)
    n = 0
    for o in observations:
        n += 1
        (fills if o.filled else cens)[o.seconds] += 1
    at_risk = n
    s = 1.0
    steps: list[Step] = []
    for t in sorted(fills.keys() | cens.keys()):
        d, c = fills.get(t, 0), cens.get(t, 0)
        s *= 1.0 - d / at_risk
        steps.append(Step(t, at_risk, d, c, s))
        at_risk -= d + c
    return Survival(n, sum(fills.values()), tuple(steps))


def _reference(
    rows: Iterable[StatsRow],
    group_by: Sequence[StatsDim],
    buckets: Collection[int] | None,
    with_curve: bool,
) -> GroupedStats:
    dims = set(group_by)
    untracked = 0
    groups: dict[StatsKey, list[Observation]] = defaultdict(list)
    missing: dict[StatsKey, int] = defaultdict(int)
    for r in rows:
        bucket = size_bucket(r.size, BOUNDS)
        if buckets is not None and bucket not in buckets:
            continue
        key = StatsKey(
            r.instrument_id if "instrument" in dims else None,
            r.kind if "kind" in dims else None,
            r.tier if "tier" in dims else None,
            r.tf if "tf" in dims else None,
            r.direction if "direction" in dims else None,
            bucket if "size_bucket" in dims else None,
        )
        if not r.tracked:
            untracked += 1
            missing[key] += 1
            continue
        groups[key].append(Observation(max(0, r.seconds), r.filled))
    out: list[GroupStats] = []
    for key in sorted(groups.keys() | missing.keys(), key=_sort_key):
        s = _curve(groups.get(key, ()))
        out.append(
            GroupStats(
                key,
                s,
                fill_rates(s),
                s.median_seconds(),
                s.curve() if with_curve else None,
                missing.get(key, 0),
            )
        )
    return GroupedStats(out, untracked)


# Few distinct values, so that rows share groups and times.
rows_ = st.builds(
    StatsRow,
    instrument_id=st.integers(1, 2),
    kind=st.sampled_from(GapKind),
    tier=st.sampled_from(GapTier),
    tf=st.sampled_from([None, Timeframe.H1, Timeframe.H4, Timeframe.D1]),
    direction=st.sampled_from(Direction),
    size=st.sampled_from([0.0, 0.0005, 0.001, 0.003, 0.01, 0.2]),
    tracked=st.booleans(),
    filled=st.booleans(),
    seconds=st.one_of(st.sampled_from([-5, 0, DAY, 7 * DAY]), st.integers(0, 200 * DAY)),
)


@given(
    st.lists(rows_, max_size=60),
    st.lists(st.sampled_from(DIMS), unique=True),
    st.none() | st.sets(st.integers(0, len(BOUNDS))),
    st.booleans(),
)
def test_grouping_is_what_it_was(
    rows: list[StatsRow], group_by: list[StatsDim], buckets: set[int] | None, curve: bool
) -> None:
    got = group_stats(rows, group_by, BOUNDS, size_buckets=buckets, with_curve=curve)
    assert got == _reference(rows, group_by, buckets, curve)


@given(observations, st.integers(-DAY, 201 * DAY))
def test_survival_is_that_of_the_last_step_reached(obs: list[Observation], at: int) -> None:
    s = kaplan_meier(obs)
    reached = [step.survival for step in s.steps if step.seconds <= at]
    assert s.survival_at(at) == (reached[-1] if reached else 1.0)
