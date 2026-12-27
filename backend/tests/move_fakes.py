"""Invented minutes for the price move tests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

import polars as pl

from swellchart.data.frame import Instrument, conform
from swellchart.domain import Timeframe
from swellchart.moves.rule import Bar
from tests.data_fakes import MemoryCandleStore
from tests.news_fakes import NOW

MINUTE = timedelta(minutes=1)
PRICE = 100_000.0
# The usual size in the tests: far below what a move has to reach anyway.
QUIET = {5: 0.001, 15: 0.001}


def minutes(end: datetime, closes: Sequence[float]) -> list[Bar]:
    """One bar a minute up to `end`; each runs from the close before to its own."""
    start = end - len(closes) * MINUTE
    before = [closes[0], *closes]
    return [
        Bar(start + i * MINUTE, max(before[i], c), min(before[i], c), c)
        for i, c in enumerate(closes)
    ]


def path(*legs: tuple[int, float], start: float = PRICE) -> list[float]:
    """Closes: per leg so many minutes in equal steps up to a price."""
    closes: list[float] = []
    at = start
    for length, to in legs:
        closes += [at + (to - at) * (i + 1) / length for i in range(length)]
        at = to
    return closes


def frame(bars: Sequence[Bar], spikes: Sequence[datetime] = ()) -> pl.DataFrame:
    return conform(
        pl.DataFrame(
            {
                "ts_open": [b.ts for b in bars],
                "o": [b.c for b in bars],
                "h": [b.h for b in bars],
                "l": [b.l for b in bars],
                "c": [b.c for b in bars],
                "is_spike": [b.ts in spikes for b in bars],
            }
        )
    )


def history(end: datetime, days: int = 15, price: float = PRICE) -> list[Bar]:
    """A quiet market: each minute goes 0.05% to each side."""
    start = end - timedelta(days=days)
    return [
        Bar(start + i * MINUTE, price * 1.0005, price * 0.9995, price)
        for i in range(days * 24 * 60)
    ]


def put(store: MemoryCandleStore, instrument: Instrument, bars: Sequence[Bar]) -> None:
    """Appends, replacing minutes that are there."""
    new = frame(bars)
    old = store.frame(instrument, Timeframe.M1)
    store.bars[(instrument.id, Timeframe.M1)] = pl.concat(
        [old.filter(~pl.col("ts_open").is_in(new["ts_open"].implode())), new]
    ).sort("ts_open")


def quiet_markets(
    store: MemoryCandleStore, instruments: Sequence[Instrument], end: datetime = NOW
) -> None:
    for instrument in instruments:
        put(store, instrument, history(end))


def moved(
    store: MemoryCandleStore, closes: Mapping[Instrument, Sequence[float]], end: datetime
) -> None:
    for instrument, series in closes.items():
        put(store, instrument, minutes(end, series))
