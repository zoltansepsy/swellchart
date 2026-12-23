# ruff: noqa: S608
# The f-strings below splice in only module constants; every value goes through query parameters.
"""Postgres for journal matching (M9·2, #36): reads what `matching` needs and writes what the
member confirmed. Every query filters on the user id.

`read` sees one moment of the database. `set_match` is one transaction that locks the account
before any plan, so two confirmations and the worker's writes take turns.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.account import matching
from swellchart.account.matching import MatchChange, MatchData
from swellchart.account.store import stored_fill, stored_position
from swellchart.db import exact_connection, get_pool
from swellchart.domain import AccountStatus, EventType, PlanStatus
from swellchart.planner.lifecycle import PlanEventKind, Standing, StoredPlan, without_match
from swellchart.planner.store import (
    JOURNAL_COLUMNS,
    PLAN_COLUMNS,
    Guard,
    change_status,
    fetch_plan,
    journal_from_row,
    restore_status,
    stored_from_row,
)

PLANS_READ = 200  # the newest plans that are matched
FILLS_READ = 10_000  # the newest fills of their instruments; `trades` allows for a cut history


class MatchStore(Protocol):
    def read(self, user_id: UUID) -> MatchData | None:
        """None when the member has no account."""
        ...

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
        """Says what the named fills are: a plan's trade, with the prices to keep, or none of the
        member's plans. Answers the plan and the one that lost its match; None when the member does
        not have one of the fills. Raises `matching.UnknownPlan` and `PlanConflict`."""
        ...


_ACCOUNT = (
    "select id, fills_through, state_read_at, status, last_sync_at from exchange_account "
    "where user_id = %s"
)
_PLANS = f"""
select {PLAN_COLUMNS} from trade_plan p where p.user_id = %(user)s and (
  p.id in (select id from trade_plan where user_id = %(user)s and status <> 'dismissed'
    order by created_at desc, id desc limit %(limit)s)
  or (p.status = 'taken' and exists (select 1 from execution e
    where e.trade_plan_id = p.id and e.user_id = %(user)s))
  or p.id = any(%(ids)s::bigint[])
) order by p.id
"""
_FILLS = """
select e.*, i.key as instrument from execution e left join instrument i on i.id = e.instrument_id
where e.account_id = %(account)s and e.user_id = %(user)s
  and e.instrument_id = any(%(instruments)s::bigint[]) and e.ts >= %(since)s
order by e.ts desc, e.exec_id desc limit %(limit)s
"""
# Needed however old they are: what a plan is linked to, and what a request names.
_KEPT = """
select e.*, i.key as instrument from execution e left join instrument i on i.id = e.instrument_id
where e.account_id = %(account)s and e.user_id = %(user)s
  and (e.trade_plan_id = any(%(plans)s::bigint[]) or e.exec_id = any(%(named)s::text[]))
"""
_POSITIONS = """
select p.*, i.key as instrument from position p
join exchange_account a on a.id = p.account_id
left join instrument i on i.id = p.instrument_id
where a.user_id = %(user)s and p.instrument_id = any(%(instruments)s::bigint[])
order by p.symbol, p.position_idx
"""
_SAVE_ENTRY = """
insert into journal (user_id, trade_plan_id, taken, fill_price, exit_price, notes, from_fills,
  before_status, before_reason, before_changed_at)
values (%(user)s, %(plan)s, true, %(fill)s, %(exit)s, %(notes)s, true,
  %(status)s, %(reason)s, %(changed)s)
on conflict (trade_plan_id) where from_fills do update set
  fill_price = excluded.fill_price, exit_price = excluded.exit_price, notes = excluded.notes
"""


class PostgresMatchStore:
    """`MatchStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(
        self,
        pool: ConnectionPool | None = None,
        *,
        plans_read: int = PLANS_READ,
        fills_read: int = FILLS_READ,
    ) -> None:
        self._given = pool
        self._plans_read, self._fills_read = plans_read, fills_read

    def read(self, user_id: UUID) -> MatchData | None:
        with exact_connection(self._given or get_pool()) as conn:
            # Positions and fills have to agree.
            conn.execute("set transaction isolation level repeatable read, read only")
            account = self._account(conn, user_id, _ACCOUNT)
            if account is None:
                return None
            return self._load(conn, user_id, account, plan_ids=(), named=(), since=None)

    def _account(self, conn: Any, user_id: UUID, query: str) -> Mapping[str, Any] | None:
        with conn.cursor(row_factory=dict_row) as cur:
            row: Mapping[str, Any] | None = cur.execute(query, [user_id]).fetchone()
        return row

    def _load(
        self,
        conn: Any,
        user_id: UUID,
        account: Mapping[str, Any],
        *,
        plan_ids: Collection[int],
        named: Sequence[str],
        since: datetime | None,
    ) -> MatchData:
        with conn.cursor(row_factory=dict_row) as cur:
            params: dict[str, Any] = {
                "user": user_id,
                "limit": self._plans_read,
                "ids": list(plan_ids),
            }
            plans = [stored_from_row(r) for r in cur.execute(_PLANS, params).fetchall()]
            journal: dict[int, list[Any]] = {p.id: [] for p in plans}
            cur.execute(
                f"select {JOURNAL_COLUMNS} from journal "
                "where user_id = %s and trade_plan_id = any(%s) "
                "order by created_at, id",
                [user_id, list(journal)],
            )
            for r in cur.fetchall():
                journal[r["trade_plan_id"]].append(journal_from_row(r))
            fills, kept, positions = [], [], []
            if plans:
                oldest = min(p.created_at for p in plans)
                params = {
                    "user": user_id,
                    "account": account["id"],
                    "instruments": sorted({p.draft.instrument_id for p in plans}),
                    "since": oldest if since is None else min(oldest, since),
                    "limit": self._fills_read,
                    "plans": list(journal),
                    "named": list(named),
                }
                fills = [stored_fill(r) for r in cur.execute(_FILLS, params).fetchall()]
                kept = [stored_fill(r) for r in cur.execute(_KEPT, params).fetchall()]
                positions = [stored_position(r) for r in cur.execute(_POSITIONS, params).fetchall()]
        return MatchData(
            plans=tuple(plans),
            journal=journal,
            fills=tuple(fills),
            positions=tuple(positions),
            read_at=account["state_read_at"],
            fills_through=account["fills_through"],
            status=AccountStatus(account["status"]),
            last_sync_at=account["last_sync_at"],
            kept=tuple(kept),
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
        named = sorted({*fills, *exit_fills})
        with exact_connection(self._given or get_pool()) as conn, conn.transaction():
            account = self._account(conn, user_id, _ACCOUNT + " for update")
            if account is None:
                return None
            found = conn.execute(
                "select ts, trade_plan_id from execution "
                "where account_id = %s and user_id = %s and exec_id = any(%s)",
                [account["id"], user_id, named],
            ).fetchall()
            if len(found) != len(named):
                return None
            ids = sorted({i for i in (plan_id, *(r[1] for r in found)) if i is not None})
            conn.execute(
                "select id from trade_plan where user_id = %s and id = any(%s) "
                "order by id for update",
                [user_id, ids],
            )
            since = min(r[0] for r in found)
            data = self._load(conn, user_id, account, plan_ids=ids, named=named, since=since)
            change = matching.change(data, fills, exit_fills, plan_id)
            if change.left is not None:
                self._take_back(conn, user_id, account["id"], change.left, data, now, guard)
            plan = change.plan
            if plan is None:
                conn.execute(
                    "update execution set no_plan = true, trade_plan_id = null "
                    "where account_id = %s and user_id = %s and exec_id = any(%s)",
                    [account["id"], user_id, list(change.opens)],
                )
            else:
                assert fill_price is not None  # noqa: S101
                self._link(conn, user_id, account["id"], change, plan)
                conn.execute(
                    _SAVE_ENTRY,
                    {
                        "user": user_id,
                        "plan": plan.id,
                        "fill": fill_price,
                        "exit": exit_price,
                        "notes": notes,
                        # Kept by the first match only: a changed one does not overwrite them.
                        "status": plan.status.value,
                        "reason": plan.status_reason,
                        "changed": plan.status_changed_at,
                    },
                )
                new = PlanStatus.CLOSED if exit_price is not None else PlanStatus.TAKEN
                if new is not plan.status:
                    kind: PlanEventKind = "closed" if new is PlanStatus.CLOSED else "taken"
                    change_status(conn, user_id, plan.id, kind, new, "match", guard)
            about = plan or change.left
            conn.execute(
                "insert into event (type, user_id, payload) values (%s, %s, %s)",
                [
                    EventType.ACCOUNT.value,
                    user_id,
                    Jsonb({"kind": "match", "plan_id": None if about is None else about.id}),
                ],
            )
            return (
                None if plan is None else fetch_plan(conn, user_id, plan.id),
                None if change.left is None else fetch_plan(conn, user_id, change.left.id),
            )

    def _link(
        self, conn: Any, user_id: UUID, account_id: int, change: MatchChange, plan: StoredPlan
    ) -> None:
        """The plan's fills become exactly those of the change."""
        linked = [*change.opens, *change.closes]
        conn.execute(
            "update execution set trade_plan_id = null "
            "where account_id = %s and user_id = %s and trade_plan_id = %s "
            "and not exec_id = any(%s)",
            [account_id, user_id, plan.id, linked],
        )
        conn.execute(
            "update execution set trade_plan_id = %s, no_plan = false "
            "where account_id = %s and user_id = %s and exec_id = any(%s)",
            [plan.id, account_id, user_id, linked],
        )

    def _take_back(
        self,
        conn: Any,
        user_id: UUID,
        account_id: int,
        plan: StoredPlan,
        data: MatchData,
        now: datetime,
        guard: Guard | None,
    ) -> None:
        conn.execute(
            "update execution set trade_plan_id = null "
            "where account_id = %s and user_id = %s and trade_plan_id = %s",
            [account_id, user_id, plan.id],
        )
        conn.execute(
            "delete from journal where user_id = %s and trade_plan_id = %s and from_fills",
            [user_id, plan.id],
        )
        standing = without_match(plan, data.journal.get(plan.id, ()), now)
        if standing != Standing(plan.status, plan.status_reason, plan.status_changed_at):
            restore_status(conn, user_id, plan.id, standing, guard)


def get_match_store() -> MatchStore:
    return PostgresMatchStore()
