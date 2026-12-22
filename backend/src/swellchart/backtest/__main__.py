"""`swellchart-backtest`: run the queued backtests, or time a replay from a terminal.

Needs DATABASE_URL, SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.

    uv run swellchart-backtest drain [--once] [--workers N]
    uv run swellchart-backtest fits
    uv run swellchart-backtest replay --start 2024-01-01 --end 2025-01-01 [--equity 10000]

`drain` (the default) is what the Railway service runs; it also works off the calibration fits
before each backtest, which `fits` does on its own. `replay` replays in this process with the
stored shared settings and writes nothing: it prints each year's summary and the report, to measure
the runtime.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from swellchart import ENGINE_VERSION
from swellchart.backtest.chunks import plan_chunks
from swellchart.backtest.coverage import (
    CoverageReader,
    PostgresCoverageReader,
    covered,
    series_coverage,
    trim,
)
from swellchart.backtest.metrics import build_report
from swellchart.backtest.model import (
    ChunkJob,
    ChunkRow,
    RunRow,
    ScenarioOutcome,
    TradeResult,
)
from swellchart.backtest.replay import MemoryGuard, run_chunk
from swellchart.backtest.service import BacktestService, terminate_children_on_sigterm
from swellchart.backtest.sources import ReplaySources
from swellchart.backtest.store import BacktestStore, PostgresBacktestStore
from swellchart.calibration.features import encode
from swellchart.calibration.service import drain_fits, fits_in_child
from swellchart.db import get_analysis_settings_store
from swellchart.domain import BacktestStatus, ChunkStatus
from swellchart.env import get_env
from swellchart.planner.step import plan_instrument_for
from swellchart.settings import AnalysisSettings, UserSettings

DEFAULT_EQUITY_USD = 10_000.0
_NOBODY = UUID(int=0)


@dataclass
class BacktestCliDeps:
    store: Callable[[], BacktestStore]
    sources: Callable[[], ReplaySources]
    coverage: Callable[[], CoverageReader]
    overrides: Callable[[], dict[str, Any]]  # the shared analysis settings
    # The calibration fits: all of them in this process, and the drain's look before each run.
    fits: Callable[[], int] | None = None
    fits_in_child: Callable[[], object] | None = None


def default_deps() -> BacktestCliDeps:
    return BacktestCliDeps(
        store=PostgresBacktestStore,
        sources=ReplaySources.from_env,
        coverage=PostgresCoverageReader,
        overrides=lambda: get_analysis_settings_store().load_overrides(),
        fits=drain_fits,
        fits_in_child=fits_in_child,
    )


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"{text} is not a positive number")
    return value


def _drain(args: argparse.Namespace, deps: BacktestCliDeps) -> int:
    terminate_children_on_sigterm()
    env = get_env()
    service = BacktestService(
        deps.store(),
        workers=args.workers or env.backtest_workers,
        max_rss_mb=env.backtest_chunk_max_rss_mb,
        coverage=deps.coverage(),
        fits=deps.fits_in_child,
    )
    count = service.drain(once=args.once)
    logging.getLogger(__name__).info(
        "ran %d backtest(s), %d failed, %d interrupted",
        count,
        service.failed,
        service.interrupted,
    )
    return 1 if service.failed or service.interrupted else 0


def _settings(args: argparse.Namespace, overrides: dict[str, Any]) -> AnalysisSettings:
    stored = AnalysisSettings.from_overrides(overrides).model_dump(mode="json")
    for name in ("warmup_days", "runout_days"):
        if getattr(args, name) is not None:
            stored["backtest"][name] = getattr(args, name)
    return AnalysisSettings.model_validate(stored)


def _replay(args: argparse.Namespace, deps: BacktestCliDeps) -> int:
    settings = _settings(args, deps.overrides())
    instrument = args.instrument or settings.data.wave_series_btc
    perp = plan_instrument_for(instrument, settings)
    if perp is None:
        print(f"{instrument} has no plan instrument", file=sys.stderr)
        return 2
    if args.end <= args.start:
        print("--end must be after --start", file=sys.stderr)
        return 2
    user = UserSettings.model_validate({"risk": {"account_equity_usd": args.equity}})
    analysis = settings.model_dump(mode="json")
    now = datetime.now(UTC)
    reader = deps.coverage()
    series = series_coverage(reader, instrument, perp)
    spans = covered(series[0].spans, series[1].spans)
    cut = trim(spans, args.start, args.end)
    if cut is None:
        print("there is no 1m data in that range", file=sys.stderr)
        return 2
    start, end = cut
    reason = None
    if cut != (args.start, args.end):
        reason = f"The 1m data covers {start} to {end} of the range asked for."
        print(reason, file=sys.stderr)
    run = RunRow(
        id=0,
        user_id=_NOBODY,
        status=BacktestStatus.RUNNING,
        instrument=instrument,
        plan_instrument=perp,
        start=start,
        end=end,
        equity_usd=args.equity,
        analysis_settings=analysis,
        user_settings=user.model_dump(mode="json"),
        engine_version=ENGINE_VERSION,
        chunks_total=0,
        chunks_done=0,
        attempts=1,
        report=None,
        error=None,
        created_at=now,
        started_at=now,
        heartbeat_at=now,
        finished_at=None,
        request={
            "requested_start": args.start.isoformat(),
            "requested_end": args.end.isoformat(),
            "trim_reason": reason,
        },
    )
    sources = deps.sources()
    trades: list[TradeResult] = []
    scenarios: list[ScenarioOutcome] = []
    chunks: list[ChunkRow] = []
    for spec in plan_chunks(start, end, settings.backtest):
        job = ChunkJob(
            0,
            _NOBODY,
            1,
            spec,
            instrument,
            perp,
            run.analysis_settings,
            run.user_settings,
            get_env().backtest_chunk_max_rss_mb,
            features=args.features is not None,
        )
        out = run_chunk(job, sources, guard=MemoryGuard(job.max_rss_mb))
        if args.features is not None and out.features is not None:
            args.features.mkdir(parents=True, exist_ok=True)
            (args.features / f"{spec.year}.parquet").write_bytes(encode(out.features))
        print(json.dumps({"year": spec.year, **out.summary}))
        trades += out.trades
        scenarios += out.scenarios
        chunks.append(
            ChunkRow(
                spec.year,
                spec.record_start,
                spec.record_end,
                ChunkStatus.SUCCEEDED,
                1.0,
                out.summary,
                None,
                now,
                datetime.now(UTC),
                ENGINE_VERSION,
            )
        )
    report = build_report(
        run=run,
        trades=trades,
        scenarios=scenarios,
        chunks=chunks,
        settings=settings,
        series=series,
    )
    print(json.dumps(report, indent=2))
    return 0


def main(
    argv: list[str] | None = None, *, deps: Callable[[], BacktestCliDeps] | None = None
) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(
        prog="swellchart-backtest", description=(__doc__ or "").splitlines()[0]
    )
    commands = parser.add_subparsers(dest="command")
    drain = commands.add_parser("drain", help="run the queued backtests, then exit (default)")
    drain.add_argument("--once", action="store_true", help="stop after one run")
    drain.add_argument("--workers", type=_positive_int, help="default: BACKTEST_WORKERS")
    commands.add_parser("fits", help="work off the queued calibration fits here, then exit")
    replay = commands.add_parser("replay", help="replay a range here and print it; writes nothing")
    replay.add_argument("--start", type=date.fromisoformat, required=True, help="YYYY-MM-DD")
    replay.add_argument("--end", type=date.fromisoformat, required=True, help="YYYY-MM-DD")
    replay.add_argument("--instrument", metavar="KEY", help="default: the BTC wave series")
    replay.add_argument("--equity", type=float, default=DEFAULT_EQUITY_USD, help="USD")
    replay.add_argument("--warmup-days", type=int, help="default: the shared setting")
    replay.add_argument("--runout-days", type=int, help="default: the shared setting")
    replay.add_argument(
        "--features", type=Path, metavar="DIR", help="write each year's scoring data there"
    )
    args = parser.parse_args(argv)
    built = (deps or default_deps)()
    if args.command == "fits":
        assert built.fits is not None  # noqa: S101
        logging.getLogger(__name__).info("worked off %d calibration fit(s)", built.fits())
        return 0
    if args.command == "replay":
        return _replay(args, built)
    if args.command is None:
        args = parser.parse_args(["drain"])
    return _drain(args, built)


if __name__ == "__main__":
    sys.exit(main())
