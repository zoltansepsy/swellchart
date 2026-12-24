"""What the account sync passes around (M9·1). Amounts are exact `Decimal`s, Bybit's own strings;
times are aware UTC. No class here holds a key in the clear: that is `seal.ApiKey`, alone."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from swellchart.domain import (
    AccountReason,
    AccountStatus,
    FillKind,
    FillSide,
    MarginMode,
    Side,
)


@dataclass(frozen=True, slots=True)
class AccountRef:
    """One stored key. A writer holding an older `key_version` writes nothing."""

    account_id: int
    user_id: UUID
    key_version: int


@dataclass(frozen=True, slots=True)
class SealedKey:
    ciphertext: bytes = field(repr=False)
    seal_key_id: str


# What Bybit said ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class KeyFacts:
    read_only: bool
    key_type: int  # 1: a personal key
    can_withdraw: bool
    ip_bound: bool
    expires_at: datetime | None
    uid: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class AccountInfo:
    unified_status: int
    margin_mode: MarginMode


@dataclass(frozen=True, slots=True)
class CoinBalance:
    coin: str
    wallet: Decimal | None
    equity: Decimal | None
    usd_value: Decimal | None
    position_im: Decimal | None
    order_im: Decimal | None


@dataclass(frozen=True, slots=True)
class Wallet:
    equity_usd: Decimal
    coins: tuple[CoinBalance, ...]


@dataclass(frozen=True, slots=True)
class FeeRates:
    maker: Decimal
    taker: Decimal


@dataclass(frozen=True, slots=True)
class PositionRead:
    """A position as Bybit sent it."""

    symbol: str
    position_idx: int  # 0 one-way, 1 and 2 the buy and sell side of hedge mode
    side: Side
    qty: Decimal
    entry_price: Decimal
    mark_price: Decimal | None
    liq_price: Decimal | None
    leverage: Decimal | None
    margin: Decimal | None  # positionIM, in settle_coin
    settle_coin: str
    auto_add_margin: bool
    unrealised_pnl: Decimal | None
    stop_loss: Decimal | None
    take_profit: Decimal | None
    trailing_stop: Decimal | None  # a distance, not a price
    opened_at: datetime | None


@dataclass(frozen=True, slots=True)
class OrderRead:
    symbol: str
    position_idx: int
    side: FillSide
    status: str
    stop_type: str
    qty: Decimal | None
    price: Decimal | None
    trigger_price: Decimal | None
    trigger_direction: int  # 1 on a rise, 2 on a fall, 0 none
    reduce_only: bool
    close_on_trigger: bool


@dataclass(frozen=True, slots=True)
class Fill:
    exec_id: str
    order_id: str
    symbol: str
    ts: datetime
    side: FillSide
    kind: FillKind
    qty: Decimal
    price: Decimal
    closed_qty: Decimal
    fee: Decimal  # negative: a rebate
    fee_coin: str
    maker: bool


# What Swellchart makes of it ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Exit:
    kind: Literal["stop", "take_profit"]
    price: Decimal
    qty: Decimal | None  # None: the whole position
    source: Literal["position", "order"]


@dataclass(frozen=True, slots=True)
class ProtectedPosition:
    position: PositionRead
    stop: Decimal | None
    stop_qty: Decimal | None
    take_profit: Decimal | None
    exits: tuple[Exit, ...]


@dataclass(frozen=True, slots=True)
class PositionFlag:
    symbol: str
    position_idx: int
    opened_at: datetime | None
    flag: Literal["no_stop", "near_liquidation"]
    on: bool
    mark: Decimal | None


# What is stored -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StoredPosition:
    symbol: str
    position_idx: int
    instrument_id: int | None
    instrument: str | None  # its key, when Swellchart has the symbol
    read_at: datetime
    opened_at: datetime | None
    side: Side
    qty: Decimal
    entry_price: Decimal
    mark_price: Decimal | None
    liq_price: Decimal | None
    leverage: Decimal | None
    margin: Decimal | None
    settle_coin: str
    auto_add_margin: bool
    unrealised_pnl: Decimal | None
    stop: Decimal | None
    stop_qty: Decimal | None
    take_profit: Decimal | None
    trailing_stop: Decimal | None
    exits: tuple[Exit, ...]
    no_stop_since: datetime | None
    no_stop_alerted_at: datetime | None
    near_liq_at: datetime | None


@dataclass(frozen=True, slots=True)
class StoredFill:
    exec_id: str
    order_id: str
    symbol: str
    instrument_id: int | None
    instrument: str | None
    trade_plan_id: int | None
    ts: datetime
    side: FillSide
    kind: FillKind
    qty: Decimal
    price: Decimal
    closed_qty: Decimal
    fee: Decimal
    fee_coin: str
    maker: bool
    no_plan: bool = False  # the member said it belongs to none of their plans


@dataclass(frozen=True, slots=True)
class Snapshot:
    read_at: datetime
    equity_usd: Decimal
    coins: tuple[CoinBalance, ...]


@dataclass(frozen=True, slots=True)
class StoredConnection:
    """One `exchange_account` row without the sealed key, its sealing key's id and the digest of
    Bybit's user id, plus the newest snapshot."""

    account_id: int
    label: str | None
    status: AccountStatus
    reason: AccountReason | None
    key_saved_at: datetime
    checked_at: datetime | None
    read_only: bool | None
    personal_key: bool | None
    can_withdraw: bool | None
    ip_bound: bool | None
    account_type: int | None
    margin_mode: MarginMode | None
    key_expires_at: datetime | None
    maker_fee_rate: Decimal | None
    taker_fee_rate: Decimal | None
    fees_at: datetime | None
    last_sync_at: datetime | None
    failing_since: datetime | None
    snapshot: Snapshot | None
    state_read_at: datetime | None = None  # when the stored positions were read


@dataclass(frozen=True, slots=True)
class SavedState:
    """What the worker needs back after storing a read."""

    positions: tuple[StoredPosition, ...]
    fills_through: datetime | None  # executions are complete up to here
