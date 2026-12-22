"""The analysis pipeline run on every closed bar (spec: Core loop).

The live worker and the backtester both call `run_bar_close`, so live and historical results come
from one implementation. Each module adds its step to `STEPS` as it is built, in core-loop order:
data (M1: loads the closed bars; quality checks and resampling run when bars are ingested), gaps
and FVGs (M2: FVGs per timeframe and every gap's fill state, `results["fvgs"]`; session gaps run
after each CME poll), swings (M3: stores the pivots and the ZigZag state per sensitivity and puts a
`SwingResult` under `results["swings"]`), waves (M4: searches counts on a new pivot, tracks
invalidation and targets on every bar, puts a `WaveResult` under `results["waves"]`), targets (M5),
plans (M6: once per user who follows the instrument, after the shared steps; puts a `PlanResult`
under `results["plans"]`), alerts (M6). Steps up to the targets are shared by every user; plans and
alerts then run once per user, with that user's settings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from swellchart.data.step import LoadBars
from swellchart.domain import Timeframe
from swellchart.gaps.fvg_step import DetectFvgs
from swellchart.planner.step import PlanTrades
from swellchart.settings import AnalysisSettings
from swellchart.swings.step import DetectSwings
from swellchart.waves.step import SearchWaves


@dataclass(slots=True)
class BarClose:
    instrument: str
    timeframe: Timeframe
    # Analysis as of this time may only use data, and pivots, confirmed by it.
    as_of: datetime
    settings: AnalysisSettings
    # Results of earlier steps, keyed by step name, for later steps to read.
    results: dict[str, Any] = field(default_factory=dict)


class Step(Protocol):
    name: str

    def __call__(self, bar: BarClose) -> Any: ...


STEPS: list[Step] = [LoadBars(), DetectFvgs(), DetectSwings(), SearchWaves(), PlanTrades()]


def run_bar_close(bar: BarClose, steps: list[Step] | None = None) -> BarClose:
    for step in STEPS if steps is None else steps:
        bar.results[step.name] = step(bar)
    return bar
