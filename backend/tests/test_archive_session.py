"""The archive refuses a connection that is not one server session (transaction poolers)."""

from __future__ import annotations

from datetime import date
from types import TracebackType
from typing import Any

import psycopg
import pytest

from swellchart.data import archive_store
from swellchart.data.archive import ArchiveError
from swellchart.data.archive_store import (
    PostgresArchiveStore,
    check_session,
    hold_backfill_locks,
)


class FakeResult:
    def __init__(self, row: tuple[Any, ...] | None) -> None:
        self._row = row

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._row


class FakeConnection:
    """pg_backend_pid() answers come from `pids`; everything else is recorded."""

    def __init__(self, pids: list[int]) -> None:
        self.pids = list(pids)
        self.statements: list[str] = []

    def execute(self, query: str, params: object = None) -> FakeResult:
        self.statements.append(query)
        if "pg_backend_pid" in query:
            return FakeResult((self.pids.pop(0),))
        return FakeResult((True,))

    def __enter__(self) -> FakeConnection:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        return None


def connect_to(conn: FakeConnection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: conn)


def test_one_server_session_passes() -> None:
    check_session(FakeConnection([7, 7]))


def test_a_transaction_pooler_is_refused_with_a_clear_message() -> None:
    with pytest.raises(ArchiveError, match=r"session-mode.*5432.*6543"):
        check_session(FakeConnection([7, 8]))


def test_the_run_lock_refuses_before_taking_a_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = FakeConnection([1, 2])
    connect_to(conn, monkeypatch)
    store = PostgresArchiveStore()
    monkeypatch.setattr(archive_store, "_conninfo", lambda pool: "postgresql://x")
    with pytest.raises(ArchiveError, match="session-mode"), store.run_lock():
        pytest.fail("the run must not start")
    assert not any("advisory" in s for s in conn.statements)


def test_the_run_lock_works_on_one_session(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = FakeConnection([5, 5])
    connect_to(conn, monkeypatch)
    monkeypatch.setattr(archive_store, "_conninfo", lambda pool: "postgresql://x")
    with PostgresArchiveStore().run_lock() as held:
        assert held
    assert any("pg_advisory_unlock" in s for s in conn.statements)


def test_the_backfill_lock_refuses_a_pooler_too(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = FakeConnection([1, 2])
    connect_to(conn, monkeypatch)
    with (
        pytest.raises(ArchiveError, match="session-mode"),
        hold_backfill_locks([3], conninfo="postgresql://x"),
    ):
        pytest.fail("the step must not start")
    assert not any("pg_advisory_lock" in s for s in conn.statements)


def test_several_backfill_locks_are_taken_in_order_and_released(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    taken: list[Any] = []

    class Recording(FakeConnection):
        def execute(self, query: str, params: object = None) -> FakeResult:
            if "advisory" in query:
                taken.append((query.split("(")[0].split()[-1], params))
            return super().execute(query, params)

    connect_to(Recording([4, 4]), monkeypatch)
    with hold_backfill_locks({9, 2, 5}, conninfo="postgresql://x"):
        pass
    assert taken == [
        ("pg_advisory_lock", [11, 2]),
        ("pg_advisory_lock", [11, 5]),
        ("pg_advisory_lock", [11, 9]),
        ("pg_advisory_unlock", [11, 2]),
        ("pg_advisory_unlock", [11, 5]),
        ("pg_advisory_unlock", [11, 9]),
    ]


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u:p@aws-0-eu.pooler.supabase.com:6543/postgres",
        "postgresql://u:p@host/postgres?port=6543",
        "host=h port=6543 dbname=postgres",
    ],
)
def test_port_6543_is_refused_before_connecting(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_connect(*args: Any, **kwargs: Any) -> None:
        pytest.fail("must not connect")

    monkeypatch.setattr(psycopg, "connect", no_connect)
    with pytest.raises(ArchiveError, match="6543"), hold_backfill_locks([1], conninfo=url):
        pytest.fail("the step must not start")
    monkeypatch.setattr(archive_store, "_conninfo", lambda pool: url)
    with pytest.raises(ArchiveError, match="6543"), PostgresArchiveStore().run_lock():
        pytest.fail("the run must not start")
    with pytest.raises(ArchiveError, match="6543"):
        PostgresArchiveStore(_FakePool()).compact_month(date(2011, 9, 1), lock_timeout_s=1)  # type: ignore[arg-type]


class _FakePool:
    conninfo = "postgresql://u:p@h:6543/postgres"
