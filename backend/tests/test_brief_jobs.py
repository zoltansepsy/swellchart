"""The worker's daily brief wiring."""

from __future__ import annotations

import logging
import subprocess
import sys
from typing import Any
from unittest.mock import MagicMock

import pytest
from apscheduler.schedulers.background import BackgroundScheduler

from swellchart.env import Env
from swellchart.worker import __main__ as worker_main
from swellchart.worker import archive_job, brief_jobs

TOKEN = "123456:TEST-TOKEN-abc"
KEY = "sk-ant-test-secret-key-000"


def env(**kw: Any) -> Env:
    return Env(_env_file=None, **kw)


@pytest.fixture(autouse=True)
def no_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(brief_jobs, "get_plan_store", lambda: object())


def test_without_a_token_there_is_no_job() -> None:
    assert brief_jobs.build_brief_job(env()) is None
    assert brief_jobs.build_brief_job(env(telegram_bot_token="", anthropic_api_key=KEY)) is None


def test_without_a_key_there_is_no_writer(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    job = brief_jobs.build_brief_job(env(telegram_bot_token=TOKEN, anthropic_api_key=""))
    assert job is not None
    assert job._sections._writer is None
    assert "briefs go without the opening" in caplog.text


def test_the_model_is_not_imported_without_a_key() -> None:
    code = (
        "import sys, swellchart.worker.brief_jobs as b\n"
        "from swellchart.env import Env\n"
        "b.get_plan_store = lambda: None\n"
        f"b.build_brief_job(Env(_env_file=None, telegram_bot_token='{TOKEN}', "
        "anthropic_api_key=None))\n"
        "assert 'anthropic' not in sys.modules\n"
        "assert 'swellchart.copilot.model' not in sys.modules\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True, env={"PATH": ""})  # noqa: S603


def test_with_a_key_there_is_a_writer_and_no_key_in_the_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    job = brief_jobs.build_brief_job(env(telegram_bot_token=TOKEN, anthropic_api_key=KEY))
    assert job is not None
    assert job._sections._writer is not None
    assert KEY not in caplog.text
    assert TOKEN not in caplog.text


class Failing:
    def run(self) -> int:
        raise RuntimeError("boom")


def test_the_job_is_registered_and_a_failing_run_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    scheduler = BackgroundScheduler(timezone="UTC")
    brief_jobs.register_brief_job(scheduler, Failing())  # type: ignore[arg-type]
    [job] = scheduler.get_jobs()
    assert (job.id, job.name, job.max_instances, job.coalesce) == (
        "daily_brief",
        "daily_brief",
        1,
        True,
    )
    assert job.misfire_grace_time == 30
    assert "second='30'" in str(job.trigger)
    job.func()
    assert "daily brief job failed" in caplog.text


def test_the_worker_registers_the_brief_with_alerts(monkeypatch: pytest.MonkeyPatch) -> None:
    scheduler = BackgroundScheduler(timezone="UTC")
    monkeypatch.setattr(scheduler, "start", lambda: None)
    for name in (
        "session_calendar",
        "PostgresCandleStore",
        "PostgresPerpStore",
        "PostgresWatermarkStore",
        "load_analysis_settings",
        "quiet_lane_skips",
        "register_alert_jobs",
        "add_road_map_job",
        "add_trend_filter_job",
        "add_news_job",
        "add_tree_jobs",
        "add_release_jobs",
        "add_context_job",
        "add_market_cap_jobs",
        "add_move_job",
        "start_bot_thread",
        "heartbeat",
    ):
        monkeypatch.setattr(worker_main, name, lambda *a, **k: None)
    monkeypatch.setattr(worker_main, "cme_worker", lambda *a: None)
    monkeypatch.setattr(worker_main, "build_market_worker", lambda *a, **k: MagicMock())
    monkeypatch.setattr(worker_main, "build_scheduler", lambda market: scheduler)
    monkeypatch.setattr(worker_main, "build_alert_worker", lambda *a, **k: object())
    monkeypatch.setattr(worker_main, "build_brief_job", lambda *a, **k: Failing())
    monkeypatch.setattr(archive_job, "add_archive_job", lambda *a: None)
    worker_main.main()
    assert [job.id for job in scheduler.get_jobs()] == ["daily_brief"]
