"""Worker entry point. Run locally with `uv run swellchart-worker`.

One process with APScheduler (spec: Stack): the live crypto feeds, funding and risk tiers, stale
checks and the bar-close dispatch (see `swellchart.worker.jobs`), and, with DATABENTO_API_KEY set,
the 15-minute CME poll of the active products (`swellchart.worker.cme_jobs`) with session gap
detection and fill tracking after each poll (`swellchart.gaps.job`, `swellchart.gaps.fill_tracker`),
so it needs DATABASE_URL.
The CME session calendar is loaded at start: a migration that changes the sessions needs a worker
restart. The worker also pings the dead-man's-switch every minute, so a crashed worker cannot
silence its own warning (spec: Alerts). With TELEGRAM_BOT_TOKEN set it also turns events into
Telegram alerts and runs the bot (`swellchart.worker.alert_jobs`), and sends the daily brief
(`swellchart.worker.brief_jobs`). With BYBIT_KEY_SEAL_PRIVATE_KEY set it
syncs the members' Bybit accounts, one thread each (`swellchart.worker.account_jobs`). Every minute
it follows the members' road maps (`swellchart.worker.roadmap_jobs`), and every five minutes it
brings the trend filter up to date (`swellchart.worker.trend_jobs`). Every minute it also reads the
news feeds that are due (`swellchart.worker.news_jobs`; with a token it also sends the news alerts
members asked for). It keeps the US release calendar (`swellchart.worker.release_jobs`), and every
hour the long/short ratio and the volatility index (`swellchart.worker.context_jobs`), and every
five minutes it reads the total crypto market cap (`swellchart.worker.market_cap_jobs`). Run exactly
one replica: the dispatcher's queue lives in memory.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

import httpx
from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.blocking import BlockingScheduler

from swellchart.data.backfill import utcnow
from swellchart.data.cme import active_products
from swellchart.data.cme_live import CmePollReport
from swellchart.data.cme_store import PostgresCmeStore
from swellchart.data.exchanges import ExchangeClient
from swellchart.data.hours import trading_hours_for
from swellchart.data.perps import PostgresPerpStore
from swellchart.data.session_store import load_session_calendar
from swellchart.data.sessions import SessionCalendar
from swellchart.data.store import PostgresCandleStore
from swellchart.env import get_env
from swellchart.gaps.fill_store import PostgresFillStore
from swellchart.gaps.fill_tracker import FillTracker, GapFillJob
from swellchart.gaps.job import SessionGapDetector, SessionGapJob, StoreMinutes
from swellchart.gaps.store import PostgresGapStore
from swellchart.worker.account_jobs import add_account_jobs
from swellchart.worker.alert_jobs import (
    build_alert_worker,
    register_alert_jobs,
    start_bot_thread,
)
from swellchart.worker.brief_jobs import build_brief_job, register_brief_job
from swellchart.worker.cme_jobs import (
    CmeWorker,
    build_cme_worker,
    databento_key,
    forget_inactive_feeds,
    register_cme_jobs,
)
from swellchart.worker.context_jobs import add_context_job
from swellchart.worker.dispatch import PostgresWatermarkStore
from swellchart.worker.jobs import (
    MarketWorker,
    build_market_worker,
    load_analysis_settings,
    quiet_lane_skips,
    register_market_jobs,
)
from swellchart.worker.market_cap_jobs import add_market_cap_jobs
from swellchart.worker.move_jobs import add_move_job
from swellchart.worker.news_jobs import add_news_job
from swellchart.worker.release_jobs import add_release_jobs
from swellchart.worker.roadmap_jobs import add_road_map_job
from swellchart.worker.tree_jobs import add_tree_jobs, stop_on_sigterm
from swellchart.worker.trend_jobs import add_trend_filter_job

log = logging.getLogger("swellchart.worker")


def heartbeat() -> None:
    url = get_env().healthcheck_ping_url
    if url is None:
        log.debug("heartbeat: HEALTHCHECK_PING_URL not set, skipping ping")
        return
    try:
        httpx.get(url, timeout=10).raise_for_status()
    except httpx.HTTPError as exc:
        # No traceback: it holds the ping URL, and anyone with that can keep the switch quiet.
        log.warning("heartbeat ping failed: %s", type(exc).__name__)


def build_scheduler(market: MarketWorker | None = None) -> BlockingScheduler:
    scheduler = BlockingScheduler(
        timezone="UTC", executors={"default": ThreadPoolExecutor(max_workers=16)}
    )
    scheduler.add_job(heartbeat, "interval", minutes=1, id="heartbeat")
    if market is not None:
        register_market_jobs(scheduler, market)
    return scheduler


def session_calendar() -> SessionCalendar | None:
    """The CME session calendar; None (logged) when it cannot be loaded."""
    try:
        return load_session_calendar()
    except Exception:
        log.exception(
            "Could not load the CME session calendar: no CME stale checks and no session gaps"
        )
        return None


def chain_after_poll(
    gap_poll: Callable[[list[CmePollReport], datetime], None] | None,
    fill_poll: Callable[[list[CmePollReport], datetime], None],
) -> Callable[[list[CmePollReport], datetime], None]:
    """Session gaps first, then fills: a gap #15 forms in this poll must exist before the fill job
    moves the watermark to the poll's end, or its first fill would not be announced. One job's
    failure is logged and the other still runs; fills run without a session calendar too."""

    def after_poll(reports: list[CmePollReport], now: datetime) -> None:
        for job in (gap_poll, fill_poll):
            if job is None:
                continue
            try:
                job(reports, now)
            except Exception:
                log.exception("after-poll job failed")

    return after_poll


def cme_worker(market: MarketWorker, calendar: SessionCalendar | None) -> CmeWorker | None:
    """The CME poll, when DATABENTO_API_KEY is set. Built before the dispatcher catches up, so
    its lanes are caught up too. After each poll, session gaps run (with a session calendar) and
    then every gap's fill state is brought up to the poll's end."""
    key = databento_key(get_env())
    if key is None:
        log.info("CME polling off: DATABENTO_API_KEY is not set")
        return None
    settings = load_analysis_settings()
    if not active_products(settings.data.cme_products):
        log.info("CME polling off: no active product (data.cme_products)")
        return None
    from swellchart.data.databento_client import make_databento_client  # heavy import

    candles, cme = PostgresCandleStore(), PostgresCmeStore()
    gap_poll = None
    if calendar is not None:
        detector = SessionGapDetector(
            calendar,
            StoreMinutes(candles),
            cme,
            PostgresGapStore(),
            load_analysis_settings,
            candles.instruments,
        )
        gap_poll = SessionGapJob(detector, candles.instruments()).after_poll
    fill_job = GapFillJob(
        FillTracker(PostgresFillStore(), StoreMinutes(candles), candles), candles.instruments()
    )

    return build_cme_worker(
        candles,
        cme,
        settings,
        make_databento_client(key),
        dispatcher=market.dispatcher,
        health=market.health,
        clock=market.clock,
        after_poll=chain_after_poll(gap_poll, fill_job.after_poll),
        calendar=calendar,
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # One line per job run (the dispatch lanes run every 5 s) buries everything else.
    logging.getLogger("apscheduler.executors.default").setLevel(logging.WARNING)
    # httpx logs every request's URL, and the ping and Telegram URLs are secrets.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    from swellchart.data.ccxt_client import make_ccxt_client

    def client_for(venue: str) -> ExchangeClient:
        return make_ccxt_client(venue, binance_api_url=get_env().binance_api_url)

    calendar = session_calendar()
    market = build_market_worker(
        PostgresCandleStore(),
        PostgresPerpStore(),
        load_analysis_settings(),
        client_for,
        settings_loader=load_analysis_settings,
        watermarks=PostgresWatermarkStore(),
        hours=calendar.hours_for if calendar else trading_hours_for,
    )
    try:
        forget_inactive_feeds(PostgresCandleStore(), load_analysis_settings())
    except Exception:
        log.exception("Could not drop the feed status of inactive CME products")
    cme = cme_worker(market, calendar)
    quiet_lane_skips()
    try:
        market.dispatcher.catch_up_all(utcnow())
    except Exception:
        log.exception("Could not queue the bar closes missed while the worker was down")
    scheduler = build_scheduler(market)
    if cme is not None:
        register_cme_jobs(scheduler, cme)
    alerts = build_alert_worker(get_env(), clock=market.clock)
    if alerts is not None:
        register_alert_jobs(scheduler, alerts, market.clock)
        brief = build_brief_job(get_env(), clock=market.clock)
        if brief is not None:
            register_brief_job(scheduler, brief)
        start_bot_thread(alerts)
    add_account_jobs(scheduler, market.clock)
    add_road_map_job(scheduler)
    add_trend_filter_job(scheduler, client_for)
    add_news_job(scheduler, clock=market.clock, env=get_env())
    tree = add_tree_jobs(scheduler, get_env(), clock=market.clock)
    if tree is not None:
        stop_on_sigterm(*tree)
    add_release_jobs(scheduler, get_env(), clock=market.clock)
    add_context_job(scheduler, clock=market.clock)
    add_market_cap_jobs(scheduler, clock=market.clock)
    add_move_job(scheduler, clock=market.clock, env=get_env())
    heartbeat()
    from swellchart.worker.archive_job import add_archive_job

    add_archive_job(scheduler, get_env())
    log.info("worker started with jobs: %s", [job.id for job in scheduler.get_jobs()])
    scheduler.start()


if __name__ == "__main__":
    main()
