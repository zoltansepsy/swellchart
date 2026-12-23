"""Trades from fills: one position from flat to flat, wherever the history starts."""

from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.account.model import StoredFill
from swellchart.account.trades import Trade, trades, vwap
from swellchart.domain import FillKind, FillSide, Side
from tests.match_fakes import position, stored_fill
from tests.plan_fakes import HOUR, T0

BUY, SELL = FillSide.BUY, FillSide.SELL
MINUTE = timedelta(minutes=1)


def ids(parts: Sequence[object]) -> list[tuple[str, Decimal]]:
    return [(p.fill.exec_id, p.qty) for p in parts]  # type: ignore[attr-defined]


def only(found: list[Trade]) -> Trade:
    assert len(found) == 1
    return found[0]


def worked_example() -> list[StoredFill]:
    return [
        stored_fill("e1", T0 + 10 * HOUR, BUY, "0.06", "95010", order_id="o1"),
        stored_fill("e2", T0 + 10 * HOUR + 2 * MINUTE, BUY, "0.04", "95000", order_id="o1"),
        stored_fill("e3", T0 + 14 * HOUR, SELL, "0.05", "99000", "0.05", order_id="o2"),
        stored_fill("e4", T0 + 15 * HOUR, SELL, "0.07", "101000", "0.05", order_id="o3"),
    ]


def test_the_worked_example() -> None:
    long, short = trades(worked_example(), [], None)
    assert long.side is Side.LONG
    assert ids(long.opens) == [("e1", Decimal("0.06")), ("e2", Decimal("0.04"))]
    assert ids(long.closes) == [("e3", Decimal("0.05")), ("e4", Decimal("0.05"))]
    assert long.flat_at == T0 + 15 * HOUR
    assert vwap(long.opens) == Decimal("95006")
    assert vwap(long.closes) == Decimal("100000")
    assert short.side is Side.SHORT
    assert ids(short.opens) == [("e4", Decimal("0.02"))]
    assert short.flat_at is None


def test_hedge_mode_keeps_both_sides_apart() -> None:
    found = trades(
        [
            stored_fill("a", T0, BUY, "1"),
            stored_fill("b", T0 + HOUR, SELL, "2"),  # opens a short beside the long
            stored_fill("c", T0 + 2 * HOUR, SELL, "1", closed="1"),
            stored_fill("d", T0 + 3 * HOUR, BUY, "2", closed="2"),
        ],
        [],
        None,
    )
    assert [(t.side, t.flat_at) for t in found] == [
        (Side.LONG, T0 + 2 * HOUR),
        (Side.SHORT, T0 + 3 * HOUR),
    ]


def test_a_turn_in_one_fill() -> None:
    long, short = trades(
        [stored_fill("a", T0, BUY, "1"), stored_fill("b", T0 + HOUR, SELL, "3", closed="1")],
        [],
        None,
    )
    assert ids(long.closes) == [("b", Decimal(1))]
    assert ids(short.opens) == [("b", Decimal(2))]


def test_adl_and_liquidations_close_without_a_closed_qty() -> None:
    for kind in (FillKind.ADL, FillKind.LIQUIDATION, FillKind.SETTLEMENT):
        trade = only(
            trades(
                [stored_fill("a", T0, BUY, "1"), stored_fill("b", T0 + HOUR, SELL, "1", kind=kind)],
                [],
                None,
            )
        )
        assert trade.flat_at == T0 + HOUR


def test_an_opening_comes_before_a_closing_of_the_same_moment() -> None:
    trade = only(
        trades(
            [stored_fill("a", T0, SELL, "1", closed="1"), stored_fill("b", T0, BUY, "1")], [], None
        )
    )
    assert trade.flat_at == T0
    assert [p.fill.exec_id for p in trade.opens] == ["b"]


def test_a_history_that_starts_inside_a_position() -> None:
    # Held 2 before the first fill; 1 more bought, then 1 sold: 2 are still live.
    fills = [stored_fill("a", T0, BUY, "1"), stored_fill("b", T0 + HOUR, SELL, "1", closed="1")]
    live = [position("2", read_at=T0 + 2 * HOUR)]
    assert only(trades(fills, live, T0 + 2 * HOUR)).flat_at is None
    assert only(trades(fills, [], T0 + 2 * HOUR)).flat_at == T0 + HOUR


def test_a_history_that_starts_with_closings() -> None:
    fills = [
        stored_fill("a", T0, SELL, "2", closed="2"),  # of what was open before
        stored_fill("b", T0 + HOUR, BUY, "1"),
        stored_fill("c", T0 + 2 * HOUR, SELL, "1", closed="1"),
    ]
    trade = only(trades(fills, [], None))
    assert [p.fill.exec_id for p in trade.opens] == ["b"]
    assert trade.flat_at == T0 + 2 * HOUR


def test_a_change_nobody_explains_cuts_the_history() -> None:
    fills = [
        stored_fill("a", T0, BUY, "1"),
        stored_fill("move", T0 + HOUR, BUY, "1", kind=FillKind.OTHER),
        stored_fill("b", T0 + 2 * HOUR, BUY, "3"),
    ]
    assert [p.fill.exec_id for p in only(trades(fills, [], None)).opens] == ["b"]


def test_positions_count_only_the_fills_before_they_were_read() -> None:
    fills = [stored_fill("a", T0, BUY, "1"), stored_fill("b", T0 + 2 * HOUR, SELL, "1", closed="1")]
    live = [position("1", read_at=T0 + HOUR)]
    assert only(trades(fills, live, T0 + HOUR)).flat_at == T0 + 2 * HOUR
    assert only(trades(fills, live, None)).flat_at == T0 + 2 * HOUR  # the position is not used


def test_without_a_reading_time_the_live_position_is_left_out() -> None:
    fills = [stored_fill("a", T0, BUY, "1"), stored_fill("b", T0 + HOUR, SELL, "1", closed="1")]
    assert only(trades(fills, [position("5", read_at=T0)], None)).flat_at == T0 + HOUR


# Any history ----------------------------------------------------------------------------------


def simulate(
    hidden: tuple[int, int], orders: list[tuple[bool, bool, int]], hedge: bool
) -> tuple[list[StoredFill], tuple[int, int], list[tuple[Side, int, int | None]]]:
    """Random orders (buy, reduce-first, size) from hidden holdings. Returns the fills, the final
    holdings and each trade as (side, index of its first opening, index of the flat or None)."""
    holding = {Side.LONG: hidden[0], Side.SHORT: hidden[1]}
    began: dict[Side, int | None] = {side: -1 if holding[side] else None for side in Side}
    fills: list[StoredFill] = []
    done: list[tuple[Side, int, int | None]] = []
    for buy, reduce, size in orders:
        own, other = (Side.LONG, Side.SHORT) if buy else (Side.SHORT, Side.LONG)
        closed = 0
        if hedge:
            if reduce:
                size = min(size, holding[other])
                closed = size
                if not closed:
                    continue
        else:  # one-way: what is open the other way is closed first, the rest opens
            closed = min(size, holding[other])
        opened = size - closed
        n = len(fills)
        fills.append(
            stored_fill(
                f"f{n:04}", T0 + n * MINUTE, BUY if buy else SELL, Decimal(size), closed=str(closed)
            )
        )
        if opened:
            if holding[own] == 0:
                began[own] = n
            holding[own] += opened
        if closed:
            holding[other] -= closed
            if holding[other] == 0:
                start = began[other]
                assert start is not None
                done.append((other, start, n))
                began[other] = None
    for side in Side:
        start = began[side]
        if start is not None:
            done.append((side, start, None))
    return fills, (holding[Side.LONG], holding[Side.SHORT]), done


@settings(max_examples=300, deadline=None)
@given(
    st.tuples(st.integers(0, 4), st.integers(0, 4)),
    st.lists(st.tuples(st.booleans(), st.booleans(), st.integers(1, 4)), max_size=25),
    st.booleans(),
    st.integers(0, 25),
    st.integers(0, 2**16),
)
def test_a_suffix_with_the_true_position_gives_the_true_flats(
    hidden: tuple[int, int],
    orders: list[tuple[bool, bool, int]],
    hedge: bool,
    cut: int,
    seed: int,
) -> None:
    if not hedge:  # one way: only one side is held
        hidden = (hidden[0], 0) if hidden[0] >= hidden[1] else (0, hidden[1])
    fills, final, truth = simulate(hidden, orders, hedge)
    suffix = fills[cut:]
    end = T0 + 1000 * MINUTE
    live = [
        position(str(qty), side, read_at=end)
        for side, qty in zip((Side.LONG, Side.SHORT), final, strict=True)
        if qty
    ]
    found = trades(suffix, live, end)
    by_start = {(t.side, t.opens[0].fill.exec_id): t for t in found}
    for side, start, flat in truth:
        if start < cut:
            continue
        trade = by_start[side, f"f{start:04}"]
        assert trade.flat_at == (None if flat is None else T0 + flat * MINUTE)
        if flat is not None:
            assert sum(p.qty for p in trade.opens) == sum(p.qty for p in trade.closes)
    used: dict[str, Decimal] = {}
    for trade in found:
        for part in (*trade.opens, *trade.closes):
            used[part.fill.exec_id] = used.get(part.fill.exec_id, Decimal(0)) + part.qty
    assert all(used[f.exec_id] <= f.qty for f in suffix if f.exec_id in used)
    shuffled = list(suffix)
    random.Random(seed).shuffle(shuffled)  # noqa: S311
    assert trades(shuffled, live, end) == found
