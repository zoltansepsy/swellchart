"""`swellchart-archive`: the 1m archive from a terminal (spec: Data layer › Storage).

Needs DATABASE_URL, SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.

    uv run swellchart-archive status
    uv run swellchart-archive run [KEY ...] [--no-delete] [--no-compact] [--replace-corrupt]
    uv run swellchart-archive run --after-backfill
    uv run swellchart-archive verify [KEY ...] [--month YYYY-MM]
    uv run swellchart-archive read KEY --start 2026-08-01 --end 2026-09-01 [--contract SYMBOL]

`run` is what the worker does every night; run it by hand once after a full backfill. `read` prints
the row count and a checksum of the range, which is the same before and after a run deletes rows.

`run --after-backfill` is for loading history in parts: it does not wait 60 minutes after a
backfill step and retries busy partitions. It exits 1 when something is left undone.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from swellchart.data.archive import (
    ArchiveError,
    content_digest,
    retention_cutoff,
)
from swellchart.data.archive_store import ArchiveStore, PostgresArchiveStore
from swellchart.data.archiver import MonthAction, OneMinuteArchiver
from swellchart.data.frame import Instrument
from swellchart.data.history import OneMinuteHistory
from swellchart.data.storage import ObjectStorage, StorageError, supabase_storage_from_env
from swellchart.data.store import MarketReader, PostgresCandleStore
from swellchart.domain import Timeframe
from swellchart.env import get_env
from swellchart.settings import DataSettings
from swellchart.worker.archive_job import load_data_settings

MAX_READ_DAYS = 400


@dataclass
class ArchiveCliDeps:
    archiver: OneMinuteArchiver
    history: OneMinuteHistory
    store: ArchiveStore
    candles: MarketReader
    settings: Callable[[], DataSettings]
    clock: Callable[[], datetime]
    sleep: Callable[[float], None] = time.sleep


def default_deps() -> ArchiveCliDeps:
    storage: ObjectStorage = supabase_storage_from_env(get_env())
    store = PostgresArchiveStore()
    candles = PostgresCandleStore()
    return ArchiveCliDeps(
        archiver=OneMinuteArchiver(store, storage, candles, settings=load_data_settings),
        history=OneMinuteHistory(store, storage),
        store=store,
        candles=candles,
        settings=load_data_settings,
        clock=lambda: datetime.now(UTC),
    )


def parse_when(text: str) -> datetime:
    """YYYY-MM-DD or an ISO datetime; a time without an offset is UTC."""
    parsed = datetime.fromisoformat(text)
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _month(text: str) -> date:
    try:
        parsed = datetime.strptime(text, "%Y-%m").replace(tzinfo=UTC)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not YYYY-MM") from None
    return parsed.date()


def _select(candles: MarketReader, keys: list[str]) -> list[Instrument] | None:
    instruments = candles.instruments()
    if not keys:
        return instruments
    by_key = {i.key: i for i in instruments}
    unknown = [k for k in keys if k not in by_key]
    if unknown:
        print(f"swellchart-archive: unknown instrument {', '.join(unknown)}", file=sys.stderr)
        return None
    return [by_key[k] for k in keys]


def _database_line(deps: ArchiveCliDeps) -> str:
    return f"database: {deps.store.database_bytes() / 1e6:.0f} MB"


def _run(deps: ArchiveCliDeps, args: argparse.Namespace) -> int:
    if _select(deps.candles, args.keys) is None:
        return 2
    run = deps.archiver.run(
        keys=args.keys or None,
        delete=not args.no_delete,
        compact=not args.no_compact,
        replace_corrupt=args.replace_corrupt,
        quiet_minutes=0 if args.after_backfill else None,
    )
    if run.skipped:
        print(run.skipped)
        return 1
    for r in run.months:
        label = r.month.strftime("%Y-%m") if r.month else "-"
        note = f" {r.note}" if r.note else ""
        print(f"{r.instrument} {label} {r.action.value} rows={r.rows} deleted={r.deleted}{note}")
    failed = any(r.action is MonthAction.FAILED for r in run.months)
    compacted, busy = run.compacted, run.compaction_busy
    if args.after_backfill and not (args.no_delete or args.no_compact or failed):
        more, busy = deps.archiver.finish_compaction(sleep=deps.sleep)
        compacted += more
    for month in compacted:
        print(f"compacted {month:%Y-%m}")
    for month in busy:
        print(f"compaction of {month:%Y-%m} postponed: partition busy")
    print(_database_line(deps))
    # After a backfill something left undone stops the loop that loads the next part.
    undone = args.after_backfill and (busy or any(r.note for r in run.months))
    return 1 if failed or undone else 0


def _status(deps: ArchiveCliDeps, args: argparse.Namespace) -> int:
    instruments = _select(deps.candles, args.keys)
    if instruments is None:
        return 2
    cutoff = retention_cutoff(deps.clock(), deps.settings().one_minute_days_in_postgres)
    far = datetime(9999, 1, 1, tzinfo=UTC)
    for inst in instruments:
        first = deps.store.first_minute(inst.id)
        months = deps.store.archived(inst.id)
        if first is None and not months:
            continue
        print(inst.key)
        if first is not None:
            last = deps.candles.read_candles(inst.id, Timeframe.M1, start=None, end=None, limit=1)
            count = deps.store.count_minutes(inst.id, None, far)
            old = deps.store.count_minutes(inst.id, None, cutoff)
            print(
                f"  postgres 1m: {count} rows, {first:%Y-%m-%d %H:%M} to "
                f"{last['ts_open'][0]:%Y-%m-%d %H:%M}; {old} older than {cutoff:%Y-%m-%d} "
                "(awaiting deletion)"
            )
        if months:
            total = sum(m.row_count for m in months)
            verified = max(m.verified_at for m in months)
            print(
                f"  archive: {len(months)} months, {months[0].month:%Y-%m} to "
                f"{months[-1].month:%Y-%m}, {total} rows, last verified {verified:%Y-%m-%d %H:%M}"
            )
    print(_database_line(deps))
    return 0


def _verify(deps: ArchiveCliDeps, args: argparse.Namespace) -> int:
    instruments = _select(deps.candles, args.keys)
    if instruments is None:
        return 2
    failed = False
    for inst in instruments:
        for row in deps.store.archived(inst.id):
            if args.month is not None and row.month != args.month:
                continue
            try:
                deps.archiver.verify(row)
                result = "ok"
            except (ArchiveError, StorageError) as exc:
                result = f"FAILED: {exc}"
                failed = True
            print(f"{inst.key} {row.month:%Y-%m} {result}")
    return 1 if failed else 0


def _read(deps: ArchiveCliDeps, args: argparse.Namespace) -> int:
    instruments = _select(deps.candles, [args.key])
    if instruments is None:
        return 2
    start, end = args.start, args.end
    if end <= start:
        print("swellchart-archive: --end must be after --start", file=sys.stderr)
        return 1
    if end - start > timedelta(days=MAX_READ_DAYS):
        print(f"swellchart-archive: at most {MAX_READ_DAYS} days at a time", file=sys.stderr)
        return 1
    frame = deps.history.read(instruments[0], start, end, contract=args.contract)
    print(f"rows: {frame.height}")
    if not frame.is_empty():
        print(f"first: {frame.item(0, 'ts_open'):%Y-%m-%d %H:%M}")
        print(f"last: {frame.item(-1, 'ts_open'):%Y-%m-%d %H:%M}")
    print(f"digest: {content_digest(frame)}")
    return 0


def main(argv: list[str] | None = None, *, deps: Callable[[], ArchiveCliDeps] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="swellchart-archive", description=(__doc__ or "").splitlines()[0]
    )
    commands = parser.add_subparsers(dest="command", required=True)

    run_cmd = commands.add_parser("run", help="archive complete months, delete old 1m rows")
    run_cmd.add_argument("keys", nargs="*", metavar="KEY")
    run_cmd.add_argument("--no-delete", action="store_true", help="archive only")
    run_cmd.add_argument("--no-compact", action="store_true", help="do not rewrite partitions")
    run_cmd.add_argument(
        "--replace-corrupt",
        action="store_true",
        help="rewrite a damaged archive file from Postgres (re-backfill the month first)",
    )

    run_cmd.add_argument(
        "--after-backfill",
        action="store_true",
        help="right after a backfill has ended: no 60-minute wait, and retries busy partitions",
    )

    status_cmd = commands.add_parser("status", help="what is in Postgres and in the archive")
    status_cmd.add_argument("keys", nargs="*", metavar="KEY")

    verify_cmd = commands.add_parser("verify", help="download every file and check it")
    verify_cmd.add_argument("keys", nargs="*", metavar="KEY")
    verify_cmd.add_argument("--month", type=_month, help="only this month (YYYY-MM)")

    read_cmd = commands.add_parser("read", help="read a range of 1m bars and print its checksum")
    read_cmd.add_argument("key", metavar="KEY")
    read_cmd.add_argument("--start", type=parse_when, required=True)
    read_cmd.add_argument("--end", type=parse_when, required=True)
    read_cmd.add_argument("--contract", help="only this contract of a continuous series")

    args = parser.parse_args(argv)
    handlers = {"run": _run, "status": _status, "verify": _verify, "read": _read}
    try:
        return handlers[args.command]((deps or default_deps)(), args)
    except (ArchiveError, StorageError) as exc:
        print(f"swellchart-archive: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
