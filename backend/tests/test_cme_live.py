from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from swellchart.data.cme import CME_PRODUCTS, CmeProduct, product_for
from swellchart.data.cme_costs import CostGuard
from swellchart.data.cme_ingest import CmeIngest, ContractResolver
from swellchart.data.cme_live import CmeFeed
from swellchart.data.cme_store import CostEntry
from swellchart.data.databento_client import DatabentoRequest, DatabentoUnavailable
from swellchart.data.health import FeedHealth
from swellchart.data.live import SerialFeedHealth
from swellchart.data.service import CandleService
from swellchart.domain import (
    CostOutcome,
    CostPurpose,
    DatabentoSchema,
    DatabentoSType,
    FeedState,
    Timeframe,
)
from swellchart.pipeline import BarClose
from swellchart.settings import AnalysisSettings
from swellchart.worker.cme_jobs import CmeWorker, build_cme_worker
from swellchart.worker.dispatch import BarCloseDispatcher
from tests.databento_fakes import (
    FakeDatabento,
    MemoryCmeStore,
    cme_candles,
    cme_definitions,
    cme_rows,
)
from tests.session_fakes import calendar, ct

MIN = timedelta(minutes=1)
T0 = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
ES = product_for("ES@cme-continuous")
BTC = product_for("BTC@cme-continuous")
ES_ID, BTC_ID, MBT_ID = 101, 201, 301


def definitions() -> pl.DataFrame:
    ts = T0 - timedelta(days=1)
    exp = datetime(2026, 12, 25, tzinfo=UTC)
    return cme_definitions(
        [
            (ES_ID, "ESZ6", "F", datetime(2027, 12, 18, tzinfo=UTC), 2027, 12, 0.25, 50.0, ts),
            (BTC_ID, "BTCZ6", "F", exp, 2026, 12, 5.0, 5.0, ts),
            (MBT_ID, "MBTZ6", "F", exp, 2026, 12, 5.0, 0.1, ts),
        ]
    )


@dataclass
class Rig:
    store: object
    cme: MemoryCmeStore
    client: FakeDatabento
    dispatcher: BarCloseDispatcher
    health: SerialFeedHealth
    feeds: dict[str, CmeFeed]
    runs: list[BarClose]
    candles: object


def build(bars: pl.DataFrame, *, available: datetime | None = None, budget: float = 10.0) -> Rig:
    candles = cme_candles()
    cme = MemoryCmeStore(candles)
    client = FakeDatabento(bars, definitions(), available=available, cost_per_row=0.0001)
    settings = AnalysisSettings()
    service = CandleService(candles, settings.data)
    health = SerialFeedHealth(FeedHealth(candles))
    runs: list[BarClose] = []
    dispatcher = BarCloseDispatcher(
        candles, settings=AnalysisSettings, run=runs.append, settle=timedelta(seconds=10)
    )
    resolver = ContractResolver(client, cme, candles)
    ingest = CmeIngest(service, candles, cme, resolver)
    guard = CostGuard.monthly(
        client, cme, purpose=CostPurpose.LIVE, budget_usd=budget, clock=lambda: T0
    )
    feeds: dict[str, CmeFeed] = {}
    by_key = {i.key: i for i in candles.instruments()}
    for product in (ES, BTC):
        dispatcher.add_lane(product.key)
        feeds[product.key] = CmeFeed(
            product,
            by_key[product.key],
            ingest,
            client,
            guard,
            candles,
            health,
            dispatcher,
            settings.data,
            clock=lambda: T0,
        )
    return Rig(candles, cme, client, dispatcher, health, feeds, runs, candles)


def es_bars(start: datetime, n: int, **kw: object) -> pl.DataFrame:
    return cme_rows("ES.v.0", start, n, iid=ES_ID, price=6000.0, step=0.25, **kw)  # type: ignore[arg-type]


def test_the_first_poll_with_an_empty_store(caplog: pytest.LogCaptureFixture) -> None:
    r = build(es_bars(T0 - timedelta(days=1, hours=2), 27 * 60), available=T0 + 16 * MIN)
    now = T0 + 17 * MIN + timedelta(seconds=5)
    with caplog.at_level(logging.WARNING):
        report = r.feeds[ES.key].poll(now)
    assert "swellchart-data cme backfill ES@cme-continuous" in caplog.text
    first = r.client.fetched()[0]
    assert first.start == T0 + 16 * MIN - timedelta(days=1)
    assert first.symbols == ("ES.v.0", "ES.v.1")
    es = next(i for i in r.candles.instruments() if i.key == ES.key)  # type: ignore[attr-defined]
    latest = r.candles.latest_bar(es.id, Timeframe.M1)  # type: ignore[attr-defined]
    assert latest is not None
    assert latest.ts_open == T0 + 15 * MIN
    assert report.newest_close == T0 + 16 * MIN
    assert report.closed > 0
    pending = r.dispatcher.pending(ES.key)
    assert [b.start for tf, b in pending if tf is Timeframe.M15] == [T0 + 0 * MIN]
    assert not any("future" in key for key in r.dispatcher.lanes)
    row = r.candles.feed_states()[es.id]  # type: ignore[attr-defined]
    assert row.cadence == timedelta(minutes=15)
    assert row.status is FeedState.LIVE


def test_the_next_poll_overlaps_and_closes_the_next_bucket() -> None:
    bars = es_bars(T0 - timedelta(hours=2), 4 * 60)
    r = build(bars, available=T0 + 16 * MIN)
    feed = r.feeds[ES.key]
    feed.poll(T0 + 17 * MIN)
    r.client.available = T0 + 31 * MIN
    r.client.requests.clear()
    report = feed.poll(T0 + 32 * MIN)
    request = r.client.fetched()[0]
    assert request.start == T0 + 16 * MIN - timedelta(minutes=15)
    assert request.end == T0 + 31 * MIN
    # The overlap added no revision; the 15m [10:15, 10:30) closed.
    assert report.closed == 1
    assert [b.start for tf, b in r.dispatcher.pending(ES.key) if tf is Timeframe.M15][-1] == (
        T0 + 15 * MIN
    )


def test_the_poll_stops_at_the_datasets_end() -> None:
    r = build(es_bars(T0 - timedelta(hours=1), 3 * 60), available=T0 + 20 * MIN)
    report = r.feeds[ES.key].poll(T0 + 32 * MIN)
    assert report.end == T0 + 20 * MIN
    assert r.client.fetched()[0].end == T0 + 20 * MIN


def test_the_catch_up_is_capped(caplog: pytest.LogCaptureFixture) -> None:
    old = T0 - timedelta(days=5)
    r = build(es_bars(old, 60 + 5 * 24 * 60), available=T0)
    es = next(i for i in r.candles.instruments() if i.key == ES.key)  # type: ignore[attr-defined]
    r.candles.upsert(es.id, Timeframe.M1, es_bars(old, 10))  # type: ignore[attr-defined]
    with caplog.at_level(logging.WARNING):
        r.feeds[ES.key].poll(T0 + 2 * MIN)
    assert r.client.fetched()[0].start == T0 - timedelta(days=3)
    assert "older minutes need" in caplog.text


@pytest.mark.parametrize(
    ("last", "now", "warns"),
    [
        # The last minute before New Year's Day; the poll comes after the Sunday's opening.
        (ct(2026, 12, 31, 15, 59), ct(2027, 1, 3, 17, 30), False),
        # A week in which the market traded.
        (ct(2026, 12, 14, 10), ct(2026, 12, 21, 10), True),
    ],
)
def test_only_missed_trading_time_asks_for_a_backfill(
    last: datetime, now: datetime, warns: bool, caplog: pytest.LogCaptureFixture
) -> None:
    r = build(es_bars(last, 10), available=now)
    # ES with its session profile, as in the database: the worker takes its hours from the calendar.
    profiled = [
        replace(i, session_profile_id="cme-equity-index") if i.key == ES.key else i
        for i in r.candles.instruments()  # type: ignore[attr-defined]
    ]
    r.candles._instruments = profiled  # type: ignore[attr-defined]
    es = next(i for i in r.candles.instruments() if i.key == ES.key)  # type: ignore[attr-defined]
    r.candles.upsert(es.id, Timeframe.M1, es_bars(last, 1))  # type: ignore[attr-defined]
    worker = build_cme_worker(
        r.candles,  # type: ignore[arg-type]
        r.cme,
        AnalysisSettings.model_validate({"data": {"cme_products": ["ES"]}}),
        r.client,
        dispatcher=r.dispatcher,
        health=r.health,
        clock=lambda: now,
        calendar=calendar(),
    )
    feed = next(f for f in worker.feeds if f.product.key == ES.key)
    with caplog.at_level(logging.WARNING):
        feed.poll(now + MIN)
    assert r.client.fetched()[0].start == now - timedelta(days=3)
    assert ("older minutes need" in caplog.text) is warns


def test_overlap_only_polls_do_not_record_health() -> None:
    bars = es_bars(T0 - timedelta(hours=2), 3 * 60)
    r = build(bars, available=T0 + 16 * MIN)
    feed = r.feeds[ES.key]
    feed.poll(T0 + 17 * MIN)
    es = next(i for i in r.candles.instruments() if i.key == ES.key)  # type: ignore[attr-defined]
    before = r.candles.feed_states()[es.id]  # type: ignore[attr-defined]
    assert before.source_delay == MIN  # polled at 10:17, the data ends at 10:16
    report = feed.poll(T0 + 40 * MIN)  # no new bars: the data ends at 10:16
    assert report.newest_close is None
    assert r.candles.feed_states()[es.id] == before  # type: ignore[attr-defined]
    assert report.closed == 0
    # New bars do.
    r.client.available = T0 + 41 * MIN
    report = feed.poll(T0 + 47 * MIN)
    assert report.newest_close == T0 + 41 * MIN
    assert r.candles.feed_states()[es.id].last_received_at == T0 + 47 * MIN  # type: ignore[attr-defined]


def test_an_edge_fill_in_is_reconsidered_through_the_overlap() -> None:
    contract_ts = T0 - timedelta(hours=2)
    btc = cme_rows("BTC.v.0", contract_ts, 180, iid=BTC_ID, price=95000.0, step=1.0)
    mbt = cme_rows("MBT.v.0", contract_ts, 180, iid=MBT_ID, price=94000.0, step=1.0)
    gap = [T0 + 10 * MIN, T0 + 11 * MIN]
    btc = btc.filter(~pl.col("ts_open").is_in(gap))
    r = build(pl.concat([btc, mbt]), available=T0 + 11 * MIN)
    feed = r.feeds[BTC.key]
    feed.poll(T0 + 12 * MIN)
    bt = next(i for i in r.candles.instruments() if i.key == BTC.key)  # type: ignore[attr-defined]
    # Data ends at 10:11: BTC's last bar is 10:09, and 10:10 follows it on the same date: filled.
    assert r.cme.fills(bt.id, T0, T0 + 1 * 60 * MIN) == [T0 + 10 * MIN]
    # Now BTC trades again at 10:12 on the same contract: 10:11 has a next bar and is filled too.
    r.client.add_bars(cme_rows("BTC.v.0", T0 + 12 * MIN, 3, iid=BTC_ID, price=95012.0, step=1.0))
    r.client.add_bars(cme_rows("MBT.v.0", T0 + 12 * MIN, 3, iid=MBT_ID, price=94012.0, step=1.0))
    r.client.available = T0 + 15 * MIN
    feed.poll(T0 + 17 * MIN)
    assert r.cme.fills(bt.id, T0, T0 + 60 * MIN) == [T0 + 10 * MIN, T0 + 11 * MIN]
    again = r.candles.frame(bt, Timeframe.M1)  # type: ignore[attr-defined]
    assert again["ts_open"].n_unique() == again.height


def test_the_monthly_budget_stops_polling(caplog: pytest.LogCaptureFixture) -> None:
    r = build(es_bars(T0 - timedelta(hours=2), 180), available=T0 + 16 * MIN, budget=1.0)
    request = DatabentoRequest(
        DatabentoSchema.OHLCV_1M, ("ES.v.0",), DatabentoSType.CONTINUOUS, T0, T0 + MIN
    )
    r.cme.log_cost(
        CostEntry(
            CostPurpose.LIVE,
            CostOutcome.FETCHED,
            request,
            1.5,
            1.0,
            datetime(2026, 12, 2, tzinfo=UTC),
        )
    )
    worker = CmeWorker(list(r.feeds.values()), r.dispatcher, lambda: T0)
    with caplog.at_level(logging.ERROR):
        reports = worker.poll_all(T0 + 17 * MIN)
    assert reports == []
    assert r.client.fetches == 0
    assert caplog.text.count("monthly budget reached") == 2


def test_one_failing_product_does_not_stop_the_others(caplog: pytest.LogCaptureFixture) -> None:
    bars = pl.concat(
        [
            es_bars(T0 - timedelta(hours=2), 180),
            cme_rows("BTC.v.0", T0 - timedelta(hours=2), 180, iid=BTC_ID, price=95000.0),
        ]
    )
    r = build(bars, available=T0 + 16 * MIN)
    original = r.client.fetch

    def flaky(request: DatabentoRequest) -> pl.DataFrame:
        if "ES.v.0" in request.symbols:
            raise DatabentoUnavailable("fetch: down")
        return original(request)

    r.client.fetch = flaky  # type: ignore[method-assign]
    feeds = [r.feeds[ES.key], r.feeds[BTC.key]]
    with caplog.at_level(logging.WARNING):
        reports = CmeWorker(feeds, r.dispatcher, lambda: T0).poll_all(T0 + 17 * MIN)
    assert [x.key for x in reports] == [BTC.key]
    assert "cme_poll:ES@cme-continuous" in caplog.text


def test_the_products_in_poll_order() -> None:
    assert [p.root for p in CME_PRODUCTS] == ["BTC", "ES", "NQ", "GC", "CL", "ETH"]
    assert isinstance(CME_PRODUCTS[0], CmeProduct)


def drain(r: Rig, key: str, now: datetime) -> None:
    r.dispatcher.run_due(key, now + timedelta(seconds=30))
    assert r.dispatcher.pending(key) == []


def test_a_revised_bar_in_the_overlap_is_dispatched_again() -> None:
    bars = es_bars(T0 - timedelta(hours=2), 4 * 60)
    r = build(bars, available=T0 + 16 * MIN)
    feed = r.feeds[ES.key]
    feed.poll(T0 + 17 * MIN)
    drain(r, ES.key, T0 + 17 * MIN)
    # Nothing changed: the overlap queues nothing.
    feed.poll(T0 + 18 * MIN)
    assert r.dispatcher.pending(ES.key) == []
    # Databento revises the 10:05 bar.
    revised = r.client.bars.with_columns(
        pl.when(pl.col("ts_open") == T0 + 5 * MIN)
        .then(pl.col("h") + 3)
        .otherwise(pl.col("h"))
        .alias("h")
    )
    r.client.bars = revised
    feed.poll(T0 + 19 * MIN)
    pending = r.dispatcher.pending(ES.key)
    assert [(tf, b.start) for tf, b in pending if tf is Timeframe.M15] == [(Timeframe.M15, T0)]
    lane = r.dispatcher._lanes[ES.key]
    assert lane.revisions[Timeframe.M15].bucket.start == T0
    assert Timeframe.M15 not in lane.closes


def test_a_real_bar_replacing_a_fill_in_deletes_its_row_and_queues_a_revision() -> None:
    start = T0 - timedelta(hours=2)
    btc = cme_rows("BTC.v.0", start, 4 * 60, iid=BTC_ID, price=95000.0, step=1.0)
    mbt = cme_rows("MBT.v.0", start, 4 * 60, iid=MBT_ID, price=94000.0, step=1.0)
    gap = T0 + 10 * MIN
    r = build(pl.concat([btc.filter(pl.col("ts_open") != gap), mbt]), available=T0 + 15 * MIN)
    feed = r.feeds[BTC.key]
    feed.poll(T0 + 16 * MIN)
    bt = next(i for i in r.candles.instruments() if i.key == BTC.key)  # type: ignore[attr-defined]
    assert r.cme.fills(bt.id, T0, T0 + 60 * MIN) == [gap]
    drain(r, BTC.key, T0 + 16 * MIN)
    # BTC's own bar for that minute turns up late.
    r.client.add_bars(cme_rows("BTC.v.0", gap, 1, iid=BTC_ID, price=95123.0))
    r.client.available = T0 + 16 * MIN
    feed.poll(T0 + 17 * MIN)
    assert r.cme.fills(bt.id, T0, T0 + 60 * MIN) == []
    bar = r.candles.frame(bt, Timeframe.M1).filter(pl.col("ts_open") == gap)  # type: ignore[attr-defined]
    assert bar["o"][0] == 95123.0
    lane = r.dispatcher._lanes[BTC.key]
    assert lane.revisions[Timeframe.M15].bucket.start == T0
