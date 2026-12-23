"""The account store in memory, for the API and the admin command."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from swellchart.account import parse
from swellchart.account.changes import apply_flags, diff_positions
from swellchart.account.exits import protect
from swellchart.account.model import (
    AccountInfo,
    AccountRef,
    FeeRates,
    Fill,
    KeyFacts,
    PositionFlag,
    ProtectedPosition,
    SavedState,
    SealedKey,
    StoredConnection,
    StoredFill,
    StoredPosition,
    Wallet,
)
from swellchart.account.stream import StreamError
from swellchart.domain import AccountReason, AccountStatus, MarginMode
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


class MemorySyncStore:
    """What the session and the supervisor are told and tell; the rules are tested on Postgres."""

    def __init__(self, *refs: AccountRef) -> None:
        self.refs = list(refs)
        self.sealed: dict[int, SealedKey] = {}
        self.calls: list[tuple[str, Any]] = []
        self.current = True  # False: the key was replaced, and nothing more is written
        self.positions: list[StoredPosition] = []
        self.fills_through: datetime | None = None
        self.marks: dict[int, Decimal] = {}
        self.checked: list[bool] = []  # of each problem
        self.flagged: list[tuple[PositionFlag, datetime]] = []

    def named(self, name: str) -> list[Any]:
        return [value for called, value in self.calls if called == name]

    def _write(self, name: str, value: Any) -> bool:
        if self.current:
            self.calls.append((name, value))
        return self.current

    def active(self) -> list[AccountRef]:
        return list(self.refs)

    def sealed_key(self, ref: AccountRef) -> SealedKey | None:
        return self.sealed.get(ref.account_id)

    def save_checks(
        self,
        ref: AccountRef,
        facts: KeyFacts,
        info: AccountInfo | None,
        outcome: tuple[AccountStatus, AccountReason] | None,
        now: datetime,
    ) -> bool:
        return self._write("checks", outcome)

    def problem(
        self,
        ref: AccountRef,
        status: AccountStatus,
        reason: AccountReason,
        now: datetime,
        *,
        checked: bool = False,
    ) -> bool:
        self.checked.append(checked)
        return self._write("problem", (status, reason))

    def save_state(
        self,
        ref: AccountRef,
        wallet: Wallet,
        positions: Sequence[ProtectedPosition],
        read_at: datetime,
        now: datetime,
    ) -> SavedState | None:
        if not self._write("state", list(positions)):
            return None
        self.positions = list(
            diff_positions(self.positions, positions, MarginMode.ISOLATED, read_at, now).rows
        )
        return SavedState(tuple(self.positions), self.fills_through)

    def save_fills(
        self, ref: AccountRef, fills: Sequence[Fill], through: datetime, now: datetime
    ) -> bool:
        # Like the SQL's `greatest`.
        self.fills_through = max(self.fills_through or through, through)
        return self._write("fills", list(fills))

    def save_fees(self, ref: AccountRef, fees: FeeRates, now: datetime) -> bool:
        return self._write("fees", fees)

    def finish_round(self, ref: AccountRef, now: datetime) -> bool:
        return self._write("finished", now)

    def flag_positions(self, ref: AccountRef, flags: Sequence[PositionFlag], now: datetime) -> bool:
        self.flagged += [(f, now) for f in flags]
        self.positions = apply_flags(self.positions, flags, now)
        return self._write("flags", list(flags))

    def mark_price(self, instrument_id: int, after: datetime) -> Decimal | None:
        return self.marks.get(instrument_id)

    def overdue(self, before: datetime) -> list[AccountRef]:
        self.calls.append(("overdue", before))
        return list(self.refs)

    def report_overdue(self, ref: AccountRef, now: datetime) -> None:
        self.calls.append(("reported", ref))

    def prune(self, now: datetime) -> None:
        self.calls.append(("pruned", now))


class FakeStream:
    def __init__(self) -> None:
        self.connects = 0
        self.closed = True
        self.changes: list[bool | StreamError] = []
        self.refuse: list[StreamError] = []

    def connect(self) -> None:
        self.connects += 1
        if self.refuse:
            raise self.refuse.pop(0)
        self.closed = False

    def wait(self, timeout: float) -> bool:
        change = self.changes.pop(0) if self.changes else False
        if isinstance(change, StreamError):
            raise change
        return change

    def close(self) -> None:
        self.closed = True
