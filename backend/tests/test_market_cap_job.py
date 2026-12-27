"""The market cap job (#142): one request a run, and what a failing source leaves behind. The
answers are recorded ones; no test calls the source."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from psycopg.errors import UndefinedTable

from swellchart.domain import MarketCapError, Timeframe
from swellchart.market_cap import source
from swellchart.market_cap.job import SpareJob
from swellchart.market_cap.model import SPARE, SourceState
from swellchart.market_cap.store import MemoryMarketCapStore
from swellchart.settings import AnalysisSettings
from swellchart.worker.market_cap_jobs import add_market_cap_jobs

NOW = datetime(2027, 1, 13, 12, 0, tzinfo=UTC)
# The shape of an answer, with rounded numbers.
ANSWER = {
    "coins_count": 15000,
    "active_markets": 23000,
    "total_mcap": 1788000000000.5,
    "total_volume": 39000000000.1,
    "btc_d": "55.60",
    "eth_d": "10.95",
    "mcap_change": "0.86",
    "mcap_ath": 33248067879029.64,
}


class Site:
    def __init__(self) -> None:
        self.asked: list[httpx.Request] = []
        self.status = 200
        self.body = json.dumps([ANSWER]).encode()
        self.broken: Exception | None = None
        self.transport = httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        if self.broken is not None:
            raise self.broken
        return httpx.Response(self.status, content=self.body)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def job(
    store: MemoryMarketCapStore, site: Site, clock: Clock | None = None, *, enabled: bool = True
) -> SpareJob:
    settings = AnalysisSettings.from_overrides({"context": {"market_cap_enabled": enabled}})
    return SpareJob(
        store, transport=site.transport, settings=lambda: settings, clock=clock or Clock()
    )


def read_three(run: SpareJob, site: Site, clock: Clock) -> None:
    """A source's first readings are stored once three agree: each a little different."""
    for n in range(3):
        site.body = json.dumps([{**ANSWER, "total_mcap": 1788000000000.5 + n}]).encode()
        run.run()
        clock.now += timedelta(minutes=5)


def state_of(store: MemoryMarketCapStore) -> SourceState:
    state = store.state(SPARE)
    assert state is not None
    return state


def test_good_answers_are_stored_with_one_request_each_that_names_nobody() -> None:
    store, site, clock = MemoryMarketCapStore(), Site(), Clock()
    run = job(store, site, clock)
    run.run()
    assert store.last(SPARE) is None  # nothing to compare the first with yet
    read_three(run, site, clock)
    stored = store.last(SPARE)
    assert stored is not None
    assert stored.total_usd == 1788000000002.5
    assert (stored.btc_percent, stored.eth_percent) == (55.6, 10.95)
    assert state_of(store).error is None
    assert len(site.asked) == 4
    [request, *_] = site.asked
    assert str(request.url) == "https://api.coinlore.net/api/global/"
    assert request.headers["User-Agent"] == "market-data/1.0"
    assert not {"from", "referer", "authorization", "cookie"} & set(request.headers)


def test_switched_off_nothing_is_asked() -> None:
    store, site = MemoryMarketCapStore(), Site()
    job(store, site, enabled=False).run()
    assert site.asked == []
    assert store.state(SPARE) is None


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (403, MarketCapError.REFUSED),
        (429, MarketCapError.REFUSED),
        (503, MarketCapError.UNREACHABLE),
        (404, MarketCapError.CHANGED),
        (302, MarketCapError.CHANGED),
    ],
)
def test_a_failing_status(status: int, error: MarketCapError) -> None:
    store, site = MemoryMarketCapStore(), Site()
    site.status = status
    job(store, site).run()
    assert state_of(store).error is error
    assert store.last(SPARE) is None
    assert len(site.asked) == 1  # no retry


def test_an_unreachable_source() -> None:
    store, site = MemoryMarketCapStore(), Site()
    site.broken = httpx.ConnectError("no")
    job(store, site).run()
    assert state_of(store).error is MarketCapError.UNREACHABLE


def test_a_slow_answer_is_given_up(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)

    monkeypatch.setattr(source, "DEADLINE", 0.05)
    store, site = MemoryMarketCapStore(), Site()
    site.transport = httpx.MockTransport(slow)
    job(store, site).run()
    assert state_of(store).error is MarketCapError.UNREACHABLE


@pytest.mark.parametrize(
    "body",
    [
        b"<html>",
        b"[]",
        b"{}",
        b"null",
        b'[{"total_mcap": 1.8e12}]',
        json.dumps([{**ANSWER, "btc_d": None}]).encode(),
        json.dumps([{**ANSWER, "total_mcap": "much"}]).encode(),
        b"x" * 200_000,
    ],
)
def test_a_changed_format(body: bytes) -> None:
    store, site = MemoryMarketCapStore(), Site()
    site.body = body
    job(store, site).run()
    assert state_of(store).error is MarketCapError.CHANGED
    assert store.last(SPARE) is None


def test_an_absurd_value_is_not_stored_and_leaves_the_stored_one(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store, site, clock = MemoryMarketCapStore(), Site(), Clock()
    run = job(store, site, clock)
    read_three(run, site, clock)
    last = store.last(SPARE)
    caplog.clear()
    site.body = json.dumps([{**ANSWER, "total_mcap": 3.3e16}]).encode()
    for _ in range(2):
        run.run()
        clock.now += timedelta(minutes=5)
    state = state_of(store)
    assert (state.error, state.read_at) == (MarketCapError.ABSURD, NOW + timedelta(minutes=10))
    assert store.last(SPARE) == last
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1  # once for each new kind of failure


def test_a_held_jump_survives_a_restart() -> None:
    store, site, clock = MemoryMarketCapStore(), Site(), Clock()
    read_three(job(store, site, clock), site, clock)

    def read(total: float) -> None:
        site.body = json.dumps([{**ANSWER, "total_mcap": total}]).encode()
        job(store, site, clock).run()  # a new job each time: a restarted worker
        clock.now += timedelta(minutes=5)

    for total in (2.2e12, 2.21e12):
        read(total)
    stored = store.last(SPARE)
    assert stored is not None
    assert stored.total_usd < 2e12
    read(2.22e12)
    [period] = store.periods(SPARE, Timeframe.H1, start=None, end=None, limit=10)
    assert (period.samples, period.total_usd) == (6, 2.22e12)
    assert state_of(store).memory.held == ()


class NoTables(MemoryMarketCapStore):
    """As before the migration."""

    missing = True

    def state(self, *args: object) -> SourceState | None:
        if self.missing:
            raise UndefinedTable("relation does not exist")
        return super().state(SPARE)


def scheduled(store: MemoryMarketCapStore, site: Site) -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone="UTC")
    add_market_cap_jobs(
        scheduler, store=store, transport=site.transport, settings=AnalysisSettings, clock=Clock()
    )
    return scheduler


def test_the_jobs_run_every_five_minutes_without_overlap_or_catch_up() -> None:
    scheduler = scheduled(MemoryMarketCapStore(), Site())
    scheduler.start(paused=True)
    try:
        added = {job.id: job for job in scheduler.get_jobs()}
        assert set(added) == {"market_cap", "market_cap_spare"}
        assert str(added["market_cap"].trigger) == "cron[minute='*/5', second='50']"
        for job in added.values():
            assert (job.max_instances, job.coalesce, job.misfire_grace_time) == (1, True, 60)
    finally:
        scheduler.shutdown(wait=False)


def test_before_the_migration_it_says_so_once_and_asks_nobody(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store, site = NoTables(), Site()
    jobs = {job.id: job.func for job in scheduled(store, site).get_jobs()}
    for run in (*jobs.values(), *jobs.values()):
        run()
    assert site.asked == []
    errors: Sequence[logging.LogRecord] = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert [r.getMessage() for r in errors] == [
        "market cap: its tables are missing; apply the market cap migration"
    ]
    store.missing = False
    jobs["market_cap_spare"]()
    assert len(site.asked) == 1
    state = store.state(SPARE)
    assert state is not None
