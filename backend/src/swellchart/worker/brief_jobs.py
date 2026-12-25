"""The worker's daily brief (spec: AI copilot › Optional daily brief): every minute, the members
whose brief is due get it through the alert outbox.

Without TELEGRAM_BOT_TOKEN there is no job at all. Without ANTHROPIC_API_KEY briefs go without
the model's opening.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from functools import partial

from apscheduler.schedulers.base import BaseScheduler

from swellchart.alerts.store import PostgresAlertStore
from swellchart.copilot.brief.facts import LeadWriter
from swellchart.copilot.brief.job import BriefJob
from swellchart.copilot.brief.sections import SectionBuilder
from swellchart.copilot.brief.store import PostgresSectionStore
from swellchart.data.backfill import utcnow
from swellchart.data.store import PostgresCandleStore
from swellchart.db import PostgresWatchlistStore
from swellchart.env import Env
from swellchart.gaps.read_store import PostgresGapReader
from swellchart.news.alerts import brief_news
from swellchart.news.store import get_news_store
from swellchart.planner.store import get_plan_store
from swellchart.releases.job import brief_releases
from swellchart.releases.store import get_release_store
from swellchart.waves.as_of import PostgresAsOfReader
from swellchart.waves.nest_store import PostgresNestReader
from swellchart.waves.store import PostgresScenarioStore
from swellchart.worker.jobs import load_analysis_settings

log = logging.getLogger("swellchart.worker")

SECOND = 30
MISFIRE_GRACE = 30


def _lead_writer(env: Env) -> LeadWriter | None:
    key = env.anthropic_api_key
    if key is None or not key.get_secret_value():
        log.info("Daily brief: ANTHROPIC_API_KEY is not set, briefs go without the opening")
        return None
    # Imported here: a worker without a key does not load the SDK.
    from swellchart.copilot.brief.lead import ModelLeadWriter
    from swellchart.copilot.model import AnthropicChatModel

    return ModelLeadWriter(AnthropicChatModel(key), lambda: load_analysis_settings().copilot)


def build_brief_job(env: Env, *, clock: Callable[[], datetime] = utcnow) -> BriefJob | None:
    """None without a bot token."""
    token = env.telegram_bot_token
    if token is None or not token.get_secret_value():
        return None
    candles, section_store = PostgresCandleStore(), PostgresSectionStore()
    sections = SectionBuilder(
        PostgresAsOfReader(),
        PostgresNestReader().states,
        PostgresScenarioStore().get,
        candles,
        section_store,
        _lead_writer(env),
    )
    return BriefJob(
        PostgresAlertStore(),
        sections,
        PostgresGapReader(),
        candles,
        get_plan_store(),
        PostgresWatchlistStore().followed,
        load_analysis_settings,
        section_store,
        web_url=env.web_app_url or None,
        clock=clock,
        releases=partial(brief_releases, get_release_store()),
        news=partial(brief_news, get_news_store()),
    )


def register_brief_job(scheduler: BaseScheduler, job: BriefJob) -> None:
    def run() -> None:
        try:
            job.run()
        except Exception:
            log.exception("daily brief job failed")

    scheduler.add_job(
        run,
        "cron",
        second=SECOND,
        id="daily_brief",
        name="daily_brief",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=MISFIRE_GRACE,
        replace_existing=True,
    )
