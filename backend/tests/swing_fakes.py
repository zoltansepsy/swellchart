"""Helpers shared by the swing tests."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime

import polars as pl

from swellchart.data.timeframes import DURATION
from swellchart.domain import Sensitivity, Timeframe
from swellchart.settings import PriceScale
from swellchart.swings.intrabar import ohlc_order
from swellchart.swings.levels import LevelSpec, degree_for, parse_threshold
from swellchart.swings.zigzag import BarOrder, BarRow
from tests.data_fakes import T0, minute_bars


def hl_bars(
    rows: Sequence[Sequence[float]],
    *,
    tf: Timeframe = Timeframe.H1,
    start: datetime = T0,
    spikes: Iterable[int] = (),
) -> pl.DataFrame:
    """A row is (h, l), with o = c = (h + l) / 2, or (o, h, l, c)."""
    full: list[tuple[float, ...]] = []
    for row in rows:
        if len(row) == 2:
            h, low = row
            mid = (h + low) / 2
            full.append((mid, h, low, mid))
        else:
            full.append(tuple(row))
    return minute_bars(start, full, tf=tf, spikes=spikes)


def spec(
    threshold: str,
    *,
    scale: PriceScale = "linear",
    tf: Timeframe = Timeframe.H1,
    sensitivity: Sensitivity = Sensitivity.MEDIUM,
    atr_period: int = 14,
) -> LevelSpec:
    return LevelSpec(
        tf, sensitivity, parse_threshold(threshold), degree_for(tf, sensitivity), scale, atr_period
    )


def close(i: int, tf: Timeframe = Timeframe.H1) -> datetime:
    """The confirmed_at of bar i."""
    return T0 + (i + 1) * DURATION[tf]


def at(i: int, tf: Timeframe = Timeframe.H1) -> datetime:
    """The ts_open of bar i."""
    return T0 + i * DURATION[tf]


class FixedOrder:
    def __init__(self, order: BarOrder) -> None:
        self.order = order

    def __call__(self, bar: BarRow) -> BarOrder:
        return self.order


class CountingOrder:
    """Wraps an order source and records the ts_open of every bar it was asked about."""

    def __init__(self, inner: object | None = None) -> None:
        self.inner = inner or OhlcOrder()
        self.asked: list[datetime] = []

    def __call__(self, bar: BarRow) -> BarOrder:
        self.asked.append(bar.ts_open)
        return self.inner(bar)  # type: ignore[operator, no-any-return]


class OhlcOrder:
    def __call__(self, bar: BarRow) -> BarOrder:
        return ohlc_order(bar.o, bar.h, bar.l, bar.c)
