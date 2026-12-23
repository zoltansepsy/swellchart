from __future__ import annotations

from datetime import UTC, datetime, timedelta

from swellchart.data.frame import Instrument
from swellchart.data.health import (
    FeedHealth,
    FeedTransition,
    delay_text,
    health_payload,
    is_stale,
)
from swellchart.data.hours import ALWAYS_OPEN, TradingHours, trading_hours_for
from swellchart.domain import FeedState, InstrumentKind
from tests.data_fakes import BINANCE, CME_BTC, CME_ES, MemoryCandleStore, ins
from tests.session_fakes import CME_ES_P, calendar

MIN = timedelta(minutes=1)
CLOSE = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)


def test_is_stale_boundaries() -> None:
    assert not is_stale(CLOSE, CLOSE + 2 * MIN, MIN, ALWAYS_OPEN)
    assert is_stale(CLOSE, CLOSE + 2 * MIN + timedelta(seconds=1), MIN, ALWAYS_OPEN)
    assert not is_stale(CLOSE, CLOSE + 2 * MIN, MIN, ALWAYS_OPEN, after_bars=2.0)
    assert is_stale(CLOSE, CLOSE + 2 * MIN, MIN, ALWAYS_OPEN, after_bars=1.5)


class WeekendClosed:
    """Closed from Saturday 2026-12-19 00:00 to Monday 2026-12-21 00:00 UTC."""

    closed_from = datetime(2026, 12, 19, tzinfo=UTC)
    closed_to = datetime(2026, 12, 21, tzinfo=UTC)

    def is_open(self, ts: datetime) -> bool:
        return not (self.closed_from <= ts < self.closed_to)

    def trading_time_between(self, start: datetime, end: datetime) -> timedelta:
        total = max(end - start, timedelta(0))
        overlap = min(end, self.closed_to) - max(start, self.closed_from)
        return total - max(overlap, timedelta(0))


def test_a_closed_market_does_not_make_a_feed_stale() -> None:
    hours = WeekendClosed()
    friday_close = datetime(2026, 12, 18, 23, 59, tzinfo=UTC)
    assert not is_stale(friday_close, datetime(2026, 12, 20, 12, tzinfo=UTC), MIN, hours)
    reopen = datetime(2026, 12, 21, tzinfo=UTC)
    assert not is_stale(friday_close, reopen + MIN, MIN, hours)
    assert is_stale(friday_close, reopen + 2 * MIN + timedelta(seconds=2), MIN, hours)


def make() -> tuple[FeedHealth, MemoryCandleStore]:
    store = MemoryCandleStore()
    return FeedHealth(store), store


def test_a_feed_goes_stale_once_and_recovers_on_a_new_bar() -> None:
    health, store = make()
    assert health.record(BINANCE, CLOSE, MIN, CLOSE) is None
    assert health.check(CLOSE + MIN) == []

    stale_at = CLOSE + 3 * MIN
    transitions = health.check(stale_at)
    assert transitions == [FeedTransition(BINANCE.key, FeedState.STALE, stale_at, CLOSE)]
    assert health.check(stale_at + MIN) == []
    assert len(store.events) == 1

    event = store.events[0]
    assert event["type"] == "health"
    assert event["ref_id"] == BINANCE.key
    assert event["user_id"] is None
    assert event["payload"] == health_payload(transitions[0])
    assert event["payload"] == {
        "kind": "feed",
        "instrument": BINANCE.key,
        "status": "stale",
        "last_bar_close": CLOSE.isoformat(),
        "since": stale_at.isoformat(),
        "delay_seconds": None,
    }

    back = stale_at + 2 * MIN
    recovered = health.record(BINANCE, CLOSE + 5 * MIN, MIN, back)
    assert recovered is not None
    assert recovered.status is FeedState.LIVE
    assert recovered.last_bar_close == CLOSE + 5 * MIN
    assert [e["payload"]["status"] for e in store.events] == ["stale", "live"]
    assert store.feeds[BINANCE.id].status_since == back


def test_a_stale_feed_does_not_recover_by_waiting() -> None:
    health, store = make()
    health.record(BINANCE, CLOSE, MIN, CLOSE)
    health.check(CLOSE + 10 * MIN)
    assert health.check(CLOSE + 20 * MIN) == []
    assert store.feeds[BINANCE.id].status is FeedState.STALE


def test_feeds_with_unknown_hours_are_skipped() -> None:
    health, store = make()
    health.record(CME_ES, CLOSE, 15 * MIN, CLOSE)
    assert health.check(CLOSE + 24 * timedelta(hours=1)) == []
    assert store.events == []


def test_hours_can_be_injected() -> None:
    store = MemoryCandleStore()
    seen: list[Instrument] = []

    def hours(inst: Instrument) -> TradingHours | None:
        seen.append(inst)
        return ALWAYS_OPEN

    health = FeedHealth(store, hours=hours, after_bars=1.0)
    health.record(CME_ES, CLOSE, 15 * MIN, CLOSE)
    assert health.check(CLOSE + 16 * MIN)[0].status is FeedState.STALE
    assert seen == [CME_ES]


def test_a_feed_row_of_an_unknown_instrument_is_ignored() -> None:
    health, store = make()
    store.record_bar(999, CLOSE, MIN, CLOSE)
    assert health.check(CLOSE + timedelta(hours=1)) == []


def test_trading_hours_for() -> None:
    assert trading_hours_for(BINANCE) is ALWAYS_OPEN
    assert trading_hours_for(ins(9, "X@v-perp", InstrumentKind.PERP)) is ALWAYS_OPEN
    assert trading_hours_for(CME_ES) is None
    with_profile = Instrument(7, "ES@cme-continuous", "ES", "cme", InstrumentKind.CONTINUOUS,
                              0.25, 50, "cme_equity", True)  # fmt: skip
    assert trading_hours_for(with_profile) is None  # a calendar supplies profiled hours


def test_cme_feed_with_session_hours() -> None:
    store = MemoryCandleStore([CME_ES_P])
    health = FeedHealth(store, after_bars=2, hours=calendar().hours_for)
    close = datetime(2026, 12, 18, 22, 0, tzinfo=UTC)  # Friday, the minute the weekend starts
    health.record(CME_ES_P, close, timedelta(minutes=15), close)
    assert health.check(datetime(2026, 12, 20, 23, 20, tzinfo=UTC)) == []  # 20 min of trading
    health.record(CME_ES_P, close, timedelta(minutes=15), close)
    assert [t.status for t in health.check(datetime(2026, 12, 20, 23, 31, tzinfo=UTC))] == [
        FeedState.STALE
    ]
    health2 = FeedHealth(MemoryCandleStore([CME_ES_P]), after_bars=2, hours=calendar().hours_for)
    health2.record(CME_ES_P, close, timedelta(minutes=15), close)
    assert health2.check(datetime(2026, 12, 19, 12, 0, tzinfo=UTC)) == []


def test_an_old_catch_up_bar_does_not_make_a_stale_feed_live_and_flap() -> None:
    health, store = make()
    health.record(BINANCE, CLOSE, MIN, CLOSE)
    health.check(CLOSE + 3 * MIN)
    late = CLOSE + timedelta(hours=3)
    # A catch-up page ending half an hour after the last bar: still hours behind.
    assert health.record(BINANCE, CLOSE + 30 * MIN, MIN, late) is None
    assert health.check(late + timedelta(seconds=30)) == []
    assert [e["payload"]["status"] for e in store.events] == ["stale"]
    # The page that reaches the present makes it live.
    recovered = health.record(BINANCE, late, MIN, late + MIN)
    assert recovered is not None
    assert recovered.status is FeedState.LIVE
    assert [e["payload"]["status"] for e in store.events] == ["stale", "live"]


LATE = timedelta(hours=8)


def test_is_stale_counts_from_the_end_of_the_source() -> None:
    assert not is_stale(CLOSE, CLOSE + LATE + 2 * MIN, MIN, ALWAYS_OPEN, delay=LATE)
    assert is_stale(CLOSE, CLOSE + LATE + 3 * MIN, MIN, ALWAYS_OPEN, delay=LATE)


def test_the_stored_delay_is_capped_at_max_delay() -> None:
    store = MemoryCandleStore()
    health = FeedHealth(store, max_delay=LATE)
    health.record(BINANCE, CLOSE, MIN, CLOSE + LATE, source_delay=LATE + timedelta(hours=1))
    assert health.check(CLOSE + LATE + MIN) == []
    (stale,) = health.check(CLOSE + LATE + 3 * MIN)
    assert stale.source_delay == LATE + timedelta(hours=1)
    assert health_payload(stale)["delay_seconds"] == 9 * 3600


def test_a_health_without_max_delay_ignores_a_stored_delay() -> None:
    health, _ = make()
    health.record(BINANCE, CLOSE, MIN, CLOSE, source_delay=LATE)
    (stale,) = health.check(CLOSE + 3 * MIN)
    assert health_payload(stale)["delay_seconds"] == 28800


def test_delay_text() -> None:
    assert delay_text(None) is None
    assert delay_text(timedelta(minutes=59)) is None
    assert delay_text(timedelta(hours=1)) == "about 1 h"
    assert delay_text(timedelta(hours=7, minutes=40)) == "about 8 h"


def test_forget_feeds() -> None:
    health, store = make()
    health.record(BINANCE, CLOSE, MIN, CLOSE)
    assert store.forget_feeds([]) == 0
    assert store.forget_feeds([BINANCE.id, 999]) == 1
    assert store.feeds == {}


def test_the_check_leaves_an_ignored_feed_alone() -> None:
    store = MemoryCandleStore()
    store.record_bar(CME_BTC.id, CLOSE, timedelta(minutes=15), CLOSE)
    later = CLOSE + timedelta(days=30)

    def hours(instrument: Instrument) -> TradingHours:
        return ALWAYS_OPEN

    assert FeedHealth(store, hours=hours, ignored={CME_BTC.key}).check(later) == []
    assert [t.status for t in FeedHealth(store, hours=hours).check(later)] == [FeedState.STALE]
