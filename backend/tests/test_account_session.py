"""One account's loop, with a fake clock, a fake Bybit and no threads (M9·1)."""

from __future__ import annotations

import logging
import random
import threading
from collections.abc import Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from swellchart.account.client import CallGate
from swellchart.account.model import AccountRef
from swellchart.account.session import AccountSession, next_round
from swellchart.account.stream import StreamError
from swellchart.domain import AccountReason, AccountStatus
from tests.account_fakes import FakeStream, MemorySyncStore
from tests.bybit_fakes import (
    ACCOUNT_INFO,
    KEY,
    NOW,
    POSITION,
    QUERY_API,
    SECRET,
    FakeBybit,
    Sleeps,
    error,
    ok,
    reader,
)

CHECKS = ["/v5/user/query-api", "/v5/account/info"]
WALLET = "/v5/account/wallet-balance"
SECOND = timedelta(seconds=1)


class World:
    def __init__(self, results: Mapping[str, Mapping[str, Any]] | None = None) -> None:
        self.now = NOW
        self.fake = FakeBybit()
        self.fake.results |= results or {}
        self.ref = AccountRef(7, uuid4(), 1)
        self.store = MemorySyncStore(self.ref)
        self.stream = FakeStream()
        gate = CallGate(spacing=0, clock=lambda: (self.now - NOW).total_seconds(), sleep=Sleeps())
        self.reader = reader(self.fake, gate=gate)
        self.session = AccountSession(
            self.ref,
            store=self.store,
            reader=self.reader,
            stream=self.stream,
            marks=self.store.mark_price,
            clock=lambda: self.now,
            rng=random.Random(1),  # noqa: S311
        )

    def step(self, after: float = 0) -> float:
        self.now += after * SECOND
        return self.session.step(self.now)

    def start(self) -> float:
        """Past the first round, and past the nudge the stream's connect gives."""
        self.step(5)
        return self.step(3)

    def next_full(self) -> float:
        """Steps to the next full round and returns the seconds that took."""
        began = self.now
        checks = self.fake.paths.count(CHECKS[0])
        for _ in range(100):
            delay = self.step()
            if self.fake.paths.count(CHECKS[0]) > checks or self.session.ended:
                return (self.now - began).total_seconds()
            self.now += delay * SECOND
        raise AssertionError("no full round")

    def fail(self, path: str, *answers: Any) -> None:
        self.fake.script[path] = list(answers)


def test_the_first_round_reads_everything_and_opens_the_stream() -> None:
    world = World()
    assert world.step() <= 5
    assert world.fake.requests == []
    world.step(5)
    assert world.fake.paths[:2] == CHECKS
    assert [name for name, _ in world.store.calls] == [
        "checks",
        "state",
        "fills",
        "finished",
        "fees",
    ]
    assert (world.stream.connects, world.stream.closed) == (1, False)
    [stored] = world.store.named("state")
    assert [p.position.symbol for p in stored] == ["BTCUSDT"]


def test_full_rounds_land_in_the_second_half_of_a_minute() -> None:
    rng = random.Random(3)  # noqa: S311
    for n in range(300):
        now = NOW + timedelta(seconds=7 * n)
        due = next_round(now, rng)
        assert 30 <= due.second + due.microsecond / 1e6 <= 55
        assert timedelta(minutes=4) < due - now < timedelta(minutes=6)


def test_stream_messages_are_bundled_and_limited() -> None:
    world = World()
    world.start()
    reads = world.fake.paths.count(WALLET)
    assert reads == 2  # the round and the connect's nudge

    world.stream.changes = [True, True, True]
    for _ in range(3):
        world.session.listen(1)
    assert world.step() == pytest.approx(3, abs=0.1)
    assert world.fake.paths.count(WALLET) == reads
    world.step(3)
    assert world.fake.paths.count(WALLET) == reads + 1
    assert world.fake.paths.count(CHECKS[0]) == 1  # a light round checks nothing

    before = world.fake.paths.count(WALLET)
    for _ in range(20):  # a bot that never rests
        world.stream.changes = [True]
        world.session.listen(1)
        world.step(5)
    assert world.fake.paths.count(WALLET) - before <= 6 + 20 * 5 // 30


def test_no_data_is_read_six_minutes_after_the_last_good_check() -> None:
    world = World()
    world.start()
    world.stream.changes = [True]
    world.session.listen(1)
    world.now += timedelta(minutes=6, seconds=30)
    world.session._next_full = world.now + timedelta(hours=1)  # no round in between
    before = len(world.fake.requests)
    world.step()
    assert len(world.fake.requests) == before


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        ({"readOnly": 0}, AccountReason.NOT_READ_ONLY),
        ({"permissions": {"Wallet": ["Withdraw"]}}, AccountReason.CAN_WITHDRAW),
        ({"type": 2}, AccountReason.THIRD_PARTY_KEY),
        ({"ips": ["*"]}, AccountReason.IP_NOT_BOUND),
    ],
)
def test_a_refused_key_is_deleted_at_once_and_nothing_is_read(
    changed: dict[str, Any], reason: AccountReason
) -> None:
    world = World({"/v5/user/query-api": QUERY_API | changed})
    world.step(5)
    assert world.store.calls == [("checks", (AccountStatus.STOPPED, reason))]
    assert world.fake.paths == CHECKS[:1]
    assert world.session.ended
    assert world.stream.connects == 0


def test_a_classic_account_is_blocked_and_not_read() -> None:
    world = World({"/v5/account/info": ACCOUNT_INFO | {"unifiedMarginStatus": 1}})
    world.step(5)
    assert world.store.calls == [("checks", (AccountStatus.BLOCKED, AccountReason.NOT_UNIFIED))]
    assert world.fake.paths == CHECKS
    assert not world.session.ended
    assert world.next_full() > 240  # again in five minutes


@pytest.mark.parametrize(
    ("code", "rounds", "outcome"),
    [
        (10003, 3, (AccountStatus.STOPPED, AccountReason.KEY_REJECTED)),
        (33004, 3, (AccountStatus.STOPPED, AccountReason.KEY_EXPIRED)),
        (10010, 2, (AccountStatus.BLOCKED, AccountReason.IP_MISMATCH)),
        (10005, 2, (AccountStatus.BLOCKED, AccountReason.MISSING_PERMISSION)),
        (10016, 2, (AccountStatus.FAILING, AccountReason.UNAVAILABLE)),
        (10006, 2, (AccountStatus.FAILING, AccountReason.RATE_LIMITED)),
    ],
)
def test_a_failure_counts_after_enough_rounds_in_a_row(
    code: int, rounds: int, outcome: tuple[AccountStatus, AccountReason]
) -> None:
    world = World()
    world.fail(CHECKS[0], *[error(code)] * 20)
    world.step(5)
    for n in range(1, rounds):
        assert world.store.named("problem") == [], n
        world.next_full()
    assert world.store.named("problem") == [outcome]
    assert world.session.ended == (outcome[0] is AccountStatus.STOPPED)


def test_an_outage_never_touches_the_key_and_the_sync_resumes() -> None:
    world = World()
    world.start()
    world.fail(CHECKS[0], *[error(10016)] * 12)
    for _ in range(6):
        world.next_full()
    assert set(world.store.named("problem")) == {(AccountStatus.FAILING, AccountReason.UNAVAILABLE)}
    assert not world.session.ended
    finished = len(world.store.named("finished"))
    assert world.next_full() <= 360  # backed off, at most 300 s and its jitter
    assert len(world.store.named("finished")) > finished


def test_after_a_ban_it_waits_ten_minutes() -> None:
    world = World()
    world.start()
    world.fail(WALLET, __import__("httpx").Response(403))
    world.next_full()
    assert world.next_full() >= 600


def test_a_replaced_key_ends_the_session() -> None:
    world = World()
    world.start()
    world.store.current = False
    world.next_full()
    assert world.session.ended
    assert world.stream.closed


def test_a_dropped_stream_reconnects_later_and_reads_again() -> None:
    world = World()
    world.start()
    world.stream.changes = [StreamError("silent")]
    world.session.listen(1)
    assert world.step() <= 6
    reads = world.fake.paths.count(WALLET)
    world.step(7)
    assert world.stream.connects == 2
    world.step(3)
    assert world.fake.paths.count(WALLET) == reads + 1
    assert world.store.named("problem") == []  # a stream that is down is no failing sync


def test_a_refused_stream_asks_rest_at_once() -> None:
    world = World()
    world.stream.refuse = [StreamError("auth")]
    world.step(5)
    world.step()
    assert world.fake.paths.count(CHECKS[0]) == 2


def test_the_watch_flags_a_missing_stop_after_two_minutes() -> None:
    world = World()
    world.fake.pages["/v5/position/list"] = {"USDT": [[POSITION | {"stopLoss": ""}]]}
    world.fake.pages["/v5/order/realtime"] = {"USDT": [[]]}
    world.start()
    for _ in range(4):
        world.step(61)
    [flags] = world.store.named("flags")
    assert [(f.flag, f.on) for f in flags] == [("no_stop", True)]


def test_the_watch_uses_the_fresh_mark_price() -> None:
    world = World()
    world.fake.pages["/v5/position/list"] = {"USDT": [[POSITION | {"liqPrice": "40000"}]]}
    world.start()
    world.store.positions = []
    world.session._positions = [
        __import__("dataclasses").replace(p, instrument_id=3) for p in world.session._positions
    ]
    world.store.marks = {3: Decimal("40100")}
    world.step(61)
    [flags] = world.store.named("flags")
    assert [(f.flag, f.on, f.mark) for f in flags] == [("near_liquidation", True, Decimal("40100"))]


def test_one_failing_read_is_named_in_the_log_and_nothing_secret_is(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    world = World()
    # An empty page that repeats its cursor.
    again = ok({"list": [], "nextPageCursor": "same"})
    world.fail("/v5/execution/list", again, again)
    world.step(5)
    assert "/v5/execution/list" in caplog.text
    assert world.store.named("finished") == []
    for secret in (KEY, SECRET, "24617700", "3.31216591"):
        assert secret not in caplog.text


def test_an_unexpected_error_is_logged_without_its_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()

    def explode(*args: Any) -> None:
        raise RuntimeError("Failing row contains (3.31216591)")

    world.store.save_state = explode  # type: ignore[method-assign,assignment]
    world.step(5)
    assert "RuntimeError" in caplog.text
    assert "3.31216591" not in caplog.text
    assert not world.session.ended


def test_run_stops_when_asked_and_closes() -> None:
    world = World()
    stop = threading.Event()
    real_step = world.session.step

    def step(now: datetime) -> float:
        delay = real_step(now)
        stop.set()
        return delay

    world.session.step = step  # type: ignore[method-assign]
    world.session.run(stop)
    assert world.stream.closed
