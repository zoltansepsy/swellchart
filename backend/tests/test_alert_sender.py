"""Delivery: quiet hours, stale feeds, batching, retries and rate limits."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from swellchart.alerts.model import AlertDraft
from swellchart.alerts.ratelimit import RateLimiter
from swellchart.alerts.sender import AlertSender
from swellchart.alerts.telegram import ErrorKind, TelegramError
from swellchart.domain import AlertReason, AlertStatus, AlertType
from tests.alert_fakes import NOW, FakeTelegram, MemoryAlertStore
from tests.conftest import ADMIN_ID, TRADER_ID

CHAT = TRADER_ID.int % 100_000


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def setup() -> tuple[MemoryAlertStore, FakeTelegram, AlertSender]:
    store = MemoryAlertStore()
    store.link(TRADER_ID)
    telegram = FakeTelegram()
    clock = FakeClock()
    limiter = RateLimiter(clock=clock.time, sleep=clock.sleep)
    return store, telegram, AlertSender(store, telegram, limiter)


def queue(
    store: MemoryAlertStore,
    key: str = "k",
    *,
    user: UUID = TRADER_ID,
    at: datetime = NOW,
    deliver_after: datetime | None = None,
    message: str | None = None,
    feeds: tuple[int, ...] = (),
) -> None:
    store.commit_events(
        [len(store.done) + 1],
        [
            AlertDraft(
                user,
                AlertType.GAP_FILLED,
                key,
                timedelta(minutes=30),
                f"summary {key}",
                message or f"<b>{key}</b>",
                None,
                None,
                len(store.done) + 1,
                feeds,
                deliver_after or at,
                deliver_after is not None,
            )
        ],
        at,
    )


def states(store: MemoryAlertStore) -> list[tuple[AlertStatus, AlertReason | None]]:
    return [(r.status, r.reason) for r in store.rows]


def error(kind: ErrorKind, retry_after: float | None = None) -> TelegramError:
    return TelegramError(kind, "no", retry_after=retry_after)


def test_due_alerts_are_sent_and_held_ones_wait() -> None:
    store, telegram, sender = setup()
    queue(store)
    queue(store, "later", deliver_after=NOW + timedelta(hours=1))
    assert sender.run(NOW).sent == 1
    assert telegram.sent == [(CHAT, "<b>k</b>")]
    assert sender.run(NOW + timedelta(minutes=59)).sent == 0
    assert sender.run(NOW + timedelta(hours=1)).sent == 1
    [first, second] = [w for w in store.written]
    assert first[0] == TRADER_ID
    assert first[2]["kind"] == "sent"
    assert first[2]["summary"] == "Sent to Telegram: summary k"
    assert second[2]["count"] == 1


def test_several_due_alerts_go_in_one_message_and_late_ones_show_their_time() -> None:
    store, telegram, sender = setup()
    store.settings[TRADER_ID] = {"alerts": {"timezone": "Europe/Budapest"}}
    queue(store, "a", at=NOW)
    queue(store, "b", at=NOW + timedelta(minutes=1))
    sender.run(NOW + timedelta(minutes=3, seconds=30))
    [(_, text)] = telegram.sent
    assert text == "14:05 CET\n<b>a</b>\n\n14:06 CET\n<b>b</b>"


def test_a_long_batch_is_split_at_alert_boundaries() -> None:
    store, telegram, sender = setup()
    for key in "abc":
        queue(store, key, message=key * 2000)
    sender.run(NOW)
    assert [len(t) for _, t in telegram.sent] == [4002, 2000]
    assert [r.status for r in store.rows] == [AlertStatus.SENT] * 3


def test_an_over_long_alert_is_cut_to_its_summary() -> None:
    store, telegram, sender = setup()
    queue(store, "a", message="x" * 5000)
    sender.run(NOW)
    assert telegram.sent == [(CHAT, "summary a")]


def test_a_stale_feed_pauses_until_live_and_expires_after_six_hours() -> None:
    store, telegram, sender = setup()
    store.stale = {9}
    queue(store, "a", feeds=(9,))
    assert sender.run(NOW).sent == 0
    store.stale = set()
    assert sender.run(NOW + timedelta(hours=1)).sent == 1
    queue(store, "b", at=NOW + timedelta(hours=2), feeds=(9,))
    store.stale = {9}
    sender.run(NOW + timedelta(hours=8, minutes=1))
    assert states(store)[-1] == (AlertStatus.EXPIRED, AlertReason.FEED_STALE)
    assert len(telegram.sent) == 1


def test_a_429_waits_as_told() -> None:
    store, telegram, sender = setup()
    queue(store)
    telegram.failures.append(error("retry_after", 30))
    assert sender.run(NOW).retried == 1
    assert states(store) == [(AlertStatus.PENDING, AlertReason.RETRY)]
    assert store.rows[0].deliver_after == NOW + timedelta(seconds=30)
    assert sender.run(NOW + timedelta(seconds=29)).sent == 0
    assert sender.run(NOW + timedelta(seconds=30)).sent == 1


def test_network_errors_back_off_then_fail() -> None:
    store, telegram, sender = setup()
    queue(store)
    at = NOW
    delays = []
    for _ in range(6):
        telegram.failures.append(error("transient"))
        sender.run(at)
        if store.rows[0].status is AlertStatus.PENDING:
            delays.append(int((store.rows[0].deliver_after - at).total_seconds()))
            at = store.rows[0].deliver_after
    assert delays == [10, 30, 120, 600, 1800]
    assert states(store) == [(AlertStatus.FAILED, AlertReason.TOO_MANY_ATTEMPTS)]
    assert store.written[-1][2]["kind"] == "failed"


def test_a_blocked_chat_is_marked_and_nothing_more_is_tried() -> None:
    store, telegram, sender = setup()
    for key in "abc":
        queue(store, key, message=key * 3000)
    telegram.failures.append(error("forbidden"))
    assert sender.run(NOW).failed == 3
    assert telegram.sent == []
    assert states(store) == [(AlertStatus.FAILED, AlertReason.CHAT_BLOCKED)] * 3
    assert store.links[TRADER_ID].link.blocked_at == NOW
    assert store.written[-1][2]["kind"] == "telegram_blocked"
    queue(store, "d")
    sender.run(NOW)
    assert states(store)[-1] == (AlertStatus.FAILED, AlertReason.CHAT_BLOCKED)


def test_a_bad_request_is_rejected() -> None:
    store, telegram, sender = setup()
    queue(store)
    telegram.failures.append(error("bad_request"))
    sender.run(NOW)
    assert states(store) == [(AlertStatus.FAILED, AlertReason.REJECTED)]


def test_a_bad_token_counts_no_attempt_and_stops_the_run() -> None:
    store, telegram, sender = setup()
    store.link(ADMIN_ID)
    queue(store)
    queue(store, user=ADMIN_ID)
    telegram.failures.append(error("unauthorized"))
    sender.run(NOW)
    assert telegram.sent == []
    assert [(r.status, r.attempts) for r in store.rows] == [(AlertStatus.PENDING, 0)] * 2


def test_a_claim_left_by_a_crash_is_sent_again() -> None:
    store, telegram, sender = setup()
    queue(store)
    store.claim_due(NOW, 10)  # the worker died here
    assert sender.run(NOW + timedelta(minutes=1)).sent == 0
    assert sender.run(NOW + timedelta(minutes=2, seconds=1)).sent == 1
    assert len(telegram.sent) == 1


def test_one_message_a_second_per_chat_and_25_a_second_overall() -> None:
    clock = FakeClock()
    limiter = RateLimiter(clock=clock.time, sleep=clock.sleep)
    limiter.wait(1)
    limiter.wait(1)
    assert clock.slept == [1.0]
    clock = FakeClock()
    limiter = RateLimiter(clock=clock.time, sleep=clock.sleep)
    for chat in range(25):
        limiter.wait(chat)
    assert clock.slept == []
    limiter.wait(99)
    assert clock.slept == [1.0]
    limiter.back_off(5, 10)
    limiter.wait(5)
    assert clock.slept[-1] == 10
