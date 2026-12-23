"""Fills and positions for the matching tests."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from swellchart.account import matching
from swellchart.account.matching import MatchData
from swellchart.account.model import StoredFill, StoredPosition
from swellchart.domain import FillKind, FillSide, PlanStatus, Side
from swellchart.planner.lifecycle import (
    JournalEntry,
    PlanEventKind,
    Standing,
    StoredPlan,
    without_match,
)
from swellchart.planner.plans import Price2
from swellchart.planner.store import Guard, MemoryPlanStore
from tests.account_fakes import MemoryAccountStore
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


class MemoryMatchStore:
    """`MatchStore` over the fake plan and account stores: the real `matching` functions, with the
    change applied to the two fakes."""

    def __init__(
        self, plans: MemoryPlanStore, account: MemoryAccountStore, through: datetime | None
    ) -> None:
        self.plans, self.account = plans, account
        self.fills_through = through

    def read(self, user_id: UUID) -> MatchData | None:
        found = self.account.connections.get(user_id)
        if found is None:
            return None
        plans = tuple(
            sorted(
                (p for p in self.plans.plans.values() if p.user_id == user_id), key=lambda p: p.id
            )
        )
        return MatchData(
            plans,
            {p.id: list(self.plans.journals.get(p.id, [])) for p in plans},
            tuple(self.account.fills.get(user_id, [])),
            tuple(self.account.positions(user_id)),
            None,
            self.fills_through,
            found.status,
            found.last_sync_at,
        )

    def set_match(
        self,
        user_id: UUID,
        fills: Sequence[str],
        *,
        exit_fills: Sequence[str],
        plan_id: int | None,
        fill_price: float | None,
        exit_price: float | None,
        notes: str | None,
        now: datetime,
        guard: Guard | None,
    ) -> tuple[StoredPlan | None, StoredPlan | None] | None:
        data = self.read(user_id)
        stored = self.account.fills.get(user_id, [])
        if data is None or not {*fills, *exit_fills} <= {f.exec_id for f in stored}:
            return None
        change = matching.change(data, fills, exit_fills, plan_id)
        left = change.left
        if left is not None:
            self._link(user_id, [f.exec_id for f in stored if f.trade_plan_id == left.id], None)
            entries = self.plans.journals.get(left.id, [])
            self.plans.journals[left.id] = [j for j in entries if not j.from_fills]
            standing = without_match(left, data.journal[left.id], now)
            if standing != Standing(left.status, left.status_reason, left.status_changed_at):
                self._set(left.id, standing, "reopened", guard)
        plan = change.plan
        if plan is None:
            self._link(user_id, change.opens, None, no_plan=True)
        else:
            assert fill_price is not None
            linked = [*change.opens, *change.closes]
            others = [
                f.exec_id
                for f in self.account.fills[user_id]
                if f.trade_plan_id == plan.id and f.exec_id not in linked
            ]
            self._link(user_id, others, None)
            self._link(user_id, linked, plan.id)
            entries = self.plans.journals.setdefault(plan.id, [])
            old = next((j for j in entries if j.from_fills), None)
            if old is None:
                entry_id = self.plans._next_entry
                self.plans._next_entry += 1
                before = Standing(plan.status, plan.status_reason, plan.status_changed_at)
                entries.append(
                    JournalEntry(entry_id, True, fill_price, exit_price, notes, now, True, before)
                )
            else:
                new = replace(old, fill_price=fill_price, exit_price=exit_price, notes=notes)
                entries[entries.index(old)] = new
            status = PlanStatus.CLOSED if exit_price is not None else PlanStatus.TAKEN
            if status is not plan.status:
                kind: PlanEventKind = "closed" if status is PlanStatus.CLOSED else "taken"
                self._set(plan.id, Standing(status, "match", now), kind, guard)
        return (
            None if plan is None else self.plans.plans[plan.id],
            None if left is None else self.plans.plans[left.id],
        )

    def _link(
        self, user_id: UUID, ids: Iterable[str], plan_id: int | None, *, no_plan: bool = False
    ) -> None:
        wanted = set(ids)
        self.account.fills[user_id] = [
            replace(f, trade_plan_id=plan_id, no_plan=no_plan) if f.exec_id in wanted else f
            for f in self.account.fills.get(user_id, [])
        ]
        self.plans.matched = {
            f.trade_plan_id
            for fills in self.account.fills.values()
            for f in fills
            if f.trade_plan_id is not None
        }

    def _set(
        self, plan_id: int, standing: Standing, kind: PlanEventKind, guard: Guard | None
    ) -> None:
        plan = self.plans.plans[plan_id]
        self.plans.plans[plan_id] = replace(
            plan,
            status=standing.status,
            status_reason=standing.reason,
            status_changed_at=standing.changed_at,
        )
        self.plans._event(plan.user_id, kind, self.plans.plans[plan_id], standing.reason, guard)
