"""The worker's search for sudden moves (#140): three times a minute, after the candles of the
minute that closed have been read. It needs no key and works without Tree News; with a Telegram
token the messages about the moves found follow in the same run."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from apscheduler.schedulers.base import BaseScheduler
from psycopg import Error as DatabaseError

from swellchart.alerts.store import AlertStore, PostgresAlertStore
from swellchart.data.backfill import utcnow
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.db import why
from swellchart.env import Env
from swellchart.moves.alerts import MoveAlertJob
from swellchart.moves.job import MoveJob
from swellchart.moves.store import MoveStore, get_move_store
from swellchart.news.store import NewsStore, get_news_store
from swellchart.releases.job import releases_now
from swellchart.releases.store import get_release_store
from swellchart.worker.jobs import load_analysis_settings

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
    env: Env | None = None,
    alerts: AlertStore | None = None,
) -> None:
    store = store or get_move_store()
    news = news or get_news_store()
    reader = reader or get_market_reader()
    job = MoveJob(reader, store, news, clock)
    token = env.telegram_bot_token if env else None
    messages = None
    if env is not None and token is not None and token.get_secret_value():
        messages = MoveAlertJob(
            alerts or PostgresAlertStore(),
            store,
            news,
            reader,
            web_url=env.web_app_url or None,
            clock=clock,
            releases=releases_now(get_release_store(), load_analysis_settings),
        )

    def run() -> None:
        try:
            job.run()
        except DatabaseError as exc:
            log.error("price move job failed: %s", why(exc))
        except Exception:
            log.exception("price move job failed")
        if messages is None:
            return
        try:  # also after a failed search: a move stored before still has to be told
            messages.run()
        except DatabaseError as exc:  # before the migration
            log.error("price move alerts job failed: %s", why(exc))
        except Exception:
            log.exception("price move alerts job failed")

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
