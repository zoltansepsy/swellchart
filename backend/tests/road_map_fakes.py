"""The owner's first road map (#105) and made-up 1m bars. No tests here."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

import polars as pl

from swellchart.data.frame import empty_candles
from swellchart.domain import Direction
from swellchart.roadmap.model import MinuteBar, RoadMapDraft, Stage

T0 = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)

OWNER_STAGES: tuple[Stage, ...] = (
    Stage(
        Direction.DOWN,
        31_000.0,
        33_000.0,
        date(2027, 1, 1),
        date(2027, 3, 31),
        cancel_above=64_603.12,
    ),
    Stage(
        Direction.UP,
        90_000.0,
        100_000.0,
        date(2028, 1, 1),
        date(2029, 12, 31),
        cancel_above=126_199.63,
    ),
    Stage(Direction.DOWN, 2_700.0, 3_300.0, date(2030, 10, 1), date(2031, 3, 31)),
    Stage(Direction.UP, 126_199.63, None),
)


def draft(
    stages: Sequence[Stage] = OWNER_STAGES,
    *,
    name: str = "Crash and recovery",
    reversal: float = 0.10,
    was: Sequence[int | None] | None = None,
) -> RoadMapDraft:
    return RoadMapDraft(
        name, reversal, tuple(stages), tuple(was) if was is not None else (None,) * len(stages)
    )


def bar(
    minute: int, low: float, high: float | None = None, close: float | None = None
) -> MinuteBar:
    """The bar that closes `minute` minutes after T0."""
    high = low if high is None else high
    close = high if close is None else close
    return MinuteBar(T0 + minute * MINUTE, high, low, close)


def walk(prices: Sequence[float], first: int = 1) -> list[MinuteBar]:
    """One flat bar per price."""
    return [bar(first + i, p) for i, p in enumerate(prices)]


def frame(bars: Sequence[MinuteBar], *, spikes: Sequence[int] = ()) -> pl.DataFrame:
    """The bars as the candle store holds them; `spikes` are positions flagged as spikes."""
    rows = [
        {
            "ts_open": b.close_at - MINUTE,
            "o": b.close,
            "h": b.high,
            "l": b.low,
            "c": b.close,
            "v": 1.0,
            "contract_symbol": None,
            "is_spike": i in spikes,
        }
        for i, b in enumerate(bars)
    ]
    return pl.DataFrame(rows, schema=empty_candles().schema)
