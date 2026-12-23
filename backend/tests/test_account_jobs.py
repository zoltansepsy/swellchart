"""The worker's account jobs (M9·1): off without the key, and never in the worker's way."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from apscheduler.schedulers.blocking import BlockingScheduler
from pydantic import SecretStr

from swellchart.account import route as route_module
from swellchart.account.model import AccountRef
from swellchart.account.route import DirectRoute, RelayRoute
from swellchart.account.seal import ApiKey, generate_seal_keys
from swellchart.env import RelaySecrets, WorkerSecrets
from swellchart.worker import account_jobs
from swellchart.worker.__main__ import build_scheduler
from tests.account_fakes import MemorySyncStore
from tests.bybit_fakes import KEY, NOW, SECRET
from tests.relay_fakes import keypair


def secrets(value: str | None) -> WorkerSecrets:
    return WorkerSecrets(
        _env_file=None,
        bybit_key_seal_private_key=None if value is None else SecretStr(value),
    )


def ids(scheduler: BlockingScheduler) -> set[str]:
    return {job.id for job in scheduler.get_jobs()}


def use(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    monkeypatch.setattr(account_jobs, "WorkerSecrets", lambda: secrets(value))


@pytest.fixture(autouse=True)
def no_relay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(account_jobs, "RelaySecrets", lambda: RelaySecrets(_env_file=None))
    for name in list(os.environ):
        if name.upper().startswith("BYBIT_RELAY_"):
            monkeypatch.delenv(name)


def forbid_the_database(monkeypatch: pytest.MonkeyPatch) -> None:
    def never(*args: Any) -> None:
        raise AssertionError("no account store without the key")

    monkeypatch.setattr(account_jobs, "PostgresAccountSyncStore", never)


@pytest.mark.parametrize("value", [None, "", "  ", "not a key", "PUBLIC"])
def test_without_a_usable_key_the_worker_starts_as_before(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, value: str | None
) -> None:
    caplog.set_level(logging.INFO)
    if value == "PUBLIC":  # the two halves swapped
        value = generate_seal_keys().public
    use(monkeypatch, value)
    forbid_the_database(monkeypatch)
    scheduler = build_scheduler()
    before = ids(scheduler)
    account_jobs.add_account_jobs(scheduler)
    assert ids(scheduler) == before
    [line] = [r for r in caplog.records if "account sync" in r.getMessage()]
    assert "off" in line.getMessage()
    if value and value.strip():
        assert value not in caplog.text


def test_with_the_key_it_adds_its_three_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, generate_seal_keys().private)
    monkeypatch.setattr(account_jobs, "PostgresAccountSyncStore", MemorySyncStore)
    scheduler = build_scheduler()
    account_jobs.add_account_jobs(scheduler)
    assert {"accounts", "accounts_overdue", "accounts_prune"} <= ids(scheduler)


def test_a_failure_to_build_does_not_stop_the_worker(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(**kwargs: Any) -> None:
        raise RuntimeError("a value")

    monkeypatch.setattr(account_jobs, "build_account_worker", broken)
    account_jobs.add_account_jobs(build_scheduler())
    assert "could not start: RuntimeError" in caplog.text
    assert "a value" not in caplog.text


def test_overdue_waits_until_the_worker_has_been_up_fifteen_minutes() -> None:
    ref = AccountRef(1, uuid4(), 1)
    store = MemorySyncStore(ref)
    now = [NOW]

    def clock() -> datetime:
        return now[0]

    worker = account_jobs.build_account_worker(
        secrets=secrets(generate_seal_keys().private), store=store, clock=clock
    )
    assert worker is not None
    scheduler = BlockingScheduler(timezone="UTC")
    account_jobs.register_account_jobs(scheduler, worker, clock)
    jobs = {job.id: job.func for job in scheduler.get_jobs()}

    jobs["accounts_overdue"]()
    assert store.calls == []
    now[0] += timedelta(minutes=15)
    jobs["accounts_overdue"]()
    assert store.calls == [("overdue", NOW), ("reported", ref)]
    jobs["accounts_prune"]()
    assert store.named("pruned") == [now[0]]


def test_a_failing_job_logs_no_text(caplog: pytest.LogCaptureFixture) -> None:
    store = MemorySyncStore()

    def down() -> list[AccountRef]:
        raise RuntimeError("Failing row contains (3.31216591)")

    store.active = down  # type: ignore[method-assign]
    worker = account_jobs.build_account_worker(
        secrets=secrets(generate_seal_keys().private), store=store
    )
    assert worker is not None
    scheduler = BlockingScheduler(timezone="UTC")
    account_jobs.register_account_jobs(scheduler, worker, lambda: NOW)
    {job.id: job.func for job in scheduler.get_jobs()}["accounts"]()
    assert "accounts job failed: RuntimeError" in caplog.text
    assert "3.31216591" not in caplog.text


def test_mark_prices_are_read_once_a_minute() -> None:
    store = MemorySyncStore()
    asked: list[int] = []
    store.mark_price = lambda i, after: asked.append(i)  # type: ignore[method-assign,assignment]
    mark = account_jobs.shared_marks(store)
    for seconds in (0, 30, 61):
        mark(3, NOW + timedelta(seconds=seconds))
    assert asked == [3, 3]


class FakeTunnel:
    started = 0

    def __init__(self, settings: Any, targets: Any) -> None:
        pass

    def start(self) -> None:
        FakeTunnel.started += 1


def relay_secrets(**values: Any) -> RelaySecrets:
    return RelaySecrets(_env_file=None, **values)


@pytest.mark.parametrize("relayed", [False, True])
def test_the_route_of_the_accounts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    relayed: bool,
) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(route_module, "RelayTunnel", FakeTunnel)
    FakeTunnel.started = 0
    routes: list[object] = []

    def reader(*args: Any, route: object, **options: Any) -> FakeReader:
        routes.append(route)
        return FakeReader()

    def stream(*args: Any, route: object, **options: Any) -> None:
        routes.append(route)

    monkeypatch.setattr(account_jobs, "BybitReader", reader)
    monkeypatch.setattr(account_jobs, "PrivateStream", stream)
    values: dict[str, Any] = {}
    if relayed:
        values = {
            "bybit_relay_address": "192.0.2.7",
            "bybit_relay_host_key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "A" * 43,
            "bybit_relay_private_key": SecretStr(keypair(tmp_path / "key")[0]),
        }
    worker = account_jobs.build_account_worker(
        secrets=secrets(generate_seal_keys().private),
        relay=relay_secrets(**values),
        store=MemorySyncStore(),
    )
    assert worker is not None
    for _ in range(2):
        worker.supervisor._make_session(AccountRef(1, uuid4(), 1), ApiKey(KEY, SECRET))
    assert len(routes) == 4
    assert len({id(route) for route in routes}) == 1  # one tunnel for every account
    assert isinstance(routes[0], RelayRoute if relayed else DirectRoute)
    assert FakeTunnel.started == int(relayed)
    how = "through the relay" if relayed else "directly"
    assert f"Bybit account sync on, {how}" in caplog.text


class FakeReader:
    def now_ms(self) -> int:
        return 0


def test_half_a_relay_setting_switches_the_sync_off(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    forbid_the_database(monkeypatch)
    worker = account_jobs.build_account_worker(
        secrets=secrets(generate_seal_keys().private),
        relay=relay_secrets(bybit_relay_address="relay.example"),
    )
    assert worker is None
    [line] = [r.getMessage() for r in caplog.records if "account sync" in r.getMessage()]
    assert line == "Bybit account sync off: BYBIT_RELAY_HOST_KEY is not set"
    assert "relay.example" not in caplog.text
