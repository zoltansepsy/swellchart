"""Which stop and take-profit protect a position (M9·1). Pure.

An exit is set on the position itself or is an open order that can only reduce it. A trailing stop
has no fixed price: the position keeps its distance and it is not listed here.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Literal

from swellchart.account.model import Exit, OrderRead, PositionRead, ProtectedPosition
from swellchart.domain import FillSide, Side

Kind = Literal["stop", "take_profit"]

# Orders that wait or rest. A filled or cancelled one protects nothing.
OPEN_STATUSES = frozenset({"New", "PartiallyFilled", "Untriggered"})
# `MmRateClose` is not here on purpose: it closes on the account's margin rate, not at a price the
# member chose for this position.
_STOP_TYPES = frozenset({"StopLoss", "PartialStopLoss"})
_TAKE_PROFIT_TYPES = frozenset({"TakeProfit", "PartialTakeProfit"})
_RISE, _FALL = 1, 2  # Bybit's triggerDirection


def _kind(order: OrderRead, side: Side) -> tuple[Kind, Decimal] | None:
    """What an order that closes the position is, and at which price; None for neither."""
    if order.stop_type in _STOP_TYPES:
        found: Kind = "stop"
    elif order.stop_type in _TAKE_PROFIT_TYPES:
        found = "take_profit"
    elif order.stop_type == "Stop":  # a conditional order: which side of the price it waits on
        if order.status != "Untriggered" or order.trigger_direction not in (_RISE, _FALL):
            return None
        against = _FALL if side is Side.LONG else _RISE
        found = "stop" if order.trigger_direction == against else "take_profit"
    elif order.stop_type == "" and order.trigger_price is None:  # a resting limit order
        if not order.reduce_only or order.price is None:
            return None
        return "take_profit", order.price
    else:
        return None
    return None if order.trigger_price is None else (found, order.trigger_price)


def _closes(order: OrderRead, position: PositionRead) -> bool:
    """Whether the order belongs to the position and can only make it smaller."""
    closing = FillSide.SELL if position.side is Side.LONG else FillSide.BUY
    return (
        order.symbol == position.symbol
        and order.position_idx == position.position_idx
        and order.side is closing
        and order.status in OPEN_STATUSES
        and (order.reduce_only or order.close_on_trigger or order.position_idx in (1, 2))
    )


def _reached_first(kind: Kind, side: Side, exits: Sequence[Exit]) -> list[Exit]:
    """In the order the price gets to them: a long's stops from the highest down, its take-profits
    from the lowest up."""
    falling = (kind == "stop") == (side is Side.LONG)
    return sorted(exits, key=lambda e: e.price, reverse=falling)


def protect(position: PositionRead, orders: Sequence[OrderRead]) -> ProtectedPosition:
    """`stop` is where the stops have closed the whole position; when they never do, the furthest
    one, with `stop_qty` saying how much they cover. `take_profit` is the one reached first."""
    size = position.qty
    # (kind, price) -> quantity; None: the whole position. Orders at one price add up.
    quantities: dict[tuple[Kind, Decimal], Decimal | None] = {}
    sources: dict[tuple[Kind, Decimal], Literal["position", "order"]] = {}
    for order in orders:
        found = _kind(order, position.side) if _closes(order, position) else None
        if found is None:
            continue
        qty = order.qty
        total = quantities.get(found, Decimal(0))
        if total is None or qty is None or total + qty >= size:  # no quantity: all of it
            quantities[found] = None
        else:
            quantities[found] = total + qty
        sources[found] = "order"
    own: tuple[tuple[Kind, Decimal | None], ...] = (
        ("stop", position.stop_loss),
        ("take_profit", position.take_profit),
    )
    for kind, price in own:
        if price is not None:
            quantities[(kind, price)] = None
            sources[(kind, price)] = "position"

    exits = [Exit(k, price, qty, sources[(k, price)]) for (k, price), qty in quantities.items()]
    stops = _reached_first("stop", position.side, [e for e in exits if e.kind == "stop"])
    takes = _reached_first(
        "take_profit", position.side, [e for e in exits if e.kind == "take_profit"]
    )

    stop: Decimal | None = None
    stop_qty: Decimal | None = None
    covered = Decimal(0)
    for e in stops:
        covered = size if e.qty is None else min(size, covered + e.qty)
        stop, stop_qty = e.price, covered
        if covered >= size:
            break
    return ProtectedPosition(
        position=position,
        stop=stop,
        stop_qty=stop_qty,
        take_profit=takes[0].price if takes else None,
        exits=(*stops, *takes),
    )
