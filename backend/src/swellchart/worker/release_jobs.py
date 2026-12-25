"""The worker's release calendar jobs (#113): the schedule pages once a week (asked about daily,
and at start), and with a Telegram token the heads-up alerts every minute."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

import httpx
from apscheduler.schedulers.base import BaseScheduler
from psycopg import Error as DatabaseError

from swellchart.alerts.store import AlertStore, PostgresAlertStore
from swellchart.db import why
from swellchart.env import Env
from swellchart.releases.fetch import make_client
from swellchart.releases.job import CalendarRefreshJob, ReleaseHeadsUpJob
from swellchart.releases.store import ReleaseStore, get_release_store

log = logging.getLogger("swellchart.worker")

CALENDAR_HOUR = 6
CALENDAR_MINUTE = 20
DAILY_GRACE = 3600
HEADS_UP_SECOND = 40
MISFIRE_GRACE = 30


def add_release_jobs(
    scheduler: BaseScheduler,
    env: Env,
    *,
    clock: Callable[[], datetime],
    store: ReleaseStore | None = None,
    client: httpx.Client | None = None,
    alerts: AlertStore | None = None,
) -> None:
    store = store or get_release_store()
    refresh_job = CalendarRefreshJob(
        store,
        client=client or make_client(),
        clock=clock,
        contact=env.calendar_contact_email or None,
    )

    def refresh() -> None:
        try:
            refresh_job.run()
        except Exception:
            log.exception("release calendar job failed")

    common = {"max_instances": 1, "coalesce": True}
    scheduler.add_job(
        refresh,
        "cron",
        hour=CALENDAR_HOUR,
        minute=CALENDAR_MINUTE,
        id="release_calendar",
        name="release_calendar",
        misfire_grace_time=DAILY_GRACE,
        **common,
    )
    # Once when the scheduler starts, so a new deployment does not wait for the morning. A restart
    # asks nothing again: the stored state says when each page was last tried.
    scheduler.add_job(
        refresh,
        id="release_calendar_start",
        name="release_calendar_start",
        misfire_grace_time=None,
        **common,
    )

    token = env.telegram_bot_token
    if token is None or not token.get_secret_value():
        return
    heads_up_job = ReleaseHeadsUpJob(
        alerts or PostgresAlertStore(), store, web_url=env.web_app_url or None, clock=clock
    )

    def heads_up() -> None:
        try:
            heads_up_job.run()
        except DatabaseError as exc:
            log.error("release heads-up job failed: %s", why(exc))
        except Exception:
            log.exception("release heads-up job failed")

    scheduler.add_job(
        heads_up,
        "cron",
        second=HEADS_UP_SECOND,
        id="release_heads_up",
        name="release_heads_up",
        misfire_grace_time=MISFIRE_GRACE,
        **common,
    )
