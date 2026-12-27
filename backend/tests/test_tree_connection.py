"""The connection to Tree News and what is done with what arrives, against a server on this
machine, or a made-up socket and clock. No test reaches Tree."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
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
from tests.tree_fakes import deaf_server, notice, post, quiet_server_logger, send, server

KEY = "sentinel-tree-key-91c4"
TREE = NewsSource.TREE


@pytest.fixture(autouse=True)
def quick_pings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stream, "PING_EVERY_S", 0.2)
    monkeypatch.setattr(stream, "PONG_WITHIN_S", 2.0)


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
    assert "connected and logged in" in caplog.text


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
        waits = [receiver.attempt(threading.Event()) for _ in range(2)]
    assert waits == [3600, 7200]
    assert inbox.failure is not None
    assert inbox.failure.error is ContextSourceError.REFUSED
    assert KEY not in caplog.text + inbox.failure.note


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

    def open(self, _key: str | None) -> None:
        self.opened += 1
        self.alive_at = self.mono

    def pass_time(self, seconds: float) -> None:
        self.mono += seconds
        self.clock.forward(seconds=seconds)

    def receive(self, _timeout: float) -> str | None:
        self.pass_time(self.step)
        self.alive_at = self.mono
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
    assert (len(inbox), inbox.dropped, inbox.broken) == (intake.QUEUE, 3, NOW)
    assert inbox.take(1)[0].key == item(3).key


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


def test_no_request_for_old_items_without_the_permission() -> None:
    assert not intake.CATCH_UP_PERMITTED
    inbox = Inbox()
    inbox.broken = NOW - timedelta(hours=1)
    Writer(inbox, MemoryNewsStore(), clock=Clock()).tick()
    assert inbox.broken is None


def test_catching_up_after_a_break() -> None:
    inbox, store, clock = Inbox(), MemoryNewsStore(), Clock()
    asked: list[Any] = []

    def listed(now: Any) -> list[PushedItem]:
        asked.append(now)
        answer = [post(serial=7), "rubbish", notice()]
        transport = httpx.MockTransport(lambda _request: httpx.Response(200, json=answer))
        return intake.recent_items(now, transport=transport)

    writer = Writer(inbox, store, clock=clock, catch_up=listed)
    inbox.broken = NOW
    writer.tick()
    assert asked == []  # that list is delayed
    clock.forward(minutes=3)
    writer.tick()
    writer.tick()
    assert len(asked) == 1
    rows = store.rows(None, None, sources=[TREE])
    assert [(r.live, r.seen_after) for r in rows] == [(False, None)] * 2
    assert rows[0].listed_at == NOW  # the source's own time
    inbox.broken = clock()
    clock.forward(minutes=4)
    writer.tick()  # not within five minutes of the last
    assert len(asked) == 1
    clock.forward(minutes=1)
    writer.tick()
    assert len(asked) == 2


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
    assert inbox.broken is not None


@pytest.mark.parametrize("answer", [httpx.Response(302), httpx.Response(200, json={"a": 1})])
def test_a_list_that_cannot_be_read(answer: httpx.Response) -> None:
    transport = httpx.MockTransport(lambda _request: answer)
    with pytest.raises((httpx.HTTPError, ValueError)):
        intake.recent_items(NOW, transport=transport)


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
