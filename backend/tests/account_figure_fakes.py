"""A connected, synced account and its positions, for the tests of what the app makes of them."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from swellchart.account.model import Exit, Snapshot, StoredConnection, StoredPosition
from swellchart.domain import AccountStatus, MarginMode, Side
from tests.account_fakes import MemoryAccountStore, connection
from tests.match_fakes import position


def synced(
    at: datetime,
    *,
    equity: str | None = "20000",
    taker: str | None = "0.00055",
    mode: MarginMode | None = MarginMode.ISOLATED,
    **changed: Any,
) -> StoredConnection:
    """Everything read at `at`."""
    snapshot = None if equity is None else Snapshot(at, Decimal(equity), ())
    fields: dict[str, Any] = {
        "status": AccountStatus.OK,
        "margin_mode": mode,
        "maker_fee_rate": None if taker is None else Decimal("0.0002"),
        "taker_fee_rate": None if taker is None else Decimal(taker),
        "fees_at": None if taker is None else at,
        "last_sync_at": at,
        "snapshot": snapshot,
        "state_read_at": at,
    }
    return replace(connection(None, at), **(fields | changed))


def stops(*found: tuple[str, str | None]) -> dict[str, Any]:
    """A position's stops as `protect` stores them, the first reached first; a quantity of None
    closes the whole position."""
    exits = tuple(
        Exit("stop", Decimal(price), None if qty is None else Decimal(qty), "order")
        for price, qty in found
    )
    return {"exits": exits}


def held(
    qty: str,
    side: Side = Side.LONG,
    *,
    at: datetime,
    entry: str = "95000",
    stop: str | None = None,
    symbol: str = "BTCUSDT",
    instrument_id: int | None = 1,
    **changed: Any,
) -> StoredPosition:
    """A position; `stop` closes all of it."""
    made = position(qty, side, symbol=symbol, instrument_id=instrument_id, read_at=at)
    fields: dict[str, Any] = {"entry_price": Decimal(entry)}
    if stop is not None:
        fields |= stops((stop, None)) | {"stop": Decimal(stop), "stop_qty": Decimal(qty)}
    return replace(made, **(fields | changed))


def connect(
    store: MemoryAccountStore,
    user_id: UUID,
    found: StoredConnection,
    positions: Sequence[StoredPosition] = (),
) -> None:
    store.connections[user_id] = found
    store.open_positions[user_id] = list(positions)


def worked_positions(at: datetime, *, eth_auto_add: bool = False) -> list[StoredPosition]:
    """The plan's worked example of the portfolio guard."""
    return [
        held("0.1", at=at, stop="93000"),
        held(
            "2",
            Side.SHORT,
            at=at,
            entry="3500",
            symbol="ETHUSDT",
            instrument_id=None,
            liq_price=Decimal(3850),
            auto_add_margin=eth_auto_add,
        ),
        held("1", at=at, entry="150", symbol="SOLUSDT", instrument_id=None, margin=Decimal(150)),
    ]
