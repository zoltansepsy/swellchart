"""The worker's release calendar jobs (#113): the schedule pages once a week (asked about daily,
and at start), and with a Telegram token the heads-up alerts every minute."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

import httpx
from apscheduler.schedulers.base import BaseScheduler

from swellchart.env import Env
from swellchart.releases.fetch import make_client
from swellchart.releases.job import CalendarRefreshJob
from swellchart.releases.store import ReleaseStore, get_release_store

log = logging.getLogger("swellchart.worker")

CALENDAR_HOUR = 6
CALENDAR_MINUTE = 20
DAILY_GRACE = 3600


def add_release_jobs(
    scheduler: BaseScheduler,
    env: Env,
    *,
    clock: Callable[[], datetime],
    store: ReleaseStore | None = None,
    client: httpx.Client | None = None,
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
