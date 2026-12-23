"""Which stop and take-profit protect a position (M9·1)."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.account import parse
from swellchart.account.exits import protect
from swellchart.account.model import OrderRead, PositionRead
from swellchart.domain import FillSide, Side
from tests.bybit_fakes import LIMIT_ORDER, POSITION


def position(side: Side = Side.LONG, qty: str = "1", idx: int = 0, **changed: Any) -> PositionRead:
    read = parse.position(POSITION, "USDT")
    assert read is not None
    read = replace(read, side=side, qty=Decimal(qty), position_idx=idx, stop_loss=None)
    return replace(read, **changed)


def order(
    price: str,
    qty: str | None = None,
    stop_type: str = "StopLoss",
    side: FillSide = FillSide.SELL,
    idx: int = 0,
    direction: int = 2,
    status: str = "Untriggered",
    reduce_only: bool = True,
) -> OrderRead:
    return OrderRead(
        symbol="BTCUSDT",
        position_idx=idx,
        side=side,
        status=status,
        stop_type=stop_type,
        qty=None if qty is None else Decimal(qty),
        price=None,
        trigger_price=Decimal(price),
        trigger_direction=direction,
        reduce_only=reduce_only,
        close_on_trigger=False,
    )


def limit(price: str, qty: str, **changed: Any) -> OrderRead:
    base = order(price, qty, stop_type="", direction=0, status="New")
    return replace(base, price=Decimal(price), trigger_price=None, **changed)


def stop_of(p: PositionRead, *orders: OrderRead) -> tuple[Decimal | None, Decimal | None]:
    found = protect(p, orders)
    return found.stop, found.stop_qty


def d(text: str) -> Decimal:
    return Decimal(text)


def test_the_positions_own_stop_covers_all_and_is_listed_once() -> None:
    p = position(stop_loss=d("90"), take_profit=d("130"))
    found = protect(p, [order("90"), order("130", stop_type="TakeProfit", direction=1)])
    assert (found.stop, found.stop_qty, found.take_profit) == (d("90"), d("1"), d("130"))
    assert [(e.kind, e.price, e.qty, e.source) for e in found.exits] == [
        ("stop", d("90"), None, "position"),
        ("take_profit", d("130"), None, "position"),
    ]


def test_partial_stops_add_up_to_where_the_position_is_closed() -> None:
    orders = [order(p, "0.4", "PartialStopLoss") for p in ("90", "95", "80")]
    assert stop_of(position(), *orders) == (d("80"), d("1"))
    assert stop_of(position(Side.SHORT), *(replace(o, side=FillSide.BUY) for o in orders)) == (
        d("95"),
        d("1"),
    )
    # Not the whole position: the furthest one, with what is covered.
    assert stop_of(position(), *orders[:2]) == (d("90"), d("0.8"))


def test_two_orders_at_one_price_add_up() -> None:
    half = order("90", "0.5", "PartialStopLoss")
    assert stop_of(position(), half, half) == (d("90"), d("1"))
    assert protect(position(), [half, half]).exits[0].qty is None


def test_no_quantity_or_the_whole_size_covers_all() -> None:
    for qty in (None, "1", "3"):
        assert stop_of(position(), order("90", qty)) == (d("90"), d("1")), qty


def test_a_trailing_stop_is_not_a_price() -> None:
    p = position(trailing_stop=d("5"))
    activation = order("110", stop_type="TrailingStop")
    assert stop_of(p, activation) == (None, None)


def test_a_conditional_order_is_a_stop_or_a_take_profit_by_its_direction() -> None:
    for side, closing, against in (
        (Side.LONG, FillSide.SELL, 2),
        (Side.SHORT, FillSide.BUY, 1),
    ):
        p = position(side)
        worse = order("90", stop_type="Stop", side=closing, direction=against)
        better = order("120", stop_type="Stop", side=closing, direction=3 - against)
        found = protect(p, [worse, better])
        assert (found.stop, found.take_profit) == (d("90"), d("120"))


def test_the_first_take_profit_reached_is_the_one() -> None:
    assert protect(position(), [limit("130", "0.5"), limit("120", "0.5")]).take_profit == d("120")
    short = [limit("70", "0.5", side=FillSide.BUY), limit("80", "0.5", side=FillSide.BUY)]
    assert protect(position(Side.SHORT), short).take_profit == d("80")


def test_what_does_not_protect() -> None:
    p = position()
    for other in (
        order("90", side=FillSide.BUY),  # would add to a long
        order("90", reduce_only=False),  # one-way mode: could open a short
        order("90", idx=1),
        replace(order("90"), symbol="ETHUSDT"),
        order("90", status="Cancelled"),
        order("90", stop_type="MmRateClose"),
        order("90", stop_type="Stop", direction=0),
        order("90", stop_type="Stop", status="New"),
        limit("120", "1", reduce_only=False),
    ):
        found = protect(p, [other])
        assert (found.stop, found.take_profit, found.exits) == (None, None, ()), other


def test_hedge_mode_closes_its_own_side_without_reduce_only() -> None:
    p = position(idx=1)
    assert stop_of(p, order("90", idx=1, reduce_only=False)) == (d("90"), d("1"))
    assert stop_of(p, order("90", idx=2, reduce_only=False)) == (None, None)


stops = st.builds(
    lambda price, qty: order(str(price), None if qty is None else str(qty), "PartialStopLoss"),
    st.integers(50, 60),
    st.none() | st.decimals("0.1", "1.5", places=1),
)


@settings(max_examples=200)
@given(st.lists(stops, max_size=6), st.lists(stops, max_size=3), st.randoms())
def test_stop_coverage(orders: list[OrderRead], more: list[OrderRead], rng: Any) -> None:
    p = position()
    found = protect(p, orders)
    covered = found.stop_qty or Decimal(0)
    assert covered <= p.qty
    assert (found.stop is None) == (not orders)
    shuffled = list(orders)
    rng.shuffle(shuffled)
    assert protect(p, shuffled) == found
    assert (protect(p, orders + more).stop_qty or Decimal(0)) >= covered


def test_a_plain_order_as_bybit_documents_it_is_a_take_profit() -> None:
    found = protect(position(qty="0.01"), [parse.order(LIMIT_ORDER)])
    assert (found.stop, found.take_profit) == (None, d("45000.00"))
