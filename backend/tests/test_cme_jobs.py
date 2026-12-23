from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import pytest
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger

from swellchart.data.cme import CME_PRODUCTS
from swellchart.data.cme_live import CmePollReport
from swellchart.data.health import FeedHealth
from swellchart.data.live import SerialFeedHealth
from swellchart.env import Env
from swellchart.settings import AnalysisSettings
from swellchart.worker import __main__ as worker_main
from swellchart.worker.cme_jobs import (
    CmeWorker,
    build_cme_worker,
    databento_key,
    register_cme_jobs,
)
from swellchart.worker.dispatch import BarCloseDispatcher
from tests.data_fakes import INSTRUMENTS, MemoryCandleStore
from tests.databento_fakes import FakeDatabento, MemoryCmeStore, cme_candles

NOW = datetime(2026, 12, 21, 10, 17, tzinfo=UTC)
KEYS = [p.key for p in CME_PRODUCTS]


def settings_of(roots: list[str]) -> AnalysisSettings:
    return AnalysisSettings.model_validate({"data": {"cme_products": roots}})


ALL = settings_of([p.root for p in CME_PRODUCTS])


def make(store: MemoryCandleStore | None = None, settings: AnalysisSettings = ALL) -> CmeWorker:
    candles = store or cme_candles()
    dispatcher = BarCloseDispatcher(candles, settings=AnalysisSettings, run=lambda bar: None)
    return build_cme_worker(
        candles,
        MemoryCmeStore(candles),
        settings,
        FakeDatabento(),
        dispatcher=dispatcher,
        health=SerialFeedHealth(FeedHealth(candles)),
        clock=lambda: NOW,
    )


def test_one_feed_per_product_and_a_lane_for_each() -> None:
    worker = make()
    assert [f.product.key for f in worker.feeds] == KEYS
    assert worker.dispatcher.lanes == frozenset(KEYS)


def test_the_default_polls_bitcoin_only() -> None:
    worker = make(settings=AnalysisSettings())
    assert [f.product.key for f in worker.feeds] == ["BTC@cme-continuous"]
    assert worker.dispatcher.lanes == frozenset({"BTC@cme-continuous"})


def test_no_active_product_is_no_poll(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    env = Env(_env_file=None, databento_api_key="db-key")
    monkeypatch.setattr(worker_main, "get_env", lambda: env)
    monkeypatch.setattr(worker_main, "load_analysis_settings", lambda: settings_of([]))
    with caplog.at_level("INFO"):
        assert worker_main.cme_worker(object(), None) is None  # type: ignore[arg-type]
    assert "no active product (data.cme_products)" in caplog.text


def test_a_missing_instrument_is_skipped(caplog: pytest.LogCaptureFixture) -> None:
    store = MemoryCandleStore([i for i in INSTRUMENTS if i.key != "ES@cme-continuous"])
    worker = make(store)
    assert "ES@cme-continuous" not in [f.product.key for f in worker.feeds]
    assert "run the migrations" in caplog.text


def test_register_cme_jobs() -> None:
    worker = make()
    scheduler = BlockingScheduler(timezone="UTC")
    register_cme_jobs(scheduler, worker)
    jobs = {j.id: j for j in scheduler.get_jobs()}
    assert set(jobs) == {"cme_poll", *(f"dispatch:{k}" for k in KEYS)}
    poll = jobs["cme_poll"]
    fields = {f.name: str(f) for f in poll.trigger.fields}
    assert (fields["minute"], fields["second"]) == ("2/15", "0")
    assert poll.max_instances == 1
    assert poll.coalesce is True
    assert poll.misfire_grace_time == 300
    trigger = jobs[f"dispatch:{KEYS[0]}"].trigger
    assert isinstance(trigger, IntervalTrigger)
    assert trigger.interval == timedelta(seconds=5)


def test_the_poll_job_calls_poll_all() -> None:
    worker = make()
    seen: list[datetime] = []
    worker.poll_all = lambda now: seen.append(now) or []  # type: ignore[method-assign,func-returns-value]
    scheduler = BlockingScheduler(timezone="UTC")
    register_cme_jobs(scheduler, worker)
    job = scheduler.get_job("cme_poll")
    assert job is not None
    job.func()
    assert seen == [NOW]


def test_databento_key() -> None:
    assert databento_key(Env(_env_file=None)) is None
    assert databento_key(Env(_env_file=None, databento_api_key="  ")) is None
    assert databento_key(Env(_env_file=None, databento_api_key=" db-key ")) == "db-key"


def test_no_jobs_without_a_key(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(worker_main, "get_env", lambda: Env(_env_file=None))
    market = object()
    with caplog.at_level("INFO"):
        assert worker_main.cme_worker(market, None) is None  # type: ignore[arg-type]
    assert "CME polling off" in caplog.text


def test_after_poll_gets_the_reports_and_now() -> None:
    worker = make()
    seen: list[tuple[list[CmePollReport], datetime]] = []
    worker.after_poll = lambda reports, now: seen.append((list(reports), now))
    reports = worker.poll_all(NOW)
    assert seen == [(list(reports), NOW)]


def test_a_failing_after_poll_is_logged_and_the_reports_still_come_back(
    caplog: pytest.LogCaptureFixture,
) -> None:
    worker = make()

    def boom(reports: list[CmePollReport], now: datetime) -> None:
        raise RuntimeError("gaps broke")

    worker.after_poll = boom
    with caplog.at_level(logging.ERROR):
        reports = worker.poll_all(NOW)
    assert isinstance(reports, list)
    assert "session gaps failed" in caplog.text


def test_chain_after_poll_runs_session_gaps_first_and_survives_a_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    order: list[str] = []

    def gaps(reports: list[CmePollReport], now: datetime) -> None:
        order.append("gaps")
        raise RuntimeError("gaps broke")

    def fills(reports: list[CmePollReport], now: datetime) -> None:
        order.append("fills")

    with caplog.at_level(logging.ERROR):
        worker_main.chain_after_poll(gaps, fills)([], NOW)
    assert order == ["gaps", "fills"]  # the failure did not skip the fills
    assert "after-poll job failed" in caplog.text

    order.clear()
    worker_main.chain_after_poll(None, fills)([], NOW)  # no session calendar: fills still run
    assert order == ["fills"]

    order.clear()

    def fills_fail(reports: list[CmePollReport], now: datetime) -> None:
        order.append("fills")
        raise RuntimeError("fills broke")

    worker_main.chain_after_poll(lambda r, n: order.append("gaps"), fills_fail)([], NOW)
    assert order == ["gaps", "fills"]
