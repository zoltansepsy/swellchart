"""CME data hours behind (#80): the live poll, feed health and, further down, alerts and the
products setting, end to end in memory against a fake Databento. Times are UTC."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import polars as pl

from swellchart.alerts.engine import AlertEngine
from swellchart.alerts.model import FeedEvent
from swellchart.data.cme import CmeProduct, product_for
from swellchart.data.cme_costs import CostGuard
from swellchart.data.cme_ingest import CmeIngest, ContractResolver
from swellchart.data.cme_live import CmeFeed
from swellchart.data.frame import Instrument
from swellchart.data.health import FeedHealth, FeedRow, FeedTransition
from swellchart.data.live import SerialFeedHealth
from swellchart.data.service import CandleService
from swellchart.domain import (
    AlertStatus,
    AlertType,
    CostPurpose,
    EventType,
    FeedState,
    Timeframe,
)
from swellchart.gaps.fill_tracker import FillTracker, GapFillJob
from swellchart.gaps.job import StoreMinutes
from swellchart.settings import AnalysisSettings
from swellchart.worker.cme_jobs import CmeWorker, build_cme_worker, forget_inactive_feeds
from swellchart.worker.dispatch import BarCloseDispatcher
from tests.alert_fakes import WEB, MemoryAlertStore
from tests.conftest import ADMIN_ID, TRADER_ID
from tests.data_fakes import INSTRUMENTS, MemoryCandleStore
from tests.databento_fakes import (
    CME_EXTRA,
    FakeDatabento,
    MemoryCmeStore,
    cme_definitions,
    cme_rows,
)
from tests.fill_fakes import MemoryFillStore
from tests.session_fakes import CME_BTC_P, CME_ES_P, calendar, open_minutes
from tests.test_alert_engine import NoScenarios
from tests.test_cme_live import BTC_ID, ES_ID, MBT_ID

MIN = timedelta(minutes=1)
H = timedelta(hours=1)
LATE = 8 * H
MONDAY = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)  # the source is then at 10:00
BTC = product_for("BTC@cme-continuous")
ES = product_for("ES@cme-continuous")
_PROFILED = {CME_BTC_P.key: CME_BTC_P, CME_ES_P.key: CME_ES_P}
INSTRUMENTS_P = [_PROFILED.get(i.key, i) for i in [*INSTRUMENTS, *CME_EXTRA]]
_PRICES = {BTC.root: (BTC_ID, 95000.0), ES.root: (ES_ID, 6000.0)}

Available = Callable[[datetime], datetime]


def definitions() -> pl.DataFrame:
    """One definition a day, as Databento publishes them, for every day of any test."""
    exp = datetime(2026, 12, 25, tzinfo=UTC)
    es_exp = datetime(2027, 12, 18, tzinfo=UTC)
    rows = []
    for day in range(1, 31):
        ts = datetime(2026, 12, day, tzinfo=UTC)
        rows += [
            (ES_ID, "ESZ6", "F", es_exp, 2027, 12, 0.25, 50.0, ts),
            (BTC_ID, "BTCZ6", "F", exp, 2026, 12, 5.0, 5.0, ts),
            (MBT_ID, "MBTZ6", "F", exp, 2026, 12, 5.0, 0.1, ts),
        ]
    return cme_definitions(rows)


def behind(delay: timedelta) -> Available:
    return lambda now: now - delay


def bars(product: CmeProduct, start: datetime, end: datetime) -> pl.DataFrame:
    """Flat bars on the minutes the product's market is open in [start, end)."""
    iid, price = _PRICES[product.root]
    instrument = next(i for i in INSTRUMENTS_P if i.key == product.key)
    schedule = calendar().schedule_for(instrument)
    assert schedule is not None
    minutes = open_minutes(schedule, start, end)["ts_open"]
    n = int((end - start) / MIN)
    rows = cme_rows(product.continuous(0), start, n, iid=iid, price=price)
    return rows.filter(pl.col("ts_open").is_in(minutes.implode()))


@dataclass
class Rig:
    product: CmeProduct
    instrument: Instrument
    store: MemoryCandleStore
    client: FakeDatabento
    health: SerialFeedHealth
    feed: CmeFeed
    transitions: list[FeedTransition]

    def row(self) -> FeedRow:
        return self.store.feed_states()[self.instrument.id]

    def play(
        self,
        start: datetime,
        end: datetime,
        available: Available,
        after_poll: Callable[[datetime, object], None] | None = None,
    ) -> None:
        """Every minute of [start, end): a poll at :02, :17, :32 and :47, then the stale check 40
        seconds later."""
        now = start
        while now < end:
            self.client.available = available(now)
            if now.minute % 15 == 2:
                report = self.feed.poll(now)
                if report.transition is not None:
                    self.transitions.append(report.transition)
                if after_poll is not None:
                    after_poll(now, report)
            self.transitions += self.health.check(now + timedelta(seconds=40))
            now += MIN


def build(frame: pl.DataFrame, product: CmeProduct = BTC) -> Rig:
    store = MemoryCandleStore(INSTRUMENTS_P)
    cme = MemoryCmeStore(store)
    client = FakeDatabento(frame, definitions(), cost_per_row=0.00001)
    settings = AnalysisSettings()
    service = CandleService(store, settings.data)
    health = SerialFeedHealth(FeedHealth(store, hours=calendar().hours_for, max_delay=LATE))
    dispatcher = BarCloseDispatcher(
        store, settings=AnalysisSettings, run=lambda bar: None, settle=timedelta(seconds=10)
    )
    ingest = CmeIngest(service, store, cme, ContractResolver(client, cme, store))
    guard = CostGuard.monthly(
        client, cme, purpose=CostPurpose.LIVE, budget_usd=100.0, clock=lambda: MONDAY
    )
    instrument = next(i for i in store.instruments() if i.key == product.key)
    dispatcher.add_lane(product.key)
    feed = CmeFeed(
        product, instrument, ingest, client, guard, store, health, dispatcher,
        settings.data, clock=lambda: MONDAY,
    )  # fmt: skip
    return Rig(product, instrument, store, client, health, feed, [])


def states(rig: Rig) -> list[tuple[FeedState, datetime]]:
    return [(t.status, t.at) for t in rig.transitions]


def went_stale(rig: Rig, after: datetime, before: datetime) -> None:
    (stale,) = rig.transitions
    assert stale.status is FeedState.STALE
    assert after < stale.at < before


# Feed health -------------------------------------------------------------------------------------


def test_a_feed_eight_hours_late_is_healthy() -> None:
    start = MONDAY + 6 * H
    r = build(bars(BTC, start - 2 * timedelta(days=1), start + 16 * H))
    r.play(start, start + 24 * H, behind(LATE))
    assert r.transitions == []
    delay = r.row().source_delay
    assert delay is not None
    assert LATE <= delay < LATE + MIN


def test_no_new_bars_while_the_source_moves_is_stale() -> None:
    last = MONDAY - LATE + 2 * MIN  # 10:02
    r = build(bars(BTC, last - 2 * timedelta(days=1), last))
    r.play(MONDAY - H, MONDAY + 32 * MIN, behind(LATE))
    assert r.transitions == []  # up to 18:31:40
    r.play(MONDAY + 32 * MIN, MONDAY + H, behind(LATE))
    went_stale(r, MONDAY + 31 * MIN, MONDAY + 34 * MIN)


def test_a_source_whose_end_stops_is_stale() -> None:
    frozen = MONDAY - LATE + 2 * MIN
    r = build(bars(BTC, frozen - 2 * timedelta(days=1), frozen + 3 * H))
    r.play(MONDAY - H, MONDAY, behind(LATE))
    r.play(MONDAY, MONDAY + 32 * MIN, lambda now: min(now - LATE, frozen))
    assert r.transitions == []
    r.play(MONDAY + 32 * MIN, MONDAY + H, lambda now: frozen)
    went_stale(r, MONDAY + 31 * MIN, MONDAY + 34 * MIN)
    r.play(MONDAY + H, MONDAY + H + 3 * MIN, behind(LATE))
    assert [s for s, _ in states(r)] == [FeedState.STALE, FeedState.LIVE]


def test_a_source_beyond_the_limit_is_stale() -> None:
    r = build(bars(BTC, MONDAY - 3 * timedelta(days=1), MONDAY))
    r.play(MONDAY, MONDAY + 2 * H, behind(9 * H))
    assert [s for s, _ in states(r)] == [FeedState.STALE]
    delay = r.row().source_delay
    assert delay is not None
    assert delay >= 9 * H


def test_a_closed_market_is_never_stale() -> None:
    friday = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)
    monday = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    es = build(bars(ES, friday - 3 * timedelta(days=1), monday), ES)
    es.play(friday, monday, behind(LATE))  # the daily maintenance and the weekend
    assert es.transitions == []
    saturday = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)  # BTC's maintenance, 8 h behind
    btc = build(bars(BTC, saturday - 3 * timedelta(days=1), saturday + 12 * H))
    btc.play(saturday, saturday + 12 * H, behind(LATE))
    assert btc.transitions == []


def test_a_near_zero_delay_works_as_before() -> None:
    frozen = MONDAY + MIN  # where the 18:02 poll ends: no later poll brings anything
    r = build(bars(BTC, MONDAY - 2 * timedelta(days=1), MONDAY + 3 * H))
    r.play(MONDAY - H, frozen, behind(MIN))
    assert r.transitions == []
    r.play(frozen, frozen + H, lambda now: min(now - MIN, frozen))
    went_stale(r, frozen + 29 * MIN, frozen + 33 * MIN)


def test_switching_to_a_plan_without_delay() -> None:
    r = build(bars(BTC, MONDAY - 3 * timedelta(days=1), MONDAY + 4 * H))
    r.play(MONDAY - H, MONDAY, behind(LATE))
    r.play(MONDAY, MONDAY + H, behind(MIN))
    assert r.transitions == []
    delay = r.row().source_delay
    assert delay is not None
    assert delay < 2 * MIN
    frozen = MONDAY + H
    r.play(MONDAY + H, MONDAY + 2 * H, lambda now: min(now - MIN, frozen))
    went_stale(r, frozen + 29 * MIN, frozen + 33 * MIN)


# Products ----------------------------------------------------------------------------------------


def all_bars(start: datetime, end: datetime) -> pl.DataFrame:
    n = int((end - start) / MIN)
    symbols = {"BTC.v.0": BTC_ID, "MBT.v.0": MBT_ID, "ES.v.0": ES_ID}
    return pl.concat([cme_rows(s, start, n, iid=i) for s, i in symbols.items()])


def worker_of(
    store: MemoryCandleStore, client: FakeDatabento, products: list[str] | None
) -> CmeWorker:
    values = {} if products is None else {"data": {"cme_products": products}}
    cme = MemoryCmeStore(store)
    dispatcher = BarCloseDispatcher(store, settings=AnalysisSettings, run=lambda bar: None)
    health = SerialFeedHealth(FeedHealth(store, hours=calendar().hours_for, max_delay=LATE))
    return build_cme_worker(
        store,
        cme,
        AnalysisSettings.model_validate(values),
        client,
        dispatcher=dispatcher,
        health=health,
        clock=lambda: MONDAY,
    )


def lane_keys(worker: CmeWorker) -> set[str]:
    return set(worker.dispatcher.lanes)


def test_an_inactive_product_does_nothing() -> None:
    store = MemoryCandleStore(INSTRUMENTS_P)
    client = FakeDatabento(all_bars(MONDAY - LATE - 2 * H, MONDAY), definitions())
    client.available = MONDAY - LATE
    worker = worker_of(store, client, None)
    worker.poll_all(MONDAY + 2 * MIN)
    symbols = {s for r in client.fetched() for s in r.symbols if "." in s}
    assert symbols == {"BTC.v.0", "BTC.v.1", "MBT.v.0"}
    es = next(i for i in store.instruments() if i.key == ES.key)
    assert es.id not in store.feed_states()
    assert lane_keys(worker) == {BTC.key}
    assert all(e["ref_id"] != ES.key for e in store.events)


def test_switching_a_product_on_and_off() -> None:
    store = MemoryCandleStore(INSTRUMENTS_P)
    client = FakeDatabento(all_bars(MONDAY - LATE - 2 * H, MONDAY), definitions())
    client.available = MONDAY - LATE
    worker = worker_of(store, client, ["BTC", "ES"])
    worker.poll_all(MONDAY + 2 * MIN)
    es = next(i for i in store.instruments() if i.key == ES.key)
    assert es.id in store.feed_states()
    assert lane_keys(worker) == {BTC.key, ES.key}
    on = AnalysisSettings.model_validate({"data": {"cme_products": ["BTC", "ES"]}})
    assert forget_inactive_feeds(store, on) == 0
    assert forget_inactive_feeds(store, AnalysisSettings()) == 1
    assert es.id not in store.feed_states()
    assert store.latest_bar(es.id, Timeframe.M1) is not None
    assert store.events == []


# Alerts ------------------------------------------------------------------------------------------


def alert_world() -> tuple[MemoryAlertStore, AlertEngine]:
    store = MemoryAlertStore()
    for user in (TRADER_ID, ADMIN_ID):
        store.link(user)
    cme_btc = next(i for i in INSTRUMENTS_P if i.key == BTC.key)
    store.follows[cme_btc.id] = {TRADER_ID}
    engine = AlertEngine(
        store,
        plans=lambda user, plan_id: None,
        scenarios=NoScenarios(),
        instruments=lambda: list(INSTRUMENTS_P),
        settings=AnalysisSettings,
        web_url=WEB,
    )
    return store, engine


def test_a_gap_filled_eight_hours_ago_is_alerted_once() -> None:
    filled_at = datetime(2026, 12, 21, 12, 30, tzinfo=UTC)
    formed_at = filled_at - timedelta(hours=2)
    start = formed_at - timedelta(days=1)
    n = int((filled_at + 30 * H - start) / MIN)
    frame = cme_rows("BTC.v.0", start, n, iid=BTC_ID, price=95000.0)
    # Price falls into the gap below at 12:30 and stays there.
    frame = frame.with_columns(
        pl.when(pl.col("ts_open") >= filled_at)
        .then(pl.col(c) - 700.0)
        .otherwise(pl.col(c))
        .alias(c)
        for c in ("o", "h", "l", "c")
    )
    r = build(frame)
    fills = MemoryFillStore()
    fills.add_session_gap(
        r.instrument, formed_at, zone_low=94_500.0, zone_high=94_900.0, contract="BTCZ2026"
    )
    job = GapFillJob(FillTracker(fills, StoreMinutes(r.store), r.store), r.store.instruments())
    alerts, engine = alert_world()
    seen = 0

    def after_poll(now: datetime, report: object) -> None:
        job.after_poll([report], now)  # type: ignore[list-item]

    now = filled_at + LATE - H
    end = now + 26 * H
    while now < end:
        r.play(now, now + MIN, behind(LATE), after_poll)
        for event in fills.events[seen:]:
            seen += 1
            alerts.events.append(FeedEvent(seen, now, EventType.GAP, event["ref_id"], None, event))
        engine.run(now)
        now += MIN
    filled = [a for a in alerts.rows if a.draft.type is AlertType.GAP_FILLED]
    assert [(a.draft.user_id, a.status) for a in filled] == [(TRADER_ID, AlertStatus.PENDING)]
    assert "Filled 12:31 UTC, found about 8 h later" in filled[0].draft.message  # the bar's close
    assert r.transitions == []  # the feed was never stale, so nothing pauses the alert


def test_an_old_gap_found_by_a_backfill_is_not_alerted() -> None:
    alerts, engine = alert_world()
    old = (MONDAY - 3 * timedelta(days=1)).isoformat()
    payload = {"action": "filled", "instrument": BTC.key, "tier": "primary", "filled_at": old}
    alerts.events.append(FeedEvent(1, MONDAY, EventType.GAP, "3", None, payload))
    assert engine.run(MONDAY).skipped_old == 1
    assert alerts.rows == []
