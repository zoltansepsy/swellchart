# ruff: noqa: S608
# The f-strings below splice in only module constants (column lists); every value goes through
# query parameters.
"""Where plans and their journals are stored (spec: Core tables › trade_plan, journal; Users and
access › Isolation).

Every personal method takes the user id as a required argument and filters on it, so no code path
can read or change another user's rows by forgetting a filter. `followers` is the one read across
users: the worker's per-user loop starts from it.

`PostgresPlanStore` opens one `exact_connection` per method and never a second one inside it.
`apply`, `dismiss` and `add_journal` are one transaction each. `MemoryPlanStore` mirrors the SQL
for tests and the backtester.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.db import exact_connection, get_pool
from swellchart.domain import (
    Degree,
    Direction,
    EntryKind,
    Pattern,
    PlanStatus,
    SetupType,
    Side,
    Timeframe,
)
from swellchart.planner.lifecycle import (
    GUARDED,
    OPEN,
    SAME_TRADE,
    SPENT,
    STOP_TOLERANCE,
    Advance,
    JournalEntry,
    PlanConflict,
    PlanEventKind,
    Standing,
    StoredPlan,
    dismiss_status,
    event_payload,
    frozen_bar,
    journal_status,
    recorded_exit,
    same_trade,
)
from swellchart.planner.line import BreakLine, MovingEntry
from swellchart.planner.plans import (
    Basis,
    PlanDraft,
    PlanEntry,
    PlanSizing,
    PlanTarget,
    PlanWarning,
    Price2,
    ScenarioRef,
)


@dataclass(frozen=True, slots=True)
class Guard:
    """The portfolio guard's inputs. Amounts only: this module does not know accounts."""

    equity_usd: float | None
    limit: float  # risk.portfolio_risk_warning
    positions_usd: float | None = 0.0  # what open positions can lose; None: no limit


@dataclass(frozen=True, slots=True)
class Applied:
    inserted: tuple[int, ...]  # new plan ids, in draft order (blocked drafts are left out)
    changed: tuple[int, ...]  # plan ids an Advance moved
    portfolio_risk_usd: float  # armed + taken, after the changes
    armed: int = 0  # plans armed by this call (inserted armed, or advanced)
    expired: int = 0
    # Indexes of the drafts no plan was made for: the member already has one for that trade.
    blocked: tuple[int, ...] = ()


class PlanStore(Protocol):
    # The worker's per-user loop ---------------------------------------------------------------
    def followers(self, instrument_ids: Sequence[int]) -> list[UUID]:
        """Members who follow any of these (watched) instruments: a read across users."""
        ...

    def users_with_open_plans(self, analysis_instrument_id: int, tf: Timeframe) -> list[UUID]:
        """Members with a proposed or armed plan on this series and timeframe, followers or not:
        the worker's only other read across users. They are given the expiry pass, never new
        drafts, so a plan of someone who has since unfollowed still expires."""
        ...

    def open_plans(
        self, user_id: UUID, analysis_instrument_id: int, tf: Timeframe
    ) -> list[StoredPlan]: ...

    def apply(
        self,
        user_id: UUID,
        advances: Sequence[Advance],
        drafts: Sequence[PlanDraft],
        at: datetime,
        guard: Guard | None,
    ) -> Applied: ...

    # The signed-in user (API) -----------------------------------------------------------------
    def list_plans(
        self,
        user_id: UUID,
        *,
        statuses: Sequence[PlanStatus] | None,
        instrument_id: int | None,
        tf: Timeframe | None,
        limit: int,
    ) -> list[StoredPlan]: ...

    def get(self, user_id: UUID, plan_id: int) -> StoredPlan | None: ...

    def journal(self, user_id: UUID, plan_ids: Sequence[int]) -> dict[int, list[JournalEntry]]: ...

    def portfolio_risk(self, user_id: UUID) -> float: ...

    def matched_risk(self, user_id: UUID) -> float:
        """The part of `portfolio_risk` of taken plans with confirmed fills: the guard measures
        those by their positions."""
        ...

    def plans_with_fills(self, user_id: UUID) -> frozenset[int]:
        """The user's plans that have fills linked to them."""
        ...

    def dismiss(self, user_id: UUID, plan_id: int, guard: Guard | None) -> StoredPlan | None:
        """None when the user has no such plan; PlanConflict when its status does not allow it."""
        ...

    def add_journal(
        self,
        user_id: UUID,
        plan_id: int,
        *,
        taken: bool,
        fill_price: float | None,
        exit_price: float | None,
        notes: str | None,
        guard: Guard | None,
        key: UUID | None = None,
    ) -> StoredPlan | None:
        """None when the user has no such plan; PlanConflict when its status does not allow the
        entry. A `key` the user has used on this plan returns it unchanged, on another plan it is a
        PlanConflict."""
        ...


_KEY_USED = "This entry was already saved for another plan"


def over_guard(risk_usd: float, matched_usd: float, guard: Guard | None) -> bool | None:
    """Whether plans and positions are above the limit. A position without a limit is, also
    without an equity figure. None: nothing to say."""
    if guard is None:
        return None
    if guard.positions_usd is None:
        return True
    if guard.equity_usd is None:
        return None
    total = risk_usd - matched_usd + guard.positions_usd
    return total > guard.limit * guard.equity_usd


# Row mapping ------------------------------------------------------------------------------------


def _pair(p: Price2) -> list[float]:
    return [p.perp, p.spot]


def _zone(zone: tuple[Price2, Price2] | None) -> tuple[list[float] | None, list[float] | None]:
    if zone is None:
        return None, None
    return [zone[0].perp, zone[1].perp], [zone[0].spot, zone[1].spot]


def _moving_to_row(m: MovingEntry | None) -> dict[str, Any] | None:
    """Times as UTC ISO text: `_INSERT_PLAN` compares them as text."""
    if m is None:
        return None
    line = m.line
    return {
        "scale": line.scale,
        "up": line.up,
        "b_ts": line.b_ts.astimezone(UTC).isoformat(),
        "b_price": line.b_price,
        "d_ts": line.d_ts.astimezone(UTC).isoformat(),
        "d_price": line.d_price,
        "offset": line.offset,
        "widest": line.widest,
        "tick": m.tick,
        "fee_per_side": m.fee_per_side,
        "slippage": m.slippage,
    }


def _moving_from_row(m: dict[str, Any] | None) -> MovingEntry | None:
    if m is None:
        return None
    line = BreakLine(
        m["scale"],
        bool(m["up"]),
        datetime.fromisoformat(m["b_ts"]),
        float(m["b_price"]),
        datetime.fromisoformat(m["d_ts"]),
        float(m["d_price"]),
        float(m["offset"]),
        float(m["widest"]),
    )
    return MovingEntry(line, float(m["tick"]), float(m["fee_per_side"]), float(m["slippage"]))


def draft_to_row(d: PlanDraft) -> dict[str, Any]:
    """The `trade_plan` columns a draft fills (jsonb values as plain dicts and lists)."""
    zone, zone_spot = _zone(d.entry.zone)
    sizing = dataclasses.asdict(d.sizing)
    sizing["limits"] = list(d.sizing.limits)
    ref = d.scenario
    return {
        "scenario_id": ref.id,
        "scenario_as_of": ref.as_of,
        "instrument_id": d.instrument_id,
        "analysis_instrument_id": d.analysis_instrument_id,
        "tf": d.timeframe.value,
        "as_of": d.as_of,
        "side": d.side.value,
        "setup_type": d.setup_type.value,
        "counter_trend": d.counter_trend,
        "entry_kind": d.entry.kind.value,
        "entry": {
            "kind": d.entry.kind.value,
            "price": d.entry.price.perp,
            "spot": d.entry.price.spot,
            "zone": zone,
            "zone_spot": zone_spot,
            "rule": d.entry.rule,
            "moving": _moving_to_row(d.entry.moving),
        },
        "entry_price": d.entry.price.perp,
        "stop": d.stop.perp,
        "targets": [
            {
                "zone": [t.low.perp, t.high.perp],
                "zone_spot": [t.low.spot, t.high.spot],
                "basis": list(t.basis),
                "strength": t.strength,
                "confluence": list(t.confluence),
                "rr": t.rr,
            }
            for t in d.targets
        ],
        "rr_tp1": d.rr_tp1,
        "qty": d.sizing.qty,
        "leverage": d.sizing.leverage,
        "liq_price": d.sizing.liquidation_price,
        "risk_usd": d.sizing.risk_usd,
        "funding_estimate_usd": d.sizing.funding_estimate_usd,
        "warnings": [{"code": w.code, "message": w.message} for w in d.warnings],
        "detail": {
            "instrument": d.instrument,
            "analysis_instrument": d.analysis_instrument,
            "stop_spot": d.stop.spot,
            "invalidation": {
                "price": d.invalidation.perp,
                "spot": d.invalidation.spot,
                "rule": d.invalidation_rule,
            },
            "basis": {"value": d.basis.value, "at": d.basis.at.isoformat()},
            "sizing": sizing,
            "scenario": {
                "timeframe": ref.timeframe.value,
                "degree": ref.degree.value,
                "pattern": ref.pattern.value,
                "direction": ref.direction.value,
                "position": ref.position,
                "rank": ref.rank,
                "relative_confidence": ref.relative_confidence,
                "score": ref.score,
                "engine_version": ref.engine_version,
                "settings_hash": ref.settings_hash,
            },
            "entry_wave": d.entry_wave,
            "traded_wave": d.traded_wave,
        },
        "expires_at": d.expires_at,
    }


def _jsonable(value: Any) -> Any:
    """What jsonb round-trips: datetimes as ISO text."""
    return json.loads(json.dumps(value, default=lambda o: o.isoformat()))


def draft_from_row(row: dict[str, Any]) -> PlanDraft:
    detail = row["detail"]
    e = row["entry"]
    zone: tuple[Price2, Price2] | None = None
    if e.get("zone") is not None:
        zone = (
            Price2(e["zone"][0], e["zone_spot"][0]),
            Price2(e["zone"][1], e["zone_spot"][1]),
        )
    sc = detail["scenario"]
    inv = detail["invalidation"]
    sizing = dict(detail["sizing"])
    sizing["limits"] = tuple(sizing["limits"])
    return PlanDraft(
        instrument_id=row["instrument_id"],
        instrument=detail["instrument"],
        analysis_instrument_id=row["analysis_instrument_id"],
        analysis_instrument=detail["analysis_instrument"],
        timeframe=Timeframe(row["tf"]),
        as_of=row["as_of"],
        scenario=ScenarioRef(
            row["scenario_id"],
            row["scenario_as_of"],
            Timeframe(sc["timeframe"]),
            Degree(sc["degree"]),
            Pattern(sc["pattern"]),
            Direction(sc["direction"]),
            sc["position"],
            sc["rank"],
            float(sc["relative_confidence"]),
            float(sc["score"]),
            sc.get("engine_version"),
            sc.get("settings_hash"),
        ),
        setup_type=SetupType(row["setup_type"]),
        side=Side(row["side"]),
        counter_trend=bool(row["counter_trend"]),
        entry=PlanEntry(
            EntryKind(e["kind"]),
            Price2(float(e["price"]), float(e["spot"])),
            zone,
            e["rule"],
            _moving_from_row(e.get("moving")),
        ),
        stop=Price2(float(row["stop"]), float(detail["stop_spot"])),
        invalidation=Price2(float(inv["price"]), float(inv["spot"])),
        invalidation_rule=inv["rule"],
        targets=tuple(
            PlanTarget(
                Price2(t["zone"][0], t["zone_spot"][0]),
                Price2(t["zone"][1], t["zone_spot"][1]),
                tuple(t["basis"]),
                float(t["strength"]),
                tuple(t["confluence"]),
                float(t["rr"]),
            )
            for t in row["targets"]
        ),
        rr_tp1=float(row["rr_tp1"]),
        sizing=PlanSizing(**sizing),
        basis=Basis(float(detail["basis"]["value"]), datetime.fromisoformat(detail["basis"]["at"])),
        warnings=tuple(PlanWarning(w["code"], w["message"]) for w in row["warnings"]),
        entry_wave=detail["entry_wave"],
        traded_wave=detail["traded_wave"],
        expires_at=row["expires_at"],
        armed_on_creation=False,
    )


def stored_from_row(row: dict[str, Any]) -> StoredPlan:
    return StoredPlan(
        id=row["id"],
        user_id=row["user_id"],
        draft=draft_from_row(row),
        status=PlanStatus(row["status"]),
        created_at=row["created_at"],
        armed_at=row["armed_at"],
        status_changed_at=row["status_changed_at"],
        status_reason=row["status_reason"],
        entry_bar=row["entry_bar"],
    )


JOURNAL_COLUMNS = (
    "id, trade_plan_id, taken, fill_price, exit_price, notes, created_at, from_fills, "
    "before_status, before_reason, before_changed_at"
)


def journal_from_row(row: dict[str, Any]) -> JournalEntry:
    return JournalEntry(
        row["id"],
        row["taken"],
        row["fill_price"],
        row["exit_price"],
        row["notes"],
        row["created_at"],
        row["from_fills"],
        None
        if row["before_status"] is None
        else Standing(
            PlanStatus(row["before_status"]), row["before_reason"], row["before_changed_at"]
        ),
    )


PLAN_COLUMNS = (
    "id, user_id, scenario_id, scenario_as_of, instrument_id, analysis_instrument_id, tf, as_of, "
    "side, setup_type, counter_trend, entry_kind, entry, entry_price, stop, targets, rr_tp1, qty, "
    "leverage, liq_price, risk_usd, funding_estimate_usd, warnings, detail, status, armed_at, "
    "status_changed_at, status_reason, expires_at, created_at, entry_bar"
)
_INSERT_COLUMNS = (
    "user_id",
    "scenario_id",
    "scenario_as_of",
    "instrument_id",
    "analysis_instrument_id",
    "tf",
    "as_of",
    "side",
    "setup_type",
    "counter_trend",
    "entry_kind",
    "entry",
    "entry_price",
    "stop",
    "targets",
    "rr_tp1",
    "qty",
    "leverage",
    "liq_price",
    "risk_usd",
    "funding_estimate_usd",
    "warnings",
    "detail",
    "status",
    "armed_at",
    "status_changed_at",
    "expires_at",
    "created_at",
)
_JSON_COLUMNS = frozenset({"entry", "targets", "warnings", "detail"})
# The not-exists rules read what is committed: two connections that insert different counts of one
# trade at the same moment both succeed. One worker with one lane per instrument does not do that.
_INSERT_PLAN = (
    f"insert into trade_plan ({', '.join(_INSERT_COLUMNS)}) "
    f"select {', '.join(f'%({c})s' for c in _INSERT_COLUMNS)} "
    "where not exists (select 1 from trade_plan where user_id = %(user_id)s "
    "and scenario_id = %(scenario_id)s and setup_type = %(setup_type)s and status <> 'expired') "
    # One plan per triangle: two counts often hold the same one (its B and D name it).
    "and (%(line_b)s::text is null or not exists (select 1 from trade_plan "
    "where user_id = %(user_id)s and analysis_instrument_id = %(analysis_instrument_id)s "
    "and tf = %(tf)s and setup_type = %(setup_type)s and side = %(side)s "
    "and (status <> 'expired' or status_reason = any(%(spent)s)) "
    "and entry->'moving'->>'b_ts' = %(line_b)s "
    "and entry->'moving'->>'d_ts' = %(line_d)s)) "
    # One plan per trade: neighbouring counts often propose the same one (`lifecycle.same_trade`).
    # Whatever the setups are called. A closed plan's exit is `lifecycle.recorded_exit`.
    "and (%(line_b)s::text is not null or not exists (select 1 from trade_plan t "
    "where t.user_id = %(user_id)s and t.analysis_instrument_id = %(analysis_instrument_id)s "
    "and t.tf = %(tf)s and t.side = %(side)s and t.entry_kind = %(entry_kind)s "
    "and t.entry->>'moving' is null "
    "and (t.status = 'taken' or ("
    "(t.status <> 'expired' or t.status_reason = any(%(spent)s)) "
    "and t.expires_at + (t.expires_at - t.as_of) > %(as_of)s "
    "and not (t.status = 'closed' and coalesce(("
    "select case t.side when 'long' then j.exit_price <= t.stop * (1 + %(stop_tolerance)s) "
    "else j.exit_price >= t.stop * (1 - %(stop_tolerance)s) end "
    "from journal j where j.trade_plan_id = t.id and j.user_id = t.user_id "
    "and j.exit_price is not null "
    "order by j.from_fills desc, j.created_at desc, j.id desc limit 1), false)))) "
    "and greatest(abs(t.entry_price - %(entry_price)s), abs(t.stop - %(stop)s)) "
    "<= %(same_trade)s * least(abs(t.entry_price - t.stop), abs(%(entry_price)s - %(stop)s)))) "
    "on conflict (user_id, scenario_id, setup_type, entry_kind) do nothing returning id"
)
# Armed and taken plans' risk, and the part of it of taken plans with confirmed fills.
_RISK = (
    "select coalesce(sum(p.risk_usd), 0), "
    "coalesce(sum(p.risk_usd) filter (where p.status = 'taken' and exists ("
    "select 1 from execution e where e.trade_plan_id = p.id and e.user_id = p.user_id)), 0) "
    "from trade_plan p where p.user_id = %s and p.status in ('armed', 'taken')"
)
_EVENT = "insert into event (type, ref_id, user_id, payload) values ('plan', %s, %s, %s)"


def _entry_bar(d: PlanDraft, at: datetime) -> datetime | None:
    """`trade_plan.entry_bar` for a plan that stops being proposed at `at`: moving entries only.
    Written with coalesce, so the first one stays."""
    return None if d.entry.moving is None else frozen_bar(d, at)


def _line_ends(entry: dict[str, Any]) -> tuple[str | None, str | None]:
    moving = entry["moving"]
    return (None, None) if moving is None else (moving["b_ts"], moving["d_ts"])


def _insert_params(user_id: UUID, d: PlanDraft, at: datetime) -> dict[str, Any]:
    row = draft_to_row(d)
    armed = d.armed_on_creation
    params: dict[str, Any] = {
        **{k: row[k] for k in _INSERT_COLUMNS if k in row},
        "user_id": user_id,
        "status": PlanStatus.ARMED.value if armed else PlanStatus.PROPOSED.value,
        "armed_at": at if armed else None,
        "status_changed_at": at if armed else None,
        "created_at": at,
    }
    params["line_b"], params["line_d"] = _line_ends(row["entry"])
    params["spent"] = list(SPENT)
    params["same_trade"] = SAME_TRADE
    params["stop_tolerance"] = STOP_TOLERANCE
    for key in _JSON_COLUMNS:
        params[key] = Jsonb(_jsonable(params[key]))
    return params


# Postgres ---------------------------------------------------------------------------------------


class PostgresPlanStore:
    """`PlanStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def followers(self, instrument_ids: Sequence[int]) -> list[UUID]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select distinct w.user_id from user_watchlist w "
                "join instrument i on i.id = w.instrument_id "
                "join private.app_user m on m.user_id = w.user_id "
                "where i.watched and w.instrument_id = any(%s) order by w.user_id",
                [list(instrument_ids)],
            ).fetchall()
        return [r[0] for r in rows]

    def users_with_open_plans(self, analysis_instrument_id: int, tf: Timeframe) -> list[UUID]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select distinct user_id from trade_plan where analysis_instrument_id = %s "
                "and tf = %s and status in ('proposed', 'armed') order by user_id",
                [analysis_instrument_id, tf.value],
            ).fetchall()
        return [r[0] for r in rows]

    def _select(self, where: str, params: list[Any], tail: str = "") -> list[StoredPlan]:
        with exact_connection(self._pool()) as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(f"select {PLAN_COLUMNS} from trade_plan where {where} {tail}", params)
            return [stored_from_row(r) for r in cur.fetchall()]

    def open_plans(
        self, user_id: UUID, analysis_instrument_id: int, tf: Timeframe
    ) -> list[StoredPlan]:
        return self._select(
            "user_id = %s and analysis_instrument_id = %s and tf = %s "
            "and status in ('proposed', 'armed')",
            [user_id, analysis_instrument_id, tf.value],
            "order by id",
        )

    def apply(
        self,
        user_id: UUID,
        advances: Sequence[Advance],
        drafts: Sequence[PlanDraft],
        at: datetime,
        guard: Guard | None,
    ) -> Applied:
        events: list[tuple[PlanEventKind, int, PlanDraft, PlanStatus, str | None]] = []
        inserted: list[int] = []
        changed: list[int] = []
        blocked: list[int] = []
        with exact_connection(self._pool()) as conn, conn.transaction():
            for a in advances:
                row = conn.execute(
                    "update trade_plan set status = %s, armed_at = coalesce(armed_at, %s), "
                    "status_changed_at = %s, status_reason = %s, "
                    "entry_bar = coalesce(entry_bar, %s) "
                    "where id = %s and user_id = %s and status = %s returning id",
                    [
                        a.to_status.value,
                        a.armed_at,
                        at,
                        a.reason,
                        _entry_bar(a.plan.draft, a.armed_at or at),
                        a.plan.id,
                        user_id,
                        a.plan.status.value,
                    ],
                ).fetchone()
                if row is None:
                    continue
                changed.append(a.plan.id)
                if a.armed_at is not None:
                    events.append(("armed", a.plan.id, a.plan.draft, PlanStatus.ARMED, None))
                if a.to_status is PlanStatus.EXPIRED:
                    events.append(
                        ("expired", a.plan.id, a.plan.draft, PlanStatus.EXPIRED, a.reason)
                    )
            for i, d in enumerate(drafts):
                row = conn.execute(_INSERT_PLAN, _insert_params(user_id, d, at)).fetchone()
                if row is None:
                    blocked.append(i)
                    continue
                inserted.append(row[0])
                events.append(("proposed", row[0], d, PlanStatus.PROPOSED, None))
                if d.armed_on_creation:
                    events.append(("armed", row[0], d, PlanStatus.ARMED, None))
            risk, matched = _risks(conn, user_id)
            warning = over_guard(risk, matched, guard)
            for kind, plan_id, d, status, reason in events:
                payload = event_payload(kind, plan_id, d, status, reason, risk, warning)
                conn.execute(_EVENT, [str(plan_id), user_id, Jsonb(payload)])
        return Applied(
            tuple(inserted),
            tuple(changed),
            risk,
            sum(1 for e in events if e[0] == "armed"),
            sum(1 for e in events if e[0] == "expired"),
            tuple(blocked),
        )

    def list_plans(
        self,
        user_id: UUID,
        *,
        statuses: Sequence[PlanStatus] | None,
        instrument_id: int | None,
        tf: Timeframe | None,
        limit: int,
    ) -> list[StoredPlan]:
        where = ["user_id = %s"]
        params: list[Any] = [user_id]
        if statuses:
            where.append("status = any(%s)")
            params.append([s.value for s in statuses])
        if instrument_id is not None:
            where.append("(instrument_id = %s or analysis_instrument_id = %s)")
            params += [instrument_id, instrument_id]
        if tf is not None:
            where.append("tf = %s")
            params.append(tf.value)
        params.append(limit)
        return self._select(
            " and ".join(where), params, "order by created_at desc, id desc limit %s"
        )

    def get(self, user_id: UUID, plan_id: int) -> StoredPlan | None:
        found = self._select("id = %s and user_id = %s", [plan_id, user_id])
        return found[0] if found else None

    def journal(self, user_id: UUID, plan_ids: Sequence[int]) -> dict[int, list[JournalEntry]]:
        out: dict[int, list[JournalEntry]] = {i: [] for i in plan_ids}
        if not plan_ids:
            return out
        with exact_connection(self._pool()) as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"select {JOURNAL_COLUMNS} from journal "
                "where user_id = %s and trade_plan_id = any(%s) "
                "order by created_at, id",
                [user_id, list(plan_ids)],
            )
            for r in cur.fetchall():
                out[r["trade_plan_id"]].append(journal_from_row(r))
        return out

    def portfolio_risk(self, user_id: UUID) -> float:
        with exact_connection(self._pool()) as conn:
            return _risks(conn, user_id)[0]

    def matched_risk(self, user_id: UUID) -> float:
        with exact_connection(self._pool()) as conn:
            return _risks(conn, user_id)[1]

    def plans_with_fills(self, user_id: UUID) -> frozenset[int]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select distinct trade_plan_id from execution "
                "where user_id = %s and trade_plan_id is not null",
                (user_id,),
            ).fetchall()
        return frozenset(int(r[0]) for r in rows)

    def dismiss(self, user_id: UUID, plan_id: int, guard: Guard | None) -> StoredPlan | None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            status = lock_plan(conn, user_id, plan_id)
            if status is None:
                return None
            new = dismiss_status(status)
            change_status(conn, user_id, plan_id, "dismissed", new, "dismissed", guard)
            stored = fetch_plan(conn, user_id, plan_id)
        return stored

    def add_journal(
        self,
        user_id: UUID,
        plan_id: int,
        *,
        taken: bool,
        fill_price: float | None,
        exit_price: float | None,
        notes: str | None,
        guard: Guard | None,
        key: UUID | None = None,
    ) -> StoredPlan | None:
        try:
            with exact_connection(self._pool()) as conn, conn.transaction():
                status = lock_plan(conn, user_id, plan_id)
                if status is None:
                    return None
                if key is not None:
                    # Before the status check: the first request may have closed the plan.
                    saved = conn.execute(
                        "select trade_plan_id from journal where user_id = %s and entry_key = %s",
                        [user_id, key],
                    ).fetchone()
                    if saved is not None:
                        if saved[0] != plan_id:
                            raise PlanConflict(_KEY_USED)
                        return fetch_plan(conn, user_id, plan_id)
                new = journal_status(status, taken=taken, exit_price=exit_price)
                conn.execute(
                    "insert into journal "
                    "(user_id, trade_plan_id, taken, fill_price, exit_price, notes, entry_key) "
                    "values (%s, %s, %s, %s, %s, %s, %s)",
                    [user_id, plan_id, taken, fill_price, exit_price, notes, key],
                )
                if new is not status:
                    kind: PlanEventKind = "closed" if new is PlanStatus.CLOSED else "taken"
                    change_status(conn, user_id, plan_id, kind, new, "journal", guard)
                stored = fetch_plan(conn, user_id, plan_id)
        except UniqueViolation as exc:
            # Two plans, one key, at once: the plan's lock does not serialise those.
            if exc.diag.constraint_name != "journal_entry_key":
                raise
            raise PlanConflict(_KEY_USED) from exc
        return stored


def _risks(conn: Any, user_id: UUID) -> tuple[float, float]:
    total, matched = conn.execute(_RISK, [user_id]).fetchone()
    return float(total), float(matched)


def lock_plan(conn: Any, user_id: UUID, plan_id: int) -> PlanStatus | None:
    """The plan's status, with its row locked until the transaction ends; None when the user has
    no such plan."""
    row = conn.execute(
        "select status from trade_plan where id = %s and user_id = %s for update",
        [plan_id, user_id],
    ).fetchone()
    return PlanStatus(row[0]) if row is not None else None


def change_status(
    conn: Any,
    user_id: UUID,
    plan_id: int,
    kind: PlanEventKind,
    status: PlanStatus,
    reason: str,
    guard: Guard | None,
) -> None:
    """Sets the status of a locked plan and says so in a `plan` event."""
    conn.execute(
        "update trade_plan set status = %s, status_changed_at = now(), status_reason = %s "
        "where id = %s and user_id = %s",
        [status.value, reason, plan_id, user_id],
    )
    risk, matched = _risks(conn, user_id)
    stored = fetch_plan(conn, user_id, plan_id)
    assert stored.status_changed_at is not None  # noqa: S101
    conn.execute(
        "update trade_plan set entry_bar = coalesce(entry_bar, %s) where id = %s and user_id = %s",
        [_entry_bar(stored.draft, stored.status_changed_at), plan_id, user_id],
    )
    payload = event_payload(
        kind, plan_id, stored.draft, status, reason, risk, over_guard(risk, matched, guard)
    )
    conn.execute(_EVENT, [str(plan_id), user_id, Jsonb(payload)])


def restore_status(
    conn: Any, user_id: UUID, plan_id: int, standing: Standing, guard: Guard | None
) -> None:
    """Puts a locked plan back where it stood and says so in a `reopened` event. A plan set back
    to `proposed` follows its line again."""
    status = standing.status
    # In one statement: `entry_bar` is only allowed on a plan that is not proposed.
    conn.execute(
        "update trade_plan set status = %s, status_reason = %s, status_changed_at = %s, "
        "entry_bar = case when %s then null else entry_bar end where id = %s and user_id = %s",
        [
            status.value,
            standing.reason,
            standing.changed_at,
            status is PlanStatus.PROPOSED,
            plan_id,
            user_id,
        ],
    )
    risk, matched = _risks(conn, user_id)
    stored = fetch_plan(conn, user_id, plan_id)
    warning = over_guard(risk, matched, guard)
    payload = event_payload(
        "reopened", plan_id, stored.draft, status, standing.reason, risk, warning
    )
    conn.execute(_EVENT, [str(plan_id), user_id, Jsonb(payload)])


def fetch_plan(conn: Any, user_id: UUID, plan_id: int) -> StoredPlan:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"select {PLAN_COLUMNS} from trade_plan where id = %s and user_id = %s",
            [plan_id, user_id],
        )
        row = cur.fetchone()
    if row is None:
        raise RuntimeError(f"plan {plan_id} vanished inside its own transaction")
    return stored_from_row(row)


def get_plan_store() -> PlanStore:
    return PostgresPlanStore()


# Memory -----------------------------------------------------------------------------------------


@dataclass
class MemoryPlanStore:
    """`PlanStore` in memory, with the same rules as the SQL: the unique key, the not-exists rule,
    compare-and-set status updates and per-user filtering. `user_ids` records the user of every
    personal call, so tests can assert isolation."""

    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    plans: dict[int, StoredPlan] = field(default_factory=dict)
    journals: dict[int, list[JournalEntry]] = field(default_factory=dict)
    events: list[tuple[UUID, dict[str, Any]]] = field(default_factory=list)
    follows: set[tuple[UUID, int]] = field(default_factory=set)
    watched: set[int] | None = None  # None: every instrument is watched
    user_ids: list[UUID] = field(default_factory=list)
    entry_keys: dict[tuple[UUID, UUID], int] = field(default_factory=dict)  # -> plan id
    matched: set[int] = field(default_factory=set)  # plans with confirmed fills; none in a backtest
    _next_plan: int = 1
    _next_entry: int = 1

    # The worker's per-user loop ---------------------------------------------------------------

    def followers(self, instrument_ids: Sequence[int]) -> list[UUID]:
        wanted = {i for i in instrument_ids if self.watched is None or i in self.watched}
        return sorted({u for u, i in self.follows if i in wanted})

    def users_with_open_plans(self, analysis_instrument_id: int, tf: Timeframe) -> list[UUID]:
        return sorted(
            {
                p.user_id
                for p in self.plans.values()
                if p.draft.analysis_instrument_id == analysis_instrument_id
                and p.draft.timeframe is tf
                and p.status in OPEN
            }
        )

    def open_plans(
        self, user_id: UUID, analysis_instrument_id: int, tf: Timeframe
    ) -> list[StoredPlan]:
        self.user_ids.append(user_id)
        return [
            p
            for p in sorted(self.plans.values(), key=lambda p: p.id)
            if p.user_id == user_id
            and p.draft.analysis_instrument_id == analysis_instrument_id
            and p.draft.timeframe is tf
            and p.status in OPEN
        ]

    def _risk(self, user_id: UUID) -> float:
        return sum(
            p.draft.sizing.risk_usd
            for p in self.plans.values()
            if p.user_id == user_id and p.status in GUARDED
        )

    def _matched(self, user_id: UUID) -> float:
        return sum(
            p.draft.sizing.risk_usd
            for p in self.plans.values()
            if p.user_id == user_id and p.status is PlanStatus.TAKEN and p.id in self.matched
        )

    def _event(
        self,
        user_id: UUID,
        kind: PlanEventKind,
        p: StoredPlan,
        reason: str | None,
        guard: Guard | None,
    ) -> None:
        risk = self._risk(user_id)
        warning = over_guard(risk, self._matched(user_id), guard)
        payload = event_payload(kind, p.id, p.draft, p.status, reason, risk, warning)
        self.events.append((user_id, payload))

    def _has_twin(self, user_id: UUID, d: PlanDraft) -> bool:
        """A plan of this user that stands for the same trade: for a moving entry one on the same
        triangle's B-D line that is live, dismissed or taken, or expired for the trade's own reasons
        (`SPENT`); otherwise one by `lifecycle.same_trade`."""
        if d.entry.moving is None:
            return any(
                p.user_id == user_id
                and same_trade(p, d, recorded_exit(self.journals.get(p.id, [])))
                for p in self.plans.values()
            )
        ends = (d.entry.moving.line.b_ts, d.entry.moving.line.d_ts)
        return any(
            p.user_id == user_id
            and (p.status is not PlanStatus.EXPIRED or p.status_reason in SPENT)
            and p.draft.analysis_instrument_id == d.analysis_instrument_id
            and p.draft.timeframe is d.timeframe
            and p.draft.setup_type is d.setup_type
            and p.draft.side is d.side
            and p.draft.entry.moving is not None
            and (p.draft.entry.moving.line.b_ts, p.draft.entry.moving.line.d_ts) == ends
            for p in self.plans.values()
        )

    def apply(
        self,
        user_id: UUID,
        advances: Sequence[Advance],
        drafts: Sequence[PlanDraft],
        at: datetime,
        guard: Guard | None,
    ) -> Applied:
        self.user_ids.append(user_id)
        pending: list[tuple[PlanEventKind, int, str | None]] = []
        inserted: list[int] = []
        changed: list[int] = []
        for a in advances:
            current = self.plans.get(a.plan.id)
            if current is None or current.user_id != user_id or current.status is not a.plan.status:
                continue
            self.plans[current.id] = dataclasses.replace(
                current,
                status=a.to_status,
                armed_at=current.armed_at or a.armed_at,
                status_changed_at=at,
                status_reason=a.reason,
                entry_bar=current.entry_bar or _entry_bar(a.plan.draft, a.armed_at or at),
            )
            changed.append(current.id)
            if a.armed_at is not None:
                pending.append(("armed", current.id, None))
            if a.to_status is PlanStatus.EXPIRED:
                pending.append(("expired", current.id, a.reason))
        blocked: list[int] = []
        for i, d in enumerate(drafts):
            ref = d.scenario
            if any(
                p.user_id == user_id
                and p.draft.scenario.id == ref.id
                and p.draft.setup_type is d.setup_type
                and (p.status is not PlanStatus.EXPIRED or p.draft.entry.kind is d.entry.kind)
                for p in self.plans.values()
            ) or self._has_twin(user_id, d):
                blocked.append(i)
                continue
            plan_id = self._next_plan
            self._next_plan += 1
            armed = d.armed_on_creation
            self.plans[plan_id] = StoredPlan(
                plan_id,
                user_id,
                dataclasses.replace(d, armed_on_creation=False),
                PlanStatus.ARMED if armed else PlanStatus.PROPOSED,
                at,
                at if armed else None,
                at if armed else None,
                None,
            )
            inserted.append(plan_id)
            pending.append(("proposed", plan_id, None))
            if armed:
                pending.append(("armed", plan_id, None))
        risk = self._risk(user_id)
        warning = over_guard(risk, self._matched(user_id), guard)
        for kind, plan_id, reason in pending:
            p = self.plans[plan_id]
            status = {
                "proposed": PlanStatus.PROPOSED,
                "armed": PlanStatus.ARMED,
                "expired": PlanStatus.EXPIRED,
            }[kind]
            self.events.append(
                (user_id, event_payload(kind, plan_id, p.draft, status, reason, risk, warning))
            )
        return Applied(
            tuple(inserted),
            tuple(changed),
            risk,
            sum(1 for e in pending if e[0] == "armed"),
            sum(1 for e in pending if e[0] == "expired"),
            tuple(blocked),
        )

    # The signed-in user -----------------------------------------------------------------------

    def list_plans(
        self,
        user_id: UUID,
        *,
        statuses: Sequence[PlanStatus] | None,
        instrument_id: int | None,
        tf: Timeframe | None,
        limit: int,
    ) -> list[StoredPlan]:
        self.user_ids.append(user_id)
        found = [
            p
            for p in self.plans.values()
            if p.user_id == user_id
            and (not statuses or p.status in statuses)
            and (
                instrument_id is None
                or instrument_id in (p.draft.instrument_id, p.draft.analysis_instrument_id)
            )
            and (tf is None or p.draft.timeframe is tf)
        ]
        found.sort(key=lambda p: (p.created_at, p.id), reverse=True)
        return found[:limit]

    def get(self, user_id: UUID, plan_id: int) -> StoredPlan | None:
        self.user_ids.append(user_id)
        p = self.plans.get(plan_id)
        return p if p is not None and p.user_id == user_id else None

    def journal(self, user_id: UUID, plan_ids: Sequence[int]) -> dict[int, list[JournalEntry]]:
        self.user_ids.append(user_id)
        return {
            i: list(self.journals.get(i, []))
            if (p := self.plans.get(i)) is not None and p.user_id == user_id
            else []
            for i in plan_ids
        }

    def portfolio_risk(self, user_id: UUID) -> float:
        self.user_ids.append(user_id)
        return self._risk(user_id)

    def matched_risk(self, user_id: UUID) -> float:
        self.user_ids.append(user_id)
        return self._matched(user_id)

    def plans_with_fills(self, user_id: UUID) -> frozenset[int]:
        self.user_ids.append(user_id)
        return frozenset(i for i in self.matched if self.plans[i].user_id == user_id)

    def _transition(
        self,
        user_id: UUID,
        plan_id: int,
        status: PlanStatus,
        kind: PlanEventKind,
        reason: str,
        guard: Guard | None,
    ) -> None:
        p = self.plans[plan_id]
        at = self.clock()
        self.plans[plan_id] = dataclasses.replace(
            p,
            status=status,
            status_changed_at=at,
            status_reason=reason,
            entry_bar=p.entry_bar or _entry_bar(p.draft, at),
        )
        self._event(user_id, kind, self.plans[plan_id], reason, guard)

    def dismiss(self, user_id: UUID, plan_id: int, guard: Guard | None) -> StoredPlan | None:
        self.user_ids.append(user_id)
        p = self.plans.get(plan_id)
        if p is None or p.user_id != user_id:
            return None
        new = dismiss_status(p.status)
        self._transition(user_id, plan_id, new, "dismissed", "dismissed", guard)
        return self.plans[plan_id]

    def add_journal(
        self,
        user_id: UUID,
        plan_id: int,
        *,
        taken: bool,
        fill_price: float | None,
        exit_price: float | None,
        notes: str | None,
        guard: Guard | None,
        key: UUID | None = None,
    ) -> StoredPlan | None:
        self.user_ids.append(user_id)
        p = self.plans.get(plan_id)
        if p is None or p.user_id != user_id:
            return None
        if key is not None and (saved := self.entry_keys.get((user_id, key))) is not None:
            if saved != plan_id:
                raise PlanConflict(_KEY_USED)
            return p
        new = journal_status(p.status, taken=taken, exit_price=exit_price)
        entry = JournalEntry(self._next_entry, taken, fill_price, exit_price, notes, self.clock())
        self._next_entry += 1
        self.journals.setdefault(plan_id, []).append(entry)
        if key is not None:
            self.entry_keys[(user_id, key)] = plan_id
        if new is not p.status:
            kind: PlanEventKind = "closed" if new is PlanStatus.CLOSED else "taken"
            self._transition(user_id, plan_id, new, kind, "journal", guard)
        return self.plans[plan_id]


__all__ = [
    "Applied",
    "Guard",
    "MemoryPlanStore",
    "PlanConflict",
    "PlanStore",
    "PostgresPlanStore",
    "get_plan_store",
]
