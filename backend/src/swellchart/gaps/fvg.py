"""Fair value gaps (spec: Gap module › Fair value gaps). Pure.

A bullish FVG at candle i is a candle-i low above the candle-(i-2) high: the zone between them was
not traded while candles i-1 and i printed. A bearish FVG is the mirror. The far edge (candle i-2's
high or low) is the fill target.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

import polars as pl

from swellchart.data.timeframes import bucket_end
from swellchart.domain import Direction, Timeframe
from swellchart.indicators import atr
from swellchart.settings import DataSettings

FVG_ATR_PERIOD = 14  # the spec's "ATR(14)", not swings.atr_period
FVG_RESCAN = timedelta(days=7)  # a live step re-detects the FVGs whose candle closed this recently


@dataclass(frozen=True, slots=True)
class FoundFvg:
    tf: Timeframe
    candle_at: datetime  # ts_open of the candle that closed the gap
    formed_at: datetime  # that candle's close
    direction: Direction
    zone_low: float
    zone_high: float
    fill_target: float
    contract_symbol: str | None
    atr: float

    def identity(self) -> tuple[object, ...]:
        """What a stored FVG must equal; a change resets its fill state."""
        return (
            self.direction,
            self.zone_low,
            self.zone_high,
            self.fill_target,
            self.contract_symbol,
        )


def find_fvgs(bars: pl.DataFrame, tf: Timeframe, min_atr_multiple: float) -> list[FoundFvg]:
    """Every FVG in `bars` (closed bars of one series, oldest first). The three candles must be
    adjacent stored bars, none a spike, all of one contract. Only a gap at least
    `min_atr_multiple` × ATR(14) of candle i high counts (equal counts); the ATR is over the
    non-spike bars, and no ATR yet means no FVG."""
    if bars.height < 3:
        return []
    real = bars.filter(~pl.col("is_spike"))
    atr_at: dict[datetime, float] = {}
    if real.height:
        series = atr(real, FVG_ATR_PERIOD).to_list()
        atr_at = {
            ts: v for ts, v in zip(real["ts_open"].to_list(), series, strict=True) if v is not None
        }
    ts = bars["ts_open"].to_list()
    high, low = bars["h"].to_list(), bars["l"].to_list()
    contract, spike = bars["contract_symbol"].to_list(), bars["is_spike"].to_list()
    found: list[FoundFvg] = []
    for i in range(2, len(ts)):
        a, b = i - 2, i - 1
        if spike[a] or spike[b] or spike[i] or not contract[a] == contract[b] == contract[i]:
            continue
        if high[a] < low[i]:
            direction, zl, zh, target = Direction.UP, high[a], low[i], high[a]
        elif low[a] > high[i]:
            direction, zl, zh, target = Direction.DOWN, high[i], low[a], low[a]
        else:
            continue
        a_i = atr_at.get(ts[i])
        if a_i is None:
            continue
        minimum = min_atr_multiple * a_i
        height = zh - zl
        if height < minimum and not math.isclose(height, minimum, rel_tol=1e-9):
            continue
        found.append(
            FoundFvg(tf, ts[i], bucket_end(ts[i], tf), direction, zl, zh, target, contract[i], a_i)
        )
    return found


def hide_through(bars: pl.DataFrame, tf: Timeframe, limit: int | None) -> datetime | None:
    """FVGs with formed_at <= the result are hidden: more than `limit` bars of the series (spike
    bars count) closed after their candle. None hides nothing."""
    n = bars.height
    if limit is None or n - 2 - limit < 0:
        return None
    return bucket_end(bars["ts_open"][n - 2 - limit], tf)


def fvg_instruments(data: DataSettings) -> tuple[str, ...]:
    """The BTC wave series and the BTC plan instrument, each once."""
    return tuple(dict.fromkeys((data.wave_series_btc, data.plan_instrument)))
