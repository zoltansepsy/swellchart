"""The connection to Tree News and what is done with what arrives, against a server on this
machine, or a made-up socket and clock. No test reaches Tree."""

from __future__ import annotations

import json
import logging
import socket as sockets
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import pytest
from psycopg import IntegrityError, OperationalError
from websockets.sync.server import ServerConnection

from swellchart.domain import ContextSourceError, NewsHeldBack, NewsSource
from swellchart.news.model import PushedItem
from swellchart.news.store import MemoryNewsStore
from swellchart.news.tree import intake, parse, stream
from swellchart.news.tree.check import run_check
from swellchart.news.tree.intake import Inbox, Receiver, Writer
from swellchart.news.tree.stream import Socket, TreeError
from tests.news_fakes import NOW, Clock
from tests.tree_fakes import (
    deaf_server,
    millis,
    notice,
    post,
    quiet_server_logger,
    send,
    server,
    serving,
)

KEY = "sentinel-tree-key-91c4"
TREE = NewsSource.TREE


@pytest.fixture(autouse=True)
def quick_pings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stream, "PING_EVERY_S", 0.2)
    monkeypatch.setattr(stream, "PONG_WITHIN_S", 2.0)


@pytest.fixture(autouse=True)
def no_list_of_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reaches Tree, also not after a break."""
    monkeypatch.setattr(intake, "CATCH_UP_URL", "http://127.0.0.1:1/")


def wait_for(done: Callable[[], bool], seconds: float = 10.0) -> None:
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


class Running:
    """A receiver in its thread, its items in an inbox."""

    def __init__(self, url: str, key: str | None = None) -> None:
        self.inbox = Inbox()
        self.stop = threading.Event()
        self.receiver = Receiver(self.inbox, key=key, socket=lambda: Socket(url=url), clock=Clock())
        self.waits: list[float] = []
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self.stop.is_set():
            self.waits.append(self.receiver.attempt(self.stop))
            self.stop.wait(0.05)

    def __enter__(self) -> Running:
        self.thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop.set()
        self.thread.join(5)
        assert not self.thread.is_alive()


def test_items_arrive_after_the_login(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    logins: list[str | bytes] = []

    def handler(ws: ServerConnection) -> None:
        logins.append(ws.recv())
        send(ws, post(), "a message that is not understood: bitcoin secret-words")
        send(ws, notice())
        ws.recv()

    with server(handler) as url, Running(url, KEY) as running:
        wait_for(lambda: len(running.inbox) == 2)
    assert logins == [f"login {KEY}"]
    first, second = running.inbox.take()
    assert (first.live, first.received_at, first.seen_after is not None) == (True, NOW, True)
    assert second.held_back is None
    assert KEY not in caplog.text
    assert "secret-words" not in caplog.text
    assert "tree: connected; login sent" in caplog.text
    assert "logged in" not in caplog.text


def test_a_cut_line_is_connected_again() -> None:
    connections = 0

    def handler(ws: ServerConnection) -> None:
        nonlocal connections
        connections += 1
        send(ws, post(serial=connections, text=f"Bitcoin story {connections}"))
        if connections == 1:
            ws.socket.shutdown(2)  # no close frame
        else:
            ws.recv()

    with server(handler) as url, Running(url) as running:
        wait_for(lambda: len(running.inbox) == 2)
        wait_for(lambda: running.inbox.failure is None)
    assert connections == 2
    assert running.waits[0] >= 0.8


def test_no_pong_ends_the_connection() -> None:
    inbox = Inbox()
    with deaf_server() as url:
        receiver = Receiver(inbox, key=None, socket=lambda: Socket(url=url))
        receiver.attempt(threading.Event())
    assert inbox.failure is not None
    assert (inbox.failure.error, inbox.failure.note) == (
        ContextSourceError.UNREACHABLE,
        "tree: no_pong",
    )


def test_pings_are_answered_and_the_line_stays_up() -> None:
    def handler(ws: ServerConnection) -> None:
        ws.recv()

    with server(handler) as url:
        socket = Socket(url=url)
        socket.measure = True
        socket.open(None)
        opened = socket.alive_at
        end = time.monotonic() + 3.0
        while time.monotonic() < end:
            socket.receive(0.05)
        socket.close()
    assert len(socket.round_trips) >= 3
    assert socket.alive_at > opened


@pytest.mark.parametrize("way", ["handshake", "close", "words"])
def test_a_refused_login_waits_an_hour_then_longer(
    way: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    def handler(ws: ServerConnection) -> None:
        ws.recv()
        if way == "close":
            ws.close(4001, f"no such key {KEY}")
        else:
            send(ws, json.dumps({"message": f"Invalid API key {KEY}"}))
            ws.recv()

    inbox = Inbox()
    with server(handler, refuse=way == "handshake") as url:
        receiver = Receiver(inbox, key=KEY, socket=lambda: Socket(url=url))
        first = receiver.attempt(threading.Event())
        assert inbox.failure is not None
        assert inbox.failure.error is ContextSourceError.UNREACHABLE  # once may be chance
        waits = [first] + [receiver.attempt(threading.Event()) for _ in range(2)]
    assert waits == [60, 3600, 7200]
    later = inbox.failure
    assert later is not None
    assert later.error.value == "refused"
    assert KEY not in caplog.text + inbox.failure.note


@pytest.mark.parametrize("after", ["an item", "half a minute", "nothing"])
def test_a_refusal_code_after_a_good_connection_is_a_disconnect(after: str) -> None:
    fake = Fake(step=10.0 if after != "half a minute" else 40.0)
    if after == "an item":
        fake.messages = [(0, json.dumps(post()))]
    inbox = Inbox()
    receiver = fake.receiver(inbox)
    receiver.refusals = 1  # one refusal before: the next would be an hour
    fake.fail_at = 40 if after == "half a minute" else 20
    wait = receiver.attempt(threading.Event())
    assert inbox.failure is not None
    if after == "nothing":
        assert (wait, inbox.failure.error) == (3600, ContextSourceError.REFUSED)
    else:
        assert wait <= 1.2
        assert inbox.failure.error is ContextSourceError.UNREACHABLE


def test_two_workers_one_after_the_other() -> None:
    """One connection per key: a deployment's new worker is turned away while the old one holds
    it, and the old one may be cut off with the same code."""
    held: list[ServerConnection] = []
    lock = threading.Lock()

    def handler(ws: ServerConnection) -> None:
        with lock:
            taken = bool(held)
            if not taken:
                held.append(ws)
        ws.recv()  # the login
        if taken:
            ws.close(4000, "in use")
            return
        send(ws, notice())
        try:
            ws.recv()
        finally:
            with lock:
                held.remove(ws)

    with server(handler) as url:
        new_inbox = Inbox()
        new = Receiver(new_inbox, key=KEY, socket=lambda: Socket(url=url), clock=Clock())
        with Running(url, KEY) as old:
            wait_for(lambda: len(old.inbox) == 1)
            assert new.attempt(threading.Event()) == intake.FIRST_REFUSED_WAIT_S
            assert new_inbox.failure is not None
            assert new_inbox.failure.error is ContextSourceError.UNREACHABLE
            held[0].close(4000, "replaced")
            wait_for(lambda: bool(old.waits))
            assert old.waits[0] <= 1.2
        wait_for(lambda: not held)
        stop = threading.Event()
        thread = threading.Thread(target=new.attempt, args=(stop,), daemon=True)
        thread.start()
        wait_for(lambda: len(new_inbox) == 1)
        stop.set()
        thread.join(5)
    assert new.refusals == 0  # an item came: the key works


@pytest.mark.parametrize("seconds", [290, 300])
def test_the_waits_start_again_after_a_steady_connection(seconds: int) -> None:
    fake = Fake(step=10.0)
    receiver = fake.receiver(Inbox())
    receiver.failures, receiver.refusals = 5, 3
    fake.fail_at, fake.failure = seconds, "closed"
    wait = receiver.attempt(threading.Event())
    if seconds < 300:
        assert (receiver.failures, receiver.refusals) == (6, 3)
        assert wait > 20
    else:
        assert (receiver.failures, receiver.refusals) == (1, 0)
        assert wait <= 1.2


def test_waits_double_up_to_five_minutes() -> None:
    receiver = Receiver(Inbox(), key=None, socket=lambda: Socket(url="ws://127.0.0.1:1"))
    waits = [receiver.attempt(threading.Event()) for _ in range(12)]
    assert 0.8 <= waits[0] <= 1.2
    assert 3.2 <= waits[2] <= 4.8
    assert max(waits) <= 300
    assert waits[-1] >= 240


def test_an_oversized_or_broken_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stream, "MAX_MESSAGE", 2000)
    connections = 0

    def handler(ws: ServerConnection) -> None:
        nonlocal connections
        connections += 1
        send(ws, "{broken", "[1, 2]", post(serial=connections, text=f"Bitcoin {connections}"))
        if connections == 1:
            send(ws, "x" * 5000)
        ws.recv()

    with server(handler) as url, Running(url) as running:
        wait_for(lambda: len(running.inbox) == 2)
    assert connections == 2


def test_an_unexpected_error_ends_the_attempt_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(_raw: object) -> None:
        raise RuntimeError("words of an item")

    monkeypatch.setattr(parse, "read_raw", broken)

    def handler(ws: ServerConnection) -> None:
        send(ws, post())
        ws.recv()

    with server(handler) as url:
        inbox = Inbox()
        receiver = Receiver(inbox, key=None, socket=lambda: Socket(url=url))
        assert receiver.attempt(threading.Event()) <= 1.2
    assert "unexpected error: RuntimeError" in caplog.text
    assert "words of an item" not in caplog.text


# A made-up socket, for what takes minutes and hours.


@dataclass
class Fake:
    """Time passes only in `receive`: `step` seconds at a time."""

    clock: Clock = field(default_factory=Clock)
    mono: float = 0.0
    step: float = 60.0
    messages: list[tuple[float, str]] = field(default_factory=list)  # (from this time on, raw)
    alive_at: float = 0.0
    opened: int = 0
    fail_at: float | None = None
    failure: stream.Kind = "refused"

    def open(self, _key: str | None) -> None:
        self.opened += 1
        self.alive_at = self.mono

    def pass_time(self, seconds: float) -> None:
        self.mono += seconds
        self.clock.forward(seconds=seconds)

    def receive(self, _timeout: float) -> str | None:
        self.pass_time(self.step)
        self.alive_at = self.mono
        if self.fail_at is not None and self.mono >= self.fail_at:
            raise TreeError(self.failure, 4000)
        if self.messages and self.messages[0][0] <= self.mono:
            return self.messages.pop(0)[1]
        return None

    def close(self) -> None:
        pass

    def receiver(self, inbox: Inbox) -> Receiver:
        return Receiver(
            inbox,
            key=None,
            socket=lambda: self,  # type: ignore[arg-type, return-value]
            clock=self.clock,
            monotonic=lambda: self.mono,
        )


def stop_after(fake: Fake, seconds: float) -> threading.Event:
    class Until(threading.Event):
        def is_set(self) -> bool:
            return fake.mono >= seconds

    return Until()


def test_silence_reconnects_once_and_is_noted(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="swellchart.worker")
    fake = Fake()
    receiver = fake.receiver(Inbox())
    stop = stop_after(fake, 5 * 3600)
    assert receiver.attempt(stop) == intake.FIRST_WAIT_S
    assert fake.mono == 3600
    receiver.attempt(stop)  # no second reconnect for the same silence
    assert (fake.opened, fake.mono) == (2, 5 * 3600)
    assert caplog.text.count("tree: silent") == 1


def test_a_message_long_after_the_last_proof_is_not_live() -> None:
    fake = Fake(step=40.0)
    fake.messages = [(0, json.dumps(post(at=NOW + timedelta(seconds=40))))]
    inbox = Inbox()
    fake.receiver(inbox).attempt(stop_after(fake, 40))
    [item] = inbox.take()
    assert not item.live


@pytest.mark.parametrize(
    ("behind", "live"), [(-6, False), (-5, True), (0, True), (120, True), (121, False)]
)
def test_live_needs_a_near_time(behind: int, live: bool) -> None:
    fake = Fake(step=10.0)
    at = NOW + timedelta(seconds=10 - behind)
    fake.messages = [(0, json.dumps(notice(at=at)))]
    inbox = Inbox()
    fake.receiver(inbox).attempt(stop_after(fake, 10))
    [item] = inbox.take()
    assert (item.live, item.seen_after) == (live, NOW)
    assert item.received_at == NOW + timedelta(seconds=10)


@pytest.mark.parametrize(("age", "live"), [(120, True), (121, False), (3 * 86400, False)])
def test_an_old_post_relayed_now_is_not_live(age: int, live: bool) -> None:
    fake = Fake(step=10.0)
    now = NOW + timedelta(seconds=10)
    message = post(at=now - timedelta(seconds=age)) | {"time": millis(now)}
    fake.messages = [(0, json.dumps(message))]
    inbox = Inbox()
    fake.receiver(inbox).attempt(stop_after(fake, 10))
    [item] = inbox.take()
    assert item.live is live


def test_a_clock_that_is_off_is_logged_once_an_hour(caplog: pytest.LogCaptureFixture) -> None:
    fake = Fake(step=10.0)
    late = json.dumps(post(at=NOW - timedelta(minutes=1)))
    fake.messages = [(0, late)] * 40
    fake.receiver(Inbox()).attempt(stop_after(fake, 400))
    assert caplog.text.count("a clock may be wrong") == 1


def test_what_is_not_understood_is_counted_once_an_hour(caplog: pytest.LogCaptureFixture) -> None:
    fake = Fake(step=600.0)
    fake.messages = [(0, json.dumps({"mood": "bitcoin words"}))] * 8
    fake.receiver(Inbox()).attempt(stop_after(fake, 4800))
    assert caplog.text.count("not understood; fields of one kind: mood") == 1
    assert "bitcoin words" not in caplog.text


def item(n: int, text: str | None = None) -> PushedItem:
    found = parse.read(post(serial=n, text=text or f"Bitcoin story {n}"))
    assert isinstance(found, parse.Parsed)
    return intake.pushed(found, received_at=NOW, seen_after=NOW, live=True)


def test_a_full_queue_drops_the_oldest_and_is_a_break() -> None:
    inbox = Inbox()
    for n in range(intake.QUEUE + 3):
        inbox.put(item(n))
    assert (len(inbox), inbox.dropped, inbox.broken) == (intake.QUEUE, 3, (NOW, NOW))
    assert inbox.take(1)[0].key == item(3).key


def test_what_is_put_back_keeps_its_order() -> None:
    inbox = Inbox()
    for n in (1, 2, 3):
        inbox.put(item(n))
    group = inbox.take(2)
    inbox.put_back(group)
    assert [i.title for i in inbox.take()] == [f"Bitcoin story {n}" for n in (1, 2, 3)]


def test_an_unexpected_store_error_does_not_lose_the_group(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Broken(MemoryNewsStore):
        def save_pushed(self, items: Any) -> int:
            if any("story 2" in i.title for i in items):
                raise RuntimeError("words of an item")
            return super().save_pushed(items)

    inbox, store = Inbox(), Broken()
    for n in (1, 2, 3):
        inbox.put(item(n))
    Writer(inbox, store, clock=Clock(), catch_up=lambda _now: []).tick()
    assert [r.title for r in store.rows(None, None, sources=[TREE])] == [
        "Bitcoin story 1",
        "Bitcoin story 3",
    ]
    assert inbox.broken == (NOW, NOW)
    assert "1 items could not be stored and are dropped: RuntimeError" in caplog.text
    assert "words of an item" not in caplog.text


def test_the_last_save_on_stop() -> None:
    inbox, store = Inbox(), MemoryNewsStore()
    for n in range(intake.GROUP + 5):
        inbox.put(item(n))
    stop = threading.Event()
    stop.set()
    Writer(inbox, store, clock=Clock()).run(stop)
    assert len(store.rows(None, None, sources=[TREE])) == intake.GROUP + 5


def test_the_last_save_waits_for_the_receiver() -> None:
    inbox, store = Inbox(), MemoryNewsStore()
    stop = threading.Event()
    stop.set()

    def late() -> None:
        time.sleep(0.2)
        inbox.put(item(1))

    receiver = threading.Thread(target=late)
    receiver.start()
    Writer(inbox, store, clock=Clock()).run(stop, receiver)
    assert len(store.rows(None, None, sources=[TREE])) == 1


def test_since_when_the_connection_is_up() -> None:
    inbox, store, clock = Inbox(), MemoryNewsStore(), Clock()

    def tick(writer: Writer, **later: float) -> str | None:
        inbox.heard = clock.forward(**later)
        writer.tick()
        return store.states()[TREE].etag

    writer = Writer(inbox, store, clock=clock)
    assert tick(writer) == NOW.isoformat()
    assert tick(writer, seconds=60) == NOW.isoformat()
    assert tick(Writer(inbox, store, clock=clock), seconds=170) == NOW.isoformat()  # a restart
    later = tick(Writer(inbox, store, clock=clock), seconds=181)  # too long down
    assert later == clock().isoformat()
    writer = Writer(inbox, store, clock=clock)
    assert tick(writer) == later
    broken = tick(writer, seconds=61)
    assert broken == clock().isoformat()


def test_the_writer_stores_and_marks_the_connection() -> None:
    inbox, store, clock = Inbox(), MemoryNewsStore(), Clock()
    writer = Writer(inbox, store, clock=clock)
    inbox.heard = NOW
    inbox.put(item(1))
    writer.tick()
    assert store.states()[TREE].read_at == NOW
    assert [r.title for r in store.rows(None, None, sources=[TREE])] == ["Bitcoin story 1"]
    inbox.heard = clock.forward(seconds=30)
    writer.tick()  # at most once a minute
    assert store.states()[TREE].read_at == NOW
    inbox.heard = clock.forward(seconds=30)
    writer.tick()
    assert store.states()[TREE].read_at == NOW + timedelta(minutes=1)
    inbox.heard = None
    inbox.failure = intake.Failure(ContextSourceError.UNREACHABLE, "tree: closed", clock(), clock())
    writer.tick()
    state = store.states()[TREE]
    assert (state.error, state.failures, state.read_at) == (
        ContextSourceError.UNREACHABLE,
        1,
        NOW + timedelta(minutes=1),
    )
    assert inbox.failure is None


def test_a_database_that_is_away_keeps_the_items(caplog: pytest.LogCaptureFixture) -> None:
    class Away(MemoryNewsStore):
        away = True

        def save_pushed(self, items: Any) -> int:
            if self.away:
                raise OperationalError("no database")
            return super().save_pushed(items)

    inbox, store, clock = Inbox(), Away(), Clock()
    writer = Writer(inbox, store, clock=clock)
    inbox.put(item(1))
    inbox.put(item(2))
    writer.tick()
    writer.tick()
    assert len(inbox) == 2
    assert caplog.text.count("tree: not stored") == 1
    store.away = False
    writer.tick()
    assert [r.title for r in store.rows(None, None, sources=[TREE])] == [
        "Bitcoin story 1",
        "Bitcoin story 2",
    ]


def test_a_refused_item_does_not_hold_back_the_others() -> None:
    class Picky(MemoryNewsStore):
        def save_pushed(self, items: Any) -> int:
            if any("story 2" in i.title for i in items):
                raise IntegrityError("refused")
            return super().save_pushed(items)

    inbox, store = Inbox(), Picky()
    for n in (1, 2, 3):
        inbox.put(item(n))
    Writer(inbox, store, clock=Clock()).tick()
    assert len(store.rows(None, None, sources=[TREE])) == 2
    assert len(inbox) == 0


def test_no_request_for_old_items_when_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(intake, "CATCH_UP_PERMITTED", False)
    inbox = Inbox()
    inbox.mark_break(NOW - timedelta(hours=1), NOW)
    Writer(inbox, MemoryNewsStore(), clock=Clock()).tick()
    assert inbox.broken is None


def test_the_list_is_asked_after_a_break_unless_switched_off() -> None:
    assert intake.CATCH_UP_PERMITTED
    assert Writer(Inbox(), MemoryNewsStore())._catch_up is intake.recent_items


def listing(asked: list[Any], *answer: Any) -> Callable[[Any], list[PushedItem]]:
    def listed(now: Any) -> list[PushedItem]:
        asked.append(now)
        transport = httpx.MockTransport(lambda _request: httpx.Response(200, json=list(answer)))
        return intake.recent_items(now, transport=transport)

    return listed


def test_catching_up_after_a_break() -> None:
    inbox, store, clock = Inbox(), MemoryNewsStore(), Clock()
    asked: list[Any] = []
    start = NOW - timedelta(minutes=10)
    inside = NOW - timedelta(minutes=5)
    answer = [
        post(serial=7, at=inside, text="Bitcoin inside"),
        "rubbish",
        notice(at=inside),
        post(serial=8, at=start - timedelta(seconds=121), text="Bitcoin before"),
        post(serial=10, at=start - timedelta(seconds=119), text="Bitcoin just before"),
        notice("Invented bitcoin later", at=NOW + timedelta(seconds=6), ident="n2"),
        # Posted long before, relayed within the break.
        post(serial=9, at=start - timedelta(days=3), text="Bitcoin old") | {"time": millis(inside)},
        {k: v for k, v in notice("Invented bitcoin, no time", ident="n3").items() if k != "time"},
    ]
    writer = Writer(inbox, store, clock=clock, catch_up=listing(asked, *answer))
    inbox.mark_break(start, NOW)
    writer.tick()
    assert asked == []  # that list is delayed
    clock.forward(minutes=3)
    writer.tick()
    writer.tick()
    assert len(asked) == 1
    rows = store.rows(None, None, sources=[TREE])
    assert sorted(r.title for r in rows) == [
        "Bitcoin inside",
        "Bitcoin just before",
        "Invented exchange lists a bitcoin product",
    ]
    assert [(r.live, r.seen_after) for r in rows] == [(False, None)] * 3
    assert [r.listed_at for r in sorted(rows, key=lambda r: r.id)] == [
        start - timedelta(seconds=119),  # stored in the order of their times
        inside,
        inside,
    ]
    inbox.mark_break(NOW, clock())
    clock.forward(minutes=4)
    writer.tick()  # not within five minutes of the last
    assert len(asked) == 1
    clock.forward(minutes=1)
    writer.tick()
    assert len(asked) == 2


@pytest.mark.parametrize(("age", "stored"), [(23, 1), (25, 0)])
def test_of_a_long_break_only_the_last_day(age: int, stored: int) -> None:
    inbox, store = Inbox(), MemoryNewsStore()
    at = NOW - timedelta(hours=age)
    writer = Writer(inbox, store, clock=Clock(), catch_up=listing([], notice(at=at)))
    inbox.mark_break(NOW - timedelta(days=9), NOW - timedelta(minutes=3))
    writer.tick()
    assert len(store.rows(None, None, sources=[TREE])) == stored


@pytest.mark.parametrize(("down", "found"), [(30, False), (61, True), (86400, True)])
def test_a_restart_of_the_worker_is_a_break_too(down: int, found: bool) -> None:
    inbox, store, clock = Inbox(), MemoryNewsStore(), Clock()
    inbox.heard = NOW
    Writer(inbox, store, clock=clock).tick()
    assert inbox.broken is None  # the first start: nothing was missed
    inbox.heard = clock.forward(seconds=down)
    Writer(inbox, store, clock=clock, catch_up=lambda _now: []).tick()
    assert inbox.broken == ((NOW, clock()) if found else None)


def test_a_list_that_could_not_be_saved_is_asked_again() -> None:
    class Away(MemoryNewsStore):
        away = True

        def save_pushed(self, items: Any) -> int:
            if self.away:
                raise OperationalError("no database")
            return super().save_pushed(items)

    inbox, store, clock, asked = Inbox(), Away(), Clock(), list[Any]()
    broken = (NOW - timedelta(minutes=10), NOW - timedelta(minutes=3))
    inside = notice(at=NOW - timedelta(minutes=5))
    writer = Writer(inbox, store, clock=clock, catch_up=listing(asked, inside))
    inbox.mark_break(*broken)
    writer.tick()
    assert (inbox.broken, len(inbox)) == (broken, 0)  # the break, not its items in the queue
    store.away = False
    clock.forward(minutes=5)
    writer.tick()
    assert (len(asked), len(store.stored), inbox.broken) == (2, 1, None)


def test_an_item_of_the_list_that_cannot_be_stored_is_dropped_alone() -> None:
    class Broken(MemoryNewsStore):
        def save_pushed(self, items: Any) -> int:
            if any("story 2" in i.title for i in items):
                raise RuntimeError("no")
            return super().save_pushed(items)

    inbox, store = Inbox(), Broken()
    at = NOW - timedelta(minutes=5)
    answer = [post(serial=n, at=at, text=f"Bitcoin story {n}") for n in (1, 2, 3)]
    writer = Writer(inbox, store, clock=Clock(), catch_up=listing([], *answer))
    inbox.mark_break(NOW - timedelta(minutes=10), NOW - timedelta(minutes=3))
    writer.tick()
    assert len(store.stored) == 2
    assert inbox.broken is None  # else it would be asked for again for ever


def test_the_whole_request_has_one_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """A server that sends a byte now and then meets every limit per read."""
    monkeypatch.setattr(intake, "CATCH_UP_WITHIN_S", 0.5)
    listener = sockets.create_server(("127.0.0.1", 0))
    done = threading.Event()

    def drip() -> None:
        connection, _ = listener.accept()
        with connection:
            connection.recv(4096)
            try:
                for byte in b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n" * 20:
                    if done.wait(0.05):
                        return
                    connection.sendall(bytes([byte]))
            except OSError:
                return

    threading.Thread(target=drip, daemon=True).start()
    port = listener.getsockname()[1]
    monkeypatch.setattr(intake, "CATCH_UP_URL", f"http://127.0.0.1:{port}/")
    started = time.monotonic()
    try:
        with pytest.raises(TimeoutError):
            intake.recent_items(NOW)
    finally:
        done.set()
        listener.close()
    assert time.monotonic() - started < 5


@pytest.mark.parametrize("name", ["denied_person", "invalid"])
def test_an_answer_to_the_login_is_not_searched(
    name: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="swellchart.worker")
    answer = json.dumps({"time": 1, "user": {"username": name, "id": "4421998", "isSub": False}})
    fake = Fake(step=1.0)
    fake.messages = [(0, answer)]
    inbox = Inbox()
    receiver = Receiver(
        inbox,
        key=KEY,
        socket=lambda: fake,  # type: ignore[arg-type, return-value]
        clock=fake.clock,
        monotonic=lambda: fake.mono,
    )
    receiver.refusals = 1
    fake.fail_at, fake.failure = 10, "refused"
    wait = receiver.attempt(threading.Event())
    assert "tree: login accepted" in caplog.text
    assert name not in caplog.text
    assert "4421998" not in caplog.text
    # The key works: what closes the connection later is no refusal.
    assert receiver.refusals == 0
    assert wait <= 1.2
    assert len(inbox) == 0


def test_no_request_while_stopping() -> None:
    inbox, asked = Inbox(), list[Any]()
    inbox.mark_break(NOW - timedelta(hours=1), NOW - timedelta(minutes=5))
    stop = threading.Event()
    stop.set()
    Writer(inbox, MemoryNewsStore(), clock=Clock(), catch_up=listing(asked)).run(stop)
    assert asked == []


def test_a_break_is_more_than_a_minute_and_never_the_first_start() -> None:
    fake = Fake(step=10.0)
    inbox = Inbox()
    receiver = fake.receiver(inbox)
    receiver.attempt(stop_after(fake, 10))
    assert inbox.broken is None
    fake.pass_time(50)
    receiver.attempt(stop_after(fake, 70))
    assert inbox.broken is None
    fake.pass_time(120)
    receiver.attempt(stop_after(fake, 200))
    assert inbox.broken == (NOW + timedelta(seconds=70), NOW + timedelta(seconds=190))


@pytest.mark.parametrize("answer", [httpx.Response(302), httpx.Response(200, json={"a": 1})])
def test_a_list_that_cannot_be_read(answer: httpx.Response) -> None:
    transport = httpx.MockTransport(lambda _request: answer)
    with pytest.raises((httpx.HTTPError, ValueError)):
        intake.recent_items(NOW, transport=transport)


def test_a_ping_every_twenty_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()  # the real pauses
    assert (stream.PING_EVERY_S, stream.PONG_WITHIN_S) == (20.0, 45.0)
    now = 0.0
    pings: list[float] = []

    class Line:
        latency = 0.0

        def recv(self, _timeout: float) -> str:
            raise TimeoutError

        def ping(self) -> threading.Event:
            pings.append(now)
            pong = threading.Event()
            if len(pings) < 3:
                pong.set()
            return pong

    socket = Socket(clock=lambda: now)
    socket._connection = Line()  # type: ignore[assignment]

    def listen() -> None:
        nonlocal now
        for second in range(200):
            now = float(second)
            socket.receive(1.0)

    with pytest.raises(TreeError, match="no_pong"):
        listen()
    assert pings[:3] == [20, 40, 60]
    assert now == 105  # 45 s after the first ping without an answer
    assert socket.round_trips == []


def test_a_redirect_is_not_followed() -> None:
    reached: list[str] = []

    def target(ws: ServerConnection) -> None:
        reached.append(str(ws.recv()))

    with server(target) as elsewhere:

        def process(connection: ServerConnection, _request: Any) -> Any:
            answer = connection.respond(HTTPStatus.TEMPORARY_REDIRECT, "moved\n")
            answer.headers["Location"] = elsewhere
            return answer

        with serving(lambda _ws: None, process) as url:
            inbox = Inbox()
            receiver = Receiver(inbox, key=KEY, socket=lambda: Socket(url=url))
            receiver.attempt(threading.Event())
    assert reached == []
    assert inbox.failure is not None
    assert inbox.failure.note == "tree: connect (307)"


def proxied(monkeypatch: pytest.MonkeyPatch) -> None:
    """A proxy from the environment that nothing answers at: whatever used it would fail."""
    for name in ("ws_proxy", "wss_proxy", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
        monkeypatch.setenv(name.upper(), "http://127.0.0.1:1")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    # Without this the library goes past a proxy for an address of this machine.
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda _host: False)


def test_a_proxy_from_the_environment_is_not_used(monkeypatch: pytest.MonkeyPatch) -> None:
    proxied(monkeypatch)

    def handler(ws: ServerConnection) -> None:
        ws.recv()

    with server(handler) as url:
        socket = Socket(url=url)
        socket.open(None)
        socket.close()


class _List(BaseHTTPRequestHandler):
    status = 200

    def do_GET(self) -> None:
        if self.status != 200 and self.path == "/list":
            self.send_response(self.status)
            self.send_header("Location", "/elsewhere")
            self.end_headers()
            return
        body = json.dumps([post()]).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        pass


@pytest.mark.parametrize("status", [200, 302])
def test_the_list_is_asked_directly(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """No proxy, and no redirect followed."""
    proxied(monkeypatch)
    monkeypatch.setattr(_List, "status", status)
    web = ThreadingHTTPServer(("127.0.0.1", 0), _List)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    monkeypatch.setattr(intake, "CATCH_UP_URL", f"http://127.0.0.1:{web.server_port}/list")
    try:
        if status == 200:
            assert len(intake.recent_items(NOW)) == 1
        else:
            with pytest.raises(httpx.HTTPStatusError):
                intake.recent_items(NOW)
    finally:
        web.shutdown()
        web.server_close()


def test_the_threads_start_store_and_stop(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    # The test server's own lines would hold the login.
    quiet_server_logger()
    store = MemoryNewsStore()

    def handler(ws: ServerConnection) -> None:
        ws.recv()
        send(ws, post(), post(), notice())  # one twice
        ws.recv()

    with server(handler) as url:
        stop, threads = intake.start(store, key=KEY, url=url)
        wait_for(lambda: len(store.rows(None, None, sources=[TREE])) == 2)
        wait_for(lambda: TREE in store.states())
        stop.set()
        for thread in threads:
            thread.join(5)
            assert not thread.is_alive()
    assert KEY not in caplog.text
    assert "Bitcoin" not in caplog.text


def test_the_check_prints_shapes_and_no_text(tmp_path: Any) -> None:
    lines: list[str] = []
    sample = tmp_path / "sample.jsonl"

    def handler(ws: ServerConnection) -> None:
        send(ws, post(text="Bitcoin very secret words"), notice(), "pong")
        ws.recv()

    with server(handler) as url:
        code = run_check(0.02, key=None, sample=sample, socket=Socket(url=url), out=lines.append)
    said = "\n".join(lines)
    assert code == 0
    assert "messages: 3, not a JSON object: 1" in said
    assert "wublockchain" in said
    assert "secret words" not in said
    assert "Invented exchange" not in said
    assert len(sample.read_text().splitlines()) == 3


def test_the_check_says_when_nothing_answers() -> None:
    lines: list[str] = []
    code = run_check(
        0.01, key=None, sample=None, socket=Socket(url="ws://127.0.0.1:1"), out=lines.append
    )
    assert code == 1
    assert any("connection ended" in line and "connect" in line for line in lines)


def test_the_real_address_is_the_one_fixed_in_code() -> None:
    assert stream.URL == "wss://news.treeofalpha.com/ws"
    with pytest.raises(TreeError):
        Socket(url="ws://127.0.0.1:1").open(None)


def test_held_back_repeat_is_decided_by_the_store() -> None:
    store = MemoryNewsStore()
    store.save_pushed([item(1, "Bitcoin same words"), item(2, "Bitcoin same words")])
    assert [held for _, held, _ in store.pushed.values()] == [None, NewsHeldBack.REPEAT]
