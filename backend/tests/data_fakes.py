"""Helpers shared by the data tests: bar builders, instruments and an in-memory candle store."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta

import polars as pl

from swellchart.data.frame import CANDLE_SCHEMA, Instrument, conform
from swellchart.data.timeframes import DURATION
from swellchart.domain import InstrumentKind, Timeframe

T0 = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)  # a Monday


def minute_bars(
    start: datetime,
    ohlc_rows: Sequence[tuple[float, ...]],
    *,
    contract: str | Sequence[str | None] | None = None,
    spikes: Iterable[int] = (),
    tf: Timeframe = Timeframe.M1,
) -> pl.DataFrame:
    """Consecutive bars from `start`. A row is (o, h, l, c) or (o, h, l, c, v); `spikes` lists
    row indexes flagged as spikes; `contract` is one symbol or one per row."""
    spike_set = set(spikes)
    contracts = [contract] * len(ohlc_rows) if isinstance(contract, str | None) else list(contract)
    rows = []
    for i, row in enumerate(ohlc_rows):
        o, h, low, c = row[:4]
        v = row[4] if len(row) > 4 else 1.0
        rows.append(
            {
                "ts_open": start + i * DURATION[tf],
                "o": o,
                "h": h,
                "l": low,
                "c": c,
                "v": v,
                "contract_symbol": contracts[i],
                "is_spike": i in spike_set,
            }
        )
    if not rows:
        return pl.DataFrame(schema=CANDLE_SCHEMA)
    return pl.DataFrame(rows, schema=CANDLE_SCHEMA)


def flat_bars(
    start: datetime, n: int, price: float = 100.0, half_range: float = 0.5, **kwargs: object
) -> pl.DataFrame:
    row = (price, price + half_range, price - half_range, price)
    return minute_bars(start, [row] * n, **kwargs)  # type: ignore[arg-type]


def ins(
    id_: int,
    key: str,
    kind: InstrumentKind,
    *,
    watched: bool = True,
    tick: float = 0.01,
    multiplier: float = 1,
) -> Instrument:
    symbol, rest = key.split("@")
    venue = rest.rsplit("-", 1)[0]
    return Instrument(id_, key, symbol, venue, kind, tick, multiplier, None, watched)


BINANCE = ins(1, "BTCUSDT@binance-spot", InstrumentKind.SPOT)
BYBIT = ins(2, "BTCUSDT@bybit-perp", InstrumentKind.PERP, tick=0.1)
BITSTAMP = ins(3, "BTCUSD@bitstamp-spot", InstrumentKind.SPOT, watched=False)
CME_BTC = ins(4, "BTC@cme-continuous", InstrumentKind.CONTINUOUS, tick=5, multiplier=5)
CME_ES = ins(5, "ES@cme-continuous", InstrumentKind.CONTINUOUS, tick=0.25, multiplier=50)
INSTRUMENTS = [BINANCE, BYBIT, BITSTAMP, CME_BTC, CME_ES]


def minutes(start: datetime, n: int) -> list[datetime]:
    return [start + timedelta(minutes=i) for i in range(n)]


__all__ = ["conform"]
