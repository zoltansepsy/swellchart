"""Fills and positions for the matching tests."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from swellchart.account.model import StoredFill, StoredPosition
from swellchart.domain import FillKind, FillSide, PlanStatus, Side
from swellchart.planner.lifecycle import StoredPlan
from swellchart.planner.plans import Price2
from tests.conftest import TRADER_ID as USER
from tests.plan_fakes import draft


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


DAY = datetime(2026, 12, 23, tzinfo=UTC)


def clock(hour: int, minute: int = 0) -> datetime:
    """A time on the day of the worked example."""
    return DAY + timedelta(hours=hour, minutes=minute)


def planned(
    plan_id: int,
    *,
    entry: float = 95_000.0,
    status: PlanStatus = PlanStatus.PROPOSED,
    created: datetime | None = None,
    expires: datetime | None = None,
    changed: datetime | None = None,
    side: Side = Side.LONG,
    instrument_id: int = 1,
    user_id: UUID = USER,
    armed: datetime | None = None,
) -> StoredPlan:
    created = created or clock(8)
    d = draft()
    d = replace(
        d,
        instrument_id=instrument_id,
        side=side,
        as_of=created,
        entry=replace(d.entry, price=Price2(entry, entry)),
        expires_at=expires or created + timedelta(hours=20),
    )
    return StoredPlan(plan_id, user_id, d, status, created, armed, changed, None)


def worked_example(instrument_id: int = 1) -> list[StoredFill]:
    """Plan 17's fills: two entries, a closing, and a fill that turns the position."""
    rows = [
        ("e1", "o1", FillSide.BUY, "0.06", "95010", "0", clock(10)),
        ("e2", "o1", FillSide.BUY, "0.04", "95000", "0", clock(10, 2)),
        ("e3", "o2", FillSide.SELL, "0.05", "99000", "0.05", clock(14)),
        ("e4", "o3", FillSide.SELL, "0.07", "101000", "0.05", clock(15)),
    ]
    return [
        stored_fill(
            exec_id, ts, side, qty, price, closed, order_id=order, instrument_id=instrument_id
        )
        for exec_id, order, side, qty, price, closed, ts in rows
    ]
