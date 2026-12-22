"""A `swellchart-backtest drain` with the real process pool and a stand-in for the replay, for the
test that stops it: `python -m tests.backtest_stopped_service`. One year ends at once and the
other goes on, so there is a busy child and an idle one. It prints `busy` when both are so."""

from __future__ import annotations

import os
import sys
import time
from dataclasses import replace
from datetime import date
from typing import Any

from swellchart.backtest import __main__ as cli
from swellchart.backtest import service
from swellchart.backtest.model import ChunkJob
from tests.backtest_fakes import ALICE, MemoryBacktestStore, MemoryCoverageReader
from tests.test_backtest_service import NOW, new_run


def stand_in(job: ChunkJob) -> dict[str, Any]:
    if job.chunk.year == 2025:
        return {}
    time.sleep(3)  # the other year's child has ended and its successor waits for work
    print("busy", flush=True)
    time.sleep(120)  # far longer than the test waits, and not for ever
    return {}


def main() -> int:
    store = MemoryBacktestStore()
    run = new_run(date(2024, 6, 1), date(2025, 6, 1))
    store.create(ALICE, replace(run, analysis_settings={}), NOW)
    defaults = service.BacktestService.__init__.__kwdefaults__
    assert defaults is not None
    defaults["run_chunk"] = stand_in
    os.cpu_count = lambda: 4  # two workers on any machine
    deps = cli.BacktestCliDeps(
        store=lambda: store,
        sources=lambda: None,  # type: ignore[arg-type,return-value]
        coverage=MemoryCoverageReader,
        overrides=dict,
    )
    return cli.main(["drain", "--workers", "2"], deps=lambda: deps)


if __name__ == "__main__":
    sys.exit(main())
