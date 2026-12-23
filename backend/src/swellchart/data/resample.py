"""Resampling 1m bars into higher timeframes (spec: Data layer › Resampling)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

import polars as pl

from swellchart.data.frame import CANDLE_COLUMNS, CANDLE_SCHEMA
from swellchart.data.timeframes import DURATION, POLARS_EVERY, Bucket, bucket_end, bucket_start
from swellchart.domain import Timeframe


def resample(bars: pl.DataFrame, tf: Timeframe) -> pl.DataFrame:
    """A candle frame of a lower timeframe (sorted) as a candle frame of `tf`.

    Bars of different contracts never merge: each run of one contract inside a bucket becomes its
    own bar. The first run keeps the bucket start; a later run starts at its first bar. Spike bars
    add volume but no prices (so spikes never create pivots or FVGs above 1m); a bar made only of
    spike bars keeps their prices and is flagged.
    """
    if bars.is_empty():
        return pl.DataFrame(schema=CANDLE_SCHEMA)
    return aggregate_runs(
        bars.with_columns(pl.col("ts_open").dt.truncate(POLARS_EVERY[tf]).alias("bucket"))
    )


def aggregate_runs(keyed: pl.DataFrame) -> pl.DataFrame:
    """Candle bars plus a `bucket` column (the start of the bar each belongs to), oldest first,
    as one candle per contract run per bucket (the rules of `resample`). `resample` buckets by
    timeframe; the 1d_session bars bucket by trading session."""
    if keyed.is_empty():
        return pl.DataFrame(schema=CANDLE_SCHEMA)
    keyed = (
        keyed.with_columns(
            pl.col("contract_symbol").fill_null("").rle_id().over("bucket").alias("run"),
        )
        .with_columns(pl.col("is_spike").all().over(["bucket", "run"]).alias("all_spike"))
        .with_columns((~pl.col("is_spike") | pl.col("all_spike")).alias("use"))
    )
    grouped = keyed.group_by(["bucket", "run"], maintain_order=True).agg(
        pl.col("o").filter(pl.col("use")).first(),
        pl.col("h").filter(pl.col("use")).max(),
        pl.col("l").filter(pl.col("use")).min(),
        pl.col("c").filter(pl.col("use")).last(),
        pl.col("v").sum(),
        pl.col("contract_symbol").first(),
        pl.col("all_spike").first().alias("is_spike"),
        pl.col("ts_open").first().alias("first_ts"),
    )
    return (
        grouped.with_columns(
            pl.when(pl.col("run") == 0)
            .then(pl.col("bucket"))
            .otherwise(pl.col("first_ts"))
            .alias("ts_open")
        )
        .select(CANDLE_COLUMNS)
        .sort("ts_open")
    )


# The rules of `aggregate_runs` in SQL, over stored bars, so that the database sends only the result
# (the two are held together by tests/test_data_resample_pg.py). date_bin's origin is a Monday, so
# 1w bars start on Mondays; every shorter bar starts at a multiple of its length either way.
RESAMPLE_SQL = """
with b as (
  select date_bin(%(step)s::interval, ts_open, timestamptz '1970-01-05 00:00+00') as bucket,
         ts_open, o, h, l, c, v, contract_symbol, is_spike
  from candle
  where instrument_id = %(id)s and tf = %(base)s and ts_open >= %(start)s and ts_open < %(end)s
), marked as (
  select *, (coalesce(contract_symbol, '') is distinct from
             lag(coalesce(contract_symbol, ''))
               over (partition by bucket order by ts_open))::int as starts
  from b
), runs as (
  select *, sum(starts) over (partition by bucket order by ts_open) as run from marked
)
select (case when run = 1 then bucket else min(ts_open) end) at time zone 'UTC' as ts_open,
  coalesce((array_agg(o order by ts_open) filter (where not is_spike))[1],
           (array_agg(o order by ts_open))[1]) as o,
  coalesce(max(h) filter (where not is_spike), max(h)) as h,
  coalesce(min(l) filter (where not is_spike), min(l)) as l,
  coalesce((array_agg(c order by ts_open desc) filter (where not is_spike))[1],
           (array_agg(c order by ts_open desc))[1]) as c,
  sum(v order by ts_open) as v,
  (array_agg(contract_symbol order by ts_open))[1] as contract_symbol,
  bool_and(is_spike) as is_spike
from runs group by bucket, run order by 1
"""


@dataclass(frozen=True, slots=True)
class BarChanges:
    closed: tuple[Bucket, ...] = ()  # data became complete in this call, oldest first
    revised: tuple[Bucket, ...] = ()  # already-closed buckets rebuilt (late bar, spike change)
    forming: tuple[Bucket, ...] = ()  # touched but not complete yet

    def __bool__(self) -> bool:
        return bool(self.closed or self.revised or self.forming)


def classify_buckets(
    tf: Timeframe,
    touched: Iterable[datetime],
    prev_last: datetime | None,
    new_last: datetime,
    base: Timeframe,
) -> BarChanges:
    """Which buckets closed, were revised or are forming, by data time (not the wall clock).

    `touched` holds bucket starts of `tf` that contain new base bars; `prev_last` and `new_last`
    are the newest stored base bar's ts_open before and after. A bucket closes when its last
    minute arrives or, if that minute never comes, with the next bar after it.
    """
    horizon_new = new_last + DURATION[base]
    horizon_prev = None if prev_last is None else prev_last + DURATION[base]
    touched_set = {bucket_start(t, tf) for t in touched}
    candidates = set(touched_set)
    if prev_last is not None:
        candidates.add(bucket_start(prev_last, tf))

    def bucket(start: datetime) -> Bucket:
        return Bucket(start, bucket_end(start, tf))

    closed, revised, forming = [], [], []
    for start in sorted(candidates):
        b = bucket(start)
        if b.end <= horizon_new and (horizon_prev is None or horizon_prev < b.end):
            closed.append(b)
        elif start in touched_set:
            if horizon_prev is not None and b.end <= horizon_prev:
                revised.append(b)
            elif b.end > horizon_new:
                forming.append(b)
    return BarChanges(tuple(closed), tuple(revised), tuple(forming))
