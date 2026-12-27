from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

import polars as pl
import pytest

from swellchart.data.exchanges import FeedError, FeedUnavailable, source_for
from swellchart.data.frame import Candle, Instrument
from swellchart.data.health import FeedHealth
from swellchart.data.live import CryptoFeed, SerialFeedHealth
from swellchart.data.service import CandleService
from swellchart.domain import FeedState, Timeframe
from swellchart.env import Env
from swellchart.pipeline import BarClose
from swellchart.settings import AnalysisSettings
from swellchart.worker.dispatch import BarCloseDispatcher
from tests.crypto_fakes import FakeExchange
from tests.data_fakes import BINANCE, BYBIT, T0, MemoryCandleStore, flat_bars, minute_bars

MIN = timedelta(minutes=1)
NOW = T0 + timedelta(minutes=15, seconds=5)  # 10:15:05
SETTLE = timedelta(seconds=10)


@dataclass
class Rig:
    store: MemoryCandleStore
    health: SerialFeedHealth
    dispatcher: BarCloseDispatcher
    runs: list[tuple[str, Timeframe, float]]
    feeds: dict[str, CryptoFeed]
    exchanges: dict[str, FakeExchange]

    def poll(self, key: str, now: datetime = NOW) -> None:
        self.feeds[key].poll(now)

    def run_lane(self, key: str, now: datetime) -> list[BarClose]:
        return self.dispatcher.run_due(key, now)


def build(
    bars: dict[str, pl.DataFrame],
    *,
    page_limit: int = 1000,
    clock_now: datetime = NOW,
    settings: AnalysisSettings | None = None,
    clock: Callable[[], datetime] | None = None,
    sleep: Callable[[float], None] = lambda _: None,
) -> Rig:
    store = MemoryCandleStore()
    settings = settings or AnalysisSettings()
    service = CandleService(store, settings.data)
    health = SerialFeedHealth(FeedHealth(store))
    runs: list[tuple[str, Timeframe, float]] = []
    by_key = {BINANCE.key: BINANCE, BYBIT.key: BYBIT}

    def run(bar: BarClose) -> None:
        inst = by_key[bar.instrument]
        frame = store.frame(inst, bar.timeframe).filter(
            pl.col("ts_open") == bar.as_of - {Timeframe.M15: 15 * MIN}.get(bar.timeframe, 60 * MIN)
        )
        runs.append((bar.instrument, bar.timeframe, frame["h"][0] if not frame.is_empty() else -1))

    dispatcher = BarCloseDispatcher(store, settings=AnalysisSettings, run=run, settle=SETTLE)
    feeds: dict[str, CryptoFeed] = {}
    exchanges: dict[str, FakeExchange] = {}
    for inst in (BINANCE, BYBIT):
        source = replace(source_for(inst.key), page_limit=page_limit)
        ex = FakeExchange(bars[inst.key], venue=source.venue)
        exchanges[inst.key] = ex
        dispatcher.add_lane(inst.key)
        feeds[inst.key] = CryptoFeed(
            source,
            inst,
            ex,
            service,
            store,
            health,
            dispatcher,
            settings.data,
            clock=clock or (lambda: clock_now),
            sleep=sleep,
        )
    return Rig(store, health, dispatcher, runs, feeds, exchanges)


def flat(start: datetime, n: int) -> pl.DataFrame:
    return flat_bars(start, n)


def both(start: datetime, n: int) -> dict[str, pl.DataFrame]:
    return {BINANCE.key: flat(start, n), BYBIT.key: flat(start, n)}


def test_first_poll_with_an_empty_store(caplog: pytest.LogCaptureFixture) -> None:
    rig = build(both(T0 - timedelta(hours=2), 240))
    with caplog.at_level("WARNING"):
        report = rig.feeds[BINANCE.key].poll(NOW)
    assert report.since == T0 - 45 * MIN
    ex = rig.exchanges[BINANCE.key]
    assert ex.requests[0][1] == NOW.replace(second=0) - timedelta(hours=1)
    frame = rig.store.frame(BINANCE, Timeframe.M1)
    assert frame["ts_open"].max() == T0 + 14 * MIN  # 10:15 is still forming
    assert "swellchart-data backfill BTCUSDT@binance-spot" in caplog.text
    pending = rig.dispatcher.pending(BINANCE.key)
    assert [tf for tf, _ in pending] == [Timeframe.H1, Timeframe.M15]
    assert pending[1][1].start == T0


def test_next_poll_overlaps_and_closes_nothing_twice() -> None:
    rig = build(both(T0 - timedelta(hours=2), 240))
    rig.poll(BINANCE.key)
    ex = rig.exchanges[BINANCE.key]
    report = rig.feeds[BINANCE.key].poll(NOW + MIN)
    assert ex.requests[-1][1] == T0 + 13 * MIN
    assert report.stored == 1
    assert report.closed == 0
    assert rig.store.frame(BINANCE, Timeframe.M1)["ts_open"].max() == T0 + 15 * MIN


def test_catch_up_stores_every_minute_in_pages() -> None:
    rig = build(both(T0 - timedelta(hours=6), 600), page_limit=50)
    rig.store.upsert(BINANCE.id, Timeframe.M1, flat(T0 - timedelta(hours=3), 5))
    rig.poll(BINANCE.key)
    ex = rig.exchanges[BINANCE.key]
    assert len(ex.requests) > 3
    frame = rig.store.frame(BINANCE, Timeframe.M1)
    first_new = T0 - timedelta(hours=3) + 3 * MIN  # the overlap starts 2 minutes before it
    tail = frame.filter(pl.col("ts_open") >= first_new)
    assert tail["ts_open"].to_list() == [
        first_new + i * MIN for i in range(int((T0 + 15 * MIN - first_new) / MIN))
    ]


def test_stale_and_live_events() -> None:
    data = both(T0 - timedelta(hours=2), 240)
    rig = build(data)
    ex = rig.exchanges[BINANCE.key]
    ex.bars = ex.bars.filter(pl.col("ts_open") < T0 + 15 * MIN)  # nothing newer than 10:14
    feed = rig.feeds[BINANCE.key]
    feed.poll(NOW)
    feed.poll(NOW + MIN)
    feed.poll(NOW + 2 * MIN)
    assert rig.store.events == []
    assert [t.status for t in rig.health.check(T0 + 17 * MIN + timedelta(seconds=40))] == [
        FeedState.STALE
    ]
    # An overlap minute that changed is stored again but does not revive the feed.
    changed = ex.bars.with_columns(
        pl.when(pl.col("ts_open") == T0 + 14 * MIN).then(5.0).otherwise(pl.col("v")).alias("v")
    )
    ex.bars = changed
    report = feed.poll(NOW + 3 * MIN)
    assert report.stored == 1
    assert report.transition is None
    assert rig.store.feeds[BINANCE.id].status is FeedState.STALE
    # New bars flip it back.
    ex.add(flat(T0 + 15 * MIN, 30))
    report = feed.poll(NOW + 4 * MIN)
    assert report.transition is not None
    assert report.transition.status is FeedState.LIVE
    assert [e["payload"]["status"] for e in rig.store.events] == ["stale", "live"]
    assert rig.store.events[0]["payload"]["kind"] == "feed"


def test_a_late_minute_is_filled_by_one_refetch() -> None:
    rig = build(both(T0 - timedelta(hours=2), 240))
    ex = rig.exchanges[BINANCE.key]
    ex.hidden_once = {T0 + 7 * MIN}
    rig.poll(BINANCE.key)
    assert (T0 + 7 * MIN) not in rig.store.frame(BINANCE, Timeframe.M1)["ts_open"].to_list()
    before = len(ex.requests)
    assert rig.feeds[BINANCE.key].repair(NOW) == []
    assert len(ex.requests) == before + 1
    assert (T0 + 7 * MIN) in rig.store.frame(BINANCE, Timeframe.M1)["ts_open"].to_list()
    assert not rig.store.holes.get(BINANCE.id)


def test_a_minute_the_exchange_never_has_is_recorded_once() -> None:
    data = both(T0 - timedelta(hours=2), 240)
    data[BINANCE.key] = data[BINANCE.key].filter(pl.col("ts_open") != T0 + 7 * MIN)
    rig = build(data)
    rig.poll(BINANCE.key)
    ex = rig.exchanges[BINANCE.key]
    before = len(ex.requests)
    holes = rig.feeds[BINANCE.key].repair(NOW)
    assert len(ex.requests) == before + 1
    assert [(h.start, h.end) for h in holes] == [(T0 + 7 * MIN, T0 + 8 * MIN)]
    rig.feeds[BINANCE.key].repair(NOW)
    assert len(ex.requests) == before + 1
    # A bar that arrives later removes the hole.
    service = CandleService(rig.store, AnalysisSettings().data)
    service.ingest(BINANCE, flat(T0 + 7 * MIN, 1), now=NOW)
    assert not rig.store.holes[BINANCE.id]


def test_repair_checks_whole_minutes_when_the_window_starts_inside_the_stored_bars() -> None:
    # Production, 2026-12-22: with more history than the window, the window starts at the wall
    # clock's seconds. Every minute then looked missing, was fetched again and could not be saved.
    one_hour = AnalysisSettings.model_validate({"data": {"hole_check_hours": 1}})
    data = both(T0 - timedelta(hours=2), 240)
    data[BINANCE.key] = data[BINANCE.key].filter(pl.col("ts_open") != T0 + 7 * MIN)
    rig = build(data, settings=one_hour)
    CandleService(rig.store, one_hour.data).ingest(
        BINANCE, flat(T0 - timedelta(hours=2), 120), now=NOW
    )
    rig.poll(BINANCE.key)
    ex = rig.exchanges[BINANCE.key]
    before = len(ex.requests)
    holes = rig.feeds[BINANCE.key].repair(NOW + timedelta(seconds=20, microseconds=1754))
    assert [(h.start, h.end) for h in holes] == [(T0 + 7 * MIN, T0 + 8 * MIN)]
    assert rig.store.holes[BINANCE.id] == {T0 + 7 * MIN}
    assert len(ex.requests) == before + 1


def test_a_range_that_fails_does_not_keep_the_repaired_bars_from_the_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = build(both(T0 - timedelta(hours=2), 240))
    ex = rig.exchanges[BINANCE.key]
    ex.hidden_once = {T0 + 2 * MIN, T0 + 7 * MIN}
    rig.poll(BINANCE.key)
    rig.run_lane(BINANCE.key, NOW + 60 * MIN)
    feed = rig.feeds[BINANCE.key]
    refetch = feed.refetch

    def fails_first(instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        if start == T0 + 2 * MIN:
            raise FeedUnavailable("svc error")
        return refetch(instrument, start, end)

    monkeypatch.setattr(feed, "refetch", fails_first)
    with pytest.raises(FeedUnavailable, match="svc error"):
        feed.repair(NOW)
    stored = rig.store.frame(BINANCE, Timeframe.M1)["ts_open"].to_list()
    assert T0 + 7 * MIN in stored
    assert T0 + 2 * MIN not in stored
    assert not rig.store.holes.get(BINANCE.id)
    assert [b.as_of for b in rig.run_lane(BINANCE.key, NOW + 60 * MIN)][:1] == [T0 + 15 * MIN]


def test_repair_logs_every_failed_range_and_raises_the_permanent_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    rig = build(both(T0 - timedelta(hours=2), 240))
    rig.exchanges[BINANCE.key].hidden_once = {T0 + 2 * MIN, T0 + 4 * MIN, T0 + 7 * MIN}
    rig.poll(BINANCE.key)
    feed = rig.feeds[BINANCE.key]

    def refetch(instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        if start == T0 + 2 * MIN:
            raise FeedUnavailable("busy")
        if start == T0 + 4 * MIN:
            raise FeedError("bad symbol")
        raise FeedError("bad request")

    monkeypatch.setattr(feed, "refetch", refetch)
    caplog.clear()
    with caplog.at_level("WARNING"), pytest.raises(FeedError, match="bad symbol"):
        feed.repair(NOW)
    logged = [(r.levelname, r.getMessage().rsplit(": ", 1)[1]) for r in caplog.records]
    assert logged == [("WARNING", "busy"), ("ERROR", "bad symbol"), ("ERROR", "bad request")]


def test_a_repair_that_gave_up_starts_the_next_one_after_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = build(both(T0 - timedelta(hours=2), 240))
    rig.exchanges[BINANCE.key].hidden_once = {T0 + m * MIN for m in (2, 4, 6, 9)}
    rig.poll(BINANCE.key)
    feed = rig.feeds[BINANCE.key]
    refetch = feed.refetch
    asked: list[int] = []

    def old_ones_fail(instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        asked.append((start - T0) // MIN)
        if start < T0 + 9 * MIN:
            raise FeedUnavailable("svc error")
        return refetch(instrument, start, end)

    monkeypatch.setattr(feed, "refetch", old_ones_fail)
    with pytest.raises(FeedUnavailable):
        feed.repair(NOW)
    assert asked == [2, 4, 6]
    asked.clear()
    with pytest.raises(FeedUnavailable):
        feed.repair(NOW)
    assert asked == [9, 2, 4, 6]
    assert T0 + 9 * MIN in rig.store.frame(BINANCE, Timeframe.M1)["ts_open"].to_list()


def _spike_rig(bybit_spike: bool) -> Rig:
    start = T0 - timedelta(minutes=30)
    binance = minute_bars(start, [(100, 100.5, 99.5, 100)] * 120)
    bybit = binance
    wick = (100, 115, 100, 100)
    rows = [(100, 100.5, 99.5, 100)] * 120
    rows[37] = wick  # 10:07
    binance = minute_bars(start, rows)
    if bybit_spike:
        bybit = minute_bars(start, rows)
    return build({BINANCE.key: binance, BYBIT.key: bybit})


@pytest.mark.parametrize("order", [(BINANCE.key, BYBIT.key), (BYBIT.key, BINANCE.key)])
def test_cross_venue_spike_is_flagged_in_either_order(order: tuple[str, str]) -> None:
    rig = _spike_rig(bybit_spike=False)
    for key in order:
        rig.poll(key)
    bar = rig.store.frame(BINANCE, Timeframe.M1).filter(pl.col("ts_open") == T0 + 7 * MIN)
    assert bar["is_spike"][0] is True
    rig.run_lane(BINANCE.key, NOW + SETTLE)
    m15 = [r for r in rig.runs if r[0] == BINANCE.key and r[1] is Timeframe.M15]
    assert m15 == [(BINANCE.key, Timeframe.M15, 100.5)]


def test_a_confirmed_wick_is_kept() -> None:
    rig = _spike_rig(bybit_spike=True)
    rig.poll(BINANCE.key)
    rig.poll(BYBIT.key)
    bar = rig.store.frame(BINANCE, Timeframe.M1).filter(pl.col("ts_open") == T0 + 7 * MIN)
    assert bar["is_spike"][0] is False
    rig.run_lane(BINANCE.key, NOW + SETTLE)
    assert (BINANCE.key, Timeframe.M15, 115.0) in rig.runs


def test_new_defaults() -> None:
    data = AnalysisSettings().data
    assert (data.live_overlap_minutes, data.hole_check_hours, data.dispatch_settle_seconds) == (
        2,
        72,
        10.0,
    )
    assert Env(_env_file=None).binance_api_url is None


def test_a_revision_of_an_older_bar_is_dispatched_with_its_own_as_of() -> None:
    """Bybit's polls fail from 10:06 to 10:29: Binance's unconfirmed 10:07 wick is dispatched at
    the 10:15 close, then flagged once Bybit catches up. The revision of the 10:00 bar runs as of
    10:15, before the 10:30 close."""
    rig = _spike_rig(bybit_spike=False)
    bybit = rig.exchanges[BYBIT.key]
    bybit_bars = bybit.bars
    bybit.bars = bybit_bars.filter(pl.col("ts_open") < T0 + 6 * MIN)
    rig.poll(BINANCE.key)  # 10:15:05
    rig.poll(BYBIT.key)
    ran = rig.run_lane(BINANCE.key, NOW + SETTLE)
    assert [(b.timeframe, b.as_of) for b in ran if b.timeframe is Timeframe.M15] == [
        (Timeframe.M15, T0 + 15 * MIN)
    ]
    first = [r for r in rig.runs if r[0] == BINANCE.key and r[1] is Timeframe.M15]
    assert first == [(BINANCE.key, Timeframe.M15, 115.0)]
    rig.runs.clear()
    later = NOW + 15 * MIN  # 10:30:05
    rig.poll(BINANCE.key, later)
    bybit.bars = bybit_bars
    rig.poll(BYBIT.key, later)
    assert [
        (tf, b.end) for tf, b in rig.dispatcher.pending(BINANCE.key) if tf is Timeframe.M15
    ] == [
        (Timeframe.M15, T0 + 15 * MIN),
        (Timeframe.M15, T0 + 30 * MIN),
    ]
    ran = rig.run_lane(BINANCE.key, later + SETTLE)
    m15 = [b.as_of for b in ran if b.timeframe is Timeframe.M15]
    assert m15 == [T0 + 15 * MIN, T0 + 30 * MIN]
    revised = [r for r in rig.runs if r[0] == BINANCE.key and r[1] is Timeframe.M15]
    assert revised[0] == (BINANCE.key, Timeframe.M15, 100.5)


# A refused poll is tried again within its minute -------------------------------------------------


@dataclass
class Clock:
    now: datetime = NOW

    def __call__(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.now += timedelta(seconds=seconds)

    waits: list[float] = field(default_factory=list)


def retrying(failures: int) -> tuple[Rig, FakeExchange, Clock]:
    clock = Clock()
    rig = build(both(T0 - timedelta(hours=2), 240), clock=clock, sleep=clock.sleep)
    exchange = rig.exchanges[BYBIT.key]
    exchange.failures = failures
    return rig, exchange, clock


@pytest.mark.parametrize("failures", [1, 2])
def test_a_refused_poll_is_tried_again_after_a_spread_out_wait(failures: int) -> None:
    rig, exchange, clock = retrying(failures)
    report = rig.feeds[BYBIT.key].poll(NOW)
    assert report.newest_close == T0 + 15 * MIN
    assert exchange.calls == failures + 1
    for wait, (low, high) in zip(clock.waits, ((3, 6), (8, 14)), strict=False):
        assert low <= wait <= high
    assert len(clock.waits) == failures


@pytest.mark.parametrize("failures", [0, 2])
def test_each_try_reads_the_newest_bar_once(failures: int, monkeypatch: pytest.MonkeyPatch) -> None:
    rig, _, _ = retrying(failures)
    reads: list[int] = []
    latest = rig.store.latest_bar

    def counted(instrument_id: int, tf: Timeframe) -> Candle | None:
        reads.append(instrument_id)
        return latest(instrument_id, tf)

    monkeypatch.setattr(rig.store, "latest_bar", counted)
    rig.feeds[BYBIT.key].poll(NOW)
    assert len(reads) == failures + 1


def test_the_third_refusal_is_raised() -> None:
    rig, exchange, clock = retrying(3)
    with pytest.raises(FeedUnavailable):
        rig.feeds[BYBIT.key].poll(NOW)
    assert exchange.calls == 3
    assert len(clock.waits) == 2
    assert sum(clock.waits) <= 20


def test_a_second_refused_minute_is_tried_only_once() -> None:
    rig, exchange, clock = retrying(100)
    feed = rig.feeds[BYBIT.key]
    for minute, calls in ((0, 3), (1, 4), (2, 5)):
        clock.now = NOW + minute * MIN
        with pytest.raises(FeedUnavailable):
            feed.poll(clock.now)
        assert exchange.calls == calls
    assert len(clock.waits) == 2

    exchange.failures = 0
    clock.now = NOW + 3 * MIN
    feed.poll(clock.now)
    exchange.failures, before = 1, exchange.calls
    clock.now = NOW + 4 * MIN
    feed.poll(clock.now)  # a minute that worked allows retries again
    assert exchange.calls == before + 2


def test_no_try_starts_late_in_the_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    rig, exchange, clock = retrying(1)
    refuse = exchange.fetch_ohlcv

    def slow(symbol: str, tf: Timeframe, since: datetime, limit: int) -> pl.DataFrame:
        clock.now += timedelta(seconds=23)  # a request that timed out twice over
        return refuse(symbol, tf, since, limit)

    monkeypatch.setattr(exchange, "fetch_ohlcv", slow)
    with pytest.raises(FeedUnavailable):
        rig.feeds[BYBIT.key].poll(NOW)
    assert clock.waits == []


def test_a_permanent_error_is_not_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    rig, exchange, clock = retrying(0)
    calls: list[datetime] = []

    def broken(symbol: str, tf: Timeframe, since: datetime, limit: int) -> pl.DataFrame:
        calls.append(since)
        raise FeedError("bad symbol")

    monkeypatch.setattr(exchange, "fetch_ohlcv", broken)
    with pytest.raises(FeedError, match="bad symbol"):
        rig.feeds[BYBIT.key].poll(NOW)
    assert len(calls) == 1
    assert clock.waits == []


def test_a_retry_starts_from_the_newest_stored_bar_and_records_the_feed() -> None:
    clock = Clock()
    rig = build(both(T0 - timedelta(hours=6), 600), page_limit=50, clock=clock, sleep=clock.sleep)
    rig.store.upsert(BYBIT.id, Timeframe.M1, flat(T0 - timedelta(hours=1), 5))
    exchange = rig.exchanges[BYBIT.key]
    check = exchange._check

    def second_page_refused_once() -> None:
        exchange.failures = 1 if exchange.calls == 1 else 0
        check()

    exchange._check = second_page_refused_once  # type: ignore[method-assign]
    report = rig.feeds[BYBIT.key].poll(NOW)
    first, again = (request[1] for request in exchange.requests[:2])
    assert again > first + 40 * MIN  # the first page was stored and is not asked for again
    assert report.transition is None
    assert rig.store.feeds[BYBIT.id].last_bar_close == T0 + 15 * MIN


@pytest.mark.parametrize("beyond", [False, True], ids=["within the retention", "older than it"])
def test_how_far_back_a_poll_catches_up(beyond: bool, caplog: pytest.LogCaptureFixture) -> None:
    """A stored bar older than the 1m retention (a history loaded in stages) is not caught up
    from."""
    days = timedelta(days=AnalysisSettings().data.one_minute_days_in_postgres)
    close = NOW - days + (-MIN if beyond else MIN)
    last = close.replace(second=0) - MIN
    rig = build(both(T0 - timedelta(hours=2), 240))
    rig.store.upsert(BINANCE.id, Timeframe.M1, flat(last, 1))
    with caplog.at_level("WARNING"):
        report = rig.feeds[BINANCE.key].poll(NOW)
    hour_back = NOW.replace(second=0) - timedelta(hours=1)
    assert report.since == (hour_back if beyond else last - MIN)  # MIN: the overlap of two
    assert rig.exchanges[BINANCE.key].requests[0][1] == report.since
    assert ("`swellchart-data backfill BTCUSDT@binance-spot`" in caplog.text) is beyond
