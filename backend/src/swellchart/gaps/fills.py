"""Gap fill rules (spec: Gap module › Fill tracking). Pure: no I/O.

A gap's state is folded over the instrument's 1m bars, oldest first, spike bars dropped. The fold is
order-preserving min/max/compare, so splitting the bars anywhere (a checkpoint, a month boundary)
gives exactly the state of one pass (`entered_at` apart: it is not stored, and for a filled gap it
depends on the split). A fill counts only inside one contract: the fold keeps the
range traded by the current contract segment (a run of one `contract_symbol`), and the gap fills at
the first bar after which that range reaches the target.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

import numpy as np
import polars as pl
from numpy.typing import NDArray

from swellchart.domain import Direction, GapKind, GapStatus, GapTier

FILL_RESCAN = timedelta(days=7)  # a live run rescans at least this much 1m data
_MIN = timedelta(minutes=1)

FillAction = Literal["partial", "filled", "reopened"]
_RANK = {GapStatus.OPEN: 0, GapStatus.PARTIAL: 1, GapStatus.FILLED: 2}


def scan_start(kind: GapKind, formed_at: datetime) -> datetime:
    """The first 1m bar a gap's fill is looked for in. A session gap forms at the close of the
    first bar after the break, and that bar counts (a gap filled in its first minute); an FVG forms
    at the close of its third candle, and only later bars count."""
    return formed_at if kind is GapKind.FVG else formed_at - _MIN


def checkpoint_time(end: datetime) -> datetime:
    """UTC midnight at or before `end` minus the rescan window."""
    t = end - FILL_RESCAN
    return datetime(t.year, t.month, t.day, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class FillGap:
    """What the tracker needs of a gap row."""

    id: int
    kind: GapKind
    tier: GapTier
    direction: Direction
    zone_low: float
    zone_high: float
    fill_target: float
    contract_symbol: str | None
    formed_at: datetime

    @property
    def scan_from(self) -> datetime:
        return scan_start(self.kind, self.formed_at)

    @property
    def near(self) -> float:
        """The zone edge price first moved away from (the far edge is the fill target)."""
        return self.zone_high if self.direction is Direction.UP else self.zone_low

    def identity(self) -> tuple[object, ...]:
        """What a checkpoint must still agree with."""
        return (
            self.formed_at,
            self.direction,
            self.zone_low,
            self.zone_high,
            self.fill_target,
            self.contract_symbol,
        )

    def problem(self) -> str | None:
        if not self.zone_low < self.zone_high:
            return f"zone {self.zone_low} to {self.zone_high} is not a zone"
        far = self.zone_low if self.direction is Direction.UP else self.zone_high
        if self.fill_target != far:
            return (
                f"fill target {self.fill_target} is not the {self.direction.value} gap's far edge"
            )
        return None


@dataclass(frozen=True, slots=True)
class FillState:
    seg_contract: str | None  # the contract of the current segment
    seg_low: float  # the range the segment traded
    seg_high: float
    deepest: float  # nearest the target any segment on the gap side came
    farthest: float  # furthest from the zone (highest high of an up gap, lowest low of a down gap)
    filled_at: datetime | None = None
    # When price first entered the zone (the close of that 1m bar), for the `partial` event. Not
    # stored: None if it has not, or did before the bars folded since the stored state. Not part
    # of what a fill is, so two states compare without it.
    entered_at: datetime | None = field(default=None, compare=False)

    @classmethod
    def start(cls, gap: FillGap) -> FillState:
        n = gap.near
        return cls(gap.contract_symbol, n, n, n, n)


@dataclass(frozen=True, slots=True)
class FillResult:
    status: GapStatus
    fill_pct: float
    filled_at: datetime | None
    max_excursion: float
    entered_at: datetime | None = field(default=None, compare=False)


class MinuteArrays:
    """One frame's non-spike 1m bars, sorted, as arrays, with per-contract-run aggregates."""

    def __init__(self, ts: list[datetime], o: list[float], h: list[float], low: list[float],
                 contract: list[str | None]) -> None:  # fmt: skip
        self.ts = ts
        self.contract = contract
        self.o: NDArray[np.float64] = np.asarray(o, dtype=np.float64)
        self.h: NDArray[np.float64] = np.asarray(h, dtype=np.float64)
        self.l: NDArray[np.float64] = np.asarray(low, dtype=np.float64)
        n = len(ts)
        self.run_start = np.zeros(n, dtype=bool)
        self.run_end = np.zeros(n, dtype=np.int64)
        self.run_low = np.zeros(n, dtype=np.float64)
        self.run_high = np.zeros(n, dtype=np.float64)
        i = 0
        while i < n:
            j = i + 1
            while j < n and contract[j] == contract[i]:
                j += 1
            self.run_start[i] = True
            self.run_end[i:j] = j
            self.run_low[i] = self.l[i:j].min()
            self.run_high[i] = self.h[i:j].max()
            i = j

    @classmethod
    def of(cls, frame: pl.DataFrame) -> MinuteArrays:
        real = frame.filter(~pl.col("is_spike")).sort("ts_open")
        return cls(
            real["ts_open"].to_list(),
            real["o"].to_list(),
            real["h"].to_list(),
            real["l"].to_list(),
            real["contract_symbol"].to_list(),
        )

    def index_at(self, ts: datetime) -> int:
        """The index of the first bar opening at or after `ts`."""
        return bisect_left(self.ts, ts)

    def __len__(self) -> int:
        return len(self.ts)


def advance(
    gap: FillGap, state: FillState, bars: MinuteArrays, start: datetime, stop: datetime
) -> FillState:
    """Folds the bars with start <= ts_open < stop (and ts_open >= the gap's scan start) into the
    state. `state` must be the state after every bar before `start`."""
    if state.filled_at is not None:
        return state
    up = gap.direction is Direction.UP
    target = gap.fill_target
    i = bars.index_at(max(start, gap.scan_from))
    end = bars.index_at(stop)
    c, lo, hi = state.seg_contract, state.seg_low, state.seg_high
    deep, far = state.deepest, state.farthest
    entered = state.entered_at
    while i < end:
        j = min(int(bars.run_end[i]), end)
        bc = bars.contract[i]
        if bc != c:  # a roll (or a roll back) starts a new segment at this bar
            c, lo, hi = bc, math.inf, -math.inf
        if bars.run_start[i] and j == bars.run_end[i]:
            rl, rh = float(bars.run_low[i]), float(bars.run_high[i])
        else:
            rl, rh = float(bars.l[i:j].min()), float(bars.h[i:j].max())
        if min(lo, rl) <= target <= max(hi, rh):  # the fill is in [i, j)
            cl = np.minimum(np.minimum.accumulate(bars.l[i:j]), lo)
            ch = np.maximum(np.maximum.accumulate(bars.h[i:j]), hi)
            k = int(np.argmax((cl <= target) & (ch >= target)))
            at = i + k
            if up:
                far = max(far, float(bars.h[i:at].max()) if at > i else far, float(bars.o[at]))
            else:
                far = min(far, float(bars.l[i:at].min()) if at > i else far, float(bars.o[at]))
            # `deepest` is moot once filled; pinning it keeps the state the same however the
            # bars were split.
            return FillState(
                bc, float(cl[k]), float(ch[k]), target, far, bars.ts[at] + _MIN, entered
            )
        lo, hi = min(lo, rl), max(hi, rh)
        was_outside = deep == gap.near
        if up:
            if lo > target:
                deep = min(deep, lo)
            far = max(far, rh)
        else:
            if hi < target:
                deep = max(deep, hi)
            far = min(far, rl)
        if was_outside and deep != gap.near:
            inside = bars.l[i:j] < gap.near if up else bars.h[i:j] > gap.near
            entered = bars.ts[i + int(np.argmax(inside))] + _MIN
        i = j
    return FillState(c, lo, hi, deep, far, None, entered)


def result_of(gap: FillGap, state: FillState) -> FillResult:
    up = gap.direction is Direction.UP
    height = gap.zone_high - gap.zone_low
    excursion = state.farthest - gap.zone_high if up else gap.zone_low - state.farthest
    if state.filled_at is not None:
        return FillResult(GapStatus.FILLED, 1.0, state.filled_at, excursion, state.entered_at)
    depth = gap.zone_high - state.deepest if up else state.deepest - gap.zone_low
    pct = min(max(depth / height, 0.0), 1.0)
    if pct >= 1.0:  # not filled: it never rounds up to "filled"
        pct = math.nextafter(1.0, 0.0)
    status = GapStatus.PARTIAL if pct > 0 else GapStatus.OPEN
    return FillResult(status, pct, None, excursion, state.entered_at)


def fill_action(old: GapStatus, new: GapStatus) -> FillAction | None:
    if old is new:
        return None
    if _RANK[new] < _RANK[old]:
        return "reopened"
    return "filled" if new is GapStatus.FILLED else "partial"
