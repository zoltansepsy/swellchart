"""How far the price usually moves within a window at this time of day: the median over the last
four weeks of the measure of `rule`, for this hour and the hours next to it, weekdays and weekends
apart. It is worked out from the minutes before the hour began, so it is the same all hour."""

from __future__ import annotations

from datetime import datetime, timedelta

import polars as pl

from swellchart.moves.rule import WINDOWS

DAYS = 28
MIN_DAYS = 14  # with less there is no telling what is usual, and nothing is reported
READ_LIMIT = DAYS * 24 * 60
_SATURDAY = 6  # polars counts Monday as 1


def usual_sizes(candles: pl.DataFrame, hour: datetime) -> dict[int, float] | None:
    """Per window of `rule.WINDOWS`; None with too few candles. `hour`: a full hour, UTC."""
    before = candles.filter(
        ~pl.col("is_spike"),
        pl.col("ts_open") >= hour - timedelta(days=DAYS),
        pl.col("ts_open") < hour,
    ).sort("ts_open")
    if before.height < MIN_DAYS * 24 * 60:
        return None
    hours = [(hour.hour + d) % 24 for d in (-1, 0, 1)]
    weekend = hour.isoweekday() >= _SATURDAY
    alike = pl.col("ts_open").dt.hour().is_in(hours) & (
        (pl.col("ts_open").dt.weekday() >= _SATURDAY) == weekend
    )
    found: dict[int, float] = {}
    for minutes, _ in WINDOWS:
        measured = (
            before.rolling(index_column="ts_open", period=f"{minutes}m")
            .agg(low=pl.col("l").min(), high=pl.col("h").max(), close=pl.col("c").last())
            .filter(alike)
            .select(
                pl.max_horizontal(
                    (pl.col("close") - pl.col("low")) / pl.col("low"),
                    (pl.col("high") - pl.col("close")) / pl.col("high"),
                ).median()
            )
            .item()
        )
        if measured is None:
            return None
        found[minutes] = float(measured)
    return found
