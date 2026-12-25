"""The worker's road map job (#105): every minute, after the live poll, the active road maps are
brought up to the newest closed 1m bar. It needs no Telegram token."""

from __future__ import annotations

import logging

from apscheduler.schedulers.base import BaseScheduler

from swellchart.data.store import MarketReader, PostgresCandleStore
from swellchart.roadmap.job import RoadMapJob
from swellchart.roadmap.store import PostgresRoadMapStore, RoadMapStore

log = logging.getLogger("swellchart.worker")

# After the live poll at :05.
ROAD_MAP_SECOND = 15
MISFIRE_GRACE = 30


def add_road_map_job(
    scheduler: BaseScheduler,
    *,
    store: RoadMapStore | None = None,
    candles: MarketReader | None = None,
) -> None:
    job = RoadMapJob(store or PostgresRoadMapStore(), candles or PostgresCandleStore())

    def run() -> None:
        try:
            report = job.run()
        except Exception:
            log.exception("road map job failed")
            return
        if report.transitions or report.failed:
            log.info(
                "road maps: %d followed, %d transitions, %d failed",
                report.followed,
                report.transitions,
                report.failed,
            )

    scheduler.add_job(
        run,
        "cron",
        second=ROAD_MAP_SECOND,
        id="road_maps",
        name="road_maps",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE,
    )
