"""`swellchart-data gaps fvg` and `gaps fills`: FVGs over the stored history and every gap's fill
state from its formation, by month through the 1m archive (needs DATABASE_URL; the archive needs
SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY). Neither writes events.

    uv run swellchart-data gaps fvg [KEY...] [--tf 1h ...] [--dry-run]
    uv run swellchart-data gaps fills [KEY...] [--start YYYY-MM-DD] [--dry-run]

Exit codes: 0 done, 1 a run failed, 2 usage (unknown key, a key that has no FVGs).
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from swellchart.data.frame import Instrument
from swellchart.data.store import MarketReader
from swellchart.domain import InstrumentKind, Timeframe
from swellchart.gaps.fill_store import FillStore
from swellchart.gaps.fill_tracker import MonthSource, track_history
from swellchart.gaps.fvg import fvg_instruments
from swellchart.gaps.fvg_step import run_fvg_history
from swellchart.gaps.fvg_store import FvgStore
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)
FILL_COMMANDS = frozenset({"fills", "fvg"})
_MIN = timedelta(minutes=1)


@dataclass
class FillCliDeps:
    reader: MarketReader
    fills: FillStore
    fvgs: FvgStore
    months: Callable[[], MonthSource]
    storage_configured: bool
    settings: Callable[[], AnalysisSettings]
    clock: Callable[[], datetime]


def default_fill_deps() -> FillCliDeps:
    from swellchart.data.backfill import utcnow
    from swellchart.data.history import history_from_env
    from swellchart.data.store import PostgresCandleStore
    from swellchart.gaps.fill_store import PostgresFillStore
    from swellchart.gaps.fill_tracker import PostgresMonths
    from swellchart.gaps.fvg_store import PostgresFvgStore
    from swellchart.worker.jobs import load_analysis_settings

    candles = PostgresCandleStore()
    storage = True
    try:
        history = history_from_env()
    except Exception as exc:
        log.warning("The 1m archive is not available (%s): reading Postgres only", exc)
        storage = False
        history = None
    months: Callable[[], MonthSource] = (
        (lambda: history) if history is not None else (lambda: PostgresMonths(candles))
    )
    return FillCliDeps(
        candles,
        PostgresFillStore(),
        PostgresFvgStore(),
        months,
        storage,
        load_analysis_settings,
        utcnow,
    )


def add_fill_commands(
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
    when: Callable[[str], datetime],
) -> None:
    fills = sub.add_parser("fills", help="track the fill state of every gap from its formation")
    fills.add_argument("keys", nargs="*", metavar="KEY")
    fills.add_argument("--start", type=when, help="only gaps formed at or after this")
    fills.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    fvg = sub.add_parser("fvg", help="detect the FVGs of the stored history")
    fvg.add_argument("keys", nargs="*", metavar="KEY")
    fvg.add_argument(
        "--tf", action="append", type=Timeframe, choices=list(Timeframe), metavar="TF",
        help="default: gaps.fvg_timeframes",
    )  # fmt: skip
    fvg.add_argument("--dry-run", action="store_true", help="report only, write nothing")


def _usage(message: str) -> int:
    print(f"swellchart-data: {message}", file=sys.stderr)
    return 2


def run_fill_command(args: argparse.Namespace, deps: FillCliDeps) -> int:
    instruments = {i.key: i for i in deps.reader.instruments()}
    settings = deps.settings()
    fvg_keys = fvg_instruments(settings.data)
    if args.gaps_command == "fvg":
        default = list(fvg_keys)
    else:
        default = [
            i.key
            for i in instruments.values()
            if i.kind is InstrumentKind.CONTINUOUS
            and i.session_profile_id is not None
            and i.symbol in settings.gaps.markets
        ] + list(fvg_keys)
    keys: list[str] = list(args.keys) or [k for k in dict.fromkeys(default) if k in instruments]
    for key in keys:
        if key not in instruments:
            return _usage(f"no instrument {key}")
        if args.gaps_command == "fvg" and key not in fvg_keys:
            return _usage(f"{key} has no FVGs: they are tracked on {', '.join(fvg_keys)}")
    chosen = [instruments[k] for k in keys]
    if args.gaps_command == "fvg":
        return _fvg(deps, settings, chosen, args)
    return _fills(deps, chosen, args)


def _fvg(
    deps: FillCliDeps,
    settings: AnalysisSettings,
    chosen: list[Instrument],
    args: argparse.Namespace,
) -> int:
    tfs = args.tf or settings.gaps.fvg_timeframes
    as_of = deps.clock()
    failed = False
    for inst in chosen:
        for tf in tfs:
            try:
                found, hidden, changes = run_fvg_history(
                    deps.fvgs, deps.reader, inst, tf, as_of, settings, dry_run=args.dry_run
                )
            except Exception as exc:
                print(f"swellchart-data: {inst.key} {tf.value}: {exc}", file=sys.stderr)
                failed = True
                continue
            tail = (
                "dry run"
                if changes is None
                else f"+{changes.inserted} ~{changes.revised} -{changes.deleted}"
            )
            print(f"{inst.key} {tf.value}: {found} FVGs ({hidden} hidden); {tail}")
    print("Run `gaps fills` next.")
    return 1 if failed else 0


def _fills(deps: FillCliDeps, chosen: list[Instrument], args: argparse.Namespace) -> int:
    if not deps.storage_configured:
        print(
            "swellchart-data: the 1m archive is not configured (SUPABASE_URL and "
            "SUPABASE_SERVICE_ROLE_KEY): only the 1m bars in Postgres are read",
            file=sys.stderr,
        )
    months = deps.months()
    failed = False
    for inst in chosen:
        latest = deps.reader.latest_bar(inst.id, Timeframe.M1)
        if latest is None:
            print(f"{inst.key}: no 1m data, nothing to do")
            continue
        data_end = latest.ts_open + _MIN
        # Without the archive only the 1m bars in Postgres can be read: a gap that starts before
        # them would get a wrong state, so history leaves it alone (as the live tracker does).
        first = None if deps.storage_configured else deps.reader.first_ts(inst.id, Timeframe.M1)
        try:
            report = track_history(
                deps.fills, months, inst, data_end, since=args.start, dry_run=args.dry_run,
                available_from=first,
            )  # fmt: skip
        except Exception as exc:
            print(f"swellchart-data: {inst.key}: {exc}", file=sys.stderr)
            failed = True
            continue
        tail = "dry run" if args.dry_run else f"{report.changed} rows changed"
        print(
            f"{inst.key}: {report.tracked} gaps to {data_end:%Y-%m-%d %H:%M}Z: "
            f"{report.filled} filled, {report.partial} partial, {report.open} open; {tail}"
            + (f"; {report.needs_history} older than Postgres's 1m bars, need the archive"
               if report.needs_history else "")
        )  # fmt: skip
    return 1 if failed else 0
