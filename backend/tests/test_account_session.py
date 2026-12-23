"""One account's loop, with a fake clock, a fake Bybit and no threads (M9·1)."""

from __future__ import annotations

import logging
import math
import random
import threading
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from swellchart.account import parse
from swellchart.account.client import CallGate
from swellchart.account.model import AccountRef, Fill
from swellchart.account.session import AccountSession, next_round
from swellchart.account.stream import StreamError
from swellchart.domain import AccountReason, AccountStatus
from tests.account_fakes import FakeStream, MemorySyncStore
from tests.bybit_fakes import (
    ACCOUNT_INFO,
    EXECUTION,
    KEY,
    NOW,
    POSITION,
    QUERY_API,
    SECRET,
    FakeBybit,
    FakeRoute,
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
        self.route = FakeRoute(self.fake)
        self.reader = reader(self.fake, gate=gate, route=self.route)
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

    def next_full_without_a_read(self) -> None:
        """Steps until the next round has failed, however long it waits."""
        failures = len(self.store.named("problem"))
        for _ in range(100):
            self.now += self.step() * SECOND
            if len(self.store.named("problem")) > failures:
                return
        raise AssertionError("no round")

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


def test_a_relay_outage_is_its_own_failure_and_the_sync_resumes() -> None:
    world = World()
    world.start()
    world.route.up = False
    sent = len(world.fake.requests)
    for _ in range(6):
        world.next_full_without_a_read()
    assert set(world.store.named("problem")) == {(AccountStatus.FAILING, AccountReason.RELAY_DOWN)}
    assert not world.session.ended
    assert len(world.fake.requests) == sent

    world.route.up = True
    finished = len(world.store.named("finished"))
    world.next_full()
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


class Executions:
    """The fills of a busy account, filtered by time and paged by a hundred."""

    def __init__(self, world: World, fills: list[Fill]) -> None:
        self.world, self.fills = world, fills
        world.reader.fills = self.read  # type: ignore[method-assign]

    def read(self, start: datetime, end: datetime, max_pages: int) -> list[Fill] | None:
        found = [f for f in self.fills if start <= f.ts <= end]
        needed = max(1, math.ceil(len(found) / 100))
        self.world.reader.pages_read += min(needed, max_pages)
        return None if needed > max_pages else found


@pytest.mark.parametrize(
    ("count", "over"),
    [
        (4_000, timedelta(minutes=10)),
        (4_000, timedelta(hours=1)),
        (8_000, timedelta(hours=1)),  # more than one round's pages
        (2_500, timedelta(seconds=50)),
    ],
)
def test_a_busy_hour_does_not_stop_the_fills(
    caplog: pytest.LogCaptureFixture, count: int, over: timedelta
) -> None:
    caplog.set_level(logging.INFO)
    one = parse.fill(EXECUTION)
    assert one is not None
    burst = NOW - timedelta(minutes=20)
    fills = [replace(one, exec_id=str(n), ts=burst - over * n / count) for n in range(count)]
    after = [
        replace(one, exec_id=f"later{n}", ts=NOW + timedelta(minutes=n)) for n in range(0, 20, 5)
    ]
    world = World()
    world.stream.refuse = [StreamError("connect")] * 100  # full rounds only
    Executions(world, fills + after)
    world.step(5)
    for _ in range(5):
        world.next_full()
    stored = {f.exec_id for found in world.store.named("fills") for f in found}
    assert stored == {f.exec_id for f in fills + after}
    assert world.store.fills_through is not None
    assert world.now - world.store.fills_through < timedelta(seconds=5)
    assert str(KEY) not in caplog.text


def test_a_catch_up_holds_the_mark_at_its_first_round() -> None:
    one = parse.fill(EXECUTION)
    assert one is not None
    world = World()
    world.stream.refuse = [StreamError("connect")] * 100  # full rounds only
    Executions(
        world,
        [replace(one, exec_id=str(n), ts=NOW - timedelta(seconds=n * 5)) for n in range(12_000)],
    )
    world.step(5)
    first = world.now  # a moment after the first round began
    for _ in range(2):  # the third round reads the last of it
        world.next_full()
    stored = {f.exec_id for found in world.store.named("fills") for f in found}
    assert len(stored) == 12_000  # caught up
    assert world.store.fills_through is not None
    assert world.store.fills_through <= first


def test_a_walk_that_ends_short_says_so_with_counts_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    one = parse.fill(EXECUTION)
    assert one is not None
    world = World()
    Executions(
        world,
        [replace(one, exec_id=str(n), ts=NOW - timedelta(seconds=n * 5)) for n in range(12_000)],
    )
    world.step(5)
    assert "more to read in the next round" in caplog.text
    assert one.order_id not in caplog.text


def test_a_fee_rate_that_cannot_be_read_fails_nothing_else(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()
    world.fail("/v5/account/fee-rate", *[error(10005)] * 20)
    world.start()
    assert world.store.named("problem") == []
    assert "fee rate not read" in caplog.text
    reads = world.fake.paths.count(WALLET)
    world.stream.changes = [True]
    world.session.listen(1)
    world.step(5)
    assert world.fake.paths.count(WALLET) == reads + 1  # stream messages are still followed
    assert world.next_full() > 240
    asked = world.fake.paths.count("/v5/account/fee-rate")
    for _ in range(2):  # the third round reads the last of it
        world.next_full()
    assert world.fake.paths.count("/v5/account/fee-rate") > asked  # tried again within the hour
    world.fake.script.clear()
    for _ in range(4):
        world.next_full()
    assert world.store.named("fees")


def without_a_stop() -> World:
    world = World()
    world.fake.pages["/v5/position/list"] = {"USDT": [[POSITION | {"stopLoss": ""}]]}
    world.fake.pages["/v5/order/realtime"] = {"USDT": [[]]}
    world.stream.refuse = [StreamError("connect")] * 100
    world.step(5)
    return world


def test_a_stop_set_meanwhile_is_read_before_no_stop_is_said() -> None:
    world = without_a_stop()
    world.fake.pages["/v5/position/list"] = {"USDT": [[POSITION]]}  # set seconds later
    reads = world.fake.paths.count(WALLET)
    for _ in range(3):
        world.step(61)
    assert world.fake.paths.count(WALLET) > reads
    assert world.store.named("flags") == []


def test_no_stop_is_not_said_when_the_position_cannot_be_read_again() -> None:
    world = without_a_stop()
    world.fail(WALLET, *[error(10016)] * 20)
    for _ in range(3):
        world.step(61)
    assert world.store.named("flags") == []


def test_a_fill_listed_late_after_a_finished_walk_is_read() -> None:
    one = parse.fill(EXECUTION)
    assert one is not None
    world = World()
    world.stream.refuse = [StreamError("connect")] * 100
    executions = Executions(world, [replace(one, ts=NOW - timedelta(minutes=5))])
    world.step(5)
    executions.fills.append(replace(one, exec_id="late", ts=NOW - timedelta(minutes=30)))
    world.next_full()
    assert "late" in {f.exec_id for found in world.store.named("fills") for f in found}


@pytest.mark.parametrize(
    ("path", "checked"), [(CHECKS[0], False), ("/v5/account/wallet-balance", True)]
)
def test_a_failure_says_whether_the_checks_had_passed(path: str, checked: bool) -> None:
    world = World()
    world.stream.refuse = [StreamError("connect")] * 100
    world.fail(path, *[error(10016)] * 20)
    world.step(5)
    for _ in range(4):
        world.next_full()
    assert world.store.named("problem")
    assert set(world.store.checked) == {checked}


def slow_fills(world: World, seconds: float, meanwhile: Any = None) -> None:
    def read(start: datetime, end: datetime, max_pages: int) -> list[Fill]:
        world.now += seconds * SECOND
        if meanwhile is not None:
            meanwhile()
        world.reader.pages_read += 1
        return []

    world.reader.fills = read  # type: ignore[method-assign]


def test_the_age_for_no_stop_counts_from_the_positions_not_the_end_of_the_round() -> None:
    world = World()
    world.stream.refuse = [StreamError("connect")] * 100
    world.fake.pages["/v5/position/list"] = {"USDT": [[POSITION | {"stopLoss": ""}]]}
    world.fake.pages["/v5/order/realtime"] = {"USDT": [[]]}

    def set_the_stop() -> None:
        world.fake.pages["/v5/position/list"] = {"USDT": [[POSITION]]}

    slow_fills(world, 150, set_the_stop)
    world.step(5)
    world.step(1)  # the watch, right after a round that read the positions 150 s ago
    assert world.store.named("flags") == []


def test_an_old_read_that_cannot_be_renewed_says_no_stop_to_nobody() -> None:
    world = World()
    world.stream.refuse = [StreamError("connect")] * 100
    world.fake.pages["/v5/position/list"] = {"USDT": [[POSITION | {"stopLoss": ""}]]}
    world.fake.pages["/v5/order/realtime"] = {"USDT": [[]]}
    slow_fills(world, 150, lambda: world.fail(WALLET, *[error(10016)] * 20))
    world.step(5)
    world.step(1)  # the round has only just ended, but its positions are old
    assert world.store.named("flags") == []


def test_slow_fills_do_not_keep_no_stop_from_being_said() -> None:
    world = without_a_stop()
    slow_fills(world, 90)
    for _ in range(2):  # the third round reads the last of it
        world.next_full()
    [(flag, _)] = world.store.flagged
    assert flag.flag == "no_stop"
