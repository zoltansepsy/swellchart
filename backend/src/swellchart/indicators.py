"""ATR, RSI and MACD on Polars frames (spec: Data layer; shared by swings, waves and gaps).

The definitions follow TradingView's Pine scripts, so the numbers match what traders compare
against. EMA and Wilder's RMA are seeded with the simple mean of their first `n` values, and the
outputs are null during warm-up. TA-Lib's ATR starts one bar later and pandas' `ewm` seeds with the
first value, so neither matches.

The recursions are plain Python loops over `Series.to_list()`: about 20 ms per 100k bars, and the
spec allows Numba only after profiling.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

import polars as pl


@dataclass(frozen=True, slots=True)
class WilderState:
    value: float | None
    seen: int
    total: float


class Wilder:
    """Incremental Wilder RMA: alpha = 1/period, seeded with the mean of the first `period` bars."""

    def __init__(self, period: int) -> None:
        if period < 1:
            raise ValueError("period must be at least 1")
        self.period = period
        self.value: float | None = None
        self._seen = 0
        self._sum = 0.0

    def update(self, x: float) -> float | None:
        if self.value is None:
            self._seen += 1
            self._sum += x
            if self._seen == self.period:
                self.value = self._sum / self.period
        else:
            self.value += (x - self.value) / self.period
        return self.value

    def state(self) -> WilderState:
        return WilderState(self.value, self._seen, self._sum)

    @classmethod
    def restore(cls, period: int, state: WilderState) -> Wilder:
        wilder = cls(period)
        wilder.value = state.value
        wilder._seen = state.seen
        wilder._sum = state.total
        return wilder


def _seeded_smooth(values: list[float | None], period: int, alpha: float) -> list[float | None]:
    """Leading Nones are allowed. The seed, at index s + period - 1, is the mean of
    values[s:s + period], where s is the first non-None index; after it v += alpha * (x - v). A
    None after s raises ValueError."""
    if period < 1:
        raise ValueError("period must be at least 1")
    out: list[float | None] = [None] * len(values)
    start = next((i for i, x in enumerate(values) if x is not None), None)
    if start is None:
        return out
    current: float | None = None
    total = 0.0
    for i in range(start, len(values)):
        x = values[i]
        if x is None:
            raise ValueError(f"null value at index {i} after the series started")
        if current is None:
            total += x
            if i - start + 1 == period:
                current = total / period
                out[i] = current
        else:
            current += alpha * (x - current)
            out[i] = current
    return out


def rma(values: pl.Series, period: int) -> pl.Series:
    if period < 1:
        raise ValueError("period must be at least 1")
    out = _seeded_smooth(values.cast(pl.Float64).to_list(), period, 1.0 / period)
    return pl.Series(values.name, out, dtype=pl.Float64)


def ema(values: pl.Series, period: int) -> pl.Series:
    out = _seeded_smooth(values.cast(pl.Float64).to_list(), period, 2.0 / (period + 1))
    return pl.Series(values.name, out, dtype=pl.Float64)


def true_range(bars: pl.DataFrame) -> pl.Series:
    """TR_0 = h - l; then max(h - l, |h - c_prev|, |l - c_prev|)."""
    prev = pl.col("c").shift(1)
    expr = pl.max_horizontal(
        pl.col("h") - pl.col("l"),
        (pl.col("h") - prev).abs(),
        (pl.col("l") - prev).abs(),
    ).alias("true_range")
    # max_horizontal skips nulls, so the first bar falls back to h - l.
    return bars.select(expr).to_series()


def atr(bars: pl.DataFrame, period: int = 14) -> pl.Series:
    return rma(true_range(bars), period).alias("atr")


def rsi(close: pl.Series, period: int = 14) -> pl.Series:
    values = close.cast(pl.Float64).to_list()
    gains: list[float | None] = [None]
    losses: list[float | None] = [None]
    for prev, cur in pairwise(values):
        change = cur - prev
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    if not values:
        return pl.Series("rsi", [], dtype=pl.Float64)
    avg_gain = _seeded_smooth(gains, period, 1.0 / period)
    avg_loss = _seeded_smooth(losses, period, 1.0 / period)
    out: list[float | None] = []
    for g, lo in zip(avg_gain, avg_loss, strict=True):
        if g is None or lo is None:
            out.append(None)
        elif lo == 0:
            out.append(100.0 if g > 0 else 50.0)
        else:
            out.append(100.0 - 100.0 / (1.0 + g / lo))
    return pl.Series("rsi", out, dtype=pl.Float64)


def macd(close: pl.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pl.DataFrame:
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return pl.DataFrame(
        {"macd": line.alias("macd"), "signal": sig.alias("signal"), "hist": (line - sig)}
    )


def with_indicators(bars: pl.DataFrame) -> pl.DataFrame:
    """Adds atr_14, rsi_14, macd, macd_signal and macd_hist."""
    m = macd(bars["c"])
    return bars.with_columns(
        atr(bars, 14).alias("atr_14"),
        rsi(bars["c"], 14).alias("rsi_14"),
        m["macd"].alias("macd"),
        m["signal"].alias("macd_signal"),
        m["hist"].alias("macd_hist"),
    )
