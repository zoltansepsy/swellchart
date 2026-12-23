"""The estimate's arithmetic: linear in the timeframes, and CPU time next to wall time."""

from __future__ import annotations

from datetime import date

import pytest

from swellchart.backtest.chunks import plan_chunks
from swellchart.backtest.estimate import cpu_seconds, estimate_seconds
from swellchart.settings import AnalysisSettings, BacktestSettings

CHUNKS = plan_chunks(date(2018, 1, 1), date(2027, 1, 1), BacktestSettings())
TIMEFRAMES = AnalysisSettings().data.timeframes


@pytest.mark.parametrize("workers", [1, 4])
def test_the_time_of_a_set_is_the_sum_of_its_timeframes(workers: int) -> None:
    together = estimate_seconds(CHUNKS, TIMEFRAMES, runout_days=30, workers=workers)
    apart = sum(
        estimate_seconds(CHUNKS, [tf], runout_days=30, workers=workers) for tf in TIMEFRAMES
    )
    assert apart == pytest.approx(together, abs=len(TIMEFRAMES))


def test_the_cpu_time_is_every_years_wherever_it_runs() -> None:
    one = estimate_seconds(CHUNKS, TIMEFRAMES, runout_days=30, workers=1)
    assert cpu_seconds(CHUNKS, TIMEFRAMES, runout_days=30) == one
