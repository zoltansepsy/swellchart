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


def setup(
    clock: FakeClock | None = None,
) -> tuple[MemoryAlertStore, FakeTelegram, AlertSender]:
    store = MemoryAlertStore()
    store.link(TRADER_ID)
    telegram = FakeTelegram()
    clock = clock or FakeClock()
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
    clock = FakeClock()
    store, telegram, sender = setup(clock)
    queue(store)
    telegram.failures.append(error("retry_after", 30))
    assert sender.run(NOW).retried == 1
    assert states(store) == [(AlertStatus.PENDING, AlertReason.RETRY)]
    assert store.rows[0].deliver_after == NOW + timedelta(seconds=30)
    assert store.rows[0].attempts == 0  # Telegram's wait is not a failed attempt
    clock.now = 29
    assert sender.run(NOW + timedelta(seconds=29)).sent == 0
    clock.now = 30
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
    limiter.back_off(5, 600)
    assert limiter.backed_off(5) == 600
    assert not limiter.try_wait(5)
    clock.slept.clear()
    for chat in range(100, 130):
        limiter.wait(chat)
    assert sum(clock.slept) <= 2  # the back-off is not in the shared window


def test_a_rate_limited_chat_is_moved_and_holds_up_nobody() -> None:
    clock = FakeClock()
    store, telegram, sender = setup(clock)
    store.link(ADMIN_ID)
    queue(store, "a")
    telegram.failures.append(error("retry_after", 600))
    sender.run(NOW)
    clock.now = 5
    queue(store, "b", at=NOW + timedelta(seconds=5))  # arrives during the back-off
    queue(store, "c", user=ADMIN_ID, at=NOW + timedelta(seconds=5))
    assert sender.run(NOW + timedelta(seconds=5)).sent == 1
    assert telegram.sent == [(ADMIN_ID.int % 100_000, "<b>c</b>")]
    assert clock.slept == []
    a, b, _ = store.rows
    assert a.deliver_after == NOW + timedelta(seconds=600)
    assert (b.status, b.deliver_after, b.attempts) == (
        AlertStatus.PENDING,
        NOW + timedelta(seconds=600),
        0,
    )
    clock.now = 600
    assert sender.run(NOW + timedelta(seconds=600)).sent == 2


def test_a_second_429_in_another_chat_pauses_the_bot_without_sleeping() -> None:
    clock = FakeClock()
    store, telegram, sender = setup(clock)
    store.link(ADMIN_ID)
    third = UUID(int=77)
    store.link(third)
    for user in (TRADER_ID, ADMIN_ID, third):
        queue(store, user=user)
    telegram.failures.extend([error("retry_after", 30), error("retry_after", 30)])
    sender.run(NOW)
    assert telegram.sent == []
    assert clock.slept == []
    assert sorted(r.attempts for r in store.rows) == [0, 0, 0]
    assert sender.run(NOW + timedelta(seconds=1)).sent == 0  # paused: nothing is claimed
    assert all(r.status is AlertStatus.PENDING for r in store.rows)
    clock.now = 30
    assert sender.run(NOW + timedelta(seconds=30)).sent == 3


def test_a_chat_with_much_waiting_takes_turns_and_is_capped() -> None:
    clock = FakeClock()
    store, telegram, sender = setup(clock)
    store.link(ADMIN_ID)
    for n in range(10):
        queue(store, f"a{n}", message="x" * 3000)
    queue(store, "b", user=ADMIN_ID)
    sender.run(NOW)
    assert [chat for chat, _ in telegram.sent][:2].count(ADMIN_ID.int % 100_000) == 1
    assert len(telegram.sent) == 5
    assert sum(clock.slept) <= 3
    assert [r.attempts for r in store.rows].count(0) == 6  # given back, not tried
    sender.run(NOW + timedelta(seconds=5))
    sender.run(NOW + timedelta(seconds=10))
    assert all(r.status is AlertStatus.SENT for r in store.rows)


def test_a_rejected_joined_message_fails_only_the_bad_alert() -> None:
    store, telegram, sender = setup()
    for key in "abc":
        queue(store, key)
    # The joined message, then "a" alone goes, "b" alone is refused.
    refused = {"<b>a</b>\n\n<b>b</b>\n\n<b>c</b>", "<b>b</b>"}
    send = telegram.send_message

    def picky(chat_id: int, text: str) -> int:
        if text in refused:
            raise error("bad_request")
        return send(chat_id, text)

    telegram.send_message = picky  # type: ignore[method-assign]
    report = sender.run(NOW)
    assert (report.sent, report.failed) == (2, 1)
    assert [r.status for r in store.rows] == [
        AlertStatus.SENT,
        AlertStatus.FAILED,
        AlertStatus.SENT,
    ]
    assert any(w[2]["kind"] == "failed" for w in store.written)


QUIET = {"alerts": {"timezone": "UTC", "quiet_hours": ["23:00", "07:00"]}}


def test_quiet_hours_hold_an_alert_that_comes_due_after_a_pause() -> None:
    store, _, sender = setup()
    store.settings[TRADER_ID] = QUIET
    created = NOW.replace(hour=22, minute=50)
    store.stale = {9}
    queue(store, "a", at=created, feeds=(9,))
    sender.run(created)
    store.stale = set()
    night = created + timedelta(hours=4, minutes=10)  # 03:00
    assert sender.run(night).sent == 0
    morning = night.replace(hour=7, minute=0)
    assert (store.rows[0].reason, store.rows[0].deliver_after) == (
        AlertReason.QUIET_HOURS,
        morning,
    )
    assert sender.run(morning).sent == 1


def test_quiet_hours_hold_a_retry() -> None:
    store, telegram, sender = setup()
    store.settings[TRADER_ID] = QUIET
    at = NOW.replace(hour=22, minute=59, second=55)
    queue(store, at=at)
    telegram.failures.append(error("transient"))
    sender.run(at)
    assert sender.run(at + timedelta(seconds=10)).sent == 0
    assert store.rows[0].reason is AlertReason.QUIET_HOURS
    assert telegram.sent == []


def test_a_member_back_on_a_one_time_password_gets_nothing() -> None:
    store, telegram, sender = setup()
    queue(store)
    store.one_time.add(TRADER_ID)
    assert sender.run(NOW).sent == 0
    assert telegram.sent == []


def test_results_are_stored_with_the_time_they_happened() -> None:
    store, telegram, _ = setup()
    clock = FakeClock()
    later = NOW + timedelta(seconds=40)
    sender = AlertSender(
        store,
        telegram,
        RateLimiter(clock=clock.time, sleep=clock.sleep),
        clock=lambda: later,
    )
    queue(store)
    sender.run(NOW)
    assert store.rows[0].sent_at == later
