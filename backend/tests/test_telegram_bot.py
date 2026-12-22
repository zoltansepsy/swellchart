"""Linking a chat with a one-time code (acceptance): expiry, single use, and the commands."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta

import pytest

from swellchart.alerts.bot import INVALID_CODE, TelegramBot, parse_command
from swellchart.alerts.links import LINK_CODE_TTL, code_digest, new_link_code
from swellchart.alerts.ratelimit import RateLimiter
from swellchart.alerts.telegram import ErrorKind, TelegramError, Update
from tests.alert_fakes import NOW, WEB, FakeTelegram, MemoryAlertStore
from tests.conftest import ADMIN_ID, TRADER_ID

CODE = "abcdefgh12345678"


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class Setup:
    def __init__(self) -> None:
        self.store = MemoryAlertStore()
        self.store.names = {TRADER_ID: "Friend <3", ADMIN_ID: "Owner"}
        self.telegram = FakeTelegram()
        self.clock = Clock()
        self.seconds = 0.0  # the rate limiter's clock: each message comes a while later
        self.bot = TelegramBot(
            self.telegram,
            self.store,
            RateLimiter(clock=lambda: self.seconds, sleep=lambda _: None),
            clock=self.clock,
            web_url=WEB,
        )
        self.next_id = 0

    def code(self, user: object = TRADER_ID, code: str = CODE) -> None:
        self.store.create_code(user, code_digest(code), self.clock() + LINK_CODE_TTL)  # type: ignore[arg-type]

    def say(self, text: str, chat: int = 7, kind: str = "private") -> str | None:
        self.next_id += 1
        self.seconds += 2
        before = len(self.telegram.sent)
        self.bot.handle(Update(self.next_id, chat, kind, text, "ann", "Ann"))
        if len(self.telegram.sent) == before:
            return None
        return self.telegram.sent[-1][1]

    def member(self, status: str, chat: int = 7) -> None:
        self.next_id += 1
        self.bot.handle(Update(self.next_id, chat, "private", member_status=status))


def test_parse_command() -> None:
    assert parse_command("/start@SwellBot ABC") == ("start", "ABC")
    assert parse_command("/STOP") == ("stop", None)
    assert parse_command("hello /start") == ("", None)
    assert parse_command("") == ("", None)


def test_new_codes_are_16_url_safe_characters() -> None:
    code, digest = new_link_code()
    assert len(code) == 16
    assert digest == code_digest(code)
    assert new_link_code()[0] != code


def test_a_code_links_once() -> None:
    s = Setup()
    s.code()
    reply = s.say(f"/start {CODE}")
    assert reply == "Linked. Swellchart alerts for Friend &lt;3 will arrive in this chat."
    assert s.store.links[TRADER_ID].chat_id == 7
    assert s.store.written[-1][2]["kind"] == "telegram_linked"
    assert s.say(f"/start {CODE}", chat=8) == INVALID_CODE
    assert s.store.links[TRADER_ID].chat_id == 7


def test_a_code_expires_after_15_minutes() -> None:
    s = Setup()
    s.code()
    s.clock.now += timedelta(minutes=15)
    assert s.say(f"/start {CODE}") == INVALID_CODE
    assert s.store.links == {}


def test_a_malformed_code_is_refused() -> None:
    s = Setup()
    assert s.say("/start nope") == INVALID_CODE


def test_another_users_code_moves_the_chat() -> None:
    s = Setup()
    s.code()
    s.say(f"/start {CODE}")
    s.code(ADMIN_ID, "Z" * 16)
    s.say(f"/start {'Z' * 16}")
    assert list(s.store.links) == [ADMIN_ID]


def test_help_stop_and_status() -> None:
    s = Setup()
    help_text = s.say("/start")
    assert help_text is not None
    assert "/stop removes it" in help_text
    assert f"{WEB}/settings/telegram" in help_text
    assert s.say("/status") == "Not linked."
    s.code()
    s.say(f"/start {CODE}")
    assert s.say("/status") == "Linked to Friend &lt;3."
    assert s.say("/stop") == "This chat is unlinked. No more alerts will arrive here."
    assert s.store.links == {}
    assert s.store.written[-1][2]["kind"] == "telegram_unlinked"


def test_groups_only_get_the_hint() -> None:
    s = Setup()
    s.code()
    assert (
        s.say(f"/start {CODE}", kind="group") == "Open a private chat with me to link Swellchart."
    )
    assert s.say("/stop", kind="group") is None
    assert s.store.links == {}
    assert s.store.offset == 3


def test_blocking_and_unblocking() -> None:
    s = Setup()
    s.code()
    s.say(f"/start {CODE}")
    sent = len(s.telegram.sent)
    s.member("kicked")
    assert s.store.links[TRADER_ID].link.blocked_at == NOW
    s.member("member")
    assert s.store.links[TRADER_ID].link.blocked_at is None
    assert len(s.telegram.sent) == sent


def test_handled_updates_are_skipped_and_the_offset_advances() -> None:
    s = Setup()
    s.telegram.updates = [Update(5, 7, "private", "/status"), Update(6, 8, "private", "/status")]
    assert s.bot.poll_once() == 2
    assert s.store.offset == 7
    assert s.bot.poll_once() == 0
    s.bot.handle(Update(5, 7, "private", "/status"))
    assert len(s.telegram.sent) == 2


def test_a_failure_leaves_the_offset_and_code_for_redelivery() -> None:
    s = Setup()
    s.code()
    s.store.fail_next = "apply_update"
    s.telegram.updates = [Update(1, 7, "private", f"/start {CODE}")]
    with pytest.raises(RuntimeError):
        s.bot.poll_once()
    assert (s.store.offset, s.store.links) == (0, {})
    s.bot.poll_once()
    assert TRADER_ID in s.store.links


def test_a_failed_reply_is_only_logged() -> None:
    s = Setup()
    s.telegram.failures.append(TelegramError("transient", "no"))
    assert s.say("/status") is None
    assert not s.telegram.failures  # it was tried
    assert s.store.offset == 2


class Stop(threading.Event):
    """Records the waits and stops after `after` of them."""

    def __init__(self, after: int) -> None:
        super().__init__()
        self.waits: list[float] = []
        self.after = after

    def wait(self, timeout: float | None = None) -> bool:
        assert timeout is not None
        self.waits.append(timeout)
        if len(self.waits) >= self.after:
            self.set()
        return self.is_set()


def failing(kind: ErrorKind, times: int) -> Setup:
    s = Setup()
    s.telegram.poll_failures.extend(TelegramError(kind, "no") for _ in range(times))
    return s


def test_run_forever_starts_and_backs_off() -> None:
    s = failing("transient", 8)
    stop = Stop(8)
    s.bot.run_forever(stop)
    assert stop.waits == [1, 2, 4, 8, 16, 32, 60, 60]
    assert s.store.bot_username == "SwellBot"
    assert s.telegram.webhook_deleted


def test_a_conflict_waits_and_a_bad_token_ends_the_loop() -> None:
    s = failing("conflict", 1)
    stop = Stop(1)
    s.bot.run_forever(stop)
    assert stop.waits == [30]
    bad = failing("unauthorized", 1)
    stop = Stop(99)
    bad.bot.run_forever(stop)  # returns
    assert stop.waits == []


def test_a_week_old_offset_is_not_trusted() -> None:
    s = Setup()
    s.bot.handle(Update(900, 7, "private", "/help"))
    s.clock.now += timedelta(days=8)
    s.code()
    s.telegram.updates = [Update(3, 7, "private", f"/start {CODE}")]  # Telegram restarted its ids
    s.bot.poll_once()
    assert s.telegram.offsets[-1] == 0
    assert s.store.links[TRADER_ID].chat_id == 7
    assert s.store.offset == 4


def test_strangers_are_answered_only_on_start_and_status() -> None:
    s = Setup()
    for text in ("hello", "/help", "/stop", "/foo"):
        assert s.say(text) is None
    assert s.say("/status") == "Not linked."


def test_a_busy_stranger_never_delays_a_members_linking() -> None:
    s = Setup()
    slept: list[float] = []
    limiter = RateLimiter(clock=lambda: 0.0, sleep=slept.append)
    s.bot = TelegramBot(s.telegram, s.store, limiter, clock=s.clock, web_url=WEB)
    for _ in range(100):
        s.say("/start nope", chat=99)
    assert len(s.telegram.sent) == 1  # the rest are dropped, not queued
    s.code()
    assert (s.say(f"/start {CODE}") or "").startswith("Linked.")
    assert slept == []


def test_the_previous_owner_of_a_moved_chat_is_told() -> None:
    s = Setup()
    s.code()
    s.say(f"/start {CODE}")
    s.code(ADMIN_ID, "Z" * 16)
    s.say(f"/start {'Z' * 16}")
    assert (TRADER_ID, "telegram", {"kind": "telegram_unlinked"}) in s.store.written


def test_a_linked_chat_gets_help_for_anything_else() -> None:
    s = Setup()
    s.code()
    s.say(f"/start {CODE}")
    assert "/stop removes it" in (s.say("hello") or "")


def test_a_delivered_reply_shows_the_bot_is_not_limited() -> None:
    s = Setup()
    limiter = RateLimiter(clock=lambda: s.seconds, sleep=lambda _: None)
    s.bot = TelegramBot(s.telegram, s.store, limiter, clock=s.clock, web_url=WEB)
    limiter.back_off(1, 60)
    s.say("/status")  # delivered in between: the two refusals are each chat's own
    limiter.back_off(2, 60)
    assert limiter.paused() == 0
