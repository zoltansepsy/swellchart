"""The worker's market cap jobs (#142): one for each source, every five minutes. No key."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from apscheduler.schedulers.base import BaseScheduler
from psycopg import Error as DatabaseError
from psycopg.errors import UndefinedTable

from swellchart.data.backfill import utcnow
from swellchart.db import why
from swellchart.market_cap.job import MainJob, SpareJob
from swellchart.market_cap.source import Transport
from swellchart.market_cap.store import MarketCapStore, get_market_cap_store
from swellchart.settings import AnalysisSettings
from swellchart.worker.jobs import load_analysis_settings

log = logging.getLogger("swellchart.worker")

# A run more than a minute late is left out: no catching up after a pause.
MISFIRE_GRACE = 60


def add_market_cap_jobs(
    scheduler: BaseScheduler,
    *,
    clock: Callable[[], datetime] = utcnow,
    store: MarketCapStore | None = None,
    transport: Transport = None,
    settings: Callable[[], AnalysisSettings] = load_analysis_settings,
) -> None:
    store = store or get_market_cap_store()
    missing = False

    def guarded(job: MainJob | SpareJob) -> Callable[[], None]:
        def run() -> None:
            nonlocal missing
            try:
                job.run()
                missing = False
            except UndefinedTable:
                # Said once, then quietly tried again until the migration is applied.
                log.log(
                    logging.DEBUG if missing else logging.ERROR,
                    "market cap: its tables are missing; apply the market cap migration",
                )
                missing = True
            except DatabaseError as exc:
                log.error("market cap job failed: %s", why(exc))
            except Exception:
                log.exception("market cap job failed")

        return run

    for name, kind, second in (("market_cap", MainJob, 50), ("market_cap_spare", SpareJob, 20)):
        job = kind(store, transport=transport, settings=settings, clock=clock)
        scheduler.add_job(
            guarded(job),
            "cron",
            minute="*/5",
            second=second,
            id=name,
            name=name,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=MISFIRE_GRACE,
        )
