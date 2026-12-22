"""The nightly 1m archive job (spec: Data layer › Storage; #11).

Archives complete months of 1m bars to Parquet in Supabase Storage, checks each file, then deletes
the archived 1m rows older than `data.one_minute_days_in_postgres` from Postgres.
"""

from __future__ import annotations

import logging
from collections import Counter

from apscheduler.schedulers.base import BaseScheduler

from swellchart.data.archive_store import PostgresArchiveStore
from swellchart.data.archiver import MonthAction, OneMinuteArchiver
from swellchart.data.storage import supabase_storage_from_env
from swellchart.data.store import PostgresCandleStore
from swellchart.db import PostgresAnalysisSettingsStore
from swellchart.env import Env
from swellchart.settings import AnalysisSettings, DataSettings

log = logging.getLogger("swellchart.archive")

ARCHIVE_JOB_ID = "archive_1m"
ARCHIVE_HOUR, ARCHIVE_MINUTE = 3, 30  # UTC


def load_data_settings() -> DataSettings:
    return AnalysisSettings.from_overrides(PostgresAnalysisSettingsStore().load_overrides()).data


def build_archiver(env: Env) -> OneMinuteArchiver | None:
    """None unless everything the job needs is set. Construction opens no connection."""
    missing = [
        name
        for name, value in (
            ("DATABASE_URL", env.database_url),
            ("SUPABASE_URL", env.supabase_url),
            ("SUPABASE_SERVICE_ROLE_KEY", env.supabase_service_role_key),
        )
        if not value
    ]
    if missing:
        log.warning("1m archive job off: %s not set", ", ".join(missing))
        return None
    return OneMinuteArchiver(
        PostgresArchiveStore(),
        supabase_storage_from_env(env),
        PostgresCandleStore(),
        settings=load_data_settings,
    )


def run_archive(archiver: OneMinuteArchiver) -> None:
    try:
        run = archiver.run()
    except Exception:
        log.exception("1m archive run failed")
        return
    if run.skipped:
        log.info("1m archive: %s", run.skipped)
        return
    counts = Counter(r.action for r in run.months)
    log.info(
        "1m archive: %d archived, %d updated, %d unchanged, %d skipped, %d failed; "
        "%d rows deleted; %d partitions compacted",
        counts[MonthAction.ARCHIVED],
        counts[MonthAction.UPDATED],
        counts[MonthAction.UNCHANGED],
        counts[MonthAction.SKIPPED],
        counts[MonthAction.FAILED],
        sum(r.deleted for r in run.months),
        len(run.compacted),
    )


def register_archive_job(scheduler: BaseScheduler, archiver: OneMinuteArchiver) -> None:
    scheduler.add_job(
        run_archive,
        "cron",
        args=[archiver],
        hour=ARCHIVE_HOUR,
        minute=ARCHIVE_MINUTE,
        id=ARCHIVE_JOB_ID,
        name=ARCHIVE_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )


def add_archive_job(scheduler: BaseScheduler, env: Env) -> bool:
    archiver = build_archiver(env)
    if archiver is None:
        return False
    register_archive_job(scheduler, archiver)
    return True
