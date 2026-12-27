"""`swellchart-data cme`: CME futures from Databento, from a terminal (needs DATABASE_URL, and
DATABENTO_API_KEY except for `status`).

    uv run swellchart-data cme check                 # costs cents: tick sizes, latest bars
    uv run swellchart-data cme backfill --estimate   # free: what the history would cost
    uv run swellchart-data cme backfill --max-cost 60
    uv run swellchart-data cme backfill BTC@cme-continuous --max-total 20
    uv run swellchart-data cme backfill ES@cme-continuous --start 2026-01-01
    uv run swellchart-data cme status

With no KEY, `backfill` and `check` take the active products (`data.cme_products`); a named
product may be inactive. `--max-cost` limits one run; `--max-total` limits what all backfill runs
ever spent, this one included (the log's estimates, `databento_cost`).

Exit codes: 0 done, 1 Databento or the data failed, 2 usage or no key, 3 over the budget.
"""

from __future__ import annotations

import argparse
import logging
import math
import sys
from collections.abc import Callable, Collection
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import polars as pl

from swellchart.data.archive import ArchiveError
from swellchart.data.backfill import ProgressStore
from swellchart.data.cme import (
    CME_FILLERS,
    CME_PRODUCTS,
    CmeProduct,
    ContractInfo,
    active_products,
    product_for,
)
from swellchart.data.cme_costs import (
    ALL_TIME,
    BudgetExceeded,
    CostGuard,
    TotalExceeded,
    plan_estimates,
)
from swellchart.data.cme_ingest import CmeBackfill, CmeIngest, ContractResolver
from swellchart.data.cme_store import CmeStore
from swellchart.data.databento_client import (
    DatabentoClient,
    DatabentoError,
    DatabentoNotConfigured,
    DatabentoRequest,
    RetryingDatabento,
)
from swellchart.data.frame import Candle, Instrument
from swellchart.data.health import delay_text
from swellchart.data.service import CandleService
from swellchart.data.timeframes import bucket_start
from swellchart.domain import CostPurpose, DatabentoSchema, DatabentoSType, Timeframe
from swellchart.settings import AnalysisSettings
from swellchart.worker.jobs import MarketStore

log = logging.getLogger("swellchart.data")

# Definition requests (a few ids, one day each) are not in the plan: a run may spend this much
# beyond its budget on them.
DEFINITIONS_ALLOWANCE_USD = 0.10
# `cme check` looks back this many days for a day with bars (weekends, holidays).
CHECK_LOOKBACK_DAYS = 7


@dataclass
class CmeCliDeps:
    client: Callable[[], DatabentoClient]  # raises DatabentoNotConfigured without a key
    candles: MarketStore
    cme: CmeStore
    progress: ProgressStore
    settings: Callable[[], AnalysisSettings]
    clock: Callable[[], datetime]
    # Held around each backfill step (the 1m archive's backfill locks); none in tests.
    hold_locks: Callable[[Collection[int]], AbstractContextManager[object]] = lambda ids: (
        nullcontext()
    )
    # The last 1m bar before a time from the Parquet archive, for a window older than the 1m
    # retention; none in tests.
    archived_before: Callable[[Instrument, datetime], Candle | None] | None = None


def archived_before(instrument: Instrument, ts: datetime) -> Candle | None:
    """From the archive when the environment has Storage; otherwise as if there were none."""
    from swellchart.data.history import history_from_env
    from swellchart.data.storage import StorageError

    try:
        return history_from_env().last_before(instrument, ts)
    except StorageError as exc:
        log.warning("No archived bar before %s for %s: %s", ts, instrument.key, exc)
        return None


def default_cme_deps() -> CmeCliDeps:
    from swellchart.data.archive_store import hold_backfill_locks
    from swellchart.data.backfill import PostgresProgressStore, utcnow
    from swellchart.data.cme_store import PostgresCmeStore
    from swellchart.data.store import PostgresCandleStore
    from swellchart.env import get_env
    from swellchart.worker.jobs import load_analysis_settings

    def client() -> DatabentoClient:
        from swellchart.data.databento_client import make_databento_client

        return make_databento_client(get_env().databento_api_key)

    return CmeCliDeps(
        client,
        PostgresCandleStore(),
        PostgresCmeStore(),
        PostgresProgressStore(),
        load_analysis_settings,
        utcnow,
        hold_backfill_locks,
        archived_before,
    )


def _usd(text: str) -> float:
    value = float(text)
    if not math.isfinite(value) or value < 0:  # NaN would pass every limit check
        raise argparse.ArgumentTypeError(f"not an amount in USD: {text}")
    return value


def add_cme_parser(
    commands: argparse._SubParsersAction[argparse.ArgumentParser],
    when: Callable[[str], datetime],
) -> None:
    cme = commands.add_parser(
        "cme",
        help="CME futures from Databento (costs money; needs DATABENTO_API_KEY)",
        description="CME futures from Databento. Exit codes: 0 done, 1 Databento or data "
        "failure, 2 usage or no key, 3 over the budget.",
    )
    sub = cme.add_subparsers(dest="cme_command", required=True)
    backfill = sub.add_parser(
        "backfill", help="fetch history; asks Databento for a cost estimate first; resumes"
    )
    keys_help = "default: the active products (data.cme_products)"
    backfill.add_argument("keys", nargs="*", metavar="KEY", help=keys_help)
    backfill.add_argument("--start", type=when, help="default: data.backfill_start")
    backfill.add_argument("--end", type=when, help="default: now")
    backfill.add_argument("--restart", action="store_true", help="fetch from --start again")
    backfill.add_argument("--estimate", action="store_true", help="print the cost and stop (free)")
    backfill.add_argument(
        "--max-cost", type=_usd, metavar="USD", help="budget for this run (exit 3 above it)"
    )
    backfill.add_argument(
        "--max-total",
        type=_usd,
        metavar="USD",
        help="limit on all backfill spending ever, this run included (exit 3 before passing it)",
    )
    check = sub.add_parser("check", help="tick sizes against Databento's definitions, latest bars")
    check.add_argument("keys", nargs="*", metavar="KEY", help=keys_help)
    status = sub.add_parser("status", help="progress, contracts, rolls and costs (no network)")
    status.add_argument("keys", nargs="*", metavar="KEY")


class NoActiveProductError(Exception):
    """No KEY given and `data.cme_products` is empty."""


def _or_active(products: list[CmeProduct] | None, settings: AnalysisSettings) -> list[CmeProduct]:
    found = products or active_products(settings.data.cme_products)
    if not found:
        raise NoActiveProductError(
            "no active CME product (data.cme_products); name one, e.g. BTC@cme-continuous"
        )
    return found


def _floor_minute(ts: datetime) -> datetime:
    return bucket_start(ts, Timeframe.M1)


def run_cme(args: argparse.Namespace, deps: CmeCliDeps) -> int:
    keys: list[str] = getattr(args, "keys", [])
    try:
        products = [product_for(k) for k in keys] or None
    except KeyError:
        bad = next(k for k in keys if k not in {p.key for p in CME_PRODUCTS})
        filled = CME_FILLERS.get(bad)
        extra = (
            f": {bad.split('@')[0]} is only a fill-in source for {filled.root}" if filled else ""
        )
        print(f"swellchart-data: no CME product {bad}{extra}", file=sys.stderr)
        return 2
    try:
        if args.cme_command == "status":
            return _status(deps, products)
        if args.cme_command == "check":
            return _check(deps, products)
        return _backfill(deps, products, args)
    except NoActiveProductError as exc:
        print(f"swellchart-data: {exc}", file=sys.stderr)
        return 2
    except DatabentoNotConfigured:
        print("swellchart-data: DATABENTO_API_KEY is not set", file=sys.stderr)
        return 2
    except BudgetExceeded as exc:
        print(f"swellchart-data: {exc}", file=sys.stderr)
        return 3
    except (DatabentoError, LookupError, ArchiveError) as exc:
        print(f"swellchart-data: {exc}", file=sys.stderr)
        return 1


def _components(
    deps: CmeCliDeps, client: DatabentoClient
) -> tuple[CandleService, ContractResolver, CmeIngest]:
    service = CandleService(deps.candles, deps.settings().data)
    resolver = ContractResolver(client, deps.cme, deps.candles)
    ingest = CmeIngest(service, deps.candles, deps.cme, resolver, before=deps.archived_before)
    return service, resolver, ingest


def _print_total(deps: CmeCliDeps, total: float) -> None:
    spent = deps.cme.spent(CostPurpose.BACKFILL, ALL_TIME)
    print(f"spent so far ${spent:.2f} of ${total:.2f}", flush=True)


def _backfill(deps: CmeCliDeps, products: list[CmeProduct] | None, args: argparse.Namespace) -> int:
    client = RetryingDatabento(deps.client())  # no key: stop before touching the database
    if args.max_total is None:
        return _run_backfill(deps, client, products, args)
    _print_total(deps, args.max_total)
    try:
        return _run_backfill(deps, client, products, args)
    finally:
        _print_total(deps, args.max_total)


def _run_backfill(
    deps: CmeCliDeps,
    client: RetryingDatabento,
    products: list[CmeProduct] | None,
    args: argparse.Namespace,
) -> int:
    settings = deps.settings()
    products = _or_active(products, settings)
    budget = args.max_cost if args.max_cost is not None else settings.data.cme_backfill_budget_usd
    start = args.start or datetime.fromisoformat(settings.data.backfill_start).replace(tzinfo=UTC)
    now = deps.clock()
    available = client.available_end(DatabentoSchema.OHLCV_1M)
    end = _floor_minute(min(args.end or now, available))
    service, _, ingest = _components(deps, client)
    backfill = CmeBackfill(
        ingest,
        service,
        deps.progress,
        deps.candles,
        clock=deps.clock,
        hold_locks=deps.hold_locks,
    )

    todo: list[tuple[CmeProduct, list[tuple[datetime, datetime]]]] = []
    ranges: list[tuple[str, DatabentoRequest]] = []
    for product in products:
        left = backfill.remaining(product, start=start, end=end, restart=args.restart)
        if not left:
            print(f"{product.key}: up to date until {end:%Y-%m-%d %H:%M}")
            continue
        todo.append((product, left))
        for lo, hi in left:
            ranges.extend((product.key, r) for r in backfill.requests_for(product, lo, hi))
    if not todo:
        return 0
    total_limit: float | None = args.max_total
    left_usd = math.inf
    if total_limit is not None:
        left_usd = max(total_limit - deps.cme.spent(CostPurpose.BACKFILL, ALL_TIME), 0.0)
    planned, fits = plan_estimates(
        client,
        deps.cme,
        ranges,
        budget_usd=min(budget, left_usd),
        purpose=CostPurpose.BACKFILL,
        now=now,
        estimate_only=args.estimate,
    )
    for product, spans in todo:
        cost = sum(p.estimated_usd for p in planned if p.key == product.key)
        shown = ", ".join(f"{lo:%Y-%m-%d} → {hi:%Y-%m-%d %H:%M}" for lo, hi in spans)
        print(f"{product.key}: {shown}, {', '.join(product.symbols)}: ${cost:.2f}")
    total = sum(p.estimated_usd for p in planned)
    print(f"total ${total:.2f} of a budget of ${budget:.2f}")
    if args.estimate:
        return 0
    if total_limit is not None and total > left_usd:
        print(
            f"this run, about ${total:.2f}, would pass the total of ${total_limit:.2f}: nothing "
            "was bought. Compare what was spent with the approved total before raising anything",
            file=sys.stderr,
        )
        return 3
    if not fits:
        needed = math.ceil(total * 100) / 100
        print(
            f"over the budget of ${budget:.2f}: rerun with --max-cost {needed:.2f} or change "
            "data.cme_backfill_budget_usd",
            file=sys.stderr,
        )
        return 3
    guard = CostGuard.for_run(
        client,
        deps.cme,
        purpose=CostPurpose.BACKFILL,
        budget_usd=budget + DEFINITIONS_ALLOWANCE_USD,
        clock=deps.clock,
        total_usd=total_limit,  # no allowance on top: definitions count too
    )
    for product, _ in todo:
        try:
            report = backfill.run(product, guard, start=start, end=end, restart=args.restart)
        except TotalExceeded as exc:
            print(
                f"swellchart-data: {exc}; stopped. Progress is saved. Compare what was spent "
                "with the approved total before raising anything",
                file=sys.stderr,
            )
            return 3
        except BudgetExceeded as exc:
            print(f"swellchart-data: {exc}; progress is saved, rerun to resume", file=sys.stderr)
            return 3
        print(f"{product.key}: {sum(c.stored for c in report.chunks)} bars stored")
    print(f"spent about ${guard.spent_usd:.2f}")
    return 0


def _check(deps: CmeCliDeps, products: list[CmeProduct] | None) -> int:
    client = RetryingDatabento(deps.client())  # no key: stop before touching the database
    settings = deps.settings()
    products = _or_active(products, settings)
    now = deps.clock()
    _, resolver, _ = _components(deps, client)
    available = client.available_end(DatabentoSchema.OHLCV_1M)
    print(f"Databento's data ends {available:%Y-%m-%d %H:%M} UTC")
    guard = CostGuard.for_run(
        client,
        deps.cme,
        purpose=CostPurpose.CHECK,
        budget_usd=settings.data.cme_backfill_budget_usd,
        clock=deps.clock,
    )
    last_day = datetime.combine(min(now, available).date(), datetime.min.time(), tzinfo=UTC)
    by_key = {i.key: i for i in deps.candles.instruments()}
    mismatch = False
    sources = dict.fromkeys(p.fill_from for p in products if p.fill_from is not None)
    for product in (*products, *sources):
        # The last full UTC day with bars: weekends and holidays have none.
        rows = pl.DataFrame()
        for back in range(1, CHECK_LOOKBACK_DAYS + 1):
            day_end = last_day - timedelta(days=back - 1)
            day_start = day_end - timedelta(days=1)
            rows = guard.fetch(
                DatabentoRequest(
                    DatabentoSchema.OHLCV_1M,
                    product.symbols,
                    DatabentoSType.CONTINUOUS,
                    day_start,
                    day_end,
                )
            )
            if not rows.is_empty():
                break
        if rows.is_empty():
            mismatch = True
            print(
                f"{product.key}: NOT CHECKED, no bars in the last {CHECK_LOOKBACK_DAYS} days "
                f"before {last_day:%Y-%m-%d}"
            )
            continue
        front = rows.filter(rows["symbol"] == product.continuous(0))
        first_seen = rows.group_by("instrument_id").agg(pl.col("ts_open").min())
        seen = {int(i): ts for i, ts in first_seen.iter_rows()}
        instruments = resolver.resolve(product, seen, day_end, guard)
        info_of = {c.instrument.id: c.info for c in resolver.contracts(product)}
        last = front.row(-1, named=True) if not front.is_empty() else None
        if last is not None:
            name = instruments[int(last["instrument_id"])].symbol
            print(f"{product.key}: latest {last['ts_open']:%Y-%m-%d %H:%M} {name} c={last['c']}")
        continuous = by_key[product.key]
        for inst in instruments.values():
            info = info_of[inst.id]
            bad = _mismatch(continuous.tick_size, continuous.multiplier, info)
            mismatch |= bad
            expires = "unknown" if info.expiration is None else f"{info.expiration:%Y-%m-%d}"
            print(
                f"  {info.contract_symbol} ({info.raw_symbol}) expires {expires}, tick "
                f"{info.tick_size} (instrument {continuous.tick_size}), multiplier "
                f"{info.multiplier} (instrument {continuous.multiplier}): "
                f"{'MISMATCH' if bad else 'OK'}"
            )
    print(f"requests this run cost about ${guard.spent_usd:.4f}")
    return 1 if mismatch or resolver.issues() else 0


def _mismatch(tick: float, multiplier: float, info: ContractInfo) -> bool:
    return any(
        actual is not None and not math.isclose(actual, expected, rel_tol=1e-9)
        for expected, actual in ((tick, info.tick_size), (multiplier, info.multiplier))
    )


def _status(deps: CmeCliDeps, products: list[CmeProduct] | None) -> int:
    now = deps.clock()
    active = {p.key for p in active_products(deps.settings().data.cme_products)}
    by_key = {i.key: i for i in deps.candles.instruments()}
    progress = {(p.instrument_id, p.tf): p for p in deps.progress.all_progress()}
    feeds = deps.candles.feed_states()
    epoch = datetime(2000, 1, 1, tzinfo=UTC)
    for product in products or CME_PRODUCTS:
        inst = by_key.get(product.key)
        if inst is None:
            print(f"{product.key}: not in the database: run the migrations")
            continue
        row = progress.get((inst.id, Timeframe.M1))
        bar = deps.candles.latest_bar(inst.id, Timeframe.M1)
        feed = feeds.get(inst.id)
        parts = [
            product.key,
            f"backfill {row.start_at:%Y-%m-%d} → {row.done_until:%Y-%m-%d %H:%M}"
            if row
            else "no backfill yet",
            f"latest bar {bar.ts_open:%Y-%m-%d %H:%M} {bar.contract_symbol}" if bar else "no bars",
            f"{len(deps.cme.contracts(inst.id))} contracts",
            f"{len(deps.cme.rolls(inst.id, epoch, now + timedelta(days=1)))} rolls",
        ]
        if product.fill_from is not None:
            fills = deps.cme.fills(inst.id, epoch, now + timedelta(days=1))
            parts.append(f"{len(fills)} minutes filled from {product.fill_from.root}")
        if feed is None:
            parts.append("no feed")
        else:
            late = delay_text(feed.source_delay)
            suffix = f", data {late} late" if late else ""
            parts.append(f"feed {feed.status.value}{suffix}")
        if product.key not in active:
            parts.append("not active (data.cme_products)")
        print("; ".join(parts))
    first = datetime(now.year, now.month, 1, tzinfo=UTC)
    spent = deps.cme.cost_summary(first)
    print(
        f"estimated Databento cost since {first:%Y-%m-%d}: "
        + ", ".join(f"{p.value} ${usd:.2f}" for p, usd in spent.items())
    )
    return 0
