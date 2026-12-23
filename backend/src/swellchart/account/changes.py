"""What changed between two reads of an account's positions, and what a member should be warned
of between them (M9·1). Pure: the store writes what this says.

An episode of a position is one `(symbol, position_idx, side, opened_at)`. Its warnings start
again with the next one.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from swellchart.account.model import PositionFlag, ProtectedPosition, StoredPosition
from swellchart.domain import AlertType, MarginMode

NO_STOP_AFTER = timedelta(minutes=2)
NEAR_LIQUIDATION = Decimal("0.05")  # of the liquidation price
REARM_BEYOND = Decimal("0.06")
# Position alerts pause when the sync fails: nothing older than this is warned about.
STALE_AFTER = timedelta(minutes=11)

Key = tuple[str, int]  # symbol, position_idx


def ref_id(symbol: str, position_idx: int) -> str:
    """The `ref_id` of a position's alerts and events."""
    return f"{symbol}:{position_idx}"


@dataclass(frozen=True, slots=True)
class PositionDiff:
    rows: tuple[StoredPosition, ...]  # every open position, to be written
    gone: tuple[Key, ...]
    events: tuple[tuple[str, dict[str, Any]], ...]  # (ref_id, payload)
    expire: tuple[tuple[AlertType, str], ...]  # waiting alerts that are no longer true


def _row(
    new: ProtectedPosition, old: StoredPosition | None, read_at: datetime, now: datetime
) -> StoredPosition:
    p = new.position
    # A trailing stop does not count: Bybit starts it only once its activation price is reached,
    # and the position does not say whether it has been.
    unprotected = new.stop is None
    return StoredPosition(
        symbol=p.symbol,
        position_idx=p.position_idx,
        instrument_id=None if old is None else old.instrument_id,
        instrument=None if old is None else old.instrument,
        read_at=read_at,
        opened_at=p.opened_at,
        side=p.side,
        qty=p.qty,
        entry_price=p.entry_price,
        mark_price=p.mark_price,
        liq_price=p.liq_price,
        leverage=p.leverage,
        margin=p.margin,
        settle_coin=p.settle_coin,
        auto_add_margin=p.auto_add_margin,
        unrealised_pnl=p.unrealised_pnl,
        stop=new.stop,
        stop_qty=new.stop_qty,
        take_profit=new.take_profit,
        trailing_stop=p.trailing_stop,
        exits=new.exits,
        no_stop_since=((old and old.no_stop_since) or now) if unprotected else None,
        no_stop_alerted_at=old.no_stop_alerted_at if old and unprotected else None,
        near_liq_at=None if old is None else old.near_liq_at,
    )


def _changed(old: StoredPosition, new: StoredPosition, margin_mode: MarginMode | None) -> bool:
    """A change worth telling the app about. Price and profit move all the time, and so does the
    liquidation price outside isolated mode."""

    def shape(p: StoredPosition) -> tuple[Any, ...]:
        return (
            p.qty,
            p.entry_price,
            p.leverage,
            p.stop,
            p.stop_qty,
            p.take_profit,
            p.trailing_stop,
            p.exits,
            p.auto_add_margin,
            p.liq_price if margin_mode is MarginMode.ISOLATED else None,
        )

    return shape(old) != shape(new)


def diff_positions(
    old: Sequence[StoredPosition],
    new: Sequence[ProtectedPosition],
    margin_mode: MarginMode | None,
    read_at: datetime,
    now: datetime,
) -> PositionDiff:
    before = {(p.symbol, p.position_idx): p for p in old}
    rows: list[StoredPosition] = []
    events: list[tuple[str, dict[str, Any]]] = []
    expire: list[tuple[AlertType, str]] = []

    def event(key: Key, change: str) -> None:
        payload = {"kind": "position", "change": change, "symbol": key[0], "position_idx": key[1]}
        events.append((ref_id(*key), payload))

    def ended(key: Key) -> None:
        event(key, "closed")
        expire.append((AlertType.POSITION_NO_STOP, ref_id(*key)))
        expire.append((AlertType.POSITION_NEAR_LIQUIDATION, ref_id(*key)))

    for protected in new:
        p = protected.position
        key = (p.symbol, p.position_idx)
        previous = before.pop(key, None)
        same = previous is not None and (previous.side, previous.opened_at) == (p.side, p.opened_at)
        if previous is not None and not same:
            ended(key)
            previous = None
        row = _row(protected, previous, read_at, now)
        rows.append(row)
        if previous is None:
            event(key, "opened")
            continue
        if _changed(previous, row, margin_mode):
            event(key, "changed")
        if previous.no_stop_since is not None and row.no_stop_since is None:
            expire.append((AlertType.POSITION_NO_STOP, ref_id(*key)))
    for key in before:
        ended(key)
    return PositionDiff(tuple(rows), tuple(before), tuple(events), tuple(expire))


def watch(
    positions: Sequence[StoredPosition],
    marks: Mapping[Key, Decimal],
    margin_mode: MarginMode | None,
    last_read: datetime | None,
    now: datetime,
) -> list[PositionFlag]:
    """The flags to change now. `marks` holds fresher mark prices than the last read's."""
    if last_read is None or now - last_read > STALE_AFTER:
        return []
    flags: list[PositionFlag] = []
    for p in positions:
        key = (p.symbol, p.position_idx)
        if (
            p.no_stop_since is not None
            and p.no_stop_alerted_at is None
            and now - p.no_stop_since >= NO_STOP_AFTER
        ):
            flags.append(PositionFlag(*key, p.opened_at, "no_stop", True, None))
        mark = marks.get(key) or p.mark_price
        if margin_mode is not MarginMode.ISOLATED or p.liq_price is None or mark is None:
            continue
        distance = abs(mark - p.liq_price) / p.liq_price
        if p.near_liq_at is None and distance <= NEAR_LIQUIDATION:
            flags.append(PositionFlag(*key, p.opened_at, "near_liquidation", True, mark))
        elif p.near_liq_at is not None and distance > REARM_BEYOND:
            flags.append(PositionFlag(*key, p.opened_at, "near_liquidation", False, mark))
    return flags


def apply_flags(
    positions: Sequence[StoredPosition], flags: Sequence[PositionFlag], now: datetime
) -> list[StoredPosition]:
    """The positions as they are once the flags are stored."""
    out = list(positions)
    for flag in flags:
        for i, p in enumerate(out):
            if (p.symbol, p.position_idx) != (flag.symbol, flag.position_idx):
                continue
            if flag.flag == "no_stop":
                out[i] = replace(p, no_stop_alerted_at=now)
            else:
                out[i] = replace(p, near_liq_at=now if flag.on else None)
    return out
