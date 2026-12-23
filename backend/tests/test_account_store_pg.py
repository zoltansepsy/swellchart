"""Integration tests for PostgresAccountStore. They need a database with the migrations applied:
set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped.

The pool holds one connection, so a method that opened a second inside a transaction would hang.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.account.model import SealedKey
from swellchart.account.store import PostgresAccountStore
from swellchart.domain import (
    AccountReason,
    AccountStatus,
    EventType,
    FillKind,
    FillSide,
    MarginMode,
)

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

NOW = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, open=True, timeout=10) as pool:
        yield pool


@pytest.fixture
def store(pool: ConnectionPool) -> PostgresAccountStore:
    return PostgresAccountStore(pool)


@pytest.fixture
def members(pool: ConnectionPool) -> Iterator[tuple[UUID, UUID]]:
    users = (uuid4(), uuid4())
    with pool.connection() as conn:
        for user in users:
            conn.execute(
                "insert into auth.users (id, instance_id, aud, role, email) values (%s, "
                "'00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', %s)",
                [user, f"{user}@example.test"],
            )
            conn.execute(
                "insert into private.app_user (user_id, role, must_change_password) "
                "values (%s, 'trader', false)",
                [user],
            )
    yield users
    with pool.connection() as conn:
        conn.execute("delete from auth.users where id = any(%s)", [list(users)])


def run(pool: ConnectionPool, sql: str, params: list[Any]) -> list[Any]:
    with pool.connection() as conn:
        cursor = conn.execute(sql, params)
        return cursor.fetchall() if cursor.description else []


def sealed(n: int) -> SealedKey:
    return SealedKey(bytes([n]) * 60, f"key-{n}")


def account_of(pool: ConnectionPool, user: UUID) -> int:
    [(account,)] = run(pool, "select id from exchange_account where user_id = %s", [user])
    return int(account)


def seed(pool: ConnectionPool, user: UUID) -> None:
    """What the worker would have synced, and what it would have told."""
    account = account_of(pool, user)
    for hour, equity in ((2, "1.5"), (1, "12345678901.123456789")):
        run(
            pool,
            "insert into account_snapshot (account_id, ts, read_at, equity_usd, coins) "
            "values (%s, %s, %s, %s, %s)",
            [
                account,
                NOW - timedelta(hours=hour),
                NOW - timedelta(hours=hour),
                Decimal(equity),
                Jsonb({"USDT": {"wallet": "2.5", "order_im": None}}),
            ],
        )
    run(
        pool,
        "insert into position (account_id, symbol, position_idx, ts, side, qty, entry_price, "
        "settle_coin, auto_add_margin, stop, stop_qty, exits) values (%s, 'ZZZUSDT', 0, %s, "
        "'short', 0.3, 100.000000000000000001, 'USDT', true, 110, 0.1, %s)",
        [account, NOW, Jsonb([{"kind": "stop", "price": "110", "qty": None, "source": "order"}])],
    )
    for n in range(5):
        run(
            pool,
            "insert into execution (account_id, user_id, exec_id, order_id, symbol, ts, side, "
            "kind, qty, price, fee, fee_coin, maker) values (%s, %s, %s, 'o', %s, %s, 'sell', "
            "'trade', 0.1, 100, -0.01, 'USDT', true)",
            [account, user, f"e{n}", "BTCUSDT" if n else "ETHUSDT", NOW - timedelta(n // 2)],
        )
    run(
        pool,
        "insert into event (type, user_id, payload) values ('account', %s, '{}'), "
        "('plan', %s, '{}')",
        [user, user],
    )
    run(
        pool,
        "insert into alert (user_id, type, dedupe_key, summary, message, status, sent_at) values "
        "(%s, 'position_no_stop', 'a', 's', 'm', 'pending', null), "
        "(%s, 'account_key', 'b', 's', 'm', 'sent', now()), "
        "(%s, 'new_plan', 'c', 's', 'm', 'pending', null)",
        [user, user, user],
    )


def test_a_key_is_saved_and_replaced(
    pool: ConnectionPool, store: PostgresAccountStore, members: tuple[UUID, UUID]
) -> None:
    user, _ = members
    assert store.connection(user) is None
    store.save_key(user, sealed(1), "Main", NOW)
    found = store.connection(user)
    assert found is not None
    assert (found.status, found.reason, found.label, found.snapshot) == (
        AccountStatus.CHECKING,
        None,
        "Main",
        None,
    )
    seed(pool, user)
    run(
        pool,
        "update exchange_account set status = 'stopped', reason = 'can_withdraw', "
        "sealed_key = null, seal_key_id = null, checked_at = %s, read_only = true, "
        "can_withdraw = true, personal_key = true, ip_bound = true, account_type = 5, "
        "margin_mode = 'cross', key_expires_at = %s, expiry_warned_days = 2, uid_digest = 'd', "
        "failing_since = %s, last_sync_at = %s where user_id = %s",
        [NOW, NOW, NOW, NOW, user],
    )
    account = account_of(pool, user)

    later = NOW + timedelta(minutes=1)
    store.save_key(user, sealed(2), None, later)
    found = store.connection(user)
    assert found is not None
    assert (found.account_id, found.status, found.reason, found.label, found.key_saved_at) == (
        account,
        AccountStatus.CHECKING,
        None,
        None,
        later,
    )
    assert (found.checked_at, found.read_only, found.can_withdraw, found.margin_mode) == (
        None,
        None,
        None,
        None,
    )
    assert (found.key_expires_at, found.failing_since, found.last_sync_at) == (None, None, NOW)
    [(version, ciphertext, key_id, digest)] = run(
        pool,
        "select key_version, sealed_key, seal_key_id, uid_digest from exchange_account "
        "where user_id = %s",
        [user],
    )
    # The synced rows and the digest stay until the worker has checked who the new key is.
    assert (version, bytes(ciphertext), key_id, digest) == (2, bytes([2]) * 60, "key-2", "d")
    assert len(store.positions(user)) == 1


def test_what_was_synced_is_read_exactly_and_only_by_its_member(
    pool: ConnectionPool, store: PostgresAccountStore, members: tuple[UUID, UUID]
) -> None:
    user, other = members
    store.save_key(user, sealed(1), None, NOW)
    seed(pool, user)
    found = store.connection(user)
    assert found is not None
    assert found.snapshot is not None
    assert found.snapshot.equity_usd == Decimal("12345678901.123456789")
    assert found.state_read_at is None
    run(pool, "update exchange_account set state_read_at = %s where user_id = %s", [NOW, user])
    again = store.connection(user)
    assert again is not None
    assert again.state_read_at == NOW
    [coin] = found.snapshot.coins
    assert (coin.coin, coin.wallet, coin.order_im) == ("USDT", Decimal("2.5"), None)
    [position] = store.positions(user)
    assert position.entry_price == Decimal("100.000000000000000001")
    assert (position.instrument, position.stop_qty, position.auto_add_margin) == (
        None,
        Decimal("0.1"),
        True,
    )
    assert [(e.kind, e.price, e.qty) for e in position.exits] == [("stop", Decimal("110"), None)]

    def ids(**asked: Any) -> list[str]:
        asked = {"limit": 50, "symbol": None, "before": None} | asked
        return [f.exec_id for f in store.executions(user, **asked)]

    assert ids() == ["e1", "e0", "e3", "e2", "e4"]
    assert ids(limit=2) == ["e1", "e0"]
    assert ids(before=(NOW, "e0")) == ["e3", "e2", "e4"]
    assert ids(symbol="ETHUSDT") == ["e0"]

    assert store.connection(other) is None
    assert store.positions(other) == []
    assert store.executions(other, limit=50, symbol=None, before=None) == []
    store.save_key(other, sealed(2), None, NOW)
    assert store.positions(other) == []
    assert store.executions(other, limit=50, symbol=None, before=None) == []


def test_disconnecting_removes_exactly_this_members_rows(
    pool: ConnectionPool, store: PostgresAccountStore, members: tuple[UUID, UUID]
) -> None:
    user, other = members
    for n, member in enumerate(members):
        store.save_key(member, sealed(n), None, NOW)
        seed(pool, member)
    account = account_of(pool, user)

    def state(member: UUID) -> dict[str, list[Any]]:
        return {
            "events": run(
                pool,
                "select type, payload->>'kind' from event where user_id = %s order by 1, 2",
                [member],
            ),
            "alerts": run(
                pool,
                "select type, status, reason from alert where user_id = %s order by 1",
                [member],
            ),
        }

    before = state(other)
    assert store.disconnect(user, NOW) is True
    assert store.connection(user) is None
    for table in ("account_snapshot", "position", "execution"):
        [(left,)] = run(pool, f"select count(*) from {table} where account_id = %s", [account])  # noqa: S608
        assert left == 0, table
    assert state(user) == {
        "events": [("account", "disconnected"), ("plan", None)],
        "alerts": [
            ("account_key", "sent", None),
            ("new_plan", "pending", None),
            ("position_no_stop", "expired", "outdated"),
        ],
    }
    assert state(other) == before
    assert store.positions(other) != []

    # Nothing left to disconnect: nothing written, no event.
    assert store.disconnect(user, NOW) is False
    assert len(state(user)["events"]) == 2


@pytest.mark.parametrize(
    ("constraint", "enum"),
    [
        ("exchange_account_status_known", AccountStatus),
        ("exchange_account_reason_known", AccountReason),
        ("exchange_account_margin_mode_known", MarginMode),
        ("execution_side_known", FillSide),
        ("execution_kind_known", FillKind),
        ("event_type_check", EventType),
    ],
)
def test_the_checks_mirror_the_enums(
    pool: ConnectionPool, constraint: str, enum: type[StrEnum]
) -> None:
    [(definition,)] = run(
        pool, "select pg_get_constraintdef(oid) from pg_constraint where conname = %s", [constraint]
    )
    assert set(re.findall(r"'([a-z_]+)'", definition)) == {m.value for m in enum}
