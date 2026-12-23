"""Trades rebuilt from a member's fills (M9·2, #36). Pure: no I/O, no clock.

A trade is one position from flat to flat. Bybit says how much of each fill closed a position; the
rest opened one. A buy closes a short and opens a long, so one rule covers one-way and hedge mode,
and a fill that turns a position closes one trade and opens the next.

The fills may start anywhere in a position's life: what was already open before the first of them
is worked out from the live position and from the fills themselves.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from swellchart.account.model import StoredFill, StoredPosition
from swellchart.domain import FillKind, FillSide, Side

OPENS = {FillSide.BUY: Side.LONG, FillSide.SELL: Side.SHORT}
# These only ever close, whatever `closed_qty` Bybit gives them.
_CLOSE_ONLY = frozenset({FillKind.ADL, FillKind.LIQUIDATION, FillKind.SETTLEMENT})
_ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class Part:
    fill: StoredFill
    qty: Decimal  # how much of the fill opened, or closed, this trade


@dataclass(frozen=True, slots=True)
class Trade:
    symbol: str
    instrument_id: int | None
    side: Side
    opens: tuple[Part, ...]  # in time order, never empty
    closes: tuple[Part, ...]
    flat_at: datetime | None  # None: still open, as far as the fills say


def opened_qty(f: StoredFill) -> Decimal:
    """How much of the fill opened a position; the rest closed one."""
    closed = f.qty if f.kind in _CLOSE_ONLY else min(f.closed_qty, f.qty)
    return f.qty - closed


def vwap(parts: Sequence[Part]) -> Decimal:
    """The average price of the parts, weighted by their quantities."""
    return sum((p.fill.price * p.qty for p in parts), _ZERO) / sum((p.qty for p in parts), _ZERO)


@dataclass(frozen=True, slots=True)
class _Move:
    """What one fill did to one side of a symbol."""

    part: Part
    closes: bool

    @property
    def signed(self) -> Decimal:
        return -self.part.qty if self.closes else self.part.qty

    @property
    def order(self) -> tuple[datetime, bool, str]:
        return (self.part.fill.ts, self.closes, self.part.fill.exec_id)  # openings first


def _known(fills: Sequence[StoredFill]) -> list[StoredFill]:
    """One symbol's fills, oldest first, from the last change nobody explained: a fill of kind
    `other` (a moved position, a stock split) changes a position without saying how."""
    ordered = sorted(fills, key=lambda f: (f.ts, f.exec_id))
    for i in range(len(ordered) - 1, -1, -1):
        if ordered[i].kind is FillKind.OTHER:
            return ordered[i + 1 :]
    return ordered


def _moves(fills: Sequence[StoredFill]) -> dict[Side, list[_Move]]:
    moves: dict[Side, list[_Move]] = {side: [] for side in Side}
    for f in fills:
        opened = opened_qty(f)
        closed = f.qty - opened
        own = OPENS[f.side]
        other = Side.SHORT if own is Side.LONG else Side.LONG
        if opened > 0:
            moves[own].append(_Move(Part(f, opened), closes=False))
        if closed > 0:
            moves[other].append(_Move(Part(f, closed), closes=True))
    for found in moves.values():
        found.sort(key=lambda m: m.order)
    return moves


def _held(moves: Sequence[_Move], live: Decimal, read_at: datetime | None) -> Decimal:
    """What was open before the first of `moves`: enough that the position never goes below zero,
    and enough to explain the live one."""
    net = lowest = at_read = _ZERO
    for m in moves:
        net += m.signed
        lowest = min(lowest, net)
        if read_at is not None and m.part.fill.ts <= read_at:
            at_read += m.signed
    held = max(_ZERO, -lowest)
    return held if read_at is None else max(held, live - at_read)


def _split(symbol: str, side: Side, moves: Sequence[_Move], held: Decimal) -> list[Trade]:
    found: list[Trade] = []
    opens: list[Part] = []
    closes: list[Part] = []
    book = held

    def end(flat_at: datetime | None) -> None:
        if opens:  # closings of what was opened before the history began are no trade
            instrument = opens[0].fill.instrument_id
            found.append(Trade(symbol, instrument, side, tuple(opens), tuple(closes), flat_at))
        opens.clear()
        closes.clear()

    for m in moves:
        (closes if m.closes else opens).append(m.part)
        book += m.signed
        if book == 0:
            end(m.part.fill.ts)
    end(None)
    return found


def trades(
    fills: Sequence[StoredFill], positions: Sequence[StoredPosition], read_at: datetime | None
) -> list[Trade]:
    """The trades of the fills, by the time of their first opening. `positions` are the live ones
    as read at `read_at`."""
    by_symbol: dict[str, list[StoredFill]] = {}
    for f in fills:
        by_symbol.setdefault(f.symbol, []).append(f)
    found: list[Trade] = []
    for symbol, of_symbol in by_symbol.items():
        for side, moves in _moves(_known(of_symbol)).items():
            live = sum((p.qty for p in positions if p.symbol == symbol and p.side is side), _ZERO)
            found += _split(symbol, side, moves, _held(moves, live, read_at))
    return sorted(found, key=lambda t: (t.opens[0].fill.ts, t.symbol, t.side))
