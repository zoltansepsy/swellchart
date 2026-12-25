"""The market context job: what it asks for, and that a refused exchange is never replaced."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from apscheduler.schedulers.background import BackgroundScheduler

from swellchart.domain import ContextSourceError
from swellchart.market_context.job import MarketContextJob
from swellchart.market_context.model import VOLATILITY, Point, SourceError, ratio_series
from swellchart.market_context.store import MemoryMarketStore
from swellchart.settings import AnalysisSettings
from swellchart.worker.context_jobs import add_context_job

NOW = datetime(2026, 12, 25, 18, 19, tzinfo=UTC)
HOUR = timedelta(hours=1)
BINANCE, BYBIT = ratio_series("binance"), ratio_series("bybit")
AT = datetime(2026, 12, 25, 18, 0, tzinfo=UTC)


def millis(ts: datetime) -> int:
    return int(ts.timestamp() * 1000)


class Sites:
    """Every source answers one point, unless told otherwise."""

    def __init__(self) -> None:
        self.asked: list[httpx.Request] = []
        self.status: dict[str, int] = {}
        self.transport = httpx.MockTransport(self.handle)
        self.bodies: dict[str, bytes] = {}

    def hosts(self) -> list[str]:
        return [r.url.host for r in self.asked]

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        host = request.url.host
        if host in self.status:
            return httpx.Response(self.status[host], text="no")
        if host in self.bodies:
            return httpx.Response(200, content=self.bodies[host])
        body: Any
        if host == "fapi.binance.com":
            body = [{"longAccount": "0.6", "shortAccount": "0.4", "timestamp": millis(AT)}]
        elif host == "api.bybit.com":
            row = {"buyRatio": "0.64", "sellRatio": "0.36", "timestamp": str(millis(AT))}
            body = {"retCode": 0, "result": {"list": [row], "nextPageCursor": ""}}
        else:
            bar = [millis(AT - HOUR), 46, 46, 46, 46.0]
            body = {"result": {"data": [bar], "continuation": None}}
        return httpx.Response(200, json=body)


def job(store: MemoryMarketStore, sites: Sites, source: str = "binance") -> MarketContextJob:
    settings = AnalysisSettings.from_overrides({"context": {"ratio_source": source}})
    return MarketContextJob(
        store, transport=sites.transport, settings=lambda: settings, clock=lambda: NOW
    )


def assert_one(point: Point | None, value: float) -> None:
    assert point is not None
    assert point.ts == AT
    assert point.value == pytest.approx(value)


def starts(sites: Sites, host: str) -> list[int]:
    name = "start_timestamp" if "deribit" in host else "startTime"
    return [int(r.url.params[name]) for r in sites.asked if r.url.host == host]


def test_the_first_run_fills_both_series_and_later_ones_overlap_a_day() -> None:
    store, sites = MemoryMarketStore(), Sites()
    job(store, sites).run()
    assert_one(store.latest(BINANCE, NOW), 1.5)
    assert store.latest(VOLATILITY, NOW) == Point(AT, 46.0)
    assert starts(sites, "fapi.binance.com")[0] == millis(NOW - timedelta(days=29, hours=23))
    assert starts(sites, "www.deribit.com") == [millis(NOW - timedelta(days=120))]
    sites.asked.clear()
    job(store, sites).run()
    assert starts(sites, "fapi.binance.com") == [millis(AT - timedelta(hours=24))]
    assert starts(sites, "www.deribit.com") == [millis(AT - timedelta(hours=24))]


def test_a_series_long_quiet_is_not_asked_for_more_than_is_served() -> None:
    store, sites = MemoryMarketStore(), Sites()
    store.save(BINANCE, [Point(NOW - timedelta(days=60), 1.0)], NOW)
    job(store, sites).run()
    assert starts(sites, "fapi.binance.com")[0] == millis(NOW - timedelta(days=29, hours=23))


def test_what_is_stored_is_kept_however_old() -> None:
    store, sites = MemoryMarketStore(), Sites()
    old = Point(NOW - timedelta(days=400), 1.0)
    for key in (BINANCE, BYBIT, VOLATILITY):
        store.save(key, [old], NOW)
    job(store, sites).run()
    for key in (BINANCE, BYBIT, VOLATILITY):
        assert old in store.points(key, old.ts)
    # And the next read still goes only as far back as a first one.
    assert starts(sites, "www.deribit.com") == [millis(NOW - timedelta(days=120))]


def test_a_refused_exchange_is_never_replaced_by_the_other(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store, sites = MemoryMarketStore(), Sites()
    sites.status["fapi.binance.com"] = 451
    caplog.set_level(logging.DEBUG, logger="swellchart.market_context.job")
    out = job(store, sites).run()
    job(store, sites).run()
    assert "api.bybit.com" not in sites.hosts()
    assert store.latest(BINANCE, NOW) is None
    assert store.latest(BYBIT, NOW) is None
    failed = out[BINANCE]
    assert isinstance(failed, SourceError)
    assert failed.kind is ContextSourceError.REFUSED
    state = store.state(BINANCE)
    assert state is not None
    assert state.error is ContextSourceError.REFUSED
    # The other series is read all the same.
    assert store.latest(VOLATILITY, NOW) is not None
    # Said once, with what an admin can do.
    loud = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert [r.getMessage() for r in loud] == [
        "long/short ratio: binance refused the request (HTTP 451), probably because of this "
        "server's region. An admin can choose the other source in Settings › Analysis › Market "
        "context. Two sources are never mixed."
    ]


def test_a_new_kind_of_failure_is_said_again(caplog: pytest.LogCaptureFixture) -> None:
    store, sites = MemoryMarketStore(), Sites()
    caplog.set_level(logging.WARNING, logger="swellchart.market_context.job")
    sites.status["www.deribit.com"] = 503
    job(store, sites).run()
    sites.status["www.deribit.com"] = 403
    job(store, sites).run()
    assert len(caplog.records) == 2
    assert "Two sources" not in caplog.records[1].getMessage()
    assert store.latest(BINANCE, NOW) is not None


def test_a_missing_page_is_changed_and_leaves_the_other_series() -> None:
    store, sites = MemoryMarketStore(), Sites()
    sites.status["fapi.binance.com"] = 404
    job(store, sites).run()
    state = store.state(BINANCE)
    assert state is not None
    assert state.error is ContextSourceError.CHANGED
    assert store.latest(VOLATILITY, NOW) is not None


def test_switching_the_source_reads_the_other_series_only() -> None:
    store, sites = MemoryMarketStore(), Sites()
    job(store, sites).run()
    sites.asked.clear()
    job(store, sites, "bybit").run()
    assert "fapi.binance.com" not in sites.hosts()
    assert starts(sites, "api.bybit.com") == [millis(NOW - timedelta(days=29, hours=23))]
    assert_one(store.latest(BYBIT, NOW), 0.64 / 0.36)
    assert_one(store.latest(BINANCE, NOW), 1.5)


def test_the_worker_reads_hourly_and_at_start() -> None:
    store, sites = MemoryMarketStore(), Sites()
    scheduler = BackgroundScheduler(timezone="UTC")
    add_context_job(
        scheduler,
        clock=lambda: NOW,
        store=store,
        transport=sites.transport,
        settings=AnalysisSettings,
    )
    jobs = {j.id: j for j in scheduler.get_jobs()}
    assert sorted(jobs) == ["market_context", "market_context_start"]
    assert "minute='4', second='35'" in str(jobs["market_context"].trigger)
    jobs["market_context_start"].func()
    assert store.latest(BINANCE, NOW) is not None


def test_an_answer_that_trips_the_reader_is_traced_once(caplog: pytest.LogCaptureFixture) -> None:
    store, sites = MemoryMarketStore(), Sites()
    caplog.set_level(logging.WARNING, logger="swellchart.market_context.job")
    # Too deeply nested for the JSON reader: a RecursionError, which no source error covers.
    sites.bodies["fapi.binance.com"] = b"[" * 200_000
    job(store, sites).run()
    job(store, sites).run()
    state = store.state(BINANCE)
    assert state is not None
    assert state.error is ContextSourceError.CHANGED
    assert [r.exc_info is not None for r in caplog.records] == [True, False]
    assert store.latest(VOLATILITY, NOW) is not None


@pytest.mark.parametrize(
    "body",
    [
        b"[]",
        # Seconds in place of milliseconds: 1970.
        b'[{"longAccount": "0.6", "shortAccount": "0.4", "timestamp": 1798221600}]',
    ],
)
def test_an_answer_without_an_hour_is_changed_not_a_success(body: bytes) -> None:
    store, sites = MemoryMarketStore(), Sites()
    store.save_failure(BINANCE, ContextSourceError.REFUSED, NOW - HOUR)
    sites.bodies["fapi.binance.com"] = body
    job(store, sites).run()
    state = store.state(BINANCE)
    assert state is not None
    assert state.error is ContextSourceError.CHANGED
    assert state.read_at is None


def test_a_row_stamped_ahead_never_turns_the_range_around() -> None:
    store, sites = MemoryMarketStore(), Sites()
    store.save(BINANCE, [Point(NOW + timedelta(days=3), 9.0)], NOW - HOUR)
    job(store, sites).run()
    [request] = [r for r in sites.asked if r.url.host == "fapi.binance.com"][:1]
    assert int(request.url.params["startTime"]) < int(request.url.params["endTime"])
    assert_one(store.latest(BINANCE, NOW), 1.5)
