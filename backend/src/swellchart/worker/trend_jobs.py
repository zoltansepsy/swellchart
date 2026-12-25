"""The worker's trend filter job (#112): every five minutes, from 00:01:30 UTC, the Bitstamp daily
candles and the filter's history are brought up to date. A run with nothing to do costs two small
queries. It needs no Telegram token."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from functools import cache

from apscheduler.schedulers.base import BaseScheduler

from swellchart.data.backfill import utcnow
from swellchart.data.exchanges import ExchangeClient
from swellchart.data.store import CandleStore, PostgresCandleStore
from swellchart.settings import AnalysisSettings
from swellchart.trend.job import TrendFilterJob
from swellchart.trend.store import PostgresTrendStore, TrendStore
from swellchart.worker.jobs import load_analysis_settings

log = logging.getLogger("swellchart.worker")

MISFIRE_GRACE = 30


def add_trend_filter_job(
    scheduler: BaseScheduler,
    client_for: Callable[[str], ExchangeClient],
    *,
    clock: Callable[[], datetime] = utcnow,
    store: TrendStore | None = None,
    candles: CandleStore | None = None,
    settings: Callable[[], AnalysisSettings] = load_analysis_settings,
) -> None:
    job = TrendFilterJob(
        store or PostgresTrendStore(),
        candles or PostgresCandleStore(),
        cache(lambda: client_for("bitstamp")),  # made on first use, then kept
        settings,
    )

    def run() -> None:
        try:
            report = job.run(clock())
        except Exception:
            log.exception("trend filter job failed")
            return
        saved = report.saved
        if report.fetched or (saved and (saved.written or saved.removed)):
            log.info(
                "trend filter: %d daily bars stored, %d rows written, %d removed",
                report.fetched,
                saved.written if saved else 0,
                saved.removed if saved else 0,
            )

    scheduler.add_job(
        run,
        "cron",
        minute="1-59/5",
        second=30,
        id="trend_filter",
        name="trend_filter",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE,
    )
