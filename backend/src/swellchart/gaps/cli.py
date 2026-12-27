"""`swellchart-data gaps`: session gap history, the CME session schedule and gap counts (needs
DATABASE_URL).

    uv run swellchart-data gaps history --dry-run              # check the calendar against the data
    uv run swellchart-data gaps history ES@cme-continuous --start 2026-01-01
    uv run swellchart-data gaps sessions ES@cme-continuous --start 2026-11-23 --end 2026-11-30
    uv run swellchart-data gaps status
    uv run swellchart-data gaps fvg [KEY...] [--tf 1h]               # FVGs over the stored history
    uv run swellchart-data gaps fills [KEY...] [--start 2026-01-01]  # fill state of every gap
    uv run swellchart-data gaps seed [--dry-run]                     # load the seed list

Exit codes: 0 done, 1 a run failed, 2 usage (unknown key, key without a session profile).
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from swellchart.data.cme import CME_FILLERS, product_for
from swellchart.data.frame import Instrument
from swellchart.data.sessions import CT, SessionCalendar
from swellchart.data.store import MarketReader, PostgresCandleStore
from swellchart.domain import InstrumentKind, Timeframe
from swellchart.gaps.fill_cli import (
    FILL_COMMANDS,
    FillCliDeps,
    add_fill_commands,
    default_fill_deps,
    run_fill_command,
)
from swellchart.gaps.job import (
    LIVE_RESCAN,
    MinuteSource,
    RunReport,
    SessionGapDetector,
    StoreMinutes,
    history_chunks,
    run_history,
)
from swellchart.gaps.seed import SEED_INSTRUMENT_KEY, seed_rows
from swellchart.gaps.seed_store import SeedStore
from swellchart.gaps.store import GapStore
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)
_MIN = timedelta(minutes=1)


@dataclass
class GapsCliDeps:
    calendar: Callable[[], SessionCalendar]
    reader: MarketReader
    detector: Callable[[SessionCalendar], SessionGapDetector]
    store: GapStore
    settings: Callable[[], AnalysisSettings]
    clock: Callable[[], datetime]
    fills: Callable[[], FillCliDeps] | None = None
    seeds: Callable[[], SeedStore] | None = None


def default_gaps_deps() -> GapsCliDeps:
    from swellchart.data.backfill import utcnow
    from swellchart.data.cme_store import PostgresCmeStore
    from swellchart.data.session_store import load_session_calendar
    from swellchart.data.store import PostgresCandleStore
    from swellchart.gaps.store import PostgresGapStore
    from swellchart.worker.jobs import load_analysis_settings

    candles, cme, store = PostgresCandleStore(), PostgresCmeStore(), PostgresGapStore()

    def detector(calendar: SessionCalendar) -> SessionGapDetector:
        return SessionGapDetector(
            calendar,
            _history_minutes(candles),
            cme,
            store,
            load_analysis_settings,
            candles.instruments,
        )

    return GapsCliDeps(
        load_session_calendar, candles, detector, store, load_analysis_settings, utcnow
    )


def _history_minutes(candles: PostgresCandleStore) -> MinuteSource:
    """Postgres plus the Parquet archive (#11), so ranges older than the 90 days in Postgres read
    too. The detector reads before it writes and never inside a transaction, which is what
    `OneMinuteHistory` requires (it opens its own pool connections). Without the archive's storage
    settings it falls back to Postgres only."""
    from swellchart.data.history import history_from_env

    try:
        return history_from_env()
    except Exception as exc:
        log.warning("The 1m archive is not available (%s): reading Postgres only", exc)
        return StoreMinutes(candles)


def add_gaps_parser(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    when: Callable[[str], datetime],
) -> None:
    gaps = commands.add_parser(
        "gaps",
        help="CME session gaps, FVGs and fills: history, the session schedule, counts",
        description="CME session gaps. Exit codes: 0 done, 1 a run failed, 2 usage.",
    )
    sub = gaps.add_subparsers(dest="gaps_command", required=True)
    history = sub.add_parser("history", help="recompute breaks, gaps and 1d_session bars by month")
    history.add_argument("keys", nargs="*", metavar="KEY")
    history.add_argument("--start", type=when, help="default: the product's first data")
    history.add_argument("--end", type=when, help="default: now")
    history.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    sessions = sub.add_parser("sessions", help="print the closures of a series (no writes)")
    sessions.add_argument("key", metavar="KEY")
    sessions.add_argument("--start", type=when, required=True)
    sessions.add_argument("--end", type=when, required=True)
    status = sub.add_parser("status", help="stored breaks, gaps and session bars")
    status.add_argument("keys", nargs="*", metavar="KEY")
    seed = sub.add_parser("seed", help="load the seed list of BTC CME gap levels (idempotent)")
    seed.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    add_fill_commands(sub, when)


def _usage(message: str) -> int:
    print(f"swellchart-data: {message}", file=sys.stderr)
    return 2


def run_gaps(args: argparse.Namespace, deps: GapsCliDeps) -> int:
    if args.gaps_command in FILL_COMMANDS:
        return run_fill_command(args, (deps.fills or default_fill_deps)())
    instruments = {i.key: i for i in deps.reader.instruments()}
    if args.gaps_command == "seed":
        return _seed(deps, instruments, args)
    single = getattr(args, "key", None)
    keys: list[str] = [single] if single else list(getattr(args, "keys", []))
    for key in keys:
        filled = CME_FILLERS.get(key)
        if filled is not None:
            return _usage(f"{key.split('@')[0]} is only a fill-in source for {filled.root}")
        found = instruments.get(key)
        if found is None:
            return _usage(f"no instrument {key}")
        if found.session_profile_id is None:
            return _usage(f"{key} has no session profile")
    if args.gaps_command == "sessions":
        return _sessions(deps, instruments[args.key], args)
    if not keys:
        markets = deps.settings().gaps.markets
        keys = [
            i.key
            for i in instruments.values()
            if i.kind is InstrumentKind.CONTINUOUS
            and i.session_profile_id is not None
            and i.symbol in markets
        ]
    chosen = [instruments[k] for k in keys]
    if args.gaps_command == "status":
        return _status(deps, chosen)
    return _history(deps, chosen, args)


def _seed(deps: GapsCliDeps, instruments: dict[str, Instrument], args: argparse.Namespace) -> int:
    btc = instruments.get(SEED_INSTRUMENT_KEY)
    if btc is None:
        return _usage(f"no instrument {SEED_INSTRUMENT_KEY}")
    if deps.seeds is None:
        from swellchart.gaps.seed_store import PostgresSeedStore

        store: SeedStore = PostgresSeedStore()
    else:
        store = deps.seeds()
    try:
        result = store.sync(btc.id, seed_rows(), dry_run=args.dry_run)
    except Exception as exc:
        log.exception("seed list sync failed")
        print(f"swellchart-data: {SEED_INSTRUMENT_KEY}: {exc}", file=sys.stderr)
        return 1
    prefix = "dry run: " if args.dry_run else ""
    print(
        f"{prefix}seed {SEED_INSTRUMENT_KEY}: {result.total} rows ({result.inserted} inserted, "
        f"{result.updated} updated, {result.deleted} deleted)"
    )
    return 0


def _ct(ts: datetime) -> str:
    return ts.astimezone(ZoneInfo(CT)).strftime("%a %Y-%m-%d %H:%M %Z")


def _sessions(deps: GapsCliDeps, instrument: Instrument, args: argparse.Namespace) -> int:
    schedule = deps.calendar().schedule_for(instrument)
    if schedule is None:
        return _usage(f"{instrument.key} has no session schedule")
    for c in schedule.closed_between(args.start, args.end):
        hours = (c.end - c.start) / timedelta(hours=1)
        line = f"{_ct(c.start)} → {_ct(c.end)}  {c.kind.value}  {hours:.2f} h"
        notes = ", ".join(f"{h.name} [{h.verification.value}]" for h in c.holidays)
        print(f"{line}  {notes}" if notes else line)
    return 0


def _status(deps: GapsCliDeps, instruments: list[Instrument]) -> int:
    for inst in instruments:
        s = deps.store.summary(inst.id)
        breaks = ", ".join(f"{n} {k.value}" for k, n in sorted(s.breaks.items())) or "none"
        gaps = ", ".join(f"{n} {t.value} {st.value}" for (t, st), n in sorted(s.gaps.items()))
        newest = f"{s.newest_break:%Y-%m-%d %H:%M}" if s.newest_break else "-"
        print(
            f"{inst.key}: breaks {breaks}; gaps {gaps or 'none'}; newest break {newest}; "
            f"{s.session_bars} 1d_session bars"
        )
    return 0


def _line(key: str, label: str, r: RunReport) -> str:
    if r.skipped:
        return f"{key} {label}: skipped ({r.skipped})"
    total = sum(r.breaks.values())
    kinds = ", ".join(
        f"{n} {k.value}" for k, n in sorted(r.breaks.items(), key=lambda kv: kv[0].value)
    )
    changes = (
        "dry run"
        if r.changes is None
        else (
            f"+{r.changes.breaks_inserted} ~{r.changes.breaks_updated} -{r.changes.breaks_deleted}"
        )
    )
    return (
        f"{key} {label}: {total} breaks ({kinds or 'none'}), "
        f"{r.gaps_primary + r.gaps_minor} gaps ({r.gaps_primary} primary, {r.gaps_minor} minor), "
        f"{r.unscheduled} unscheduled, {r.pending} pending, {len(r.anomalies)} anomalies, "
        f"{len(r.roll_skips)} roll skips; {changes}"
    )


def _history(deps: GapsCliDeps, instruments: list[Instrument], args: argparse.Namespace) -> int:
    calendar = deps.calendar()
    detector = deps.detector(calendar)
    failed = False
    totals: Counter[str] = Counter()
    for inst in instruments:
        try:
            product = product_for(inst.key)
        except KeyError:
            return _usage(f"no CME product {inst.key}")
        start = args.start or product.history_start
        latest = deps.reader.latest_bar(inst.id, Timeframe.M1)
        if latest is None:
            print(f"{inst.key}: no 1m data, nothing to do")
            continue
        newest = latest.ts_open + _MIN
        # By default history stops where the worker's rescan window begins: the worker owns the
        # live window, so a new gap there still gets its `formed` event.
        end = args.end or (min(deps.clock(), newest) - LIVE_RESCAN)
        data_end = min(end, newest)
        if end <= start:
            print(f"{inst.key}: nothing before the live window, nothing to do")
            continue
        chunks = history_chunks(start, end)
        try:
            reports = run_history(
                detector, inst, start, end, data_end=data_end, dry_run=args.dry_run
            )
            for (lo, _), report in zip(chunks, reports, strict=True):
                print(_line(inst.key, f"{lo:%Y-%m}", report))
                for a in report.anomalies:
                    print(
                        f"  anomaly: {a.bars} bar(s) inside the closure {_ct(a.closure.start)} → "
                        f"{_ct(a.closure.end)} ({a.closure.start:%Y-%m-%d %H:%M}Z → "
                        f"{a.closure.end:%Y-%m-%d %H:%M}Z), first at {a.first_ts:%Y-%m-%d %H:%M}Z"
                    )
                for b in report.roll_skips:
                    print(
                        f"  roll skip: {_ct(b.ts_close)} ({b.ts_close:%Y-%m-%d %H:%M}Z): {b.notes}"
                    )
                totals["breaks"] += sum(report.breaks.values())
                totals["gaps"] += report.gaps_primary + report.gaps_minor
                totals["unscheduled"] += report.unscheduled
                totals["anomalies"] += len(report.anomalies)
                totals["roll skips"] += len(report.roll_skips)
        except Exception as exc:
            print(f"swellchart-data: {inst.key}: {exc}", file=sys.stderr)
            failed = True
    print("total: " + ", ".join(f"{n} {k}" for k, n in totals.items()))
    return 1 if failed else 0
