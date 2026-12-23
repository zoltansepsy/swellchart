"""How long a run will take (spec: Walk-forward replay), from the measured cost of one bar close.
Pure.

A rough figure for the person who starts a run, not a promise: the costs were measured on a shared
busy 6-core machine with synthetic data (docs/decisions.md), nothing was timed on a real year, and
the time in the queue is not in it.
"""

from __future__ import annotations

import heapq
from collections.abc import Sequence
from datetime import timedelta

from swellchart.backtest.model import ChunkSpec
from swellchart.data.timeframes import DURATION
from swellchart.domain import Timeframe

# CPU seconds per bar close of each timeframe, every step of the pipeline together: three weeks of
# all five timeframes, 2,670 closes in 1,298 CPU-seconds.
SECONDS_PER_CLOSE: dict[Timeframe, float] = {
    Timeframe.M15: 0.54,
    Timeframe.H1: 0.36,
    Timeframe.H4: 0.18,
    Timeframe.D1: 0.1,
    Timeframe.W1: 0.05,
}
# Until the backtest service has said how many years it replays at once.
DEFAULT_WORKERS = 4


def estimate_seconds(
    chunks: Sequence[ChunkSpec],
    timeframes: Sequence[Timeframe],
    *,
    runout_days: int,
    workers: int,
) -> int:
    """Wall time, assigning the years as the service does: newest first, each to the next free
    worker. A year cannot be split, so the longest worker decides. Linear in the timeframes: the
    same worker is the longest whatever they are."""
    busy = [0.0] * max(1, workers)
    for c in sorted(chunks, key=lambda c: c.year, reverse=True):
        heapq.heapreplace(busy, busy[0] + _chunk_seconds(c, timeframes, runout_days))
    return round(max(busy))


def cpu_seconds(
    chunks: Sequence[ChunkSpec], timeframes: Sequence[Timeframe], *, runout_days: int
) -> int:
    """CPU time of the whole run, all years together: what the service is paid for."""
    return round(sum(_chunk_seconds(c, timeframes, runout_days) for c in chunks))


def _chunk_seconds(c: ChunkSpec, timeframes: Sequence[Timeframe], runout_days: int) -> float:
    per_day = sum(timedelta(days=1) / DURATION[tf] * SECONDS_PER_CLOSE[tf] for tf in timeframes)
    days = (c.record_end - c.warmup_start) / timedelta(days=1) + runout_days
    return days * per_day
