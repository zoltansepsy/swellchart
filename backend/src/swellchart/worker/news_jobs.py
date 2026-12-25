"""The worker's news job (#114): every minute, the feeds that are due are read and their new
headlines stored. It needs no key and no Telegram token."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

import httpx
from apscheduler.schedulers.base import BaseScheduler
from psycopg import Error as DatabaseError

from swellchart import db
from swellchart.data.backfill import utcnow
from swellchart.news.fetch import new_client
from swellchart.news.job import NewsJob
from swellchart.news.store import NewsStore, PostgresNewsStore

log = logging.getLogger("swellchart.worker")

# :05 poll, :15 road maps, :30 brief, :50 gap proximity.
NEWS_SECOND = 45
MISFIRE_GRACE = 30


def build_news_job(
    *,
    clock: Callable[[], datetime] = utcnow,
    store: NewsStore | None = None,
    client: httpx.Client | None = None,
) -> NewsJob:
    return NewsJob(store or PostgresNewsStore(), client=client or new_client(), clock=clock)


def add_news_job(
    scheduler: BaseScheduler,
    *,
    clock: Callable[[], datetime] = utcnow,
    store: NewsStore | None = None,
    client: httpx.Client | None = None,
) -> None:
    job = build_news_job(clock=clock, store=store, client=client)

    def run() -> None:
        try:
            report = job.run()
        except DatabaseError as exc:  # before the migration: nothing is asked
            log.error("news job failed: %s", db.why(exc))
            return
        except Exception:
            log.exception("news job failed")
            return
        if report.new or report.failed:
            log.debug(
                "news: %d sources asked, %d new, %d failed",
                report.asked,
                report.new,
                report.failed,
            )

    scheduler.add_job(
        run,
        "cron",
        second=NEWS_SECOND,
        id="news",
        name="news",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE,
    )
