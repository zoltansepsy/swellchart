"""The ZigZag: an online swing detector whose state can be saved and restored (spec: Swing
detection).

One `ZigZag` runs per instrument, timeframe and sensitivity. It tracks one provisional extreme.
When price reverses from it by the threshold, the extreme becomes a confirmed pivot and the
reversal starts the next provisional extreme. Feeding bars in chunks gives exactly what feeding
them all at once gives, because everything the next bar needs is in `ZigZagState`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, NamedTuple, Protocol

import polars as pl

from swellchart.data.timeframes import bucket_end
from swellchart.domain import Direction, PivotKind, Timeframe
from swellchart.indicators import Wilder, WilderState
from swellchart.swings.levels import LevelSpec, Measure, ThresholdMode
from swellchart.swings.model import Pivot

# A reversal counts when it reaches the threshold within this relative tolerance, which absorbs
# float noise such as ln(110) - ln(100) against ln(1.1).
REVERSAL_RTOL = 1e-9

BarOrder = Literal["HL", "LH"]  # which of the bar's extremes came first


class BarRow(NamedTuple):
    ts_open: datetime
    o: float
    h: float
    l: float  # noqa: E741
    c: float
    contract_symbol: str | None


class OrderSource(Protocol):
    def __call__(self, bar: BarRow) -> BarOrder: ...


@dataclass(frozen=True, slots=True)
class Extreme:
    ts: datetime
    price: float  # raw price
    threshold: float  # θ needed to confirm this extreme, in the level's measure; fixed when set


_NO_ATR = WilderState(None, 0, 0.0)


@dataclass(frozen=True, slots=True)
class ZigZagState:
    processed_through: datetime | None = None  # ts_open of the last bar fed (spike bars count)
    # UP: tracking a provisional high; DOWN: a provisional low; None: searching for the first pivot.
    trend: Direction | None = None
    high: Extreme | None = None  # searching: highest high so far; UP: the provisional high
    low: Extreme | None = None  # searching: lowest low so far; DOWN: the provisional low
    atr: WilderState = field(default=_NO_ATR)  # ATR mode only, in the level's scale
    prev_close: float | None = None  # last non-spike close in the level's scale (ATR mode only)


def _up(measure: Measure, ref: float, p: float) -> float:
    """How far p is above ref."""
    if measure is Measure.RATIO:
        return (p - ref) / ref
    if measure is Measure.LOG:
        return math.log(p) - math.log(ref)
    return p - ref


def _down(measure: Measure, ref: float, p: float) -> float:
    """How far p is below ref."""
    if measure is Measure.RATIO:
        return (ref - p) / ref
    if measure is Measure.LOG:
        return math.log(ref) - math.log(p)
    return ref - p


def _reversed_up(measure: Measure, low: Extreme, p: float) -> bool:
    return _up(measure, low.price, p) >= low.threshold * (1 - REVERSAL_RTOL)


def _reversed_down(measure: Measure, high: Extreme, p: float) -> bool:
    return _down(measure, high.price, p) >= high.threshold * (1 - REVERSAL_RTOL)


_Core = tuple[Direction | None, Extreme | None, Extreme | None, Pivot | None]


def _event(
    measure: Measure,
    tf: Timeframe,
    is_high: bool,
    core: _Core,
    ts: datetime,
    p: float,
    theta: float,
) -> _Core:
    """One extreme of a bar (its high or its low) applied to the tracked state. Pure.

    A bar holds at most one pivot, and a pivot is confirmed only by a later bar: an extreme set on
    this bar (`ts`) can never be reversed by this same bar."""
    trend, high, low, _ = core
    if is_high:
        if trend is Direction.UP:
            if high is None:
                raise RuntimeError("an up leg has no high")
            if p > high.price:  # equal highs keep the first
                high = Extreme(ts, p, theta)
            return trend, high, low, None
        if low is not None and low.ts < ts and _reversed_up(measure, low, p):
            pivot = Pivot(low.ts, low.price, PivotKind.LOW, bucket_end(ts, tf))
            return Direction.UP, Extreme(ts, p, theta), None, pivot
        if trend is None and (high is None or p > high.price):
            high = Extreme(ts, p, theta)
        return trend, high, low, None
    if trend is Direction.DOWN:
        if low is None:
            raise RuntimeError("a down leg has no low")
        if p < low.price:  # equal lows keep the first
            low = Extreme(ts, p, theta)
        return trend, high, low, None
    if high is not None and high.ts < ts and _reversed_down(measure, high, p):
        pivot = Pivot(high.ts, high.price, PivotKind.HIGH, bucket_end(ts, tf))
        return Direction.DOWN, None, Extreme(ts, p, theta), pivot
    if trend is None and (low is None or p < low.price):
        low = Extreme(ts, p, theta)
    return trend, high, low, None


def _bar(
    measure: Measure,
    tf: Timeframe,
    order: BarOrder,
    core: _Core,
    ts: datetime,
    h: float,
    low: float,
    theta: float,
) -> _Core:
    first, second = ((True, h), (False, low)) if order == "HL" else ((False, low), (True, h))
    core = _event(measure, tf, first[0], core, ts, first[1], theta)
    pivot = core[3]
    core = _event(measure, tf, second[0], core, ts, second[1], theta)
    # The guard makes a second pivot on one bar impossible.
    return core[0], core[1], core[2], pivot if core[3] is None else core[3]


def provisional_of(s: ZigZagState) -> Pivot | None:
    """The unconfirmed extreme of the last leg; None while searching."""
    if s.trend is Direction.UP and s.high is not None:
        return Pivot(s.high.ts, s.high.price, PivotKind.HIGH, None)
    if s.trend is Direction.DOWN and s.low is not None:
        return Pivot(s.low.ts, s.low.price, PivotKind.LOW, None)
    return None


@dataclass(frozen=True, slots=True)
class BarColumns:
    """The bars of a frame as Python lists. Converting a long history is slow, and the three
    levels of one run read the same bars, so a run converts once and slices."""

    ts: list[datetime]
    o: list[float]
    h: list[float]
    low: list[float]
    c: list[float]
    contract: list[str | None]
    spike: list[bool]

    @classmethod
    def of(cls, bars: pl.DataFrame) -> BarColumns:
        return cls(
            bars["ts_open"].to_list(),
            bars["o"].to_list(),
            bars["h"].to_list(),
            bars["l"].to_list(),
            bars["c"].to_list(),
            bars["contract_symbol"].to_list(),
            bars["is_spike"].to_list(),
        )

    def __len__(self) -> int:
        return len(self.ts)

    def slice(self, start: int, stop: int) -> BarColumns:
        return BarColumns(
            self.ts[start:stop],
            self.o[start:stop],
            self.h[start:stop],
            self.low[start:stop],
            self.c[start:stop],
            self.contract[start:stop],
            self.spike[start:stop],
        )


class ZigZag:
    def __init__(
        self, spec: LevelSpec, order: OrderSource, state: ZigZagState | None = None
    ) -> None:
        self._spec = spec
        self._order = order
        self._state = state or ZigZagState()

    @property
    def state(self) -> ZigZagState:
        return self._state

    @property
    def provisional(self) -> Pivot | None:
        return provisional_of(self._state)

    def feed(self, bars: pl.DataFrame | BarColumns) -> list[Pivot]:
        """Bars in the candle schema, oldest first, each with ts_open > processed_through
        (otherwise ValueError). Returns the pivots these bars confirmed, in order."""
        cols = bars if isinstance(bars, BarColumns) else BarColumns.of(bars)
        if not cols.ts:
            return []
        spec = self._spec
        tf = spec.timeframe
        measure = spec.measure
        atr_mode = spec.threshold.mode is ThresholdMode.ATR
        k = spec.threshold.value
        order_of = self._order
        s = self._state
        last = s.processed_through
        trend, high, low = s.trend, s.high, s.low
        wilder = Wilder.restore(spec.atr_period, s.atr)
        prev_close = s.prev_close
        use_log = measure is Measure.LOG
        out: list[Pivot] = []
        for ts, o, h, lo, c, contract, spike in zip(
            cols.ts, cols.o, cols.h, cols.low, cols.c, cols.contract, cols.spike, strict=True
        ):
            if last is not None and ts <= last:
                raise ValueError(f"bar {ts} is not after the last processed bar {last}")
            last = ts
            if spike:
                continue
            if atr_mode:
                if use_log:
                    hh, ll, cc = math.log(h), math.log(lo), math.log(c)
                else:
                    hh, ll, cc = h, lo, c
                tr = hh - ll
                if prev_close is not None:
                    tr = max(tr, abs(hh - prev_close), abs(ll - prev_close))
                value = wilder.update(tr)
                prev_close = cc
                if value is None:
                    continue
                theta = k * value
            else:
                theta = k
            if trend is Direction.UP and high is not None:
                # Most bars neither extend the leg's extreme nor reverse it.
                if not _reversed_down(measure, high, lo):
                    if h > high.price:
                        high = Extreme(ts, h, theta)
                    continue
            elif trend is Direction.DOWN and low is not None and not _reversed_up(measure, low, h):
                if lo < low.price:
                    low = Extreme(ts, lo, theta)
                continue
            core: _Core = (trend, high, low, None)
            if trend is None:
                hl = _bar(measure, tf, "HL", core, ts, h, lo, theta)
                lh = _bar(measure, tf, "LH", core, ts, h, lo, theta)
                if hl != lh:
                    which = order_of(BarRow(ts, o, h, lo, c, contract))
                    hl = hl if which == "HL" else lh
                core = hl
            else:
                ambiguous = False
                if trend is Direction.UP:
                    if high is None:
                        raise RuntimeError("an up leg has no high")
                    ambiguous = h > high.price and _reversed_down(measure, high, lo)
                else:
                    if low is None:
                        raise RuntimeError("a down leg has no low")
                    ambiguous = lo < low.price and _reversed_up(measure, low, h)
                which = order_of(BarRow(ts, o, h, lo, c, contract)) if ambiguous else "HL"
                core = _bar(measure, tf, which, core, ts, h, lo, theta)
            trend, high, low, pivot = core
            if pivot is not None:
                out.append(pivot)
        self._state = ZigZagState(last, trend, high, low, wilder.state(), prev_close)
        return out


@dataclass(frozen=True, slots=True)
class ZigZagRun:
    pivots: tuple[Pivot, ...]  # confirmed, oldest first
    provisional: Pivot | None
    state: ZigZagState


def detect_pivots(bars: pl.DataFrame, spec: LevelSpec, order: OrderSource) -> ZigZagRun:
    """Full recomputation: a fresh ZigZag fed every bar."""
    zz = ZigZag(spec, order)
    pivots = zz.feed(bars)
    return ZigZagRun(tuple(pivots), zz.provisional, zz.state)
