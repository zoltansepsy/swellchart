"""Kaplan–Meier time-to-fill statistics (spec: Gap module, Fill statistics; domain fact 5).

Each tracked computed gap gives one observation (T_i, δ_i) with the time origin `formed_at`:

- filled: T_i = filled_at − formed_at, δ_i = 1;
- open or partial: T_i = C_i − formed_at, δ_i = 0, where C_i is the fill watermark of its instrument
  (capped at now; now when it has none). The gap is followed that long and has not filled yet.

T_i is calendar time in whole seconds, never negative (a first-minute fill is 0).

Let t_1 < … < t_k be the distinct values of T_i. At t_j: d_j fills, c_j censorings, and n_j = the
number of gaps with T_i ≥ t_j at risk. Ties: a censoring at the same time as a fill is still at risk
at that time (censoring happens just after the fills), so n_{j+1} = n_j − d_j − c_j.

    S(t) = Π over t_j ≤ t of (1 − d_j / n_j);   S(t) = 1 before t_1.

S is right-continuous: a fill at exactly t counts as filled by t. τ = max T_i. The fill rate at
horizon h is F(h) = 1 − S(h), defined iff n > 0 and (h ≤ τ or S(τ) = 0); otherwise `None`: no gap
was followed that long and the curve has not reached 0. Sample sizes at h always accompany the
rate and add up to n: `filled` = fills with T ≤ h, `censored` = open gaps with T ≤ h, `beyond` =
gaps with T > h. "To date" is 1 − S(τ). The median is the first t_j with S(t_j) ≤ 0.5.

Dropping the open gaps instead of censoring them would overstate every rate.
"""

from __future__ import annotations

import bisect
import math
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from swellchart.domain import Direction, GapKind, GapTier, Timeframe

StatsDim = Literal["instrument", "kind", "tier", "tf", "direction", "size_bucket"]
DEFAULT_GROUP_BY: tuple[StatsDim, ...] = ("instrument", "kind", "tier", "tf")
HorizonKey = Literal["24h", "7d", "30d", "90d", "to_date"]
DAY = 86_400
HORIZONS: tuple[tuple[HorizonKey, int], ...] = (
    ("24h", DAY),
    ("7d", 7 * DAY),
    ("30d", 30 * DAY),
    ("90d", 90 * DAY),
)
MAX_CURVE_POINTS = 300
_TOL = 1e-9
_TOL_S = 1e-12


def size_bucket(size: float, bounds: Sequence[float]) -> int:
    """Index of the bucket: the number of boundaries b with b <= size * (1 + 1e-9)."""
    return bisect.bisect_right(bounds, size * (1 + _TOL))


@dataclass(frozen=True, slots=True)
class SizeBucket:
    index: int
    low: float  # a fraction; 0 for bucket 0
    high: float | None  # None for the last bucket
    label: str


def _pct(x: float) -> str:
    return f"{round(x * 100, 6):g}%"


def size_buckets(bounds: Sequence[float]) -> list[SizeBucket]:
    out = [SizeBucket(0, 0.0, bounds[0], f"<{_pct(bounds[0])}")]
    for i, low in enumerate(bounds):
        if i + 1 < len(bounds):
            high = bounds[i + 1]
            out.append(SizeBucket(i + 1, low, high, f"{round(low * 100, 6):g}–{_pct(high)}"))
        else:
            out.append(SizeBucket(i + 1, low, None, f"≥{_pct(low)}"))
    return out


@dataclass(frozen=True, slots=True)
class Observation:
    seconds: int  # >= 0
    filled: bool


@dataclass(frozen=True, slots=True)
class Step:
    seconds: int  # a distinct observation time t_j
    at_risk: int  # n_j
    filled: int  # d_j
    censored: int  # c_j
    survival: float  # S(t_j), just after t_j


@dataclass(frozen=True, slots=True)
class Survival:
    n: int
    filled: int
    steps: tuple[Step, ...]  # every distinct time, fills and censorings, ascending

    def tau(self) -> int | None:
        return self.steps[-1].seconds if self.steps else None

    def survival_at(self, seconds: int) -> float:
        i = bisect.bisect_right(self.steps, seconds, key=lambda s: s.seconds)
        return self.steps[i - 1].survival if i else 1.0

    def defined_at(self, seconds: int) -> bool:
        tau = self.tau()
        return tau is not None and (seconds <= tau or self.steps[-1].survival == 0.0)

    def counts_at(self, seconds: int) -> tuple[int, int, int]:
        """(filled, censored, beyond) at a horizon; they add up to n."""
        filled = censored = 0
        for s in self.steps:
            if s.seconds > seconds:
                break
            filled += s.filled
            censored += s.censored
        return filled, censored, self.n - filled - censored

    def median_seconds(self) -> int | None:
        for s in self.steps:
            if s.survival <= 0.5 + _TOL_S:  # a product of fractions can land just above 0.5
                return s.seconds
        return None

    def curve(self, max_points: int = MAX_CURVE_POINTS) -> list[Step]:
        """One point per distinct fill time, thinned to about `max_points`; the last is kept."""
        points = [s for s in self.steps if s.filled > 0]
        if len(points) <= max_points:
            return points
        k = math.ceil(len(points) / max_points)
        kept = points[k - 1 :: k]
        if kept[-1] is not points[-1]:
            kept.append(points[-1])
        return kept


def kaplan_meier(observations: Iterable[Observation]) -> Survival:
    fills: dict[int, int] = defaultdict(int)
    censored: dict[int, int] = defaultdict(int)
    for o in observations:
        (fills if o.filled else censored)[o.seconds] += 1
    return _survival(fills, censored)


def _survival(fills: Mapping[int, int], censored: Mapping[int, int]) -> Survival:
    """The curve from the number of fills and of censorings at each time."""
    filled = sum(fills.values())
    n = at_risk = filled + sum(censored.values())
    s = 1.0
    steps: list[Step] = []
    for t in sorted(fills.keys() | censored.keys()):
        d, c = fills.get(t, 0), censored.get(t, 0)
        s *= 1.0 - d / at_risk
        steps.append(Step(t, at_risk, d, c, s))
        at_risk -= d + c
    return Survival(n, filled, tuple(steps))


@dataclass(frozen=True, slots=True)
class FillRate:
    horizon: HorizonKey
    seconds: int | None  # the horizon; for to_date the longest observation (None if n == 0)
    rate: float | None
    filled: int
    censored: int
    beyond: int


def fill_rates(s: Survival) -> list[FillRate]:
    out: list[FillRate] = []
    for key, h in HORIZONS:
        filled, censored, beyond = s.counts_at(h)
        rate = 1.0 - s.survival_at(h) if s.defined_at(h) else None
        out.append(FillRate(key, h, rate, filled, censored, beyond))
    tau = s.tau()
    if tau is None:
        out.append(FillRate("to_date", None, None, 0, 0, 0))
    else:
        out.append(FillRate("to_date", tau, 1.0 - s.survival_at(tau), s.filled, s.n - s.filled, 0))
    return out


@dataclass(frozen=True, slots=True)
class StatsRow:  # one computed gap, from the store
    instrument_id: int
    kind: GapKind
    tier: GapTier
    tf: Timeframe | None
    direction: Direction
    size: float  # (zone_high - zone_low) / fill_target
    tracked: bool  # has a gap_fill checkpoint for its current identity
    filled: bool
    seconds: int


@dataclass(frozen=True, slots=True)
class StatsKey:  # None for a dimension not grouped by (tf is also None for session gaps)
    instrument_id: int | None = None
    kind: GapKind | None = None
    tier: GapTier | None = None
    tf: Timeframe | None = None
    direction: Direction | None = None
    size_bucket: int | None = None


@dataclass(frozen=True, slots=True)
class GroupStats:
    key: StatsKey
    survival: Survival
    rates: list[FillRate]
    median_seconds: int | None
    curve: list[Step] | None
    untracked: int  # gaps of this group with no fill state yet: left out of `survival`


@dataclass(frozen=True, slots=True)
class GroupedStats:
    groups: list[GroupStats]
    untracked: int  # every group's untracked gaps together


_ORDER = {e: i for i, e in enumerate([*GapKind, *GapTier, *Timeframe, *Direction])}


def _sort_key(k: StatsKey) -> tuple[int, ...]:
    def o(v: GapKind | GapTier | Timeframe | Direction | None) -> int:
        return -1 if v is None else _ORDER[v]

    return (
        -1 if k.instrument_id is None else k.instrument_id,
        o(k.kind),
        o(k.tier),
        o(k.tf),
        o(k.direction),
        -1 if k.size_bucket is None else k.size_bucket,
    )


def group_stats(
    rows: Iterable[StatsRow],
    group_by: Sequence[StatsDim],
    bounds: Sequence[float],
    *,
    size_buckets: Collection[int] | None = None,  # filter on the bucket index; None = all
    with_curve: bool = False,
) -> GroupedStats:
    dims = set(group_by)
    by_instrument, by_kind = "instrument" in dims, "kind" in dims
    by_tier, by_tf = "tier" in dims, "tf" in dims
    by_direction, by_bucket = "direction" in dims, "size_bucket" in dims
    need_bucket = by_bucket or size_buckets is not None
    untracked = 0
    # The loop runs once per gap: plain tuples as keys, and the times counted as they come.
    groups: dict[tuple[Any, ...], tuple[dict[int, int], dict[int, int]]] = {}
    missing: dict[tuple[Any, ...], int] = defaultdict(int)
    for r in rows:
        bucket = None
        if need_bucket:
            bucket = size_bucket(r.size, bounds)
            if size_buckets is not None and bucket not in size_buckets:
                continue
        key = (  # in the order of StatsKey's fields
            r.instrument_id if by_instrument else None,
            r.kind if by_kind else None,
            r.tier if by_tier else None,
            r.tf if by_tf else None,
            r.direction if by_direction else None,
            bucket if by_bucket else None,
        )
        if not r.tracked:
            untracked += 1
            missing[key] += 1
            continue
        times = groups.get(key)
        if times is None:
            times = groups[key] = ({}, {})
        at = times[0] if r.filled else times[1]
        seconds = r.seconds if r.seconds > 0 else 0
        at[seconds] = at.get(seconds, 0) + 1
    keys = {StatsKey(*key): key for key in groups.keys() | missing.keys()}
    out: list[GroupStats] = []
    for named in sorted(keys, key=_sort_key):
        s = _survival(*groups.get(keys[named], ({}, {})))
        out.append(
            GroupStats(
                named,
                s,
                fill_rates(s),
                s.median_seconds(),
                s.curve() if with_curve else None,
                missing.get(keys[named], 0),
            )
        )
    return GroupedStats(out, untracked)
