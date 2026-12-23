"""Data quality (spec: Data layer › Data quality): validation, spike flagging, missing minutes."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import polars as pl

from swellchart.data.frame import CANDLE_COLUMNS, conform
from swellchart.data.hours import TradingHours
from swellchart.data.timeframes import DURATION, POLARS_EVERY
from swellchart.domain import Timeframe
from swellchart.indicators import Wilder

CLOCK_TOLERANCE = timedelta(seconds=5)
# Warm-up read before new bars; the Wilder weight of a bar 200 bars back is below 1e-6.
SPIKE_HISTORY_BARS = 200


def validate_bars(
    bars: pl.DataFrame, tf: Timeframe, *, now: datetime
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Split bars into (valid, rejected). `rejected` has the candle columns plus `reason`, the
    first failing rule. Rejected bars are never stored; they become holes and get the one re-fetch.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    frame = conform(bars)
    finite = pl.all_horizontal(
        *(pl.col(c).is_finite().fill_null(False) for c in ("o", "h", "l", "c", "v"))
    )
    reason = (
        pl.when(~finite)
        .then(pl.lit("not_finite"))
        .when(pl.min_horizontal("o", "h", "l", "c") <= 0)
        .then(pl.lit("non_positive_price"))
        .when(pl.col("h") < pl.col("l"))
        .then(pl.lit("high_below_low"))
        .when((pl.col("o") < pl.col("l")) | (pl.col("o") > pl.col("h")))
        .then(pl.lit("open_outside_range"))
        .when((pl.col("c") < pl.col("l")) | (pl.col("c") > pl.col("h")))
        .then(pl.lit("close_outside_range"))
        .when(pl.col("v") < 0)
        .then(pl.lit("negative_volume"))
        .when(pl.col("ts_open") != pl.col("ts_open").dt.truncate(POLARS_EVERY[tf]))
        .then(pl.lit("misaligned"))
        .when(pl.col("ts_open") + DURATION[tf] > pl.lit(now + CLOCK_TOLERANCE))
        .then(pl.lit("not_closed"))
        .otherwise(pl.lit(None, dtype=pl.String))
        .alias("reason")
    )
    marked = frame.with_columns(reason)
    valid = marked.filter(pl.col("reason").is_null()).select(CANDLE_COLUMNS)
    rejected = marked.filter(pl.col("reason").is_not_null()).select(*CANDLE_COLUMNS, "reason")
    return valid, rejected


def relative_range(bars: pl.DataFrame) -> pl.Expr:
    """(h - l) / ((h + l) / 2); `bars` is only there to match the call style of other helpers."""
    del bars
    return (pl.col("h") - pl.col("l")) / ((pl.col("h") + pl.col("l")) / 2)


def contradicted(
    bars: pl.DataFrame, peers: Sequence[pl.DataFrame], confirm_ratio: float
) -> list[bool]:
    """Per bar of the conformed frame, oldest first: a peer has a bar for the same minute and none
    confirms it (relative range at least `confirm_ratio` of the bar's). Only such a bar can be a
    spike."""
    peer_ranges: list[dict[datetime, float]] = []
    for peer in peers:
        p = conform(peer)
        rel = p.select("ts_open", relative_range(p).alias("rel"))
        peer_ranges.append(dict(rel.iter_rows()))
    out: list[bool] = []
    for ts, h, low in bars.select("ts_open", "h", "l").iter_rows():
        checked = [r[ts] for r in peer_ranges if ts in r]
        if not checked:
            out.append(False)
            continue
        own = (h - low) / ((h + low) / 2)
        out.append(not any(rel >= confirm_ratio * own for rel in checked))
    return out


def flag_spikes(
    bars: pl.DataFrame,
    *,
    peers: Sequence[pl.DataFrame],
    history: pl.DataFrame | None = None,
    atr_period: int = 14,
    atr_multiple: float = 10.0,
    confirm_ratio: float = 0.5,
) -> pl.DataFrame:
    """`bars` with `is_spike` recomputed; `history` (older bars) keeps its stored flags.

    One pass over history, then bars, with one Wilder ATR state. A new bar is a spike when ATR is
    warm, its range is strictly above `atr_multiple` x ATR, at least one peer has a bar for the
    same minute, and no such peer bar confirms it (relative range at least `confirm_ratio` of the
    bar's). A bar no peer can check is not flagged. Spike bars update neither the ATR nor the
    previous close, so one bad print cannot hide the next.
    """
    frame = conform(bars)
    if frame.is_empty():
        return frame
    contra = contradicted(frame, peers, confirm_ratio)
    wilder = Wilder(atr_period)
    prev_close: float | None = None

    def feed(h: float, low: float, c: float) -> None:
        nonlocal prev_close
        rng = h - low
        tr = rng if prev_close is None else max(rng, abs(h - prev_close), abs(low - prev_close))
        wilder.update(tr)
        prev_close = c

    if history is not None and not history.is_empty():
        for h, low, c, spike in conform(history).select("h", "l", "c", "is_spike").iter_rows():
            if not spike:
                feed(h, low, c)

    flags: list[bool] = []
    for i, (h, low, c) in enumerate(frame.select("h", "l", "c").iter_rows()):
        atr = wilder.value
        spike = contra[i] and atr is not None and (h - low) > atr_multiple * atr
        flags.append(spike)
        if not spike:
            feed(h, low, c)
    return frame.with_columns(pl.Series("is_spike", flags, dtype=pl.Boolean))


@dataclass(frozen=True, slots=True)
class HoleRange:
    start: datetime
    end: datetime  # exclusive
    minutes: int


def find_missing_minutes(
    present: pl.Series, start: datetime, end: datetime, hours: TradingHours
) -> list[datetime]:
    """Every minute in [start, end) that is not in `present` and falls in trading hours."""
    if end <= start:
        return []
    grid = pl.datetime_range(start, end, "1m", closed="left", time_zone="UTC", eager=True)
    have = present.cast(pl.Datetime("us", "UTC"))
    missing = grid.filter(~grid.is_in(have.implode()))
    return [m for m in missing.to_list() if hours.is_open(m)]


def to_ranges(minutes: Iterable[datetime]) -> list[HoleRange]:
    ranges: list[HoleRange] = []
    step = timedelta(minutes=1)
    for minute in sorted(set(minutes)):
        if ranges and ranges[-1].end == minute:
            last = ranges[-1]
            ranges[-1] = HoleRange(last.start, minute + step, last.minutes + 1)
        else:
            ranges.append(HoleRange(minute, minute + step, 1))
    return ranges
