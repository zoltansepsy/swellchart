"""Fills and positions for the matching tests."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from swellchart.account.model import StoredFill, StoredPosition
from swellchart.domain import FillKind, FillSide, Side


def stored_fill(
    exec_id: str,
    ts: datetime,
    side: FillSide,
    qty: str | Decimal,
    price: str | Decimal = "100",
    closed: str | Decimal = "0",
    *,
    order_id: str = "",
    kind: FillKind = FillKind.TRADE,
    symbol: str = "BTCUSDT",
    instrument_id: int | None = 1,
    plan_id: int | None = None,
    no_plan: bool = False,
) -> StoredFill:
    return StoredFill(
        exec_id=exec_id,
        order_id=order_id or f"order-{exec_id}",
        symbol=symbol,
        instrument_id=instrument_id,
        instrument=None,
        trade_plan_id=plan_id,
        ts=ts,
        side=side,
        kind=kind,
        qty=Decimal(qty),
        price=Decimal(price),
        closed_qty=Decimal(closed),
        fee=Decimal(0),
        fee_coin="USDT",
        maker=False,
        no_plan=no_plan,
    )


def position(
    qty: str | Decimal,
    side: Side = Side.LONG,
    *,
    symbol: str = "BTCUSDT",
    instrument_id: int | None = 1,
    read_at: datetime,
) -> StoredPosition:
    return StoredPosition(
        symbol=symbol,
        position_idx=0,
        instrument_id=instrument_id,
        instrument=None,
        read_at=read_at,
        opened_at=None,
        side=side,
        qty=Decimal(qty),
        entry_price=Decimal(100),
        mark_price=None,
        liq_price=None,
        leverage=None,
        margin=None,
        settle_coin="USDT",
        auto_add_margin=False,
        unrealised_pnl=None,
        stop=None,
        stop_qty=None,
        take_profit=None,
        trailing_stop=None,
        exits=(),
        no_stop_since=None,
        no_stop_alerted_at=None,
        near_liq_at=None,
    )
