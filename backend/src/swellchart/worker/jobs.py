"""The worker's market-data jobs (spec: Stack, System architecture): per-instrument feeds, funding
and risk tiers, stale checks and the bar-close dispatch lanes."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from apscheduler.schedulers.base import BaseScheduler

from swellchart.data.backfill import utcnow
from swellchart.data.cme import inactive_keys
from swellchart.data.exchanges import CRYPTO_SOURCES, ExchangeClient, FeedUnavailable
from swellchart.data.frame import Instrument
from swellchart.data.health import FeedHealth, FeedStore
from swellchart.data.hours import TradingHours, trading_hours_for
from swellchart.data.live import CryptoFeed, SerialFeedHealth
from swellchart.data.perps import DEFAULT_PERP_SPECS, NO_PERP_FACTS, PerpStore, PerpSync
from swellchart.data.service import CandleService
from swellchart.data.store import CandleStore
from swellchart.db import PostgresAnalysisSettingsStore
from swellchart.settings import AnalysisSettings
from swellchart.worker.dispatch import BarCloseDispatcher, WatermarkStore

log = logging.getLogger("swellchart.worker")

LIVE_SECOND, QUOTE_SECOND, HEALTH_SECOND = 5, 20, 40
HOLES_MINUTE, HOLES_SECOND = "*/10", 25
FUNDING_MINUTE, FUNDING_SECOND = 2, 30  # hourly
TIERS_HOUR, TIERS_MINUTE = 0, 10  # daily, and once at start
DISPATCH_SECONDS = 5
CATCH_UP_MINUTES = 5


class MarketStore(CandleStore, FeedStore, Protocol):
    """`PostgresCandleStore` and `MemoryCandleStore`."""


@dataclass
class MarketWorker:
    feeds: Sequence[CryptoFeed]
    perps: Sequence[PerpSync]
    dispatcher: BarCloseDispatcher
    health: SerialFeedHealth
    clock: Callable[[], datetime]


class _LaneSkipFilter(logging.Filter):
    """Drops APScheduler's "maximum number of running instances reached" warning for the dispatch
    lanes: a lane whose run outlasts its 5 s tick skips ticks on purpose."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not ("dispatch:" in message and "maximum number of running instances" in message)


def quiet_lane_skips() -> None:
    logging.getLogger("apscheduler.scheduler").addFilter(_LaneSkipFilter())


def load_analysis_settings() -> AnalysisSettings:
    return AnalysisSettings.from_overrides(PostgresAnalysisSettingsStore().load_overrides())


def build_market_worker(
    store: MarketStore,
    perps: PerpStore,
    settings: AnalysisSettings,
    client_for: Callable[[str], ExchangeClient],
    *,
    settings_loader: Callable[[], AnalysisSettings],
    clock: Callable[[], datetime] = utcnow,
    watermarks: WatermarkStore | None = None,
    hours: Callable[[Instrument], TradingHours | None] = trading_hours_for,
    sleep: Callable[[float], None] = time.sleep,
) -> MarketWorker:
    service = CandleService(store, settings.data)
    health = SerialFeedHealth(
        FeedHealth(
            store,
            after_bars=settings.data.stale_after_bars,
            hours=hours,
            max_delay=timedelta(hours=settings.data.cme_max_delay_hours),
            ignored=inactive_keys(settings.data.cme_products),
        )
    )
    dispatcher = BarCloseDispatcher(
        store,
        settings=settings_loader,
        settle=timedelta(seconds=settings.data.dispatch_settle_seconds),
        watermarks=watermarks,
    )
    by_key = {i.key: i for i in store.instruments()}
    clients: dict[str, ExchangeClient] = {}
    feeds: list[CryptoFeed] = []
    syncs: list[PerpSync] = []
    for source in CRYPTO_SOURCES:
        if not source.live:
            continue
        instrument = by_key.get(source.key)
        if instrument is None:
            log.error("Instrument %s is not in the database: run the migrations", source.key)
            continue
        if source.venue not in clients:
            clients[source.venue] = client_for(source.venue)
        client = clients[source.venue]
        dispatcher.add_lane(source.key)
        feeds.append(
            CryptoFeed(
                source,
                instrument,
                client,
                service,
                store,
                health,
                dispatcher,
                settings.data,
                clock=clock,
                sleep=sleep,
            )
        )
        if source.perp:
            spec = DEFAULT_PERP_SPECS.get(source.key)
            if spec is None:
                log.error(NO_PERP_FACTS, source.key)
                continue
            syncs.append(PerpSync(client, perps, source, instrument, spec))
    return MarketWorker(feeds, syncs, dispatcher, health, clock)


def _job(
    job_id: str, fn: Callable[[datetime], object], clock: Callable[[], datetime]
) -> Callable[[], None]:
    def run() -> None:
        try:
            fn(clock())
        except FeedUnavailable as exc:
            log.warning("%s: %s", job_id, exc)

    return run


def _add(
    scheduler: BaseScheduler,
    job_id: str,
    fn: Callable[[datetime], object],
    clock: Callable[[], datetime],
    trigger: str,
    grace: int,
    **trigger_args: Any,
) -> None:
    scheduler.add_job(
        _job(job_id, fn, clock),
        trigger,
        id=job_id,
        name=job_id,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=grace,
        **trigger_args,
    )


def register_dispatch_lane(
    scheduler: BaseScheduler,
    dispatcher: BarCloseDispatcher,
    key: str,
    clock: Callable[[], datetime],
) -> None:
    """The lane and its job; the CME feed (#10) calls this for its keys."""
    dispatcher.add_lane(key)
    _add(
        scheduler,
        f"dispatch:{key}",
        lambda now: dispatcher.run_due(key, now),
        clock,
        "interval",
        DISPATCH_SECONDS,
        seconds=DISPATCH_SECONDS,
    )


def register_market_jobs(scheduler: BaseScheduler, market: MarketWorker) -> None:
    clock = market.clock
    for feed in market.feeds:
        key = feed.source.key
        _add(scheduler, f"live:{key}", feed.poll, clock, "cron", 30, second=LIVE_SECOND)
        _add(
            scheduler,
            f"holes:{key}",
            feed.repair,
            clock,
            "cron",
            120,
            minute=HOLES_MINUTE,
            second=HOLES_SECOND,
        )
        register_dispatch_lane(scheduler, market.dispatcher, key, clock)
    for sync in market.perps:
        key = sync.source.key
        _add(scheduler, f"quote:{key}", sync.quote, clock, "cron", 30, second=QUOTE_SECOND)
        _add(
            scheduler,
            f"funding:{key}",
            sync.funding,
            clock,
            "cron",
            600,
            minute=FUNDING_MINUTE,
            second=FUNDING_SECOND,
            next_run_time=clock(),
        )
        _add(
            scheduler,
            f"tiers:{key}",
            sync.tiers,
            clock,
            "cron",
            3600,
            hour=TIERS_HOUR,
            minute=TIERS_MINUTE,
            next_run_time=clock(),
        )
    _add(
        scheduler,
        "catch_up",
        market.dispatcher.catch_up_all,
        clock,
        "interval",
        CATCH_UP_MINUTES * 60,
        minutes=CATCH_UP_MINUTES,
    )
    _add(scheduler, "feed_health", market.health.check, clock, "cron", 30, second=HEALTH_SECOND)
