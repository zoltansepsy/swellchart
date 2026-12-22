"""How long a run will take (spec: Walk-forward replay), from the measured cost of one bar close.
Pure.

A rough figure for the person who starts a run, not a promise: the costs were measured on a shared
busy 6-core machine with synthetic data (docs/decisions.md), and the time in the queue is not in
it.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

from swellchart.backtest.model import ChunkSpec
from swellchart.data.timeframes import DURATION
from swellchart.domain import Timeframe

# CPU seconds per bar close of each timeframe, every step of the pipeline together.
SECONDS_PER_CLOSE: dict[Timeframe, float] = {
    Timeframe.M15: 0.5,
    Timeframe.H1: 0.35,
    Timeframe.H4: 0.18,
    Timeframe.D1: 0.1,
    Timeframe.W1: 0.05,
}


def estimate_seconds(
    chunks: Sequence[ChunkSpec],
    timeframes: Sequence[Timeframe],
    *,
    runout_days: int,
    workers: int,
) -> int:
    """Wall time: the years run side by side, so the longer of the longest year and the shared
    work over the workers."""
    per_day = sum(timedelta(days=1) / DURATION[tf] * SECONDS_PER_CLOSE[tf] for tf in timeframes)
    costs = [
        ((c.record_end - c.warmup_start) / timedelta(days=1) + runout_days) * per_day
        for c in chunks
    ]
    if not costs:
        return 0
    return round(max(max(costs), sum(costs) / min(workers, len(costs))))
