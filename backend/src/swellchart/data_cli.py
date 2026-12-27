"""`swellchart-data`: crypto market data from a terminal (spec: Data layer).

Needs DATABASE_URL (except `check` and `news check`). Typical first run, once per environment (an
hour or two):

    uv run swellchart-data check
    uv run swellchart-data backfill            # Bitstamp, Binance, Bybit; resumes where it stopped
    uv run swellchart-data backfill BTCUSDT@binance-spot --start 2026-12-01
    uv run swellchart-data backfill --only tiers
    uv run swellchart-data repair BTCUSDT@binance-spot --start 2026-01-01 --end 2026-02-01
    uv run swellchart-data status
    uv run swellchart-data cme --help          # CME futures from Databento (costs money)
    uv run swellchart-data gaps --help         # CME session gaps: history, sessions, status
    uv run swellchart-data news --help         # news headlines: check feeds, status, export
    uv run swellchart-data releases --help     # the US release calendar: status, read, load
    uv run swellchart-data market-cap --help   # the total crypto market cap: backfill, status
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Collection, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import polars as pl

from swellchart.data.archive import ArchiveError
from swellchart.data.archive_store import hold_backfill_locks
from swellchart.data.backfill import (
    BarBackfill,
    PostgresProgressStore,
    ProgressStore,
    utcnow,
)
from swellchart.data.cme_cli import CmeCliDeps, add_cme_parser, default_cme_deps, run_cme
from swellchart.data.exchanges import (
    CRYPTO_SOURCES,
    CryptoSource,
    ExchangeClient,
    FeedError,
    RetryingClient,
    bars_between,
    source_for,
)
from swellchart.data.frame import Instrument
from swellchart.data.perps import (
    DEFAULT_PERP_SPECS,
    NO_PERP_FACTS,
    PerpStore,
    PerpSync,
    PostgresPerpStore,
)
from swellchart.data.service import CandleService
from swellchart.data.store import PostgresCandleStore
from swellchart.data.timeframes import DURATION, bucket_start
from swellchart.domain import Timeframe
from swellchart.env import get_env
from swellchart.gaps.cli import GapsCliDeps, add_gaps_parser, default_gaps_deps, run_gaps
from swellchart.market_cap.cli import (
    MarketCapCliDeps,
    add_market_cap_parser,
    default_market_cap_deps,
    run_market_cap,
)
from swellchart.news.cli import NewsCliDeps, add_news_parser, default_news_deps, run_news
from swellchart.releases.cli import (
    ReleasesCliDeps,
    add_releases_parser,
    default_releases_deps,
    run_releases,
)
from swellchart.settings import AnalysisSettings
from swellchart.worker.jobs import MarketStore, load_analysis_settings

log = logging.getLogger("swellchart.data")


@dataclass
class CliDeps:
    client_for: Callable[[str], ExchangeClient]  # wrapped in RetryingClient by the commands
    candles: MarketStore
    perps: PerpStore
    progress: ProgressStore
    settings: Callable[[], AnalysisSettings]
    clock: Callable[[], datetime]
    # Holds the 1m archive's backfill lock for these instrument ids while a step runs.
    hold_locks: Callable[[Collection[int]], AbstractContextManager[object]] = lambda ids: (
        nullcontext()
    )


def _guard(deps: CliDeps, instrument: Instrument) -> AbstractContextManager[object]:
    """The archive's backfill lock for the instrument a step stores. A step also rebuilds its
    dependents (instruments that list it as a spike peer); their retention delete try-locks their
    own peers, so it is skipped while this lock is held."""
    return deps.hold_locks({instrument.id})


def default_deps() -> CliDeps:
    from swellchart.data.ccxt_client import make_ccxt_client

    def client_for(venue: str) -> ExchangeClient:
        return make_ccxt_client(venue, binance_api_url=get_env().binance_api_url)

    return CliDeps(
        client_for,
        PostgresCandleStore(),
        PostgresPerpStore(),
        PostgresProgressStore(),
        load_analysis_settings,
        utcnow,
        hold_backfill_locks,
    )


def parse_when(text: str) -> datetime:
    """`YYYY-MM-DD` or an ISO datetime; no offset means UTC, others are converted to UTC."""
    try:
        value = datetime.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a date or ISO datetime: {text!r}") from exc
    return (value.replace(tzinfo=UTC) if value.tzinfo is None else value).astimezone(UTC)


def _sources(keys: Sequence[str]) -> list[CryptoSource]:
    return [source_for(k) for k in keys] if keys else list(CRYPTO_SOURCES)


def _instrument(deps: CliDeps, key: str) -> Instrument:
    for i in deps.candles.instruments():
        if i.key == key:
            return i
    raise FeedError(f"{key} is not in the database: apply the migrations")


def cmd_check(deps: CliDeps, args: argparse.Namespace) -> int:
    now = deps.clock()
    failed = False
    for source in _sources(args.keys):
        client = deps.client_for(source.venue)
        try:
            step = DURATION[source.tf]
            bars = bars_between(
                client, source, bucket_start(now, source.tf) - 3 * step, now, now=now
            )
            if bars.is_empty():
                raise FeedError("no closed bars returned")
            last = bars.row(-1, named=True)
            line = (
                f"{source.key}: last closed {source.tf.value} bar "
                f"{last['ts_open']:%Y-%m-%d %H:%M} c={last['c']}"
            )
            if source.perp:
                q = client.fetch_perp_quote(source.symbol)
                tiers = client.fetch_risk_tiers(source.symbol)
                settles = (
                    f", next settlement {q.next_funding_at:%H:%M}" if q.next_funding_at else ""
                )
                line += (
                    f"; mark {q.mark_price}, funding {q.funding_rate:+.6f}{settles}, "
                    f"{len(tiers)} risk tiers"
                )
            print(line)
        except FeedError as exc:
            failed = True
            print(f"{source.key}: FAILED: {exc}", file=sys.stderr)
    return 1 if failed else 0


def cmd_backfill(deps: CliDeps, args: argparse.Namespace) -> int:
    end = args.end
    if end is not None and not args.any_end and end != bucket_start(end, Timeframe.W1):
        print(
            "swellchart-data: --end must be a Monday 00:00 UTC: an archive run after a stop inside "
            "a week deletes that week's first minutes, and its 1w bar stays built from a part of "
            "it (--any-end to do it anyway)",
            file=sys.stderr,
        )
        return 2
    failed = False
    now = deps.clock()
    settings = deps.settings()
    service = CandleService(deps.candles, settings.data)
    instruments = deps.candles.instruments()
    backfill = BarBackfill(
        service,
        deps.progress,
        instruments,
        clock=deps.clock,
        guard=lambda instrument: _guard(deps, instrument),
    )
    for source in _sources(args.keys):
        only = args.only
        if only in ("funding", "tiers") and not source.perp:
            continue
        instrument = _instrument(deps, source.key)
        client = RetryingClient(deps.client_for(source.venue))
        start = args.start or source.history_start
        if only in (None, "bars"):

            def fetch(
                lo: datetime, hi: datetime, _s: CryptoSource = source, _c: ExchangeClient = client
            ) -> pl.DataFrame:
                return bars_between(_c, _s, lo, hi, now=now)

            def refetch(
                inst: Instrument,
                lo: datetime,
                hi: datetime,
                _s: CryptoSource = source,
                _c: ExchangeClient = client,
            ) -> pl.DataFrame:
                return bars_between(_c, _s, lo, hi, now=deps.clock())

            backfill.run(
                instrument,
                source.tf,
                fetch,
                start=start,
                end=args.end,
                chunk=source.chunk,
                restart=args.restart,
                refetch=None if args.no_repair else refetch,
            )
        if source.perp:
            spec = DEFAULT_PERP_SPECS.get(source.key)
            if spec is None:
                failed = True
                print(NO_PERP_FACTS % source.key, file=sys.stderr)
                continue
            sync = PerpSync(client, deps.perps, source, instrument, spec)
            if only in (None, "funding"):
                n = sync.funding(now, since=start)
                print(f"{source.key}: {n} funding settlements stored")
            if only in (None, "tiers"):
                changed = sync.tiers(now)
                print(
                    f"{source.key}: risk tiers {'updated' if changed else 'unchanged or refused'}"
                )
    return 1 if failed else 0


def cmd_repair(deps: CliDeps, args: argparse.Namespace) -> int:
    source = source_for(args.key)
    instrument = _instrument(deps, source.key)
    data = deps.settings().data
    if source.tf is not Timeframe.M1 or source.key not in data.hole_check_instruments:
        raise FeedError(
            f"{source.key} has no 1m hole check: repair only fills missing 1m minutes of "
            f"{', '.join(data.hole_check_instruments)}"
        )
    service = CandleService(deps.candles, data)
    client = RetryingClient(deps.client_for(source.venue))
    now = deps.clock()
    end = min(args.end or now, now)

    def refetch(inst: Instrument, lo: datetime, hi: datetime) -> pl.DataFrame:
        return bars_between(client, source, lo, hi, now=deps.clock())

    by_key = {i.key: i for i in deps.candles.instruments()}
    lo, total = args.start, 0
    while lo < end:
        hi = min(bucket_start(lo, Timeframe.W1) + timedelta(days=7), end)
        with _guard(deps, instrument):
            result = service.repair_holes(instrument, lo, hi, refetch, now=now)
            # Weeks older than the 1m retention are not resampled by the ingest: rebuild the weeks
            # in which bars were stored (and the peers whose spike flags changed) while their 1m
            # bars are in Postgres.
            if any(ingest.stored for ingest in result.ingests):
                service.rebuild(instrument, lo, hi)
            peers: dict[str, list[datetime]] = {}
            for ingest in result.ingests:
                for update in ingest.rechecked:
                    peers.setdefault(update.instrument, []).extend(update.minutes)
            for peer_key, minutes in sorted(peers.items()):
                peer = by_key.get(peer_key)
                if peer is not None:
                    service.rebuild(peer, min(minutes), max(minutes) + timedelta(minutes=1))
        remaining = sum(int((h.end - h.start) / timedelta(minutes=1)) for h in result.holes)
        total += remaining
        print(f"{lo:%Y-%m-%d} → {hi:%Y-%m-%d}: {remaining} minutes still missing")
        lo = hi
    print(f"{total} minutes missing in total")
    return 0


def cmd_status(deps: CliDeps, args: argparse.Namespace) -> int:
    now = deps.clock()
    progress = {(p.instrument_id, p.tf): p for p in deps.progress.all_progress()}
    feeds = deps.candles.feed_states()
    for source in _sources(args.keys):
        instrument = _instrument(deps, source.key)
        parts = [source.key]
        row = progress.get((instrument.id, source.tf))
        parts.append(
            f"backfill {row.start_at:%Y-%m-%d} → {row.done_until:%Y-%m-%d %H:%M}"
            if row
            else "no backfill yet"
        )
        bar = deps.candles.latest_bar(instrument.id, source.tf)
        parts.append(f"latest bar {bar.ts_open:%Y-%m-%d %H:%M}" if bar else "no bars")
        feed = feeds.get(instrument.id)
        parts.append(f"feed {feed.status.value}" if feed else "no feed")
        if source.perp:
            facts = deps.perps.perp_facts(source.key)
            age = "no quote" if facts.quote is None else f"quote {now - facts.quote.fetched_at} old"
            parts.append(f"{len(facts.tiers)} tiers, {age}")
        print("; ".join(parts))
    return 0


def main(
    argv: list[str] | None = None,
    *,
    deps: Callable[[], CliDeps] | None = None,
    cme_deps: Callable[[], CmeCliDeps] | None = None,
    gaps_deps: Callable[[], GapsCliDeps] | None = None,
    news_deps: Callable[[], NewsCliDeps] | None = None,
    releases_deps: Callable[[], ReleasesCliDeps] | None = None,
    market_cap_deps: Callable[[], MarketCapCliDeps] | None = None,
) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(prog="swellchart-data", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", help="ask each exchange for its latest bar (no database)")
    check.add_argument("keys", nargs="*", metavar="KEY")

    backfill = commands.add_parser("backfill", help="fetch history; resumes where it stopped")
    backfill.add_argument("keys", nargs="*", metavar="KEY")
    backfill.add_argument("--start", type=parse_when, help="default: the venue's first bar")
    backfill.add_argument("--end", type=parse_when, help="a Monday 00:00 UTC; default: now")
    backfill.add_argument(
        "--any-end", action="store_true", help="take an --end inside a week (see the README)"
    )
    backfill.add_argument("--restart", action="store_true", help="fetch from --start again")
    backfill.add_argument("--no-repair", action="store_true", help="skip the one re-fetch")
    backfill.add_argument("--only", choices=["bars", "funding", "tiers"])

    repair = commands.add_parser("repair", help="re-fetch missing minutes of an older range")
    repair.add_argument("key", metavar="KEY")
    repair.add_argument("--start", type=parse_when, required=True)
    repair.add_argument("--end", type=parse_when)

    status = commands.add_parser("status", help="progress, latest bars and feed status")
    status.add_argument("keys", nargs="*", metavar="KEY")

    add_cme_parser(commands, parse_when)
    add_gaps_parser(commands, parse_when)
    add_news_parser(commands, parse_when)
    add_releases_parser(commands)
    add_market_cap_parser(commands, parse_when)

    args = parser.parse_args(argv)
    if args.command == "cme":
        return run_cme(args, (cme_deps or default_cme_deps)())
    if args.command == "gaps":
        return run_gaps(args, (gaps_deps or default_gaps_deps)())
    if args.command == "news":
        # httpx logs every request; the command prints what matters.
        logging.getLogger("httpx").setLevel(logging.WARNING)
        return run_news(args, (news_deps or default_news_deps)())
    if args.command == "releases":
        return run_releases(args, (releases_deps or default_releases_deps)())
    if args.command == "market-cap":
        logging.getLogger("httpx").setLevel(logging.WARNING)
        return run_market_cap(args, (market_cap_deps or default_market_cap_deps)())
    keys = args.keys if hasattr(args, "keys") else [args.key]
    for key in keys:
        try:
            source_for(key)
        except KeyError:
            print(f"swellchart-data: no crypto source {key}", file=sys.stderr)
            return 2
    handlers = {
        "check": cmd_check,
        "backfill": cmd_backfill,
        "repair": cmd_repair,
        "status": cmd_status,
    }
    try:
        return handlers[args.command]((deps or default_deps)(), args)
    except (FeedError, ArchiveError) as exc:
        print(f"swellchart-data: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
