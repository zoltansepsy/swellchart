"""The worker's alert wiring."""

from __future__ import annotations

import logging
import threading
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from psycopg import errors

from swellchart.env import Env
from swellchart.worker import __main__ as worker_main
from swellchart.worker import alert_jobs

TOKEN = "123456:TEST-TOKEN-abc"


class Stored:
    names: list[str | None] = []  # noqa: RUF012

    def set_bot_username(self, username: str | None) -> None:
        self.names.append(username)


def test_without_a_token_there_are_no_alerts(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(alert_jobs, "PostgresTelegramStore", Stored)
    caplog.set_level(logging.INFO)
    for env in (Env(_env_file=None), Env(_env_file=None, telegram_bot_token="")):
        assert alert_jobs.build_alert_worker(env) is None
    assert Stored.names[-2:] == [None, None]
    assert "Telegram alerts off" in caplog.text


def test_with_a_token_it_builds_and_logs_no_token(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(alert_jobs, "get_plan_store", lambda: object())
    caplog.set_level(logging.DEBUG)
    worker = alert_jobs.build_alert_worker(Env(_env_file=None, telegram_bot_token=TOKEN))
    assert worker is not None
    assert "WEB_APP_URL is not set" in caplog.text
    assert TOKEN not in caplog.text


class Fake:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[datetime] = []
        self.fail = fail

    def run(self, now: datetime) -> None:
        self.calls.append(now)
        if self.fail:
            raise RuntimeError("boom")


class FakeBot:
    def __init__(self) -> None:
        self.ran = threading.Event()

    def run_forever(self, stop: threading.Event) -> None:
        self.ran.set()
        stop.wait(5)


def fake_worker() -> Any:
    return alert_jobs.AlertWorker(
        engine=Fake(fail=True),  # type: ignore[arg-type]
        proximity=Fake(),  # type: ignore[arg-type]
        sender=Fake(),  # type: ignore[arg-type]
        bot=FakeBot(),  # type: ignore[arg-type]
    )


def test_jobs_are_registered_and_a_failing_engine_still_sends() -> None:
    scheduler = BackgroundScheduler(timezone="UTC")
    worker = fake_worker()
    now = datetime(2026, 12, 22, tzinfo=UTC)
    alert_jobs.register_alert_jobs(scheduler, worker, lambda: now)
    jobs = {j.id: j for j in scheduler.get_jobs()}
    assert set(jobs) == {"alerts", "gap_proximity"}
    assert str(jobs["alerts"].trigger) == "interval[0:00:05]"
    assert "second='50'" in str(jobs["gap_proximity"].trigger)
    jobs["alerts"].func()
    jobs["gap_proximity"].func()
    assert worker.sender.calls == [now]
    assert worker.proximity.calls == [now]


def test_the_bot_thread_is_a_daemon_and_stops() -> None:
    worker = fake_worker()
    thread, stop = alert_jobs.start_bot_thread(worker)
    assert worker.bot.ran.wait(5)
    assert thread.daemon
    assert thread.name == "telegram-bot"
    stop.set()
    thread.join(5)
    assert not thread.is_alive()


def test_the_heartbeat_failure_does_not_log_the_url(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    url = "http://ping.invalid/secret-check-id"
    monkeypatch.setattr(
        worker_main, "get_env", lambda: Env(_env_file=None, healthcheck_ping_url=url)
    )
    worker_main.heartbeat()
    assert "heartbeat ping failed: ConnectError" in caplog.text
    assert "secret-check-id" not in caplog.text


@pytest.mark.parametrize(
    ("job", "part"), [("alerts", "engine"), ("alerts", "sender"), ("gap_proximity", "proximity")]
)
def test_a_refused_write_is_logged_without_its_text(
    caplog: pytest.LogCaptureFixture, job: str, part: str
) -> None:
    class Refused:
        def run(self, now: datetime) -> None:
            raise errors.CheckViolation("Failing row contains (secret alert text)")

    scheduler = BackgroundScheduler(timezone="UTC")
    worker = replace(fake_worker(), **{"engine": Fake(), part: Refused()})
    alert_jobs.register_alert_jobs(scheduler, worker, lambda: datetime(2026, 12, 22, tzinfo=UTC))
    {j.id: j for j in scheduler.get_jobs()}[job].func()
    assert "job failed: CheckViolation" in caplog.text
    assert "secret alert text" not in caplog.text
