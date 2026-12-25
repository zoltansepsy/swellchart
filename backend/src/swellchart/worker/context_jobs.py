"""The worker's market context job (#113): every hour, and once at start, the long/short ratio and
the volatility index are brought up to date. It needs no key and no Telegram token."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

import httpx
from apscheduler.schedulers.base import BaseScheduler
from psycopg import Error as DatabaseError

from swellchart.data.backfill import utcnow
from swellchart.db import why
from swellchart.market_context.job import MarketContextJob
from swellchart.market_context.sources import make_client
from swellchart.market_context.store import MarketStore, get_market_store
from swellchart.settings import AnalysisSettings
from swellchart.worker.jobs import load_analysis_settings

log = logging.getLogger("swellchart.worker")

MINUTE = 4
SECOND = 35
MISFIRE_GRACE = 600


def add_context_job(
    scheduler: BaseScheduler,
    *,
    clock: Callable[[], datetime] = utcnow,
    store: MarketStore | None = None,
    client: httpx.Client | None = None,
    settings: Callable[[], AnalysisSettings] = load_analysis_settings,
) -> None:
    job = MarketContextJob(
        store or get_market_store(),
        client=client or make_client(),
        settings=settings,
        clock=clock,
    )

    def run() -> None:
        try:
            job.run()
        except DatabaseError as exc:
            log.error("market context job failed: %s", why(exc))
        except Exception:
            log.exception("market context job failed")

    common = {"max_instances": 1, "coalesce": True}
    scheduler.add_job(
        run,
        "cron",
        minute=MINUTE,
        second=SECOND,
        id="market_context",
        name="market_context",
        misfire_grace_time=MISFIRE_GRACE,
        **common,
    )
    scheduler.add_job(
        run,
        id="market_context_start",
        name="market_context_start",
        misfire_grace_time=None,
        **common,
    )
