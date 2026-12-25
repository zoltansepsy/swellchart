"""Daily closes and results for the trend filter's tests (#112)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

import polars as pl

from swellchart.data.frame import conform
from swellchart.trend.model import DailyClose, TrendDay

START = datetime(2024, 1, 1, tzinfo=UTC)
DAY = timedelta(days=1)


def closes(returns: Sequence[float], c0: float = 100.0) -> list[float]:
    """Closes from `c0` and daily log returns."""
    out = [c0]
    for r in returns:
        out.append(out[-1] * math.exp(r))
    return out


def daily_bars(values: Sequence[float], start: datetime = START) -> list[DailyClose]:
    return [DailyClose(start + i * DAY, c) for i, c in enumerate(values)]


def day(
    n: int,
    size_limit: float,
    *,
    score: float | None = None,
    votes_up: int = 4,
    close: float = 100.0,
    volatility: float = 0.5,
    wanted: float | None = None,
) -> TrendDay:
    """Day `n` after 1 January 2024."""
    return TrendDay(
        date(2024, 1, 1) + n * DAY,
        close,
        votes_up if size_limit else 0,
        score if score is not None else (1.0 if size_limit else 0.0),
        volatility,
        size_limit if wanted is None else wanted,
        size_limit,
    )


def candle_frame(values: Sequence[float], start: datetime = START) -> pl.DataFrame:
    """Daily candles that close at `values`, one a day from `start`."""
    return conform(
        pl.DataFrame(
            {
                "ts_open": [start + i * DAY for i in range(len(values))],
                "o": values,
                "h": values,
                "l": values,
                "c": values,
                "v": [1.0] * len(values),
            },
            schema_overrides={"ts_open": pl.Datetime("us", "UTC")},
        )
    )
