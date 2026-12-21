"""The candle frame: one Polars schema for bars in memory, tests, the store and the API."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import polars as pl

from swellchart.domain import InstrumentKind

CANDLE_SCHEMA: dict[str, pl.DataType | type[pl.DataType]] = {
    "ts_open": pl.Datetime("us", "UTC"),
    "o": pl.Float64,
    "h": pl.Float64,
    "l": pl.Float64,
    "c": pl.Float64,
    "v": pl.Float64,
    "contract_symbol": pl.String,
    "is_spike": pl.Boolean,
}
CANDLE_COLUMNS: tuple[str, ...] = tuple(CANDLE_SCHEMA)


def empty_candles() -> pl.DataFrame:
    return pl.DataFrame(schema=CANDLE_SCHEMA)


def conform(bars: pl.DataFrame) -> pl.DataFrame:
    """The candle schema: missing v, contract_symbol and is_spike are filled in, ts_open is UTC
    with microseconds, rows are sorted by ts_open and the LAST row of a duplicate ts_open wins."""
    dtype = bars.schema["ts_open"]
    if not isinstance(dtype, pl.Datetime) or dtype.time_zone is None:
        raise ValueError("ts_open must be a timezone-aware datetime")
    if "v" not in bars.columns:
        bars = bars.with_columns(pl.lit(0.0).alias("v"))
    if "contract_symbol" not in bars.columns:
        bars = bars.with_columns(pl.lit(None, dtype=pl.String).alias("contract_symbol"))
    if "is_spike" not in bars.columns:
        bars = bars.with_columns(pl.lit(False).alias("is_spike"))
    out = bars.select(
        pl.col("ts_open").dt.convert_time_zone("UTC").dt.cast_time_unit("us"),
        *(pl.col(c).cast(pl.Float64) for c in ("o", "h", "l", "c", "v")),
        pl.col("contract_symbol").cast(pl.String),
        pl.col("is_spike").cast(pl.Boolean),
    )
    return (
        out.sort("ts_open", maintain_order=True)
        .unique(subset="ts_open", keep="last", maintain_order=True)
        .cast(CANDLE_SCHEMA)  # type: ignore[arg-type]
    )


@dataclass(frozen=True, slots=True)
class Instrument:
    id: int
    key: str
    symbol: str
    venue: str
    kind: InstrumentKind
    tick_size: float
    multiplier: float
    session_profile_id: str | None
    watched: bool


@dataclass(frozen=True, slots=True)
class Candle:
    """One bar, for `latest_bar`."""

    ts_open: datetime
    o: float
    h: float
    l: float  # noqa: E741
    c: float
    v: float
    contract_symbol: str | None
    is_spike: bool
