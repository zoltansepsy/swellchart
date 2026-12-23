"""Postgres for the members' Bybit accounts. The API's half (M9·1): it writes a sealed key it
cannot open and reads what the worker stored. Every method takes the user id; no answer holds the
sealed key, its sealing key's id or the digest of Bybit's user id.

The API writes one `account` event, when a member disconnects. The other `account` events are the
worker's, whose half is in `sync_store`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.account.model import (
    CoinBalance,
    Exit,
    SealedKey,
    Snapshot,
    StoredConnection,
    StoredFill,
    StoredPosition,
)
from swellchart.db import exact_connection, get_pool
from swellchart.domain import (
    AccountReason,
    AccountStatus,
    AlertType,
    EventType,
    FillKind,
    FillSide,
    MarginMode,
    Side,
)

ACCOUNT_ALERTS = (
    AlertType.ACCOUNT_KEY,
    AlertType.ACCOUNT_KEY_EXPIRY,
    AlertType.ACCOUNT_SYNC_FAILING,
    AlertType.ACCOUNT_MARGIN_MODE,
    AlertType.POSITION_NO_STOP,
    AlertType.POSITION_NEAR_LIQUIDATION,
)


class AccountReader(Protocol):
    """What those who only read the account need (planner, sizing, copilot)."""

    def connection(self, user_id: UUID) -> StoredConnection | None:
        """The member's connection with its newest snapshot; never the sealed key."""
        ...

    def positions(self, user_id: UUID) -> list[StoredPosition]: ...


class NoAccount:
    """A reader for nobody: a backtest never reads the live account."""

    def connection(self, user_id: UUID) -> StoredConnection | None:
        return None

    def positions(self, user_id: UUID) -> list[StoredPosition]:
        return []


class AccountStore(AccountReader, Protocol):
    def save_key(self, user_id: UUID, sealed: SealedKey, label: str | None, now: datetime) -> None:
        """Connects, or replaces the key: a new `key_version`, not checked yet."""
        ...

    def disconnect(self, user_id: UUID, now: datetime) -> bool:
        """Deletes the key and everything synced with it; False when nothing was connected."""
        ...

    def executions(
        self,
        user_id: UUID,
        *,
        limit: int,
        symbol: str | None,
        before: tuple[datetime, str] | None,
    ) -> list[StoredFill]:
        """Newest first, after `before` (a fill's time and id)."""
        ...


_CONNECTION = """
select a.id, a.label, a.status, a.reason, a.key_saved_at, a.checked_at, a.read_only,
  a.personal_key, a.can_withdraw, a.ip_bound, a.account_type, a.margin_mode, a.key_expires_at,
  a.maker_fee_rate, a.taker_fee_rate, a.fees_at, a.last_sync_at, a.failing_since,
  a.state_read_at,
  s.read_at, s.equity_usd, s.coins
from exchange_account a
left join lateral (
  select read_at, equity_usd, coins from account_snapshot
  where account_id = a.id order by ts desc limit 1
) s on true
where a.user_id = %s
"""

_SAVE_KEY = """
insert into exchange_account (user_id, label, sealed_key, seal_key_id, key_saved_at)
values (%(user)s, %(label)s, %(sealed)s, %(seal_key_id)s, %(now)s)
on conflict (user_id) do update set
  label = excluded.label, sealed_key = excluded.sealed_key, seal_key_id = excluded.seal_key_id,
  key_saved_at = excluded.key_saved_at, key_version = exchange_account.key_version + 1,
  status = 'checking', reason = null, checked_at = null, read_only = null, personal_key = null,
  can_withdraw = null, ip_bound = null, account_type = null, margin_mode = null,
  key_expires_at = null, expiry_warned_days = null, failing_since = null,
  overdue_alerted_at = null
"""


def _decimal(raw: str | None) -> Decimal | None:
    return None if raw is None else Decimal(raw)


def stored_position(r: Mapping[str, Any]) -> StoredPosition:
    """A `position` row, with its instrument's key as `instrument`."""
    return StoredPosition(
        symbol=r["symbol"],
        position_idx=r["position_idx"],
        instrument_id=r["instrument_id"],
        instrument=r["instrument"],
        read_at=r["ts"],
        opened_at=r["opened_at"],
        side=Side(r["side"]),
        qty=r["qty"],
        entry_price=r["entry_price"],
        mark_price=r["mark_price"],
        liq_price=r["liq_price"],
        leverage=r["leverage"],
        margin=r["margin"],
        settle_coin=r["settle_coin"],
        auto_add_margin=r["auto_add_margin"],
        unrealised_pnl=r["unrealised_pnl"],
        stop=r["stop"],
        stop_qty=r["stop_qty"],
        take_profit=r["take_profit"],
        trailing_stop=r["trailing_stop"],
        exits=tuple(_exit(e) for e in r["exits"]),
        no_stop_since=r["no_stop_since"],
        no_stop_alerted_at=r["no_stop_alerted_at"],
        near_liq_at=r["near_liq_at"],
    )


def stored_fill(r: Mapping[str, Any]) -> StoredFill:
    """An `execution` row, with its instrument's key as `instrument`."""
    return StoredFill(
        exec_id=r["exec_id"],
        order_id=r["order_id"],
        symbol=r["symbol"],
        instrument_id=r["instrument_id"],
        instrument=r["instrument"],
        trade_plan_id=r["trade_plan_id"],
        ts=r["ts"],
        side=FillSide(r["side"]),
        kind=FillKind(r["kind"]),
        qty=r["qty"],
        price=r["price"],
        closed_qty=r["closed_qty"],
        fee=r["fee"],
        fee_coin=r["fee_coin"],
        maker=r["maker"],
        no_plan=r["no_plan"],
    )


def _coins(raw: Mapping[str, Mapping[str, str | None]]) -> tuple[CoinBalance, ...]:
    return tuple(
        CoinBalance(
            coin,
            *(_decimal(v.get(n)) for n in ("wallet", "equity", "usd_value")),
            *(_decimal(v.get(n)) for n in ("position_im", "order_im")),
        )
        for coin, v in sorted(raw.items())
    )


def _exit(raw: Mapping[str, Any]) -> Exit:
    return Exit(
        kind=raw["kind"],
        price=Decimal(raw["price"]),
        qty=_decimal(raw["qty"]),
        source=raw["source"],
    )


class PostgresAccountStore:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _rows(self, query: str, params: Any) -> list[dict[str, Any]]:
        with (
            exact_connection(self._given or get_pool()) as conn,
            conn.cursor(row_factory=dict_row) as cursor,
        ):
            return cursor.execute(query, params).fetchall()

    def connection(self, user_id: UUID) -> StoredConnection | None:
        rows = self._rows(_CONNECTION, [user_id])
        if not rows:
            return None
        r = rows[0]
        snapshot = None
        if r["read_at"] is not None:
            snapshot = Snapshot(r["read_at"], r["equity_usd"], _coins(r["coins"]))
        return StoredConnection(
            account_id=r["id"],
            label=r["label"],
            status=AccountStatus(r["status"]),
            reason=None if r["reason"] is None else AccountReason(r["reason"]),
            key_saved_at=r["key_saved_at"],
            checked_at=r["checked_at"],
            read_only=r["read_only"],
            personal_key=r["personal_key"],
            can_withdraw=r["can_withdraw"],
            ip_bound=r["ip_bound"],
            account_type=r["account_type"],
            margin_mode=None if r["margin_mode"] is None else MarginMode(r["margin_mode"]),
            key_expires_at=r["key_expires_at"],
            maker_fee_rate=r["maker_fee_rate"],
            taker_fee_rate=r["taker_fee_rate"],
            fees_at=r["fees_at"],
            last_sync_at=r["last_sync_at"],
            failing_since=r["failing_since"],
            snapshot=snapshot,
            state_read_at=r["state_read_at"],
        )

    def save_key(self, user_id: UUID, sealed: SealedKey, label: str | None, now: datetime) -> None:
        with exact_connection(self._given or get_pool()) as conn:
            conn.execute(
                _SAVE_KEY,
                {
                    "user": user_id,
                    "label": label,
                    "sealed": sealed.ciphertext,
                    "seal_key_id": sealed.seal_key_id,
                    "now": now,
                },
            )

    def disconnect(self, user_id: UUID, now: datetime) -> bool:
        with exact_connection(self._given or get_pool()) as conn, conn.transaction():
            # Snapshots, positions and fills go with the row.
            gone = conn.execute(
                "delete from exchange_account where user_id = %s returning id", [user_id]
            ).fetchone()
            # Nothing was connected: no event, which a worker of the version before could not read.
            if gone is None:
                return False
            conn.execute(
                "delete from event where user_id = %s and type = %s",
                [user_id, EventType.ACCOUNT.value],
            )
            conn.execute(
                "update alert set status = 'expired', reason = 'outdated' "
                "where user_id = %s and type = any(%s) and status = 'pending'",
                [user_id, [t.value for t in ACCOUNT_ALERTS]],
            )
            conn.execute(
                "insert into event (ts, type, user_id, payload) values (%s, %s, %s, %s)",
                [now, EventType.ACCOUNT.value, user_id, Jsonb({"kind": "disconnected"})],
            )
        return True

    def positions(self, user_id: UUID) -> list[StoredPosition]:
        rows = self._rows(
            "select p.*, i.key as instrument from position p "
            "join exchange_account a on a.id = p.account_id "
            "left join instrument i on i.id = p.instrument_id "
            "where a.user_id = %s order by p.symbol, p.position_idx",
            [user_id],
        )
        return [stored_position(r) for r in rows]

    def executions(
        self,
        user_id: UUID,
        *,
        limit: int,
        symbol: str | None,
        before: tuple[datetime, str] | None,
    ) -> list[StoredFill]:
        # `account_id =` so that the index (account_id, ts desc, exec_id desc) is read in order.
        where = [
            "e.account_id = (select id from exchange_account where user_id = %(user)s)",
            "e.user_id = %(user)s",
        ]
        params: dict[str, Any] = {"user": user_id, "limit": limit}
        if symbol is not None:
            where.append("e.symbol = %(symbol)s")
            params["symbol"] = symbol
        if before is not None:
            where.append("(e.ts, e.exec_id) < (%(ts)s, %(exec_id)s)")
            params["ts"], params["exec_id"] = before
        rows = self._rows(  # the conditions are fixed strings, the values parameters
            "select e.*, i.key as instrument from execution e "  # noqa: S608
            "left join instrument i on i.id = e.instrument_id "
            f"where {' and '.join(where)} order by e.ts desc, e.exec_id desc limit %(limit)s",
            params,
        )
        return [stored_fill(r) for r in rows]


def get_account_store() -> AccountStore:
    return PostgresAccountStore()
