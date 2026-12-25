from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger

from swellchart.data.exchanges import ExchangeClient
from swellchart.data.frame import Instrument
from swellchart.data.hours import ALWAYS_OPEN, TradingHours, trading_hours_for
from swellchart.domain import FeedState, Timeframe
from swellchart.roadmap.model import Following
from swellchart.roadmap.store import MemoryRoadMapStore
from swellchart.settings import AnalysisSettings
from swellchart.trend.store import MemoryTrendStore
from swellchart.worker.__main__ import build_scheduler
from swellchart.worker.jobs import MarketWorker, build_market_worker, register_market_jobs
from swellchart.worker.roadmap_jobs import add_road_map_job
from swellchart.worker.trend_jobs import add_trend_filter_job
from tests.crypto_fakes import FakeExchange, MemoryPerpStore
from tests.data_fakes import (
    BINANCE,
    BYBIT,
    CME_BTC,
    CME_ES,
    INSTRUMENTS,
    MemoryCandleStore,
    flat_bars,
)

NOW = datetime(2026, 12, 21, 10, 15, 5, tzinfo=UTC)


def make(
    store: MemoryCandleStore | None = None,
    hours: Callable[[Instrument], TradingHours | None] = trading_hours_for,
) -> tuple[MarketWorker, dict[str, FakeExchange], list[str]]:
    store = store or MemoryCandleStore()
    exchanges = {
        "binance": FakeExchange(
            flat_bars(NOW.replace(second=0) - timedelta(hours=3), 200), venue="binance"
        ),
        "bybit": FakeExchange(
            flat_bars(NOW.replace(second=0) - timedelta(hours=3), 200), venue="bybit"
        ),
    }
    asked: list[str] = []

    def client_for(venue: str) -> ExchangeClient:
        asked.append(venue)
        return exchanges[venue]

    market = build_market_worker(
        store,
        MemoryPerpStore(),
        AnalysisSettings(),
        client_for,
        settings_loader=AnalysisSettings,
        clock=lambda: NOW,
        hours=hours,
        sleep=lambda _: None,
    )
    return market, exchanges, asked


def test_build_market_worker() -> None:
    market, _, asked = make()
    assert [f.source.key for f in market.feeds] == [BINANCE.key, BYBIT.key]
    assert [p.source.key for p in market.perps] == [BYBIT.key]
    assert sorted(asked) == ["binance", "bybit"]
    assert market.dispatcher.lanes == {BINANCE.key, BYBIT.key}


def test_the_worker_allows_cme_its_delay_and_ignores_inactive_products() -> None:
    """The settings reach the feed check: `cme_max_delay_hours` and `cme_products`."""
    store = MemoryCandleStore()
    market, _, _ = make(store, hours=lambda _: ALWAYS_OPEN)
    quarter = timedelta(minutes=15)
    late = timedelta(hours=8)
    market.health.record(CME_BTC, NOW - late, quarter, NOW, source_delay=late)
    store.record_bar(CME_ES.id, NOW - timedelta(days=30), quarter, NOW)  # ES is switched off
    assert market.health.check(NOW + timedelta(minutes=10)) == []
    assert store.feed_states()[CME_BTC.id].status is FeedState.LIVE


def test_missing_instrument(caplog: pytest.LogCaptureFixture) -> None:
    store = MemoryCandleStore([i for i in INSTRUMENTS if i.key != BYBIT.key])
    with caplog.at_level(logging.ERROR):
        market, _, _ = make(store)
    assert [f.source.key for f in market.feeds] == [BINANCE.key]
    assert market.perps == []
    assert "run the migrations" in caplog.text


def test_register_market_jobs() -> None:
    market, _, _ = make()
    scheduler = BlockingScheduler(timezone="UTC")
    register_market_jobs(scheduler, market)
    jobs = {j.id: j for j in scheduler.get_jobs()}
    k1, k2 = BINANCE.key, BYBIT.key
    assert set(jobs) == {f"{p}:{k}" for p in ("live", "holes", "dispatch") for k in (k1, k2)} | {
        f"{p}:{k2}" for p in ("quote", "funding", "tiers")
    } | {"feed_health", "catch_up"}
    for job in jobs.values():
        assert job.max_instances == 1
        assert job.coalesce is True

    def fields(job_id: str) -> dict[str, str]:
        return {f.name: str(f) for f in jobs[job_id].trigger.fields}

    assert fields(f"live:{k1}")["second"] == "5"
    assert fields("feed_health")["second"] == "40"
    assert fields(f"holes:{k1}")["minute"] == "*/10"
    trigger = jobs[f"dispatch:{k1}"].trigger
    assert isinstance(trigger, IntervalTrigger)
    assert trigger.interval == timedelta(seconds=5)


def test_run_a_job_and_unavailable_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    market, exchanges, _ = make()
    scheduler = BlockingScheduler(timezone="UTC")
    register_market_jobs(scheduler, market)
    scheduler.get_job(f"live:{BINANCE.key}").func()
    assert market.feeds[0]._reader.latest_bar(BINANCE.id, Timeframe.M1) is not None
    exchanges["bybit"].failures = 3  # the poll and both its retries
    with caplog.at_level(logging.WARNING):
        scheduler.get_job(f"live:{BYBIT.key}").func()
    assert "live:BTCUSDT@bybit-perp" in caplog.text


def test_build_scheduler_without_a_market() -> None:
    assert [j.id for j in build_scheduler().get_jobs()] == ["heartbeat"]
    market, _, _ = make()
    assert "feed_health" in {j.id for j in build_scheduler(market).get_jobs()}


def test_the_road_map_job_runs_at_second_15_and_needs_no_telegram(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    store = MemoryRoadMapStore()
    scheduler = BlockingScheduler(timezone="UTC")
    add_road_map_job(scheduler, store=store, candles=MemoryCandleStore())
    job = scheduler.get_job("road_maps")
    assert {f.name: str(f) for f in job.trigger.fields}["second"] == "15"
    assert (job.max_instances, job.coalesce, job.misfire_grace_time) == (1, True, 30)
    job.func()

    def missing() -> list[Following]:
        raise RuntimeError('relation "road_map" does not exist')  # before the migration

    monkeypatch.setattr(store, "following", missing)
    job.func()
    assert "road map job failed" in caplog.text


def test_the_trend_filter_job_runs_every_five_minutes_and_survives_an_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    scheduler = BlockingScheduler(timezone="UTC")
    candles = MemoryCandleStore()
    asked: list[str] = []

    def client_for(venue: str) -> FakeExchange:
        asked.append(venue)
        raise AssertionError("not needed without candles")

    add_trend_filter_job(
        scheduler,
        client_for,
        store=MemoryTrendStore(),
        candles=candles,
        settings=AnalysisSettings,
    )
    job = scheduler.get_job("trend_filter")
    fields = {f.name: str(f) for f in job.trigger.fields}
    assert (fields["minute"], fields["second"]) == ("1-59/5", "30")
    assert (job.max_instances, job.coalesce, job.misfire_grace_time) == (1, True, 30)
    job.func()
    assert asked == []

    def missing() -> list[Instrument]:
        raise RuntimeError('relation "trend_filter_day" does not exist')  # before the migration

    monkeypatch.setattr(candles, "instruments", missing)
    job.func()
    assert "trend filter job failed" in caplog.text
