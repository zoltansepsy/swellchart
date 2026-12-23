# ruff: noqa: S608
# The f-strings below splice in only module constants; every value goes through query parameters.
"""The worker's half of the account tables (M9·1).

`active`, `overdue` and `prune` read across members, like the alert store's worker loops. Every
other method takes an `AccountRef`, and every write starts by locking the account's row with the
ref's `key_version` and a key in it: a worker holding a replaced, refused or deleted key writes
nothing. The row lock also serialises two workers during a deployment.

Each method is one transaction on one connection, and no method calls anyone. At most
`CONNECTIONS` of them run at once in a process, so that the account sync can never take the whole
pool from the market jobs.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.account.changes import diff_positions, ref_id
from swellchart.account.checks import expiry_warning, kept_warning, uid_digest
from swellchart.account.model import (
    AccountInfo,
    AccountRef,
    FeeRates,
    Fill,
    KeyFacts,
    PositionFlag,
    ProtectedPosition,
    SavedState,
    SealedKey,
    StoredPosition,
    Wallet,
)
from swellchart.account.store import stored_position
from swellchart.db import exact_connection, get_pool
from swellchart.domain import (
    AccountReason,
    AccountStatus,
    AlertType,
    EventType,
    MarginMode,
)

CONNECTIONS = 2  # of the worker's pool of 5
SNAPSHOTS_KEPT = timedelta(days=400)
EVENTS_KEPT = timedelta(days=30)

_GATE = threading.BoundedSemaphore(CONNECTIONS)
_POSITION_ALERTS = (AlertType.POSITION_NO_STOP, AlertType.POSITION_NEAR_LIQUIDATION)


class AccountSyncStore(Protocol):
    """Writers answer False or None when the ref's key is no longer the stored one: the session
    then ends."""

    def active(self) -> list[AccountRef]:
        """Every account with a key."""
        ...

    def sealed_key(self, ref: AccountRef) -> SealedKey | None: ...

    def save_checks(
        self,
        ref: AccountRef,
        facts: KeyFacts,
        info: AccountInfo | None,
        outcome: tuple[AccountStatus, AccountReason] | None,
        now: datetime,
    ) -> bool: ...

    def problem(
        self,
        ref: AccountRef,
        status: AccountStatus,
        reason: AccountReason,
        now: datetime,
        *,
        checked: bool = False,
    ) -> bool:
        """`stopped` deletes the key in the same write."""
        ...

    def save_state(
        self,
        ref: AccountRef,
        wallet: Wallet,
        positions: Sequence[ProtectedPosition],
        read_at: datetime,
        now: datetime,
    ) -> SavedState | None:
        """`read_at` is when the read started: an older read never replaces a newer one."""
        ...

    def save_fills(
        self, ref: AccountRef, fills: Sequence[Fill], through: datetime, now: datetime
    ) -> bool: ...

    def save_fees(self, ref: AccountRef, fees: FeeRates, now: datetime) -> bool: ...

    def finish_round(self, ref: AccountRef, now: datetime) -> bool:
        """A complete read with a checked key: the account is `ok`."""
        ...

    def flag_positions(
        self, ref: AccountRef, flags: Sequence[PositionFlag], now: datetime
    ) -> bool: ...

    def mark_price(self, instrument_id: int, after: datetime) -> Decimal | None: ...

    def overdue(self, before: datetime) -> list[AccountRef]:
        """Accounts without a complete read since `before` that have not been reported."""
        ...

    def report_overdue(self, ref: AccountRef, now: datetime) -> None: ...

    def prune(self, now: datetime) -> None: ...


_ACCOUNT = """
select status, reason, margin_mode, expiry_warned_days, key_expires_at, uid_digest,
  state_read_at, fills_through
from exchange_account
where id = %s and user_id = %s and key_version = %s and sealed_key is not null
for update
"""

_OVERDUE = (
    "sealed_key is not null and status <> 'blocked' and overdue_alerted_at is null "
    "and greatest(coalesce(last_sync_at, key_saved_at), key_saved_at) < %s"
)

_INSTRUMENT = (
    "(select id from instrument where venue = 'bybit' and kind = 'perp' and symbol = %(symbol)s)"
)

_POSITION_COLUMNS = (
    "ts",
    "opened_at",
    "side",
    "qty",
    "entry_price",
    "mark_price",
    "liq_price",
    "leverage",
    "margin",
    "settle_coin",
    "auto_add_margin",
    "unrealised_pnl",
    "stop",
    "stop_qty",
    "take_profit",
    "trailing_stop",
    "exits",
    "no_stop_since",
    "no_stop_alerted_at",
    "near_liq_at",
)

_UPSERT_POSITION = (
    "insert into position (account_id, symbol, position_idx, instrument_id, "
    f"{', '.join(_POSITION_COLUMNS)}) values (%(account)s, %(symbol)s, %(position_idx)s, "
    f"{_INSTRUMENT}, {', '.join(f'%({c})s' for c in _POSITION_COLUMNS)}) "
    "on conflict (account_id, symbol, position_idx) do update set "
    "instrument_id = excluded.instrument_id, "
    f"{', '.join(f'{c} = excluded.{c}' for c in _POSITION_COLUMNS)} "
    "returning instrument_id, "
    "(select key from instrument where id = position.instrument_id) as instrument"
)

_SAVE_FILLS = """
with stored as (
  insert into execution (account_id, user_id, exec_id, order_id, symbol, instrument_id, ts, side,
    kind, qty, price, closed_qty, fee, fee_coin, maker)
  select %(account)s, %(user)s, f.exec_id, f.order_id, f.symbol, i.id, f.ts, f.side, f.kind, f.qty,
    f.price, f.closed_qty, f.fee, f.fee_coin, f.maker
  from jsonb_to_recordset(%(fills)s) as f(exec_id text, order_id text, symbol text,
    ts timestamptz, side text, kind text, qty numeric, price numeric, closed_qty numeric,
    fee numeric, fee_coin text, maker boolean)
  left join instrument i on i.venue = 'bybit' and i.kind = 'perp' and i.symbol = f.symbol
  on conflict (account_id, exec_id) do nothing
  returning symbol
)
select symbol, count(*) from stored group by symbol order by symbol
"""


def _event(
    conn: Connection[Any], user_id: UUID, now: datetime, ref: str, payload: dict[str, Any]
) -> None:
    conn.execute(
        "insert into event (ts, type, ref_id, user_id, payload) values (%s, %s, %s, %s, %s)",
        [now, EventType.ACCOUNT.value, ref, user_id, Jsonb(payload)],
    )


def _outdate(
    conn: Connection[Any], user_id: UUID, types: Sequence[AlertType], ref: str | None = None
) -> None:
    """Alerts still waiting that are no longer true: quiet hours never deliver an old warning."""
    conn.execute(
        "update alert set status = 'expired', reason = 'outdated' where user_id = %s "
        "and type = any(%s) and status = 'pending' and (%s::text is null or ref_id = %s)",
        [user_id, [t.value for t in types], ref, ref],
    )


def _set_problem(
    conn: Connection[Any],
    ref: AccountRef,
    row: dict[str, Any],
    status: AccountStatus,
    reason: AccountReason,
    now: datetime,
    *,
    checked: bool = False,
) -> None:
    # An outage does not undo what the member still has to do at Bybit: `blocked` stays. But once
    # the key and account checks pass, a lasting failure is something else, and must show.
    blocked = row["status"] == AccountStatus.BLOCKED.value
    if blocked and status is AccountStatus.FAILING and not checked:
        return
    conn.execute(
        "update exchange_account set status = %(status)s, reason = %(reason)s, "
        "failing_since = case when %(status)s = 'failing' "
        "then coalesce(failing_since, %(now)s) end, "
        "sealed_key = case when %(status)s <> 'stopped' then sealed_key end, "
        "seal_key_id = case when %(status)s <> 'stopped' then seal_key_id end "
        "where id = %(id)s",
        {"status": status.value, "reason": reason.value, "now": now, "id": ref.account_id},
    )
    if status is AccountStatus.STOPPED:
        _outdate(conn, ref.user_id, (*_POSITION_ALERTS, AlertType.ACCOUNT_SYNC_FAILING))
    if (row["status"], row["reason"]) != (status.value, reason.value):
        payload = {
            "kind": "status",
            "status": status.value,
            "reason": reason.value,
            "key_version": ref.key_version,
        }
        _event(conn, ref.user_id, now, "status", payload)


def _forget_synced(conn: Connection[Any], ref: AccountRef) -> None:
    """The new key is another Bybit user's: nothing of the old account stays."""
    for table in ("account_snapshot", "position", "execution"):
        conn.execute(f"delete from {table} where account_id = %s", [ref.account_id])
    conn.execute(
        "update exchange_account set fills_through = null, state_read_at = null, "
        "last_sync_at = null, maker_fee_rate = null, taker_fee_rate = null, fees_at = null "
        "where id = %s",
        [ref.account_id],
    )
    _outdate(conn, ref.user_id, _POSITION_ALERTS)


def _coins(wallet: Wallet) -> dict[str, dict[str, str | None]]:
    def text(value: Decimal | None) -> str | None:
        return None if value is None else str(value)

    return {
        c.coin: {
            "wallet": text(c.wallet),
            "equity": text(c.equity),
            "usd_value": text(c.usd_value),
            "position_im": text(c.position_im),
            "order_im": text(c.order_im),
        }
        for c in wallet.coins
    }


def _position_values(account_id: int, p: StoredPosition) -> dict[str, Any]:
    values: dict[str, Any] = {c: getattr(p, c, None) for c in _POSITION_COLUMNS}
    values |= {
        "account": account_id,
        "symbol": p.symbol,
        "position_idx": p.position_idx,
        "ts": p.read_at,
        "side": p.side.value,
        "exits": Jsonb(
            [
                {
                    "kind": e.kind,
                    "price": str(e.price),
                    "qty": None if e.qty is None else str(e.qty),
                    "source": e.source,
                }
                for e in p.exits
            ]
        ),
    }
    return values


class PostgresAccountSyncStore:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    @contextmanager
    def _transaction(self, *, timeout: str = "10s") -> Iterator[Connection[Any]]:
        with (
            _GATE,
            exact_connection(self._given or get_pool()) as conn,
            conn.transaction(),
        ):
            # A session never keeps a connection waiting for a lock or a slow statement.
            conn.execute("select set_config('lock_timeout', '5s', true)")
            conn.execute("select set_config('statement_timeout', %s, true)", [timeout])
            yield conn

    @contextmanager
    def _locked(self, ref: AccountRef) -> Iterator[tuple[Connection[Any], dict[str, Any] | None]]:
        """The fence: the account's row, locked; None when `ref` may write nothing."""
        with self._transaction() as conn:
            with conn.cursor(row_factory=dict_row) as cursor:
                row = cursor.execute(
                    _ACCOUNT, [ref.account_id, ref.user_id, ref.key_version]
                ).fetchone()
            yield conn, row

    def active(self) -> list[AccountRef]:
        with self._transaction() as conn:
            rows = conn.execute(
                "select id, user_id, key_version from exchange_account "
                "where sealed_key is not null order by id"
            ).fetchall()
        return [AccountRef(*r) for r in rows]

    def sealed_key(self, ref: AccountRef) -> SealedKey | None:
        with self._transaction() as conn:
            row = conn.execute(
                "select sealed_key, seal_key_id from exchange_account where id = %s "
                "and user_id = %s and key_version = %s and sealed_key is not null",
                [ref.account_id, ref.user_id, ref.key_version],
            ).fetchone()
        return None if row is None else SealedKey(bytes(row[0]), row[1])

    def save_checks(
        self,
        ref: AccountRef,
        facts: KeyFacts,
        info: AccountInfo | None,
        outcome: tuple[AccountStatus, AccountReason] | None,
        now: datetime,
    ) -> bool:
        stopped = outcome is not None and outcome[0] is AccountStatus.STOPPED
        with self._locked(ref) as (conn, row):
            if row is None:
                return False
            digest = row["uid_digest"]
            if not stopped:  # a refused key says nothing about whose rows these are
                digest = uid_digest(ref.account_id, facts.uid)
                if row["uid_digest"] not in (None, digest):
                    _forget_synced(conn, ref)

            # A warning belongs to one expiry, so both are stored in one write.
            warned, warned_for = row["expiry_warned_days"], row["key_expires_at"]
            due = None
            if not stopped:
                due = expiry_warning(facts.expires_at, warned, warned_for, now)
            if warned_for is not None and warned_for != facts.expires_at:
                _outdate(conn, ref.user_id, (AlertType.ACCOUNT_KEY_EXPIRY,))
            conn.execute(
                "update exchange_account set checked_at = %s, read_only = %s, "
                "personal_key = %s, can_withdraw = %s, ip_bound = %s, key_expires_at = %s, "
                "expiry_warned_days = %s, uid_digest = %s, "
                "account_type = coalesce(%s, account_type), "
                "margin_mode = coalesce(%s, margin_mode) where id = %s",
                [
                    now,
                    facts.read_only,
                    facts.key_type == 1,
                    facts.can_withdraw,
                    facts.ip_bound,
                    facts.expires_at,
                    due or kept_warning(warned, warned_for, facts.expires_at),
                    digest,
                    None if info is None else info.unified_status,
                    None if info is None else info.margin_mode.value,
                    ref.account_id,
                ],
            )
            if due is not None and facts.expires_at is not None:
                payload = {
                    "kind": "key_expiry",
                    "days": due,
                    "expires_at": facts.expires_at.isoformat(),
                }
                _event(conn, ref.user_id, now, "key_expiry", payload)
            if info is not None:
                if info.margin_mode is MarginMode.ISOLATED:
                    _outdate(conn, ref.user_id, (AlertType.ACCOUNT_MARGIN_MODE,))
                elif row["margin_mode"] in (None, MarginMode.ISOLATED.value):
                    payload = {"kind": "margin_mode", "mode": info.margin_mode.value}
                    _event(conn, ref.user_id, now, "margin_mode", payload)
            if outcome is not None:
                _set_problem(conn, ref, row, *outcome, now)
        return True

    def problem(
        self,
        ref: AccountRef,
        status: AccountStatus,
        reason: AccountReason,
        now: datetime,
        *,
        checked: bool = False,
    ) -> bool:
        with self._locked(ref) as (conn, row):
            if row is None:
                return False
            _set_problem(conn, ref, row, status, reason, now, checked=checked)
        return True

    def save_state(
        self,
        ref: AccountRef,
        wallet: Wallet,
        positions: Sequence[ProtectedPosition],
        read_at: datetime,
        now: datetime,
    ) -> SavedState | None:
        with self._locked(ref) as (conn, row):
            if row is None:
                return None
            with conn.cursor(row_factory=dict_row) as cursor:
                old = [
                    stored_position(r)
                    for r in cursor.execute(
                        "select p.*, i.key as instrument from position p "
                        "left join instrument i on i.id = p.instrument_id "
                        "where p.account_id = %s order by p.symbol, p.position_idx",
                        [ref.account_id],
                    ).fetchall()
                ]
                if row["state_read_at"] is not None and row["state_read_at"] >= read_at:
                    return SavedState(tuple(old), row["fills_through"])

                conn.execute(
                    "insert into account_snapshot (account_id, ts, read_at, equity_usd, coins) "
                    "values (%s, %s, %s, %s, %s) on conflict (account_id, ts) do update set "
                    "read_at = excluded.read_at, equity_usd = excluded.equity_usd, "
                    "coins = excluded.coins",
                    [
                        ref.account_id,
                        read_at.replace(minute=0, second=0, microsecond=0),
                        read_at,
                        wallet.equity_usd,
                        Jsonb(_coins(wallet)),
                    ],
                )
                mode = None if row["margin_mode"] is None else MarginMode(row["margin_mode"])
                diff = diff_positions(old, positions, mode, read_at, now)
                for symbol, position_idx in diff.gone:
                    conn.execute(
                        "delete from position where account_id = %s and symbol = %s "
                        "and position_idx = %s",
                        [ref.account_id, symbol, position_idx],
                    )
                stored: list[StoredPosition] = []
                for p in diff.rows:
                    found = cursor.execute(
                        _UPSERT_POSITION, _position_values(ref.account_id, p)
                    ).fetchone()
                    assert found is not None  # noqa: S101
                    stored.append(
                        replace(
                            p,
                            instrument_id=found["instrument_id"],
                            instrument=found["instrument"],
                        )
                    )
            conn.execute(
                "update exchange_account set state_read_at = %s where id = %s",
                [read_at, ref.account_id],
            )
            for alert_type, alert_ref in diff.expire:
                _outdate(conn, ref.user_id, (alert_type,), alert_ref)
            for event_ref, payload in diff.events:
                _event(conn, ref.user_id, now, event_ref, payload)
        return SavedState(tuple(stored), row["fills_through"])

    def save_fills(
        self, ref: AccountRef, fills: Sequence[Fill], through: datetime, now: datetime
    ) -> bool:
        records = [
            {
                "exec_id": f.exec_id,
                "order_id": f.order_id,
                "symbol": f.symbol,
                "ts": f.ts.isoformat(),
                "side": f.side.value,
                "kind": f.kind.value,
                "qty": str(f.qty),
                "price": str(f.price),
                "closed_qty": str(f.closed_qty),
                "fee": str(f.fee),
                "fee_coin": f.fee_coin,
                "maker": f.maker,
            }
            for f in fills
        ]
        with self._locked(ref) as (conn, row):
            if row is None:
                return False
            added: list[tuple[str, int]] = []
            if records:
                params = {"account": ref.account_id, "user": ref.user_id, "fills": Jsonb(records)}
                added = conn.execute(_SAVE_FILLS, params).fetchall()
            conn.execute(
                "update exchange_account set fills_through = greatest(fills_through, %s) "
                "where id = %s",
                [through, ref.account_id],
            )
            if added:
                payload = {
                    "kind": "execution",
                    "count": sum(n for _, n in added),
                    "symbols": [symbol for symbol, _ in added[:5]],
                }
                _event(conn, ref.user_id, now, "execution", payload)
        return True

    def save_fees(self, ref: AccountRef, fees: FeeRates, now: datetime) -> bool:
        with self._locked(ref) as (conn, row):
            if row is None:
                return False
            conn.execute(
                "update exchange_account set maker_fee_rate = %s, taker_fee_rate = %s, "
                "fees_at = %s where id = %s",
                [fees.maker, fees.taker, now, ref.account_id],
            )
        return True

    def finish_round(self, ref: AccountRef, now: datetime) -> bool:
        with self._locked(ref) as (conn, row):
            if row is None:
                return False
            conn.execute(
                "update exchange_account set status = 'ok', reason = null, last_sync_at = %s, "
                "failing_since = null, overdue_alerted_at = null where id = %s",
                [now, ref.account_id],
            )
            _outdate(conn, ref.user_id, (AlertType.ACCOUNT_SYNC_FAILING, AlertType.ACCOUNT_KEY))
            if row["status"] != AccountStatus.OK.value:
                payload = {
                    "kind": "status",
                    "status": AccountStatus.OK.value,
                    "reason": None,
                    "key_version": ref.key_version,
                }
                _event(conn, ref.user_id, now, "status", payload)
        return True

    def flag_positions(self, ref: AccountRef, flags: Sequence[PositionFlag], now: datetime) -> bool:
        with self._locked(ref) as (conn, row):
            if row is None:
                return False
            for flag in flags:
                self._flag(conn, ref, flag, now)
        return True

    def _flag(
        self, conn: Connection[Any], ref: AccountRef, flag: PositionFlag, now: datetime
    ) -> None:
        """Changes one flag, once: another worker, or a newer read, may have been first."""
        column = "no_stop_alerted_at" if flag.flag == "no_stop" else "near_liq_at"
        condition = f"{column} is {'null' if flag.on else 'not null'}"
        if flag.flag == "no_stop":
            condition += " and no_stop_since is not null"
        found = conn.execute(
            f"update position set {column} = %s where account_id = %s and symbol = %s "
            f"and position_idx = %s and opened_at is not distinct from %s and {condition} "
            "returning side, instrument_id, liq_price, trailing_stop is not null",
            [
                now if flag.on else None,
                ref.account_id,
                flag.symbol,
                flag.position_idx,
                flag.opened_at,
            ],
        ).fetchone()
        if found is None:
            return
        side, instrument_id, liq, trailing = found
        name = ref_id(flag.symbol, flag.position_idx)
        if not flag.on:
            _outdate(conn, ref.user_id, (AlertType.POSITION_NEAR_LIQUIDATION,), name)
            return
        payload = {
            "kind": flag.flag,
            "symbol": flag.symbol,
            "position_idx": flag.position_idx,
            "side": side,
            "instrument_id": instrument_id,
            # When this warning began: the next one of the same position is another alert.
            "flagged_at": now.isoformat(),
            "opened_at": None if flag.opened_at is None else flag.opened_at.isoformat(),
        }
        if flag.flag == "no_stop":
            payload["trailing"] = trailing
        else:
            payload |= {"mark": str(flag.mark), "liq": str(liq)}
        _event(conn, ref.user_id, now, name, payload)

    def mark_price(self, instrument_id: int, after: datetime) -> Decimal | None:
        with self._transaction() as conn:
            row = conn.execute(
                "select mark_price from perp_quote where instrument_id = %s and ts > %s",
                [instrument_id, after],
            ).fetchone()
        return None if row is None else Decimal(str(row[0]))

    def overdue(self, before: datetime) -> list[AccountRef]:
        with self._transaction() as conn:
            rows = conn.execute(
                f"select id, user_id, key_version from exchange_account where {_OVERDUE} "
                "order by id",
                [before],
            ).fetchall()
        return [AccountRef(*r) for r in rows]

    def report_overdue(self, ref: AccountRef, now: datetime) -> None:
        with self._transaction() as conn:
            row = conn.execute(
                "update exchange_account set overdue_alerted_at = %s where id = %s "
                "and user_id = %s and key_version = %s and sealed_key is not null "
                "and status <> 'blocked' and overdue_alerted_at is null "
                "returning greatest(coalesce(last_sync_at, key_saved_at), key_saved_at), reason",
                [now, ref.account_id, ref.user_id, ref.key_version],
            ).fetchone()
            if row is None:
                return
            since, reason = row
            payload = {
                "kind": "sync_failing",
                "since": since.isoformat(),
                # No reason recorded: the session is not getting as far as an error.
                "reason": reason or AccountReason.UNAVAILABLE.value,
            }
            _event(conn, ref.user_id, now, "sync_failing", payload)

    def prune(self, now: datetime) -> None:
        with self._transaction(timeout="60s") as conn:
            conn.execute("delete from account_snapshot where ts < %s", [now - SNAPSHOTS_KEPT])
            # Nothing is removed from a symbol's first linked fill on: a matched trade that lost
            # fills (a turn, a closing without an exit) would never be flat again.
            conn.execute(
                "delete from execution e where e.ts < %s and e.trade_plan_id is null "
                "and not exists (select 1 from execution l where l.account_id = e.account_id "
                "and l.symbol = e.symbol and l.trade_plan_id is not null and l.ts <= e.ts)",
                [now - SNAPSHOTS_KEPT],
            )
            conn.execute(
                "delete from event where type = %s and ts < %s",
                [EventType.ACCOUNT.value, now - EVENTS_KEPT],
            )
