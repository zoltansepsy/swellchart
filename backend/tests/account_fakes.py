"""The account store in memory, for the API and the admin command."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from swellchart.account import parse
from swellchart.account.exits import protect
from swellchart.account.model import (
    ProtectedPosition,
    SealedKey,
    StoredConnection,
    StoredFill,
    StoredPosition,
)
from swellchart.domain import AccountStatus
from tests.bybit_fakes import POSITION


def connection(label: str | None, now: datetime) -> StoredConnection:
    """A new key, not checked yet."""
    return StoredConnection(
        account_id=1,
        label=label,
        status=AccountStatus.CHECKING,
        reason=None,
        key_saved_at=now,
        checked_at=None,
        read_only=None,
        personal_key=None,
        can_withdraw=None,
        ip_bound=None,
        account_type=None,
        margin_mode=None,
        key_expires_at=None,
        maker_fee_rate=None,
        taker_fee_rate=None,
        fees_at=None,
        last_sync_at=None,
        failing_since=None,
        snapshot=None,
    )


class MemoryAccountStore:
    def __init__(self) -> None:
        self.connections: dict[UUID, StoredConnection] = {}
        self.keys: dict[UUID, SealedKey] = {}
        self.versions: dict[UUID, int] = {}
        self.open_positions: dict[UUID, list[StoredPosition]] = {}
        self.fills: dict[UUID, list[StoredFill]] = {}

    def connection(self, user_id: UUID) -> StoredConnection | None:
        return self.connections.get(user_id)

    def save_key(self, user_id: UUID, sealed: SealedKey, label: str | None, now: datetime) -> None:
        old = self.connections.get(user_id)
        new = connection(label, now)
        if old is not None:
            new = replace(new, snapshot=old.snapshot, last_sync_at=old.last_sync_at)
        self.connections[user_id] = new
        self.keys[user_id] = sealed
        self.versions[user_id] = self.versions.get(user_id, 0) + 1

    def disconnect(self, user_id: UUID, now: datetime) -> bool:
        self.keys.pop(user_id, None)
        self.open_positions.pop(user_id, None)
        self.fills.pop(user_id, None)
        return self.connections.pop(user_id, None) is not None

    def positions(self, user_id: UUID) -> list[StoredPosition]:
        return list(self.open_positions.get(user_id, []))

    def executions(
        self,
        user_id: UUID,
        *,
        limit: int,
        symbol: str | None,
        before: tuple[datetime, str] | None,
    ) -> list[StoredFill]:
        found = sorted(
            (
                f
                for f in self.fills.get(user_id, [])
                if (symbol is None or f.symbol == symbol)
                and (before is None or (f.ts, f.exec_id) < before)
            ),
            key=lambda f: (f.ts, f.exec_id),
            reverse=True,
        )
        return found[:limit]


def protected(stop: str | None = None, **changed: Any) -> ProtectedPosition:
    """The documented example position, with or without a stop on it."""
    read = parse.position(POSITION, "USDT")
    assert read is not None
    read = replace(read, stop_loss=None if stop is None else Decimal(stop), take_profit=None)
    return protect(replace(read, **changed), [])
