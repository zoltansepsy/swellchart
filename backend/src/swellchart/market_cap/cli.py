"""`swellchart-data market-cap backfill` and `status` (#142)."""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from psycopg import Error as DatabaseError
from psycopg.errors import UndefinedTable

from swellchart.db import why
from swellchart.domain import MarketCapSource
from swellchart.market_cap.backfill import FIRST, backfill, status
from swellchart.market_cap.source import Transport
from swellchart.market_cap.store import MarketCapStore, get_market_cap_store

# The newest hour is the worker's: its samples have no neighbour after them yet.
LIVE = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class MarketCapCliDeps:
    store: MarketCapStore
    clock: Callable[[], datetime]
    sleep: Callable[[float], None] = time.sleep
    transport: Transport = None


def default_market_cap_deps() -> MarketCapCliDeps:
    return MarketCapCliDeps(get_market_cap_store(), lambda: datetime.now(UTC))


def add_market_cap_parser(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    parse_when: Callable[[str], datetime],
) -> None:
    parser = commands.add_parser("market-cap", help="the total crypto market cap")
    actions = parser.add_subparsers(dest="action", required=True)
    load = actions.add_parser("backfill", help="load past samples; resumes where it stopped")
    load.add_argument("--start", type=parse_when, default=FIRST, help="default: 2017-08-17")
    load.add_argument("--end", type=parse_when, help="default: an hour ago")
    actions.add_parser("status", help="what is stored, and what is missing per year")


def run_market_cap(args: argparse.Namespace, deps: MarketCapCliDeps) -> int:
    def say(line: str) -> None:
        print(line, flush=True)

    try:
        if args.action == "status":
            for source in MarketCapSource:
                status(deps.store, source, say)
            return 0
        newest = deps.clock() - LIVE
        done = backfill(
            deps.store,
            start=max(args.start, FIRST),
            end=newest if args.end is None else min(args.end, newest),
            transport=deps.transport,
            sleep=deps.sleep,
            say=say,
        )
        return 0 if done else 1
    except UndefinedTable:
        print("swellchart-data: apply the market cap migration first", file=sys.stderr)
    except DatabaseError as exc:
        print(f"swellchart-data: {why(exc)}", file=sys.stderr)
    return 1
