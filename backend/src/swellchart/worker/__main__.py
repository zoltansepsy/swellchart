"""Worker entry point. Run locally with `uv run swellchart-worker`.

One process with APScheduler (spec: Stack): the live crypto feeds, funding and risk tiers, stale
checks and the bar-close dispatch (see `swellchart.worker.jobs`), and, with DATABENTO_API_KEY set,
the 15-minute CME poll (`swellchart.worker.cme_jobs`), so it needs DATABASE_URL. The
worker also pings the dead-man's-switch every minute, so a crashed worker cannot silence its own
warning (spec: Alerts). Run exactly one replica: the dispatcher's queue lives in memory.
"""

from __future__ import annotations

import logging

import httpx
from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.blocking import BlockingScheduler

from swellchart.data.backfill import utcnow
from swellchart.data.cme_store import PostgresCmeStore
from swellchart.data.exchanges import ExchangeClient
from swellchart.data.perps import PostgresPerpStore
from swellchart.data.store import PostgresCandleStore
from swellchart.env import get_env
from swellchart.worker.cme_jobs import (
    CmeWorker,
    build_cme_worker,
    databento_key,
    register_cme_jobs,
)
from swellchart.worker.dispatch import PostgresWatermarkStore
from swellchart.worker.jobs import (
    MarketWorker,
    build_market_worker,
    load_analysis_settings,
    quiet_lane_skips,
    register_market_jobs,
)

log = logging.getLogger("swellchart.worker")


def heartbeat() -> None:
    url = get_env().healthcheck_ping_url
    if url is None:
        log.debug("heartbeat: HEALTHCHECK_PING_URL not set, skipping ping")
        return
    try:
        httpx.get(url, timeout=10).raise_for_status()
    except httpx.HTTPError:
        log.warning("heartbeat ping failed", exc_info=True)


def build_scheduler(market: MarketWorker | None = None) -> BlockingScheduler:
    scheduler = BlockingScheduler(
        timezone="UTC", executors={"default": ThreadPoolExecutor(max_workers=16)}
    )
    scheduler.add_job(heartbeat, "interval", minutes=1, id="heartbeat")
    if market is not None:
        register_market_jobs(scheduler, market)
    return scheduler


def cme_worker(market: MarketWorker) -> CmeWorker | None:
    """The CME poll, when DATABENTO_API_KEY is set. Built before the dispatcher catches up, so
    its lanes are caught up too."""
    key = databento_key(get_env())
    if key is None:
        log.info("CME polling off: DATABENTO_API_KEY is not set")
        return None
    from swellchart.data.databento_client import make_databento_client  # heavy import

    return build_cme_worker(
        PostgresCandleStore(),
        PostgresCmeStore(),
        load_analysis_settings(),
        make_databento_client(key),
        dispatcher=market.dispatcher,
        health=market.health,
        clock=market.clock,
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # One line per job run (the dispatch lanes run every 5 s) buries everything else.
    logging.getLogger("apscheduler.executors.default").setLevel(logging.WARNING)
    from swellchart.data.ccxt_client import make_ccxt_client

    def client_for(venue: str) -> ExchangeClient:
        return make_ccxt_client(venue, binance_api_url=get_env().binance_api_url)

    market = build_market_worker(
        PostgresCandleStore(),
        PostgresPerpStore(),
        load_analysis_settings(),
        client_for,
        settings_loader=load_analysis_settings,
        watermarks=PostgresWatermarkStore(),
    )
    cme = cme_worker(market)
    quiet_lane_skips()
    try:
        market.dispatcher.catch_up_all(utcnow())
    except Exception:
        log.exception("Could not queue the bar closes missed while the worker was down")
    scheduler = build_scheduler(market)
    if cme is not None:
        register_cme_jobs(scheduler, cme)
    heartbeat()
    from swellchart.worker.archive_job import add_archive_job

    add_archive_job(scheduler, get_env())
    log.info("worker started with jobs: %s", [job.id for job in scheduler.get_jobs()])
    scheduler.start()


if __name__ == "__main__":
    main()
