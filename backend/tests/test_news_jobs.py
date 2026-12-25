"""The worker's news job."""

from __future__ import annotations

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from psycopg import errors

from swellchart.domain import NewsSource
from swellchart.news.store import MemoryNewsStore
from swellchart.worker.news_jobs import add_news_job
from tests.news_fakes import Clock, all_fixtures


def test_the_job_is_registered_and_runs_without_a_token() -> None:
    scheduler, store = BackgroundScheduler(timezone="UTC"), MemoryNewsStore()
    add_news_job(scheduler, clock=Clock(), store=store, transport=all_fixtures().transport())
    [job] = scheduler.get_jobs()
    assert (job.id, job.name, job.max_instances, job.coalesce) == ("news", "news", 1, True)
    assert job.misfire_grace_time == 30
    assert "second='45'" in str(job.trigger)
    job.func()
    assert {r.source for r in store.headlines} == set(NewsSource)


def test_before_the_migration_it_logs_and_asks_nothing(caplog: pytest.LogCaptureFixture) -> None:
    class Missing(MemoryNewsStore):
        def states(self) -> dict:  # type: ignore[type-arg]
            raise errors.UndefinedTable('relation "news_source" does not exist')

    scheduler, site = BackgroundScheduler(timezone="UTC"), all_fixtures()
    add_news_job(scheduler, store=Missing(), transport=site.transport())
    scheduler.get_jobs()[0].func()
    assert "news job failed: UndefinedTable" in caplog.text
    assert site.requests == []
