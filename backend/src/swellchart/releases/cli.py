"""`swellchart-data releases`: the US release calendar (needs DATABASE_URL).

    uv run swellchart-data releases status                     # what is stored and how it was read
    uv run swellchart-data releases read [EVENT]               # ask the sites now
    uv run swellchart-data releases load EVENT FILE            # a page saved in a browser, or its
                                                               # table as text; "-" reads stdin

`load` refuses a page that would remove at least two more coming dates than it adds, in total or in
any one year, unless `--allow-removals` is given.

EVENT is fomc_statement, cpi or jobs_report. Exit codes: 0 done, 1 a page or file could not be
read, 2 usage.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import httpx

from swellchart.domain import ReleaseEvent
from swellchart.releases.fetch import MAX_BYTES, SOURCES, make_client
from swellchart.releases.job import CalendarRefreshJob
from swellchart.releases.model import NAMES, CalendarError, Release, RemovalsRefusedError
from swellchart.releases.pages import NEW_YORK
from swellchart.releases.store import ReadResult, ReleaseStore, get_release_store

NEXT_SHOWN = 4
PASTE = (
    "Paste the page's heading and its table as text, correct the row if one is named, and load that"
)


@dataclass
class ReleasesCliDeps:
    store: ReleaseStore
    client: Callable[[], httpx.Client]
    contact: str | None
    clock: Callable[[], datetime]


def default_releases_deps() -> ReleasesCliDeps:
    from swellchart.data.backfill import utcnow
    from swellchart.env import get_env

    return ReleasesCliDeps(
        get_release_store(), make_client, get_env().calendar_contact_email or None, utcnow
    )


def add_releases_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    releases = commands.add_parser("releases", help="the US release calendar")
    actions = releases.add_subparsers(dest="releases_command", required=True)
    actions.add_parser("status", help="last read, last error and next dates")
    events = [e.value for e in ReleaseEvent]
    read = actions.add_parser("read", help="ask the sites now")
    read.add_argument("event", nargs="?", choices=events)
    load = actions.add_parser("load", help="load a saved page")
    load.add_argument("event", choices=events)
    load.add_argument(
        "file", help='a saved page, or its heading and table as text; "-" reads stdin'
    )
    load.add_argument(
        "--allow-removals",
        action="store_true",
        help="store it even if it removes more coming dates than it adds",
    )


def run_releases(args: argparse.Namespace, deps: ReleasesCliDeps) -> int:
    if args.releases_command == "status":
        return _status(deps)
    if args.releases_command == "read":
        return _read(deps, None if args.event is None else ReleaseEvent(args.event))
    return _load(deps, ReleaseEvent(args.event), args.file, args.allow_removals)


def _when(r: Release) -> str:
    local = r.ts.astimezone(NEW_YORK)
    return f"{local:%Y-%m-%d %H:%M} New York ({r.ts:%Y-%m-%d %H:%M} UTC)"


def _status(deps: ReleasesCliDeps) -> int:
    ahead = deps.store.releases(deps.clock())
    sources = deps.store.sources()
    for event in ReleaseEvent:
        state = sources.get(event)
        print(f"{event.value} ({NAMES[event]})")
        if state is None:
            print("  never tried")
        else:
            read = "never" if state.read_at is None else f"{state.read_at:%Y-%m-%d %H:%M} UTC"
            by_hand = " (from a saved page)" if state.by_hand else ""
            print(f"  last read: {read}{by_hand}")
            if state.error is not None:
                print(f"  last try: {state.tried_at:%Y-%m-%d %H:%M} UTC, {state.error.value}")
        mine = [r for r in ahead if r.event is event]
        if not mine:
            print("  no coming date is stored")
        for r in mine[:NEXT_SHOWN]:
            print(f"  next: {_when(r)}")
    return 0


def _month_of(r: Release) -> tuple[int, int]:
    local = r.ts.astimezone(NEW_YORK)
    return local.year, local.month


def _report(event: ReleaseEvent, result: ReadResult) -> None:
    """A date that left and one that came in the same month are one release that moved."""
    added = list(result.added)
    moved: list[tuple[Release, Release]] = []
    removed: list[Release] = []
    for old in result.removed:
        new = next((r for r in added if _month_of(r) == _month_of(old)), None)
        if new is None:
            removed.append(old)
        else:
            added.remove(new)
            moved.append((old, new))
    print(
        f"{event.value} ({NAMES[event]}): {len(added)} added, {len(moved)} changed, "
        f"{len(removed)} removed"
    )
    for r in added:
        print(f"  added {_when(r)}")
    for old, new in moved:
        print(f"  changed {_when(old)} to {_when(new)}")
    for r in removed:
        print(f"  removed {_when(r)}")


def _read(deps: ReleasesCliDeps, only: ReleaseEvent | None) -> int:
    with deps.client() as client:
        job = CalendarRefreshJob(deps.store, client=client, clock=deps.clock, contact=deps.contact)
        results = job.run(force=True, only=only)
    failed = 0
    for event, result in results.items():
        if isinstance(result, CalendarError):
            print(f"swellchart-data: {event.value} could not be read ({result})", file=sys.stderr)
            failed = 1
        else:
            _report(event, result)
    # A page whose dates could not be stored is in no result.
    wanted = 1 if only is not None else len(SOURCES)
    return 1 if failed or len(results) < wanted else 0


def _advise(event: ReleaseEvent, url: str, what: str) -> None:
    print(f"{what}. The {NAMES[event]} page: {url}", file=sys.stderr)


def _load(deps: ReleasesCliDeps, event: ReleaseEvent, path: str, allow_removals: bool) -> int:
    source = next(s for s in SOURCES if s.event is event)
    try:
        if path == "-":
            body = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            with open(path, "rb") as file:
                body = file.read(MAX_BYTES + 1)
    except OSError as exc:
        print(f"swellchart-data: cannot read {path}: {exc.strerror}", file=sys.stderr)
        return 1
    if len(body) > MAX_BYTES:
        print(f"swellchart-data: {path} is over {MAX_BYTES:,} bytes", file=sys.stderr)
        _advise(event, source.url, "Save only the page's heading and table, and load that")
        return 1
    now = deps.clock()
    text = body.decode("utf-8", errors="replace")
    try:
        releases = source.parse(text, now)
    except CalendarError as exc:
        print(
            f"swellchart-data: {path} is not the {event.value} calendar: {exc.detail}",
            file=sys.stderr,
        )
        _advise(
            event,
            source.url,
            PASTE
            if event is not ReleaseEvent.FOMC_STATEMENT
            else "Save the whole page again and load that",
        )
        return 1
    if unread := source.unread(text):
        print(
            f"swellchart-data: not loaded: {path} has {len(unread)} dates with a time that were "
            "not understood, the first in:",
            file=sys.stderr,
        )
        print(f"  {unread[0]!r}", file=sys.stderr)
        _advise(event, source.url, PASTE)
        return 1
    if not any(r.ts > now for r in releases):
        print(
            f"swellchart-data: not loaded: {path} lists no date after today (an old page?)",
            file=sys.stderr,
        )
        _advise(event, source.url, "Save the page as it is now and load that")
        return 1
    try:
        result = deps.store.save_read(
            event, releases, now, by_hand=True, allow_removals=allow_removals
        )
    except RemovalsRefusedError as exc:
        print(
            f"swellchart-data: not loaded: {path} would remove {len(exc.removed)} coming "
            f"{NAMES[event]} dates and add {len(exc.added)}. It would remove:",
            file=sys.stderr,
        )
        for r in exc.removed:
            print(f"  {_when(r)}", file=sys.stderr)
        _advise(event, source.url, "If that is right, run it again with --allow-removals")
        return 1
    for near in source.undated(text):
        print(f"warning: a date without a time was not stored: {near!r}", file=sys.stderr)
    _report(event, result)
    print("loaded")
    return 0
