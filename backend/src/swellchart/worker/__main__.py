"""Worker entry point. Run locally with `uv run swellchart-worker`.

One process with APScheduler (spec: Stack). Per instrument and timeframe pipeline jobs are added
in M1, when there is data to run on. From day one the worker pings the dead-man's-switch every
minute, so a crashed worker cannot silence its own warning (spec: Alerts).
"""

from __future__ import annotations

import logging

import httpx
from apscheduler.schedulers.blocking import BlockingScheduler

from swellchart.env import get_env

log = logging.getLogger("swellchart.worker")


def heartbeat() -> None:
    url = get_env().healthcheck_ping_url
    if url is None:
        log.debug("heartbeat: HEALTHCHECK_PING_URL not set, skipping ping")
        return
    try:
        httpx.get(url, timeout=10).raise_for_status()
    except httpx.HTTPError:
        log.warning("heartbeat ping failed", exc_info=True)


def build_scheduler() -> BlockingScheduler:
    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(heartbeat, "interval", minutes=1, id="heartbeat")
    return scheduler


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    scheduler = build_scheduler()
    heartbeat()
    log.info("worker started with jobs: %s", [job.id for job in scheduler.get_jobs()])
    scheduler.start()


if __name__ == "__main__":
    main()
