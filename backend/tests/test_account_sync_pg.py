"""The worker's half of the account store on Postgres. Needs SWELLCHART_TEST_DATABASE_URL (see the
README) or it is skipped.

The pool holds one connection, so a method that opened a second inside a transaction would hang.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.account import parse
from swellchart.account.model import (
    AccountRef,
    Fill,
    KeyFacts,
    PositionFlag,
    SealedKey,
)
from swellchart.account.store import PostgresAccountStore
from swellchart.account.sync_store import PostgresAccountSyncStore
from swellchart.alerts.store import PostgresAlertStore
from swellchart.domain import AccountReason, AccountStatus, MarginMode
from tests.account_fakes import protected
from tests.bybit_fakes import ACCOUNT_INFO, EXECUTION, FEE_RATE, QUERY_API, WALLET
from tests.pg_traffic import Traffic, traffic_pool

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

NOW = datetime.now(UTC).replace(microsecond=0)
MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)

FACTS = parse.key_facts(QUERY_API)
INFO = parse.account_info(ACCOUNT_INFO)
CROSS = replace(INFO, margin_mode=MarginMode.CROSS)
MONEY = parse.wallet(WALLET)
FEES = parse.fee_rates(FEE_RATE)
_FILL = parse.fill(EXECUTION)


def fill(exec_id: str, ts: datetime = NOW, symbol: str = "BTCUSDT") -> Fill:
    assert _FILL is not None
    return replace(_FILL, exec_id=exec_id, ts=ts, symbol=symbol)


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, open=True, timeout=10) as pool:
        yield pool


@pytest.fixture
def store(pool: ConnectionPool) -> PostgresAccountSyncStore:
    return PostgresAccountSyncStore(pool)


@pytest.fixture
def user(pool: ConnectionPool) -> Iterator[UUID]:
    user = uuid4()
    with pool.connection() as conn:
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
    yield user
    with pool.connection() as conn:
        conn.execute("delete from auth.users where id = %s", [user])


def run(pool: ConnectionPool, sql: str, params: list[Any] | None = None) -> list[Any]:
    with pool.connection() as conn:
        cursor = conn.execute(sql, params or [])
        return cursor.fetchall() if cursor.description else []


def connect(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID, at: datetime = NOW
) -> AccountRef:
    PostgresAccountStore(pool).save_key(user, SealedKey(b"x" * 60, "key"), None, at)
    [ref] = [r for r in store.active() if r.user_id == user]
    return ref


def events(pool: ConnectionPool, user: UUID, kind: str | None = None) -> list[dict[str, Any]]:
    rows = run(pool, "select payload from event where user_id = %s order by id", [user])
    return [r[0] for r in rows if kind is None or r[0]["kind"] == kind]


def account(pool: ConnectionPool, user: UUID, columns: str) -> tuple[Any, ...]:
    [row] = run(pool, f"select {columns} from exchange_account where user_id = %s", [user])  # noqa: S608
    return tuple(row)


def pending(pool: ConnectionPool, user: UUID, alert_type: str, ref: str) -> None:
    run(
        pool,
        "insert into alert (user_id, type, ref_id, dedupe_key, summary, message) "
        "values (%s, %s, %s, %s, 's', 'm')",
        [user, alert_type, ref, str(uuid4())],
    )


def waiting(pool: ConnectionPool, user: UUID) -> list[str]:
    rows = run(
        pool,
        "select type from alert where user_id = %s and status = 'pending' order by type",
        [user],
    )
    return [r[0] for r in rows]


def full_round(
    store: PostgresAccountSyncStore,
    ref: AccountRef,
    at: datetime = NOW,
    facts: KeyFacts = FACTS,
    stop: str | None = "41000",
) -> None:
    assert store.save_checks(ref, facts, INFO, None, at)
    assert store.save_state(ref, MONEY, [protected(stop=stop)], at, at) is not None
    assert store.save_fills(ref, [fill("e1")], at, at)
    assert store.save_fees(ref, FEES, at)
    assert store.finish_round(ref, at)


def test_a_round_is_stored_and_said_once(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user)
    assert store.sealed_key(ref) == SealedKey(b"x" * 60, "key")
    full_round(store, ref)
    api = PostgresAccountStore(pool)
    found = api.connection(user)
    assert found is not None
    assert (found.status, found.margin_mode, found.account_type, found.last_sync_at) == (
        AccountStatus.OK,
        MarginMode.ISOLATED,
        5,
        NOW,
    )
    assert found.snapshot is not None
    assert found.snapshot.equity_usd == MONEY.equity_usd
    [position] = api.positions(user)
    assert (position.instrument, position.stop, position.stop_qty) == (
        "BTCUSDT@bybit-perp",
        Decimal("41000"),
        Decimal("0.01"),
    )
    assert [e["kind"] for e in events(pool, user)] == ["position", "execution", "status"]

    full_round(store, ref, NOW + 5 * MINUTE)
    assert len(events(pool, user)) == 3  # nothing changed
    assert len(run(pool, "select 1 from execution where user_id = %s", [user])) == 1


def test_an_unchanged_round_returns_a_dozen_rows(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user)
    assert URL is not None
    traffic = Traffic()
    with traffic_pool(URL, traffic, max_size=1) as counted:
        sync = PostgresAccountSyncStore(counted)
        three = [protected(symbol=s, stop="41000") for s in ("AUSDT", "BUSDT", "CUSDT")]

        def read(at: datetime) -> None:
            sync.save_checks(ref, FACTS, INFO, None, at)
            sync.save_state(ref, MONEY, three, at, at)
            sync.save_fills(ref, [fill("e1")], at, at)
            sync.finish_round(ref, at)

        read(NOW)
        traffic.clear()
        read(NOW + 5 * MINUTE)
        assert traffic.total_rows(without=["set_config", "extra_float_digits"]) <= 12


def test_a_replaced_key_writes_nothing(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    old = connect(pool, store, user)
    new = connect(pool, store, user)
    assert new.key_version == old.key_version + 1
    stop = (AccountStatus.STOPPED, AccountReason.KEY_REJECTED)
    assert store.sealed_key(old) is None
    assert store.save_checks(old, FACTS, INFO, None, NOW) is False
    assert store.problem(old, *stop, NOW) is False
    assert store.save_state(old, MONEY, [protected()], NOW, NOW) is None
    assert store.save_fills(old, [fill("e1")], NOW, NOW) is False
    assert store.save_fees(old, FEES, NOW) is False
    assert store.finish_round(old, NOW) is False
    assert store.flag_positions(old, [], NOW) is False
    store.report_overdue(old, NOW)
    assert events(pool, user) == []
    assert account(pool, user, "status, checked_at, last_sync_at") == ("checking", None, None)
    for table in ("account_snapshot", "position", "execution"):
        assert run(pool, f"select 1 from {table} where account_id = %s", [new.account_id]) == []  # noqa: S608

    assert store.problem(new, *stop, NOW)
    assert account(pool, user, "status, reason, sealed_key, seal_key_id") == (
        "stopped",
        "key_rejected",
        None,
        None,
    )
    assert new not in store.active()
    assert store.finish_round(new, NOW) is False  # no key: nothing more is written
    [event] = events(pool, user)
    assert (event["status"], event["key_version"]) == ("stopped", new.key_version)


def test_two_workers_give_one_set_of_rows_and_one_event(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user)
    assert URL is not None
    errors: list[BaseException] = []
    with ConnectionPool(URL, min_size=2, max_size=2, open=True, timeout=10) as other:
        together = threading.Barrier(2)

        def work(sync: PostgresAccountSyncStore) -> None:
            try:
                together.wait(10)
                full_round(sync, ref)
            except BaseException as error:
                errors.append(error)

        threads = [
            threading.Thread(target=work, args=(PostgresAccountSyncStore(p),))
            for p in (pool, other)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
    assert errors == []
    assert sorted(e["kind"] for e in events(pool, user)) == ["execution", "position", "status"]
    for table in ("account_snapshot", "position", "execution"):
        assert len(run(pool, f"select 1 from {table} where account_id = %s", [ref.account_id])) == 1  # noqa: S608


def test_an_older_read_does_not_replace_a_newer_one(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user)
    store.save_state(ref, MONEY, [protected(stop="41000")], NOW, NOW)
    before = len(events(pool, user))
    late = store.save_state(ref, MONEY, [], NOW - MINUTE, NOW + MINUTE)
    assert late is not None
    assert [p.symbol for p in late.positions] == ["BTCUSDT"]
    assert len(events(pool, user)) == before
    assert len(PostgresAccountStore(pool).positions(user)) == 1


def test_a_key_of_another_bybit_user_clears_the_old_rows(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    full_round(store, connect(pool, store, user))
    api = PostgresAccountStore(pool)
    same = connect(pool, store, user)
    assert store.save_checks(same, FACTS, INFO, None, NOW)
    assert len(api.positions(user)) == 1

    refused = connect(pool, store, user)
    assert store.save_checks(
        refused,
        replace(FACTS, uid="999", can_withdraw=True),
        None,
        (AccountStatus.STOPPED, AccountReason.CAN_WITHDRAW),
        NOW,
    )
    assert len(api.positions(user)) == 1  # a refused key says nothing about whose rows these are

    pending(pool, user, "position_no_stop", "BTCUSDT:0")
    other = connect(pool, store, user)
    assert store.save_checks(other, replace(FACTS, uid="999"), INFO, None, NOW)
    assert api.positions(user) == []
    assert api.executions(user, limit=10, symbol=None, before=None) == []
    found = api.connection(user)
    assert found is not None
    assert (found.snapshot, found.last_sync_at, found.maker_fee_rate) == (None, None, None)
    assert account(pool, user, "fills_through") == (None,)
    assert waiting(pool, user) == []


def test_a_renewed_keys_next_expiry_is_announced_again(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user)

    def check(expires: datetime | None, at: datetime) -> None:
        assert store.save_checks(ref, replace(FACTS, expires_at=expires), INFO, None, at)

    def warned() -> list[int]:
        return [e["days"] for e in events(pool, user, "key_expiry")]

    check(NOW + 7 * DAY, NOW)  # a password change: seven days left
    check(NOW + 7 * DAY, NOW + 5 * MINUTE)
    assert warned() == [14]
    check(NOW + 7 * DAY, NOW + 5 * DAY)
    assert warned() == [14, 2]

    pending(pool, user, "account_key_expiry", "key_expiry")
    check(None, NOW + 6 * DAY)  # renewed at Bybit
    assert waiting(pool, user) == []
    assert account(pool, user, "expiry_warned_days") == (None,)
    later = NOW + 100 * DAY
    check(later, later - 13 * DAY)
    assert warned() == [14, 2, 14]
    # A new expiry without "none" in between: announced again, in the same write.
    check(later + 90 * DAY, later + 89 * DAY)
    assert warned() == [14, 2, 14, 2]


def test_leaving_isolated_margin_is_said_once(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user)

    def modes() -> list[str]:
        return [e["mode"] for e in events(pool, user, "margin_mode")]

    store.save_checks(ref, FACTS, INFO, None, NOW)
    assert modes() == []
    store.save_checks(ref, FACTS, CROSS, None, NOW)
    store.save_checks(ref, FACTS, CROSS, None, NOW)
    assert modes() == ["cross"]
    pending(pool, user, "account_margin_mode", "margin_mode")
    store.save_checks(ref, FACTS, INFO, None, NOW)
    assert waiting(pool, user) == []


def test_flags_are_set_once_and_a_cleared_one_takes_its_alert_back(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user)
    store.save_checks(ref, FACTS, INFO, None, NOW)
    liq = protected(liq_price=Decimal("43000"))
    saved = store.save_state(ref, MONEY, [liq], NOW, NOW)
    assert saved is not None
    [p] = saved.positions
    no_stop = PositionFlag(p.symbol, 0, p.opened_at, "no_stop", True, None)
    near = PositionFlag(p.symbol, 0, p.opened_at, "near_liquidation", True, Decimal("43100"))
    assert store.flag_positions(ref, [no_stop, near], NOW)
    assert store.flag_positions(ref, [no_stop, near], NOW)
    [first] = events(pool, user, "no_stop")
    assert (first["side"], first["instrument_id"]) == ("long", p.instrument_id)
    assert p.opened_at is not None
    assert (first["opened_at"], first["flagged_at"]) == (p.opened_at.isoformat(), NOW.isoformat())
    [second] = events(pool, user, "near_liquidation")
    assert (second["mark"], second["liq"]) == ("43100", "43000")

    pending(pool, user, "position_near_liquidation", "BTCUSDT:0")
    pending(pool, user, "position_no_stop", "BTCUSDT:0")
    store.flag_positions(ref, [replace(near, on=False)], NOW)
    assert waiting(pool, user) == ["position_no_stop"]
    store.save_state(ref, MONEY, [protected(stop="41000")], NOW + MINUTE, NOW + MINUTE)
    assert waiting(pool, user) == []
    [position] = PostgresAccountStore(pool).positions(user)
    assert (position.no_stop_since, position.no_stop_alerted_at, position.near_liq_at) == (
        None,
        None,
        None,
    )


def test_a_failing_sync_is_reported_once_and_recovers(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user, at=NOW - 20 * MINUTE)
    assert ref in store.overdue(NOW - 15 * MINUTE)
    assert ref not in store.overdue(NOW - 25 * MINUTE)
    down = (AccountStatus.FAILING, AccountReason.UNAVAILABLE)
    store.problem(ref, *down, NOW - 10 * MINUTE)
    store.problem(ref, *down, NOW - 5 * MINUTE)
    assert account(pool, user, "failing_since") == (NOW - 10 * MINUTE,)
    assert len(events(pool, user, "status")) == 1

    store.report_overdue(ref, NOW)
    store.report_overdue(ref, NOW)
    assert ref not in store.overdue(NOW)
    [report] = events(pool, user, "sync_failing")
    assert report == {
        "kind": "sync_failing",
        "since": (NOW - 20 * MINUTE).isoformat(),
        "reason": "unavailable",
    }

    pending(pool, user, "account_sync_failing", "sync_failing")
    assert store.finish_round(ref, NOW)
    assert waiting(pool, user) == []
    assert account(pool, user, "status, reason, failing_since, overdue_alerted_at") == (
        "ok",
        None,
        None,
        None,
    )


def test_a_relay_outage_is_stored_and_reported_once(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user, at=NOW - 20 * MINUTE)
    down = (AccountStatus.FAILING, AccountReason.RELAY_DOWN)
    store.problem(ref, *down, NOW - 5 * MINUTE)
    assert account(pool, user, "status, reason") == ("failing", "relay_down")

    store.report_overdue(ref, NOW)
    store.report_overdue(ref, NOW)
    [report] = events(pool, user, "sync_failing")
    assert report["reason"] == "relay_down"


def test_a_blocked_account_is_not_reported_as_failing(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user, at=NOW - 20 * MINUTE)
    store.problem(ref, AccountStatus.BLOCKED, AccountReason.IP_MISMATCH, NOW)
    assert ref not in store.overdue(NOW)
    assert ref in store.active()  # the key stays


def test_the_mark_price_must_be_fresh(
    pool: ConnectionPool, store: PostgresAccountSyncStore
) -> None:
    [(instrument,)] = run(pool, "select id from instrument where key = 'BTCUSDT@bybit-perp'")
    run(pool, "delete from perp_quote where instrument_id = %s", [instrument])
    run(
        pool,
        "insert into perp_quote (instrument_id, ts, mark_price, funding_rate, fetched_at) "
        "values (%s, %s, 43000.5, 0, %s)",
        [instrument, NOW, NOW],
    )
    assert store.mark_price(instrument, NOW - 3 * MINUTE) == Decimal("43000.5")
    assert store.mark_price(instrument, NOW) is None
    run(pool, "delete from perp_quote where instrument_id = %s", [instrument])


def test_an_ether_position_is_linked_and_has_no_stored_mark(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    """The ether perpetual's row links the position; with no quote stored for it, the liquidation
    warning still reads only the mark price Bybit gave with the position."""
    [(instrument,)] = run(pool, "select id from instrument where key = 'ETHUSDT@bybit-perp'")
    ref = connect(pool, store, user)
    store.save_checks(ref, FACTS, INFO, None, NOW)
    saved = store.save_state(ref, MONEY, [protected(symbol="ETHUSDT", stop="1000")], NOW, NOW)
    assert saved is not None
    assert [p.instrument_id for p in saved.positions] == [instrument]
    assert store.save_fills(ref, [fill("eth", symbol="ETHUSDT")], NOW, NOW)
    [(linked,)] = run(pool, "select instrument_id from execution where user_id = %s", [user])
    assert linked == instrument
    assert store.mark_price(instrument, NOW - 3 * MINUTE) is None


def test_old_rows_are_pruned(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user)
    old = NOW - 401 * DAY
    store.save_state(ref, MONEY, [], old, old)
    store.save_state(ref, MONEY, [], NOW, NOW)
    store.save_fills(ref, [fill("old", old), fill("new")], NOW, NOW)
    run(
        pool,
        "insert into event (ts, type, user_id, payload) values (%s, 'account', %s, "
        '\'{"kind": "stale"}\')',
        [NOW - 31 * DAY, user],
    )
    store.prune(NOW)
    assert [
        r[0] for r in run(pool, "select exec_id from execution where user_id = %s", [user])
    ] == ["new"]
    [(snapshots,)] = run(
        pool, "select count(*) from account_snapshot where account_id = %s", [ref.account_id]
    )
    assert snapshots == 1
    assert events(pool, user, "stale") == []
    assert events(pool, user, "execution") != []


def test_an_outage_does_not_end_blocked(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user, at=NOW - 20 * MINUTE)
    ip = (AccountStatus.BLOCKED, AccountReason.IP_MISMATCH)
    down = (AccountStatus.FAILING, AccountReason.UNAVAILABLE)
    assert store.problem(ref, *ip, NOW)
    assert store.problem(ref, *down, NOW + MINUTE)
    assert account(pool, user, "status, reason, failing_since") == ("blocked", "ip_mismatch", None)
    assert ref not in store.overdue(NOW)
    assert store.problem(ref, *ip, NOW + 2 * MINUTE)
    assert len(events(pool, user, "status")) == 1  # one "sync blocked"

    permission = (AccountStatus.BLOCKED, AccountReason.MISSING_PERMISSION)
    store.problem(ref, *permission, NOW + 3 * MINUTE)
    assert account(pool, user, "status, reason") == ("blocked", "missing_permission")
    store.finish_round(ref, NOW + 4 * MINUTE)
    store.problem(ref, *down, NOW + 5 * MINUTE)
    assert account(pool, user, "status, reason") == ("failing", "unavailable")


@pytest.mark.parametrize("alert_type", ["position_no_stop", "position_near_liquidation"])
def test_a_position_warning_is_checked_again_when_claimed(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID, alert_type: str
) -> None:
    ref = connect(pool, store, user)
    store.save_checks(ref, FACTS, INFO, None, NOW)
    open_position = protected(liq_price=Decimal("43000"))
    saved = store.save_state(ref, MONEY, [open_position], NOW, NOW)
    assert saved is not None
    [p] = saved.positions
    assert p.opened_at is not None
    kind = "no_stop" if alert_type == "position_no_stop" else "near_liquidation"
    flag = PositionFlag(p.symbol, 0, p.opened_at, kind, True, Decimal("43100"))  # type: ignore[arg-type]
    store.flag_positions(ref, [flag], NOW)

    def alert(side: str, opened_at: datetime) -> None:
        run(
            pool,
            "insert into alert (user_id, type, ref_id, dedupe_key, summary, message, payload, "
            "deliver_after) values (%s, %s, 'BTCUSDT:0', %s, 's', 'm', %s, %s)",
            [
                user,
                alert_type,
                str(uuid4()),
                Jsonb({"side": side, "opened_at": opened_at.isoformat()}),
                NOW,
            ],
        )

    def states() -> list[str]:
        rows = run(pool, "select status from alert where user_id = %s order by id", [user])
        return [r[0] for r in rows]

    alerts = PostgresAlertStore(pool)
    alert("long", p.opened_at)
    alert("short", p.opened_at)  # made after the position it was about had gone
    alert("long", p.opened_at - DAY)
    alerts.claim_due(NOW, 10)
    assert states()[1:] == ["expired", "expired"]
    assert states()[0] != "expired"

    run(pool, "update alert set status = 'pending' where user_id = %s", [user])
    store.save_state(ref, MONEY, [], NOW + MINUTE, NOW + MINUTE)
    alert("long", p.opened_at)  # the engine ran after the position closed
    alerts.claim_due(NOW + 2 * MINUTE, 10)
    assert states()[-1] == "expired"


def test_after_good_checks_another_failure_replaces_blocked(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID
) -> None:
    ref = connect(pool, store, user, at=NOW - 20 * MINUTE)
    store.problem(ref, AccountStatus.BLOCKED, AccountReason.IP_MISMATCH, NOW)
    broken = (AccountStatus.FAILING, AccountReason.UNEXPECTED_ANSWER)
    store.problem(ref, *broken, NOW + MINUTE, checked=True)
    assert account(pool, user, "status, reason") == ("failing", "unexpected_answer")
    assert ref in store.overdue(NOW)  # "sync failing" can be said now


@pytest.mark.parametrize("alert_type", ["position_no_stop", "position_near_liquidation"])
def test_a_warning_whose_flag_was_cleared_is_not_sent(
    pool: ConnectionPool, store: PostgresAccountSyncStore, user: UUID, alert_type: str
) -> None:
    ref = connect(pool, store, user)
    store.save_checks(ref, FACTS, INFO, None, NOW)
    saved = store.save_state(ref, MONEY, [protected(liq_price=Decimal("43000"))], NOW, NOW)
    assert saved is not None
    [p] = saved.positions
    assert p.opened_at is not None
    kind = "no_stop" if alert_type == "position_no_stop" else "near_liquidation"
    flag = PositionFlag(p.symbol, 0, p.opened_at, kind, True, Decimal("43100"))  # type: ignore[arg-type]
    store.flag_positions(ref, [flag], NOW)
    # The position stays open: the stop appears, or the price leaves the band.
    if kind == "no_stop":
        stopped = protected(stop="41000", liq_price=Decimal("43000"))
        store.save_state(ref, MONEY, [stopped], NOW + MINUTE, NOW + MINUTE)
    else:
        store.flag_positions(ref, [replace(flag, on=False)], NOW + MINUTE)
    run(  # the engine ran late: nothing was waiting to be taken back
        pool,
        "insert into alert (user_id, type, ref_id, dedupe_key, summary, message, payload, "
        "deliver_after) values (%s, %s, 'BTCUSDT:0', %s, 's', 'm', %s, %s)",
        [
            user,
            alert_type,
            str(uuid4()),
            Jsonb({"side": "long", "opened_at": p.opened_at.isoformat()}),
            NOW,
        ],
    )
    PostgresAlertStore(pool).claim_due(NOW + 2 * MINUTE, 10)
    [(status,)] = run(pool, "select status from alert where user_id = %s", [user])
    assert status == "expired"
