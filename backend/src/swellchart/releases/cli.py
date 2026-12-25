"""`swellchart-data releases`: the US release calendar (needs DATABASE_URL).

    uv run swellchart-data releases status                     # what is stored and how it was read
    uv run swellchart-data releases read [EVENT]               # ask the sites now
    uv run swellchart-data releases load EVENT FILE            # a page saved in a browser, or its
                                                               # table as text; "-" reads stdin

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
from swellchart.releases.model import NAMES, CalendarError, Release
from swellchart.releases.pages import NEW_YORK
from swellchart.releases.store import ReadResult, ReleaseStore, get_release_store

NEXT_SHOWN = 4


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
    load.add_argument("file", help='a saved page or its table as text; "-" reads stdin')


def run_releases(args: argparse.Namespace, deps: ReleasesCliDeps) -> int:
    if args.releases_command == "status":
        return _status(deps)
    if args.releases_command == "read":
        return _read(deps, None if args.event is None else ReleaseEvent(args.event))
    return _load(deps, ReleaseEvent(args.event), args.file)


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
            print(f"  last read: {read}")
            if state.error is not None:
                print(f"  last try: {state.tried_at:%Y-%m-%d %H:%M} UTC, {state.error.value}")
        mine = [r for r in ahead if r.event is event]
        if not mine:
            print("  no coming date is stored")
        for r in mine[:NEXT_SHOWN]:
            print(f"  next: {_when(r)}")
    return 0


def _report(event: ReleaseEvent, result: ReadResult) -> None:
    print(f"{event.value}: {len(result.added)} added, {len(result.removed)} removed")
    for r in result.added:
        print(f"  added {_when(r)}")
    for r in result.removed:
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


def _load(deps: ReleasesCliDeps, event: ReleaseEvent, path: str) -> int:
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
        return 1
    now = deps.clock()
    source = next(s for s in SOURCES if s.event is event)
    try:
        releases = source.parse(body.decode("utf-8", errors="replace"), now)
    except CalendarError as exc:
        print(
            f"swellchart-data: {path} is not the {event.value} calendar: {exc.detail}",
            file=sys.stderr,
        )
        return 1
    _report(event, deps.store.save_read(event, releases, now))
    return 0
