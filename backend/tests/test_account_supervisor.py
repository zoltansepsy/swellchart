"""Which sessions run (M9·1)."""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

from swellchart.account.model import AccountRef
from swellchart.account.seal import ApiKey, KeyOpener, KeySealer, generate_seal_keys
from swellchart.account.supervisor import AccountSupervisor
from swellchart.domain import AccountReason, AccountStatus
from tests.account_fakes import MemorySyncStore
from tests.bybit_fakes import KEY, NOW, SECRET

PAIR = generate_seal_keys()


class FakeSession:
    def __init__(self, die: bool = False) -> None:
        self.die = die
        self.started = threading.Event()
        self.stopped = threading.Event()

    def run(self, stop: threading.Event) -> None:
        self.started.set()
        if not self.die:
            stop.wait(10)
        self.stopped.set()


class World:
    def __init__(self, sealing: str = PAIR.public) -> None:
        self.ref = AccountRef(1, uuid4(), 1)
        self.store = MemorySyncStore(self.ref)
        self.store.sealed[1] = KeySealer(sealing).seal(self.ref.user_id, KEY, SECRET)
        self.sessions: list[tuple[AccountRef, FakeSession]] = []
        self.die = False
        self.now = NOW
        self.supervisor = AccountSupervisor(
            self.store, KeyOpener(PAIR.private), self.make, clock=lambda: self.now
        )

    def make(self, ref: AccountRef, key: ApiKey) -> FakeSession:
        session = FakeSession(self.die)
        self.sessions.append((ref, session))
        return session


def test_one_session_per_key_replaced_and_stopped_with_it() -> None:
    world = World()
    world.supervisor.sync()
    world.supervisor.sync()
    [(_, first)] = world.sessions
    assert first.started.wait(5)

    world.store.refs = [replace(world.ref, key_version=2)]
    world.supervisor.sync()
    assert first.stopped.wait(5)
    assert [ref.key_version for ref, _ in world.sessions] == [1, 2]

    world.store.refs = []  # disconnected, or the key refused
    world.supervisor.sync()
    assert world.sessions[1][1].stopped.wait(5)
    assert len(world.sessions) == 2


def test_a_dead_thread_is_started_again_at_most_once_a_minute() -> None:
    world = World()
    world.die = True
    world.supervisor.sync()
    assert world.sessions[0][1].stopped.wait(5)
    for thread in threading.enumerate():
        if thread.name == "bybit-account-1":
            thread.join(5)
    world.supervisor.sync()
    assert len(world.sessions) == 1
    world.now += timedelta(minutes=1)
    world.supervisor.sync()
    assert len(world.sessions) == 2
    world.supervisor.stop_all()


def test_a_key_sealed_for_another_sealing_key_is_refused() -> None:
    world = World(sealing=generate_seal_keys().public)
    world.supervisor.sync()
    assert world.sessions == []
    assert world.store.named("problem") == [
        (AccountStatus.STOPPED, AccountReason.SEALING_KEY_CHANGED)
    ]


def test_a_hung_session_holds_up_nothing() -> None:
    world = World()
    release = threading.Event()

    class Hung(FakeSession):
        def run(self, stop: threading.Event) -> None:
            self.started.set()
            release.wait(30)  # a call that does not come back, whatever it is told

    hung = Hung()
    world.supervisor._make_session = lambda ref, key: hung
    world.supervisor.sync()
    assert hung.started.wait(5)

    world.supervisor._make_session = world.make
    world.store.refs = [replace(world.ref, key_version=2)]
    began = time.monotonic()
    world.supervisor.sync()
    world.supervisor.sync()
    assert time.monotonic() - began < 2
    [(ref, replacement)] = world.sessions
    assert ref.key_version == 2
    assert replacement.started.wait(5)
    release.set()
    world.supervisor.stop_all()
