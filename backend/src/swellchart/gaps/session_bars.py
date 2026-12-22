"""`1d_session` bars: one candle per CME trading session (spec: Gap module, session candles).

A session runs from the end of one day-splitting closure (a daily break, a weekend or a holiday)
to the start of the next. The ES/NQ 15:15 halt and the 24/7 Saturday window do not split.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

import polars as pl

from swellchart.data.frame import CANDLE_SCHEMA
from swellchart.data.resample import aggregate_runs
from swellchart.data.sessions import ClosedInterval

SESSION_TF = "1d_session"


def session_starts(closures: Sequence[ClosedInterval]) -> list[datetime]:
    return [c.end for c in closures if c.splits_day]


def session_bars(
    bars: pl.DataFrame,
    closures: Sequence[ClosedInterval],
    *,
    start: datetime,
    end: datetime,
) -> pl.DataFrame:
    """One candle per trading session (per contract run) for sessions starting in [start, end).

    Each 1m bar joins the newest session start at or before it, then `aggregate_runs` builds the
    candles. Fill-ins are included (they are part of the continuous series); spikes follow the
    resample rule. `ts_open` is the scheduled session start.
    """
    starts = session_starts(closures)
    if bars.is_empty() or not starts:
        return pl.DataFrame(schema=CANDLE_SCHEMA)
    sessions = pl.DataFrame({"bucket": starts}).with_columns(
        pl.col("bucket").cast(pl.Datetime("us", "UTC"))
    )
    keyed = (
        bars.sort("ts_open")
        .join_asof(sessions, left_on="ts_open", right_on="bucket", strategy="backward")
        .filter(
            pl.col("bucket").is_not_null() & (pl.col("bucket") >= start) & (pl.col("bucket") < end)
        )
    )
    return aggregate_runs(keyed)
