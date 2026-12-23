"""Delivery: quiet hours, stale feeds, batching, retries and rate limits."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest

from swellchart.alerts.messages import render_batch
from swellchart.alerts.model import (
    FEED_STALE_GRACE,
    LATE_AFTER,
    AlertDraft,
    Claimed,
    ClaimedAlert,
)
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
    event_id = max(store.done, default=store.floor) + 1
    store.commit_events(
        [event_id],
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
                event_id,
                feeds,
                deliver_after or at,
                deliver_after is not None,
            )
        ],
        at,
    )


def feed_alert(
    store: MemoryAlertStore,
    type: AlertType,
    at: datetime,
    *,
    deliver_after: datetime | None = None,
) -> None:
    event_id = max(store.done, default=store.floor) + 1
    draft = AlertDraft(
        TRADER_ID,
        type,
        type.value,
        timedelta(minutes=30),
        type.value,
        f"<b>{type.value}</b>",
        None,
        "F",
        event_id,
        (),
        deliver_after or at,
        False,
        {"instrument_id": 9},
    )
    store.commit_events([event_id], [draft], at)


def states(store: MemoryAlertStore) -> list[tuple[AlertStatus, AlertReason | None]]:
    return [(r.status, r.reason) for r in store.rows]


def error(kind: ErrorKind, retry_after: float | None = None) -> TelegramError:
    return TelegramError(kind, "no", retry_after=retry_after)


def test_due_alerts_are_sent_and_held_ones_wait() -> None:
    store, telegram, sender = setup()
    queue(store)
    queue(store, "later", deliver_after=NOW + timedelta(hours=1))
    store.rows[1].reason = None  # held by something other than quiet hours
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


@pytest.mark.parametrize(
    ("late", "stamped"),
    [(FEED_STALE_GRACE, False), (FEED_STALE_GRACE + LATE_AFTER + timedelta(seconds=1), True)],
)
def test_a_stale_feed_alert_is_late_only_beyond_its_grace(late: timedelta, stamped: bool) -> None:
    alert = ClaimedAlert(1, AlertType.FEED_STALE, "stale", "<b>stale</b>", NOW, 0)
    [(text, _)] = render_batch([alert], ZoneInfo("UTC"), NOW + late)
    assert text == ("13:05 UTC\n<b>stale</b>" if stamped else "<b>stale</b>")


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


def limited_setup() -> tuple[FakeClock, MemoryAlertStore, list[tuple[float, int]], AlertSender]:
    """Chats 1-4; `limits[chat]` (set by the test) is the retry_after it answers with."""
    clock = FakeClock()
    store, telegram, sender = setup(clock)
    store.links.clear()
    for n in range(1, 5):
        store.link(UUID(int=n), n)
    return clock, store, telegram, sender  # type: ignore[return-value]


class Limited:
    def __init__(self, telegram: FakeTelegram, clock: FakeClock) -> None:
        self.limits: dict[int, float] = {}
        self.got: list[tuple[float, int]] = []
        self.texts: list[str] = []
        self.tried = 0
        self.clock = clock
        telegram.send_message = self.send  # type: ignore[method-assign]

    def send(self, chat_id: int, text: str) -> int:
        self.tried += 1
        if chat_id in self.limits:
            raise error("retry_after", self.limits[chat_id])
        self.got.append((self.clock.now, chat_id))
        self.texts.append(text)
        return len(self.got)


class Hour:
    def __init__(self) -> None:
        self.clock, self.store, telegram, self.sender = limited_setup()
        self.bot = Limited(telegram, self.clock)  # type: ignore[arg-type]
        self.queued = 0

    def queue(self, chat: int, second: float) -> None:
        self.queued += 1
        queue(
            self.store,
            f"k{self.queued}",
            user=UUID(int=chat),
            at=NOW + timedelta(seconds=second),
        )

    def run(self, second: float) -> None:
        self.clock.now = max(self.clock.now, second)
        self.sender.run(NOW + timedelta(seconds=second))


def test_two_429s_far_apart_do_not_pause_the_bot() -> None:
    h = Hour()
    h.bot.limits = {1: 600}
    h.queue(1, 0)
    h.run(0)
    del h.bot.limits[1]
    h.queue(3, 60)
    h.queue(4, 60)
    h.run(60)  # delivered in between: the first 429 was that chat's alone
    h.bot.limits = {2: 600}
    h.queue(2, 300)
    h.run(300)
    h.queue(3, 305)
    h.queue(4, 305)
    h.run(305)
    assert [chat for _, chat in h.bot.got] == [3, 4, 3, 4]


def test_two_chats_that_always_answer_429_do_not_starve_the_others() -> None:
    h = Hour()
    h.bot.limits = {1: 60, 2: 60}
    for second in range(0, 3600, 5):
        if second % 80 == 0:
            for chat in (1, 2, 3, 4):
                h.queue(chat, second)
        h.run(second)
    h.run(3700)
    healthy = [r for r in h.store.rows if r.draft.user_id.int >= 3]
    assert len(healthy) == 90
    assert all(r.status is AlertStatus.SENT for r in healthy)
    assert max((r.sent_at - r.created_at).total_seconds() for r in healthy if r.sent_at) <= 60


def test_a_bot_wide_limit_pauses_briefly_and_everything_arrives_afterwards() -> None:
    h = Hour()
    h.bot.limits = dict.fromkeys(range(1, 5), 600.0)
    for chat in range(1, 5):
        h.queue(chat, 0)
    h.run(0)
    assert h.bot.tried == 2  # the second refusal says it is the bot's limit
    assert h.clock.slept == []
    h.run(29)
    assert h.bot.tried == 2
    h.run(30)  # the pause is capped, and there is no second one: the other two chats are tried
    assert h.bot.tried == 4
    for second in range(35, 600, 5):
        h.run(second)
    assert h.bot.tried == 4  # each waits out its own back-off: nothing hammers Telegram
    due = sorted((r.deliver_after - NOW).total_seconds() for r in h.store.rows)
    assert due == [600, 600, 630, 630]  # each chat keeps its own back-off
    h.bot.limits = {}
    for second in (600, 630):
        h.run(second)
    assert sorted(chat for _, chat in h.bot.got) == [1, 2, 3, 4]


def test_a_stale_alert_recovered_after_the_feed_did_is_not_sent_last() -> None:
    store, telegram, sender = setup()
    feed_alert(store, AlertType.FEED_STALE, NOW)
    store.stale.add(9)
    store.claim_due(NOW, 10)  # the worker is killed while sending
    store.stale.discard(9)
    store.live.add(9)
    later = NOW + timedelta(minutes=1)
    feed_alert(store, AlertType.FEED_RECOVERED, later)
    sender.run(later)
    sender.run(NOW + timedelta(minutes=3))
    assert [t for _, t in telegram.sent] == ["<b>feed_recovered</b>"]
    assert states(store)[0] == (AlertStatus.EXPIRED, AlertReason.OUTDATED)


@pytest.mark.parametrize("why", ["blocked", "one-time password"])
def test_a_stale_alert_held_back_is_dropped_once_the_feed_is_live(why: str) -> None:
    store, telegram, sender = setup()
    later = NOW + timedelta(minutes=30)
    feed_alert(store, AlertType.FEED_STALE, NOW, deliver_after=later)
    if why == "blocked":
        link = store.links[TRADER_ID].link
        store.links[TRADER_ID].link = replace(link, blocked_at=NOW)
    else:
        store.one_time.add(TRADER_ID)
    store.live.add(9)  # it recovers; the admin cannot be told
    sender.run(NOW + timedelta(minutes=10))
    if why == "blocked":
        store.links[TRADER_ID].link = link
    store.one_time.clear()
    sender.run(later)
    assert telegram.sent == []
    assert states(store) == [(AlertStatus.EXPIRED, AlertReason.OUTDATED)]


def test_an_alert_held_by_a_password_reset_expires_after_a_day() -> None:
    store, telegram, sender = setup()
    queue(store)
    store.one_time.add(TRADER_ID)
    sender.run(NOW + timedelta(hours=23))
    assert states(store) == [(AlertStatus.PENDING, None)]
    store.one_time.clear()
    sender.run(NOW + timedelta(days=7))
    assert telegram.sent == []
    assert states(store) == [(AlertStatus.EXPIRED, AlertReason.TOO_OLD)]


def test_quiet_hours_never_expire_an_alert() -> None:
    store, telegram, sender = setup()
    at = NOW.replace(hour=7, minute=0)
    end = at + timedelta(hours=23, minutes=59)
    store.settings[TRADER_ID] = {"alerts": {"timezone": "UTC", "quiet_hours": ["07:00", "06:59"]}}
    queue(store, at=at, deliver_after=end)
    telegram.failures.append(error("transient"))
    sender.run(end + timedelta(seconds=5))  # a failure just before it is a day old
    store.settings.clear()
    sender.run(end + timedelta(minutes=2))  # and the retry just after
    assert len(telegram.sent) == 1
    assert telegram.sent[0][1].startswith("22 Dec 07:00 UTC")  # not today: it shows the date


def test_switching_quiet_hours_off_releases_what_they_held() -> None:
    store, _telegram, sender = setup()
    store.settings[TRADER_ID] = QUIET
    night = NOW.replace(hour=23, minute=30)
    queue(store, at=night, deliver_after=night.replace(hour=7, minute=0) + timedelta(days=1))
    assert sender.run(night).sent == 0
    store.settings.clear()
    assert sender.run(night + timedelta(minutes=1)).sent == 1


def test_more_than_a_claim_of_alerts_keeps_its_order() -> None:
    store, telegram, sender = setup()
    store.link(ADMIN_ID)
    for n in range(150):
        queue(store, f"{n:03}", message=f"{n:03} " + "x" * 1000, at=NOW)
    queue(store, "other", user=ADMIN_ID)
    for second in range(0, 120, 5):
        sender.run(NOW + timedelta(seconds=second))
    mine = "\n".join(text for chat, text in telegram.sent if chat == CHAT)
    assert [int(w) for w in re.findall(r"\b\d{3}(?= x)", mine)] == list(range(150))
    assert store.links[ADMIN_ID].chat_id in [chat for chat, _ in telegram.sent[:2]]


@pytest.mark.parametrize("limited", [2, 3, 10, 20])
def test_limited_chats_that_sort_first_delay_the_others_by_one_pause_at_most(limited: int) -> None:
    h = Hour()
    h.store.links.clear()
    for n in range(1, limited + 3):
        h.store.link(UUID(int=n), n)
    h.bot.limits = dict.fromkeys(range(1, limited + 1), 300.0)
    for chat in range(1, limited + 3):
        h.queue(chat, 0)
    for second in range(0, 45, 5):
        h.run(second)
    assert sorted(chat for _, chat in h.bot.got) == [limited + 1, limited + 2]
    assert max(at for at, _ in h.bot.got) <= 40
    assert h.bot.tried == limited + 2


def test_a_back_off_that_ends_during_a_run_does_not_let_newer_alerts_overtake() -> None:
    h = Hour()
    h.bot.limits = {1: 10}
    h.queue(1, 0)
    h.run(0)
    h.bot.limits = {}
    h.queue(1, 5)
    claim = h.store.claim_due

    def slow(now: datetime, limit: int) -> list[Claimed]:
        claimed = claim(now, limit)
        h.clock.now = 11  # the back-off ends between the claim and the chat's turn
        return claimed

    h.store.claim_due = slow  # type: ignore[method-assign]
    h.run(9)
    assert h.bot.got == []
    h.store.claim_due = claim  # type: ignore[method-assign]
    h.run(12)
    [sent] = h.bot.texts
    assert sent.index("k1") < sent.index("k2")
