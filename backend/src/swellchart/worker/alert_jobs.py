"""The worker's Telegram alerts (spec: Alerts): the engine and the sender every few seconds, gap
proximity every minute, and the bot's long poll in its own thread.

Without TELEGRAM_BOT_TOKEN there are no alerts at all, and everything else runs as usual.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from apscheduler.schedulers.base import BaseScheduler
from psycopg import Error as DatabaseError

from swellchart.alerts.bot import TelegramBot
from swellchart.alerts.engine import AlertEngine
from swellchart.alerts.links import PostgresTelegramStore
from swellchart.alerts.proximity import GapProximityJob
from swellchart.alerts.ratelimit import RateLimiter
from swellchart.alerts.sender import AlertSender
from swellchart.alerts.sources import plan_brief
from swellchart.alerts.store import PostgresAlertStore
from swellchart.alerts.telegram import HttpTelegramClient, protect_token_in_logs
from swellchart.data.backfill import utcnow
from swellchart.data.store import PostgresCandleStore
from swellchart.db import why
from swellchart.domain import Timeframe
from swellchart.env import Env
from swellchart.gaps.ledger import PriceNow, latest_price
from swellchart.gaps.read_store import PostgresGapReader
from swellchart.planner.store import get_plan_store
from swellchart.releases.job import releases_now
from swellchart.releases.store import get_release_store
from swellchart.waves.store import PostgresScenarioStore
from swellchart.worker.jobs import load_analysis_settings

log = logging.getLogger("swellchart.worker")

ALERT_SECONDS = 5
PROXIMITY_SECOND = 50
MISFIRE_GRACE = 30


@dataclass
class AlertWorker:
    engine: AlertEngine
    proximity: GapProximityJob
    sender: AlertSender
    bot: TelegramBot


def build_alert_worker(env: Env, *, clock: Callable[[], datetime] = utcnow) -> AlertWorker | None:
    """None without a bot token; then the stored bot name is cleared so the API says the bot is
    not set up."""
    token = env.telegram_bot_token
    if token is None or not token.get_secret_value():
        log.info("Telegram alerts off: TELEGRAM_BOT_TOKEN is not set")
        try:
            PostgresTelegramStore().set_bot_username(None)
        except Exception:
            log.warning("Could not clear the stored bot name", exc_info=True)
        return None
    protect_token_in_logs()
    web_url = env.web_app_url or None
    if web_url is None:
        log.warning("WEB_APP_URL is not set: alerts go without links")
    store, links = PostgresAlertStore(), PostgresTelegramStore()
    candles = PostgresCandleStore()
    # Two clients: the long poll must not share one with sending.
    sending = HttpTelegramClient(token.get_secret_value())
    polling = HttpTelegramClient(token.get_secret_value())
    limiter = RateLimiter()

    def price(instrument_id: int) -> PriceNow | None:
        return latest_price(
            candles.read_candles(instrument_id, Timeframe.M1, start=None, end=None, limit=10)
        )

    near = releases_now(get_release_store(), load_analysis_settings)
    return AlertWorker(
        engine=AlertEngine(
            store,
            plans=partial(plan_brief, get_plan_store()),
            scenarios=PostgresScenarioStore(),
            instruments=candles.instruments,
            settings=load_analysis_settings,
            web_url=web_url,
            releases=near,
        ),
        proximity=GapProximityJob(
            store,
            PostgresGapReader(),
            candles.instruments,
            candles.feed_states,
            price,
            web_url=web_url,
            releases=near,
        ),
        sender=AlertSender(store, sending, limiter, clock=clock),
        bot=TelegramBot(polling, links, limiter, clock=clock, web_url=web_url),
    )


def register_alert_jobs(
    scheduler: BaseScheduler, alerts: AlertWorker, clock: Callable[[], datetime]
) -> None:
    def deliver() -> None:
        # The engine failing must not stop what is already queued from going out.
        for step in (alerts.engine.run, alerts.sender.run):
            try:
                step(clock())
            except DatabaseError as exc:
                log.error("alerts job failed: %s", why(exc))
            except Exception:
                log.exception("alerts job failed")

    def proximity() -> None:
        try:
            alerts.proximity.run(clock())
        except DatabaseError as exc:
            log.error("gap proximity job failed: %s", why(exc))
        except Exception:
            log.exception("gap proximity job failed")

    common = {
        "max_instances": 1,
        "coalesce": True,
        "misfire_grace_time": MISFIRE_GRACE,
        "replace_existing": True,
    }
    scheduler.add_job(
        deliver, "interval", seconds=ALERT_SECONDS, id="alerts", name="alerts", **common
    )
    scheduler.add_job(
        proximity,
        "cron",
        second=PROXIMITY_SECOND,
        id="gap_proximity",
        name="gap_proximity",
        **common,
    )


def start_bot_thread(alerts: AlertWorker) -> tuple[threading.Thread, threading.Event]:
    """Its own daemon thread: a 25-second long poll would trip the scheduler's one-instance
    limit on every tick."""
    stop = threading.Event()
    thread = threading.Thread(
        target=alerts.bot.run_forever, args=(stop,), name="telegram-bot", daemon=True
    )
    thread.start()
    return thread, stop
