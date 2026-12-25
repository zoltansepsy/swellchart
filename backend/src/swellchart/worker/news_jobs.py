"""The worker's news jobs (#114): every minute, the feeds that are due are read and their new
headlines stored, which needs no key; with a Telegram token the news alerts follow."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

import httpx
from apscheduler.schedulers.base import BaseScheduler
from psycopg import Error as DatabaseError

from swellchart import db
from swellchart.alerts.store import AlertStore, PostgresAlertStore
from swellchart.data.backfill import utcnow
from swellchart.env import Env
from swellchart.news.alerts import NewsAlertJob
from swellchart.news.job import NewsJob
from swellchart.news.store import NewsStore, PostgresNewsStore

log = logging.getLogger("swellchart.worker")

# :05 poll, :15 road maps, :30 brief, :50 gap proximity.
NEWS_SECOND = 45
ALERTS_SECOND = 55  # after the read of the same minute
MISFIRE_GRACE = 30


def build_news_job(
    *,
    clock: Callable[[], datetime] = utcnow,
    store: NewsStore | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> NewsJob:
    return NewsJob(store or PostgresNewsStore(), transport=transport, clock=clock)


def add_news_job(
    scheduler: BaseScheduler,
    *,
    clock: Callable[[], datetime] = utcnow,
    store: NewsStore | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    env: Env | None = None,
    alerts: AlertStore | None = None,
) -> None:
    store = store or PostgresNewsStore()
    job = build_news_job(clock=clock, store=store, transport=transport)
    token = env.telegram_bot_token if env else None
    if env is not None and token is not None and token.get_secret_value():
        _add_alert_job(
            scheduler,
            NewsAlertJob(
                alerts or PostgresAlertStore(),
                store,
                web_url=env.web_app_url or None,
                clock=clock,
            ),
        )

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


def _add_alert_job(scheduler: BaseScheduler, job: NewsAlertJob) -> None:
    def run() -> None:
        try:
            job.run()
        except DatabaseError as exc:  # before the migration
            log.error("news alerts job failed: %s", db.why(exc))
        except Exception:
            log.exception("news alerts job failed")

    scheduler.add_job(
        run,
        "cron",
        second=ALERTS_SECOND,
        id="news_alerts",
        name="news_alerts",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE,
    )
