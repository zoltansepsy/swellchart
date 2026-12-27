"""The worker's search for sudden moves (#140): three times a minute, after the candles of the
minute that closed have been read. It needs no key and works without Tree News."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from apscheduler.schedulers.base import BaseScheduler
from psycopg import Error as DatabaseError

from swellchart.data.backfill import utcnow
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.db import why
from swellchart.moves.job import MoveJob
from swellchart.moves.store import MoveStore, get_move_store
from swellchart.news.store import NewsStore, get_news_store

log = logging.getLogger("swellchart.worker")

SECONDS = "12,32,52"
MISFIRE_GRACE = 15


def add_move_job(
    scheduler: BaseScheduler,
    *,
    clock: Callable[[], datetime] = utcnow,
    reader: MarketReader | None = None,
    store: MoveStore | None = None,
    news: NewsStore | None = None,
) -> None:
    job = MoveJob(
        reader or get_market_reader(),
        store or get_move_store(),
        news or get_news_store(),
        clock,
    )

    def run() -> None:
        try:
            job.run()
        except DatabaseError as exc:
            log.error("price move job failed: %s", why(exc))
        except Exception:
            log.exception("price move job failed")

    scheduler.add_job(
        run,
        "cron",
        second=SECONDS,
        id="price_moves",
        name="price_moves",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE,
    )
