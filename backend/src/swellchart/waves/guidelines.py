"""Guideline scores from 0 to 1 (spec: Guideline scores).

Fibonacci closeness is s = exp(-(d / sigma)^2). Only complete waves are scored: the unfinished
wave's current extent is not. A guideline whose inputs are missing is absent from the result.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

import polars as pl

from swellchart.data.timeframes import DURATION, POLARS_EVERY
from swellchart.domain import Direction, Guideline, Pattern, Timeframe
from swellchart.indicators import atr, macd, rsi
from swellchart.settings import PriceScale, WaveSettings
from swellchart.waves.measure import Geometry
from swellchart.waves.model import WaveCount
from swellchart.waves.rules import Validation
from swellchart.waves.subwaves import SubwaveStatus

# Constants the spec leaves open; all to calibrate in M7.
W2_PREFERRED = (0.5, 0.618)  # wave 2 retraces half to 61.8% of wave 1
W2_ACCEPT = (0.382, 0.786)  # accepted band, worth half
ACCEPT_BAND_SCORE = 0.5
W3_PREFERRED = (1.0, 1.618, 2.618)  # wave 3 as a multiple of wave 1
W4_PREFERRED = (0.236, 0.382)  # wave 4 retraces this share of wave 3
W5_EQUAL_W1 = 1.0
W5_OF_W1_TO_W3 = 0.618  # wave 5 as a share of waves 1 to 3 together
W5_EXTENDED = 1.618  # wave 5 as a multiple of wave 1 when wave 3 did not extend
W3_EXTENDED_FROM = 1.618  # wave 3 counts as extended from this multiple of wave 1
ALTERNATION_DEPTH_STEP = 0.236  # retracements this far apart alternate fully
ALTERNATION_TIME_RATIO = 2.0  # durations this far apart alternate fully
CHANNEL_SIGMA_ATR = 1.0  # distance from the channel line that costs 1 - exp(-1)
ZIGZAG_B_BAND = (0.382, 0.786)
ZIGZAG_C_PREFERRED = (0.618, 1.0, 1.618)
FLAT_REGULAR_B = (0.9, 1.05)
FLAT_REGULAR_C = (1.0, 1.15)
FLAT_EXPANDED_B = (1.236, 1.382)
FLAT_EXPANDED_C = 1.618
TRIANGLE_LEG_BAND = (0.618, 0.8)  # spec: Triangle, each leg against the previous
DIAGONAL_RETRACE_BAND = (0.66, 0.81)  # assumption (Frost & Prechter): diagonal waves 2 and 4
COMBINATION_PREFERRED = (0.618, 1.0, 1.618)  # assumption: Y against W and Z against Y
SUBDIVISION_EXTRA_LEGS_SCORE = 1.0  # finer legs that group into the right structure are a match

Target = float | tuple[float, float]


def fib_closeness(x: float, targets: Sequence[Target], sigma: float) -> float:
    """exp(-(d/sigma)^2) with d the distance to the nearest target: |x - r| for a ratio, 0
    inside a band (lo, hi) and the distance to its nearer edge outside."""
    d = min(_distance(x, t) for t in targets)
    return math.exp(-((d / sigma) ** 2))


def _distance(x: float, target: Target) -> float:
    if isinstance(target, tuple):
        lo, hi = target
        return 0.0 if lo <= x <= hi else (lo - x if x < lo else x - hi)
    return abs(x - target)


@dataclass(frozen=True, slots=True)
class BarContext:
    """Closed bars as of T with what the guidelines read. Spike bars are dropped (as the ZigZag
    skips them). Indicators follow swellchart.indicators (TradingView definitions)."""

    as_of: datetime | None
    ts: tuple[datetime, ...]
    volume: tuple[float, ...]
    rsi: tuple[float | None, ...]  # RSI(14) of raw closes
    macd_hist: tuple[float | None, ...]  # MACD(12, 26, 9) histogram of raw closes
    atr_linear: tuple[float | None, ...]  # ATR of prices
    atr_log: tuple[float | None, ...]  # ATR of ln h, ln l, ln c
    _by_ts: dict[datetime, int] = field(init=False, repr=False, compare=False, default_factory=dict)

    @classmethod
    def of(
        cls,
        bars: pl.DataFrame,
        *,
        timeframe: Timeframe,
        as_of: datetime | None = None,
        atr_period: int = 14,
    ) -> BarContext:
        frame = bars
        if "is_spike" in frame.columns:
            frame = frame.filter(~pl.col("is_spike").fill_null(False))
        if as_of is not None:
            closed = pl.col("ts_open").dt.truncate(POLARS_EVERY[timeframe]) + DURATION[timeframe]
            frame = frame.filter(closed <= as_of)
        frame = frame.sort("ts_open")
        log = frame.select(
            "ts_open",
            pl.col("o").log(),
            pl.col("h").log(),
            pl.col("l").log(),
            pl.col("c").log(),
        )
        hist = macd(frame["c"])["hist"]
        return cls(
            as_of=as_of,
            ts=tuple(frame["ts_open"].to_list()),
            volume=tuple(frame["v"].to_list()),
            rsi=tuple(rsi(frame["c"], 14).to_list()),
            macd_hist=tuple(hist.to_list()),
            atr_linear=tuple(atr(frame, atr_period).to_list()),
            atr_log=tuple(atr(log, atr_period).to_list()),
        )

    def __post_init__(self) -> None:
        object.__setattr__(self, "_by_ts", {t: i for i, t in enumerate(self.ts)})

    def index(self, ts: datetime) -> int | None:
        """The position of the bar opening exactly at `ts`, else None."""
        return self._by_ts.get(ts)

    def wave_bars(self, start: datetime, end: datetime) -> range | None:
        """Bars of a wave: the one after `start`'s bar through `end`'s bar. None if either bar
        is missing."""
        a, b = self.index(start), self.index(end)
        if a is None or b is None:
            return None
        return range(a + 1, b + 1)

    def atr(self, i: int, scale: PriceScale) -> float | None:
        series = self.atr_log if scale == "log" else self.atr_linear
        return series[i]


def guideline_scores(
    count: WaveCount,
    g: Geometry,
    validation: Validation,
    settings: WaveSettings,
    bars: BarContext | None,
) -> dict[Guideline, float]:
    """The guidelines whose inputs exist, each in [0, 1], in `Guideline` order."""
    scores: dict[Guideline, float | None] = {}
    sigma = settings.fib_sigma
    done = len(count.complete_waves())  # waves 1..done are complete

    def length(w: int) -> float:
        return g.length(w)

    if count.pattern is Pattern.IMPULSE:
        if done >= 2 and length(1) > 0:
            r = length(2) / length(1)
            scores[Guideline.W2_RETRACE] = max(
                fib_closeness(r, W2_PREFERRED, sigma),
                ACCEPT_BAND_SCORE * fib_closeness(r, [W2_ACCEPT], sigma),
            )
        if done >= 3 and length(1) > 0:
            scores[Guideline.W3_EXTENSION] = fib_closeness(
                length(3) / length(1), W3_PREFERRED, sigma
            )
        if done >= 4 and length(3) > 0:
            scores[Guideline.W4_RETRACE] = fib_closeness(length(4) / length(3), W4_PREFERRED, sigma)
        if done >= 5 and length(1) > 0 and g.y[3] > g.y[0]:
            l1, l5 = length(1), length(5)
            best = max(
                fib_closeness(l5 / l1, [W5_EQUAL_W1], sigma),
                fib_closeness(l5 / (g.y[3] - g.y[0]), [W5_OF_W1_TO_W3], sigma),
            )
            if length(3) / l1 < W3_EXTENDED_FROM:
                best = max(best, fib_closeness(l5 / l1, [W5_EXTENDED], sigma))
            scores[Guideline.W5_LENGTH] = best
        if done >= 4 and length(1) > 0 and length(3) > 0:
            scores[Guideline.ALTERNATION] = _alternation(g)
        if done >= 5 and bars is not None:
            scores[Guideline.CHANNEL] = _channel(count, g, bars)
        if done >= 3 and bars is not None:
            scores[Guideline.MOMENTUM] = _momentum(count, bars, done)
            scores[Guideline.VOLUME] = _volume(count, bars, done)
    elif count.pattern is Pattern.ZIGZAG:
        if done >= 2 and length(1) > 0:
            scores[Guideline.ZIGZAG_B_RETRACE] = fib_closeness(
                length(2) / length(1), [ZIGZAG_B_BAND], sigma
            )
        if done >= 3 and length(1) > 0:
            scores[Guideline.ZIGZAG_C_VS_A] = fib_closeness(
                length(3) / length(1), ZIGZAG_C_PREFERRED, sigma
            )
    elif count.pattern is Pattern.FLAT:
        # The variant is only a label: B and C are scored against the nearer of the regular and
        # expanded targets, so the score is continuous where the variants meet.
        variant = validation.flat_variant
        if done >= 2 and variant is not None and length(1) > 0:
            b = length(2) / length(1)
            scores[Guideline.FLAT_B_RETRACE] = max(
                fib_closeness(b, [FLAT_REGULAR_B], sigma),
                fib_closeness(b, [FLAT_EXPANDED_B], sigma),
            )
        if done >= 3 and variant is not None and length(1) > 0:
            c = length(3) / length(1)
            scores[Guideline.FLAT_C_VS_A] = max(
                fib_closeness(c, [FLAT_REGULAR_C], sigma),
                fib_closeness(c, [FLAT_EXPANDED_C], sigma),
            )
    elif count.pattern in (Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL):
        # Both retracements or none: wave 2 alone says too little to tell a diagonal from the
        # impulses and zigzags that fit the same pivots.
        retraces = [
            fib_closeness(length(w) / length(w - 1), [DIAGONAL_RETRACE_BAND], sigma)
            for w in (2, 4)
            if done >= 4 and length(w - 1) > 0
        ]
        if retraces:
            scores[Guideline.DIAGONAL_RETRACE] = sum(retraces) / len(retraces)
    elif count.pattern is Pattern.CONTRACTING_TRIANGLE:
        legs = [
            fib_closeness(length(w) / length(w - 1), [TRIANGLE_LEG_BAND], sigma)
            for w in range(2, 6)
            if done >= w and length(w - 1) > 0
        ]
        if legs:
            scores[Guideline.TRIANGLE_LEGS] = sum(legs) / len(legs)
    elif count.pattern is Pattern.COMBINATION:
        parts = [
            fib_closeness(length(w) / length(w - 2), COMBINATION_PREFERRED, sigma)
            for w in (3, 5)
            if done >= w and length(w - 2) > 0
        ]
        if parts:
            scores[Guideline.COMBINATION_LEGS] = sum(parts) / len(parts)
    scores[Guideline.SUBDIVISION] = _subdivision(count, validation)
    return {gl: scores[gl] for gl in Guideline if scores.get(gl) is not None}  # type: ignore[misc]


def _alternation(g: Geometry) -> float:
    r2, r4 = g.length(2) / g.length(1), g.length(4) / g.length(3)
    d2, d4 = g.duration(2), g.duration(4)
    c_depth = min(1.0, abs(r2 - r4) / ALTERNATION_DEPTH_STEP)
    c_time = 0.0
    if d2 > 0 and d4 > 0 and (r2 == r4 or (r2 > r4) == (d2 < d4)):
        c_time = min(1.0, abs(math.log(d2 / d4)) / math.log(ALTERNATION_TIME_RATIO))
    return (c_depth + c_time) / 2


def _channel(count: WaveCount, g: Geometry, bars: BarContext) -> float | None:
    i5 = bars.index(count.points[5].ts)
    if i5 is None:
        return None
    atr_value = bars.atr(i5, count.scale)
    if atr_value is None or atr_value <= 0:
        return None
    y, t = g.y, g.t
    slope = (y[4] - y[2]) / (t[4] - t[2])
    line = y[3] + slope * (t[5] - t[3])
    d = abs(y[5] - line) / atr_value
    return math.exp(-((d / CHANNEL_SIGMA_ATR) ** 2))


def _momentum(count: WaveCount, bars: BarContext, done: int) -> float | None:
    up = count.direction is Direction.UP

    # Only the values a wave covers are oriented: this runs for every candidate.
    def rsi_o(v: float) -> float:
        return v if up else 100.0 - v

    def hist_o(v: float) -> float:
        return v if up else -v

    def peak(
        series: Sequence[float | None], orient: Callable[[float], float], w: int
    ) -> float | None:
        rng = bars.wave_bars(count.points[w - 1].ts, count.points[w].ts)
        if rng is None:
            return None
        values = [orient(v) for v in series[rng.start : rng.stop] if v is not None]
        return max(values) if values else None

    parts: list[float] = []
    for series, orient in ((bars.rsi, rsi_o), (bars.macd_hist, hist_o)):
        p1, p3 = peak(series, orient, 1), peak(series, orient, 3)
        p5 = peak(series, orient, 5) if done >= 5 else None
        if p1 is None or p3 is None or (done >= 5 and p5 is None):
            continue
        parts.append(1.0 if p3 >= max(p1, p5 if p5 is not None else p1) else 0.0)
    if done >= 5:
        i3, i5 = bars.index(count.points[3].ts), bars.index(count.points[5].ts)
        if i3 is not None and i5 is not None:
            a, b = bars.rsi[i5], bars.rsi[i3]
            if a is not None and b is not None:
                parts.append(1.0 if rsi_o(a) < rsi_o(b) else 0.0)
        h3, h5 = peak(bars.macd_hist, hist_o, 3), peak(bars.macd_hist, hist_o, 5)
        if h3 is not None and h5 is not None:
            parts.append(1.0 if h5 < h3 else 0.0)
    return sum(parts) / len(parts) if parts else None


def _volume(count: WaveCount, bars: BarContext, done: int) -> float | None:
    def mean_volume(w: int) -> float | None:
        rng = bars.wave_bars(count.points[w - 1].ts, count.points[w].ts)
        if not rng:
            return None
        return sum(bars.volume[rng.start : rng.stop]) / len(rng)

    v1, v3 = mean_volume(1), mean_volume(3)
    v5 = mean_volume(5) if done >= 5 else None
    if v1 is None or v3 is None or (done >= 5 and v5 is None):
        return None
    top = max(v1, v5 if v5 is not None else v1)
    if top <= 0:
        return None
    return min(1.0, v3 / top)


def _subdivision(count: WaveCount, validation: Validation) -> float | None:
    scores: list[float] = []
    for w in count.complete_waves():
        check = validation.subwaves[w - 1]
        if check is None or check.legs <= 1:
            continue
        nominal = int(check.structure.value)
        if check.status is SubwaveStatus.MISMATCH:
            scores.append(0.0)
        elif check.status is SubwaveStatus.UNRESOLVED:
            if check.legs < nominal:
                scores.append(0.0)  # a five showing three legs
            # else: more legs that v1 cannot group (a possible diagonal or triangle): left out
        elif check.legs == nominal:
            scores.append(1.0)
        else:
            scores.append(SUBDIVISION_EXTRA_LEGS_SCORE)
    return sum(scores) / len(scores) if scores else None
