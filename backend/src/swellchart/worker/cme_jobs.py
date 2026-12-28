"""The worker's CME job (spec: System architecture): one 15-minute poll of Databento for every
active product (`data.cme_products`), and a bar-close dispatch lane for each watched continuous
series of those. Nothing is registered without a Databento key."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from apscheduler.schedulers.base import BaseScheduler

from swellchart.data.cme import active_products, inactive_keys
from swellchart.data.cme_costs import BudgetExceeded, CostGuard
from swellchart.data.cme_ingest import CmeIngest, ContractResolver
from swellchart.data.cme_live import CmeFeed, CmePollReport
from swellchart.data.cme_store import CmeStore
from swellchart.data.databento_client import DatabentoClient, DatabentoUnavailable
from swellchart.data.health import FeedStore
from swellchart.data.live import SerialFeedHealth
from swellchart.data.service import CandleService
from swellchart.data.sessions import SessionCalendar
from swellchart.domain import CostPurpose
from swellchart.env import Env
from swellchart.settings import AnalysisSettings
from swellchart.worker.dispatch import BarCloseDispatcher
from swellchart.worker.jobs import MarketStore, register_dispatch_lane

log = logging.getLogger("swellchart.worker")

POLL_MINUTE, POLL_SECOND, POLL_GRACE = "2/15", 0, 300  # :02, :17, :32, :47 UTC


@dataclass
class CmeWorker:
    feeds: Sequence[CmeFeed]
    dispatcher: BarCloseDispatcher
    clock: Callable[[], datetime]
    # Runs after every poll with its reports (session gap detection, #15).
    after_poll: Callable[[list[CmePollReport], datetime], None] | None = None

    def poll_all(self, now: datetime) -> list[CmePollReport]:
        """Each feed in `CME_PRODUCTS` order. A failing product is logged and the next one still
        runs."""
        reports: list[CmePollReport] = []
        for feed in self.feeds:
            key = feed.product.key
            try:
                reports.append(feed.poll(now))
            except DatabentoUnavailable as exc:
                log.warning("cme_poll:%s: %s", key, exc)
            except BudgetExceeded as exc:
                log.error("cme_poll:%s: monthly budget reached: %s", key, exc)
            except Exception:
                log.exception("cme_poll:%s failed", key)
        if self.after_poll is not None:
            try:
                self.after_poll(reports, now)
            except Exception:
                log.exception("cme_poll: session gaps failed")
        return reports


def databento_key(env: Env) -> str | None:
    """The key from the environment, stripped; None when unset or blank."""
    secret = env.databento_api_key
    if secret is None:
        return None
    return secret.get_secret_value().strip() or None


def forget_inactive_feeds(store: FeedStore, settings: AnalysisSettings) -> int:
    """Drop the feed rows of CME products that are switched off: nothing polls them, so they would
    turn stale and warn. Their bars and gaps stay."""
    inactive = inactive_keys(settings.data.cme_products)
    ids = [i.id for i in store.instruments() if i.key in inactive]
    dropped = store.forget_feeds(ids)
    if dropped:
        log.info("Dropped the feed status of %d inactive CME product(s)", dropped)
    return dropped


def build_cme_worker(
    store: MarketStore,
    cme: CmeStore,
    settings: AnalysisSettings,
    client: DatabentoClient,
    *,
    dispatcher: BarCloseDispatcher,
    health: SerialFeedHealth,
    clock: Callable[[], datetime],
    after_poll: Callable[[list[CmePollReport], datetime], None] | None = None,
    calendar: SessionCalendar | None = None,
) -> CmeWorker:
    service = CandleService(store, settings.data)
    resolver = ContractResolver(client, cme, store)
    ingest = CmeIngest(service, store, cme, resolver)
    guard = CostGuard.monthly(
        client,
        cme,
        purpose=CostPurpose.LIVE,
        budget_usd=settings.data.cme_live_monthly_budget_usd,
        clock=clock,
    )
    by_key = {i.key: i for i in store.instruments()}
    feeds: list[CmeFeed] = []
    for product in active_products(settings.data.cme_products):
        instrument = by_key.get(product.key)
        if instrument is None:
            log.error("Instrument %s is not in the database: run the migrations", product.key)
            continue
        if instrument.watched:
            dispatcher.add_lane(product.key)
        feeds.append(
            CmeFeed(
                product,
                instrument,
                ingest,
                client,
                guard,
                store,
                health,
                dispatcher,
                settings.data,
                clock=clock,
                hours=None if calendar is None else calendar.hours_for(instrument),
            )
        )
    return CmeWorker(feeds, dispatcher, clock, after_poll)


def register_cme_jobs(scheduler: BaseScheduler, worker: CmeWorker) -> None:
    clock = worker.clock

    def poll() -> None:
        worker.poll_all(clock())

    scheduler.add_job(
        poll,
        "cron",
        id="cme_poll",
        name="cme_poll",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=POLL_GRACE,
        minute=POLL_MINUTE,
        second=POLL_SECOND,
    )
    for feed in worker.feeds:
        if feed.instrument.watched:
            register_dispatch_lane(scheduler, worker.dispatcher, feed.product.key, clock)
