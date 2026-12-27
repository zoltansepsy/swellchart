"""What keeps members apart, written down once (spec: Users and access > Isolation).

`test_isolation_registry.py` (no database) and `test_isolation_pg.py` (the real app on the local
database) compare this file with the app's routes, the database catalog, `EventType` and the
copilot's tools. Something new that is not named here fails them. No tests here.

Adding something:

- A route that reads or writes a member's own rows: add a `Case` to `CASES`.
- A route with the same answer for every member: add it to `SHARED_ROUTES` (or `ADMIN_ROUTES`).
- A personal table: give it a required, cascading foreign key path to `private.app_user`, and seed
  a row of it in `seed_member`. Without a `user_id` column it also needs an `OWNER_WHERE` entry.
- A shared table: add it to `SHARED_TABLES`.
- An event type or a copilot tool: add it to its personal or shared set.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Literal, get_args, get_type_hints
from uuid import UUID, uuid4

from fastapi import FastAPI, params
from fastapi.routing import APIRoute, iter_route_contexts
from psycopg import Connection, sql
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart import ENGINE_VERSION
from swellchart.api.auth import require_admin, require_signed_in, require_user
from swellchart.domain import Direction, EventType, Pattern, SetupType
from swellchart.planner.store import PostgresPlanStore
from swellchart.roadmap.model import RoadMapDraft, Stage
from swellchart.roadmap.store import PostgresRoadMapStore
from swellchart.waves.snapshot import Snapshot
from tests.plan_fakes import HOUR, T0, draft, shifted_plan, snapshot

Route = tuple[str, str]  # ("GET", "/plans/{plan_id}")


class Access(StrEnum):
    PUBLIC = "public"  # no sign-in
    SHARED = "shared"  # the same answer for every member
    ADMIN = "admin"  # admins only: shared state or another member's account
    PERSONAL = "personal"  # the signed-in member's own rows


PUBLIC_ROUTES: frozenset[Route] = frozenset({("GET", "/health")})

SHARED_ROUTES: frozenset[Route] = frozenset(
    ("GET", path)
    for path in (
        "/analysis-settings",
        "/analysis-settings/defaults",
        "/analysis/summary",
        "/calibration",
        "/candles",
        "/gaps",
        "/gaps/reconciliation",
        "/gaps/stats",
        "/instruments",
        "/market-cap",
        "/market-context",
        "/news",
        "/news/marks",
        "/pivots",
        "/releases",
        "/price-moves",
        "/scenarios",
        "/scenarios/{scenario_id}",
        "/settings/defaults",
        "/trend-filter",
        "/trend-filter/history",
        "/zone-measure",
    )
) | {("POST", "/backtests/estimate")}  # stores nothing, and reads no member's rows

ADMIN_ROUTES: frozenset[Route] = frozenset(
    {
        ("PUT", "/analysis-settings"),
        ("GET", "/calibration/history"),
        ("POST", "/calibration/revert"),
        ("GET", "/admin/users"),
        ("POST", "/admin/users"),
        ("POST", "/admin/users/{user_id}/reset"),
        ("DELETE", "/admin/users/{user_id}"),
        ("GET", "/admin/instruments"),
        ("PUT", "/admin/instruments/{key}"),
    }
)

# Shared or admin routes whose member parameter is not `_`, each with the reason.
NAMED_MEMBER: dict[Route, str] = {
    ("GET", "/calibration"): "reads only is_admin, to say who applied it",
    ("POST", "/calibration/revert"): "records who undid the change",
    ("POST", "/admin/users/{user_id}/reset"): "refuses to reset oneself",
    ("DELETE", "/admin/users/{user_id}"): "refuses to remove oneself",
}


# Numbers a member's answers hold, fixed and different per member: drawn at random they could be
# equal, or one inside another, and a member's own answer would then look like a leak.
_NUMBERS: dict[str, tuple[float, int, float]] = {
    # name: equity, copilot messages today, risk of their taken plan
    "alice": (1_234_567.25, 41, 1_111.25),
    "bob": (2_345_678.5, 57, 2_222.5),
    "ada": (3_456_789.75, 63, 3_333.75),
    "abe": (4_567_891.25, 79, 4_444.25),
}

# When each became a member, different per member too.
_MEMBER_SINCE: dict[str, datetime] = {
    name: datetime(2025, month, 3, 12, tzinfo=UTC) for month, name in enumerate(_NUMBERS, start=1)
}

# The shared routes, each as a call that answers 200: `test_isolation_pg.py` makes it as two
# members and compares. Filled with %(instrument)s and %(scenario)s.
SHARED_CALLS: dict[str, str] = {
    "/analysis-settings": "/analysis-settings",
    "/analysis-settings/defaults": "/analysis-settings/defaults",
    "/analysis/summary": "/analysis/summary?instrument=%(instrument)s",
    "/calibration": "/calibration",
    "/candles": "/candles?instrument=%(instrument)s&tf=1h",
    "/gaps": "/gaps?instrument=%(instrument)s",
    "/gaps/reconciliation": "/gaps/reconciliation?instrument=%(instrument)s",
    "/gaps/stats": "/gaps/stats?instrument=%(instrument)s",
    "/instruments": "/instruments",
    "/market-cap": "/market-cap?tf=1h",
    "/market-context": "/market-context",
    "/news": "/news",
    "/news/marks": "/news/marks?tf=1h",
    "/pivots": "/pivots?instrument=%(instrument)s&tf=1h&sensitivity=coarse",
    "/releases": "/releases",
    "/price-moves": "/price-moves",
    "/scenarios": "/scenarios?instrument=%(instrument)s&tf=1h",
    "/scenarios/{scenario_id}": "/scenarios/%(scenario)s",
    "/settings/defaults": "/settings/defaults",
    "/trend-filter": "/trend-filter",
    "/trend-filter/history": "/trend-filter/history",
    "/zone-measure": "/zone-measure?instrument=%(instrument)s&low=1&high=1000000",
}
# The same for the shared routes that take a body.
SHARED_POSTS: dict[str, dict[str, str]] = {"/backtests/estimate": {"start": "2025-01-01"}}


@dataclass(frozen=True)
class SharedSeeds:
    """Market rows the members' rows point at."""

    instrument_id: int
    scenario_id: str
    scenario_as_of: datetime
    gap_id: int


@dataclass(frozen=True)
class Seeded:
    """One member and the ids of their rows. Every value here but the shared ones is theirs alone,
    so finding one in another member's answer is a leak."""

    user_id: UUID
    session_id: UUID
    marker: str  # in every free-text column
    email: str
    member_since: datetime
    equity: float  # in their settings
    messages: int  # copilot messages counted today
    risk: float  # of their taken plan, so their portfolio risk
    plan_id: int  # proposed
    taken_plan_id: int
    conversation_id: int
    question_key: UUID
    backtest_id: int
    fit_id: int
    instrument_id: int
    instrument_key: str  # watched by everyone, followed by this member alone
    symbol: str  # of their open Bybit position
    road_map_id: int

    def traces_in(self, text: str) -> list[str]:
        """What in `text`, an answer everyone gets, gives this member away: who they are, the
        symbol of their position and their money (also as it reads in a sentence)."""
        own = (self.marker, self.email, str(self.user_id), self.symbol)
        found = [v for v in own if v in text]
        for amount in (self.equity, self.risk):
            for shown in (str(int(amount)), f"{int(amount):,}"):
                # As a whole number: a price of 11110 does not hold a risk of 1111.
                if re.search(rf"(?<![\w.]){shown}(?!\d)", text):
                    found.append(shown)
        return found


@dataclass
class Created:
    """What the seeding has made so far, to delete even when it fails half way."""

    users: list[UUID] = field(default_factory=list)
    instruments: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class Case:
    route: Route
    path: Callable[[Seeded], str]  # as the owner would call it
    body: Callable[[Seeded], object] | None = None
    # What the second member gets: 404, or their own data with the owner's status.
    other: Literal["404", "own"] = "404"
    owner_status: int = 200
    shows: Callable[[Seeded], str] | None = None  # must be in the owner's own answer
    why: str = ""  # required when `shows` is None
    admin: bool = False  # both callers are admins
    # Checks that an answer holds the caller's rows and no more, for lists and sums.
    own: Callable[[Seeded, Any], None] | None = None
    # SQL run on the owner's rows before both calls, with %(backtest_id)s and %(engine)s.
    prepare: str | None = None


def _at(template: str) -> Callable[[Seeded], str]:
    return lambda s: template.format(**vars(s))


def _marker(s: Seeded) -> str:
    return s.marker


def own_plans(member: Seeded, answer: Any) -> None:
    """A plan list (the route's or the tool's) holds this member's two plans and their risk."""
    assert sorted(p["id"] for p in answer["plans"]) == sorted(
        [member.plan_id, member.taken_plan_id]
    ), answer
    assert answer["portfolio"]["risk_usd"] == member.risk, answer


def _own_member_since(member: Seeded, answer: Any) -> None:
    assert datetime.fromisoformat(answer["member_since"]) == member.member_since, answer


def _own_positions(member: Seeded, answer: Any) -> None:
    assert [p["symbol"] for p in answer["positions"]] == [member.symbol], answer


def _own_road_maps(member: Seeded, answer: Any) -> None:
    assert [m["id"] for m in answer["road_maps"]] == [member.road_map_id], answer


_STAGES = [{"direction": "down", "low": 90.0, "high": 100.0, "was": 1}]
_NO_BODY = "no body to show: the rows are compared"
_OWNER_WORKS = "no member data in the answer: the owner's same call succeeds"

# A queued run, so that there is something to cancel.
_QUEUE_THE_RUN = (
    "update backtest_run set status = 'queued', finished_at = null where id = %(backtest_id)s"
)
# A succeeded run of this engine, so that it can be fitted on.
_FINISH_THE_RUN = (
    "update backtest_run set status = 'succeeded', error = null, report = '{}', "
    "engine_version = %(engine)s where id = %(backtest_id)s"
)

CASES: tuple[Case, ...] = (
    Case(
        ("GET", "/me"),
        _at("/me"),
        other="own",
        shows=lambda s: s.email,
        own=_own_member_since,
    ),
    Case(
        ("POST", "/me/password-changed"),
        _at("/me/password-changed"),
        other="own",
        owner_status=204,
        why=_NO_BODY,
    ),
    Case(("GET", "/settings"), _at("/settings"), other="own", shows=lambda s: str(s.equity)),
    Case(
        ("PUT", "/settings"),
        _at("/settings"),
        body=lambda _: {"risk": {"account_equity_usd": 777}},
        other="own",
        why="the answer holds what was just sent: the rows are compared",
    ),
    Case(("GET", "/watchlist"), _at("/watchlist"), other="own", shows=lambda s: s.instrument_key),
    Case(
        ("PUT", "/watchlist"),
        _at("/watchlist"),
        body=lambda _: {"instruments": []},
        other="own",
        why="an empty list: the rows are compared",
    ),
    Case(("GET", "/plans"), _at("/plans"), other="own", shows=_marker, own=own_plans),
    Case(("GET", "/plans/{plan_id}"), _at("/plans/{plan_id}"), shows=_marker),
    Case(("POST", "/plans/{plan_id}/dismiss"), _at("/plans/{plan_id}/dismiss"), shows=_marker),
    Case(
        ("POST", "/plans/{plan_id}/journal"),
        _at("/plans/{plan_id}/journal"),
        body=lambda _: {"taken": True, "fill_price": 103.8},
        shows=_marker,
    ),
    Case(
        ("POST", "/sizing"),
        _at("/sizing"),
        body=lambda _: {"side": "long", "entry": 100.0, "stop": 90.0},
        other="own",
        shows=lambda s: str(s.equity),
    ),
    Case(
        ("GET", "/copilot/conversations"),
        _at("/copilot/conversations"),
        other="own",
        shows=_marker,
    ),
    Case(
        ("GET", "/copilot/conversations/{conversation_id}"),
        _at("/copilot/conversations/{conversation_id}"),
        shows=_marker,
    ),
    Case(
        ("DELETE", "/copilot/conversations/{conversation_id}"),
        _at("/copilot/conversations/{conversation_id}"),
        owner_status=204,
        why=_OWNER_WORKS,
    ),
    Case(
        ("GET", "/copilot/questions/{key}"),
        _at("/copilot/questions/{question_key}"),
        # Another member's key is unknown, not a 404: the same answer as for a key never used.
        other="own",
        shows=_marker,
    ),
    Case(
        ("POST", "/copilot/chat"),
        _at("/copilot/chat"),
        body=lambda s: {
            "message": "and now?",
            "conversation_id": s.conversation_id,
            "instrument": s.instrument_key,
            "timeframe": "1d",
        },
        shows=_marker,
    ),
    Case(
        ("GET", "/copilot/usage"),
        _at("/copilot/usage"),
        other="own",
        shows=lambda s: f'"used":{s.messages},',
    ),
    Case(("GET", "/telegram"), _at("/telegram"), other="own", shows=_marker),
    Case(
        ("POST", "/telegram/link-code"),
        _at("/telegram/link-code"),
        other="own",
        owner_status=201,
        why="a new code: the rows are compared",
    ),
    Case(
        ("POST", "/telegram/test"),
        _at("/telegram/test"),
        other="own",
        owner_status=202,
        why="only the new alert's id: the rows are compared",
    ),
    Case(("DELETE", "/telegram"), _at("/telegram"), other="own", owner_status=204, why=_NO_BODY),
    Case(("GET", "/alerts"), _at("/alerts"), other="own", shows=_marker),
    Case(("GET", "/backtests"), _at("/backtests"), other="own", shows=_marker),
    Case(("GET", "/backtests/{backtest_id}"), _at("/backtests/{backtest_id}"), shows=_marker),
    Case(
        ("GET", "/backtests/{backtest_id}/curve"),
        _at("/backtests/{backtest_id}/curve"),
        why="numbers and setup names only: the owner's same call succeeds",
        prepare=_FINISH_THE_RUN,
    ),
    Case(
        ("POST", "/backtests"),
        _at("/backtests"),
        body=lambda _: {"start": "2025-01-01"},
        other="own",
        owner_status=202,
        why="the new run holds nothing seeded: the rows are compared",
    ),
    Case(
        ("POST", "/backtests/{backtest_id}/cancel"),
        _at("/backtests/{backtest_id}/cancel"),
        why="only id and status, see the admin exception: the owner's same call succeeds",
        prepare=_QUEUE_THE_RUN,
    ),
    Case(
        ("GET", "/calibration/fits"),
        _at("/calibration/fits"),
        other="own",
        shows=_marker,
        admin=True,
    ),
    Case(
        ("GET", "/calibration/fits/{fit_id}"),
        _at("/calibration/fits/{fit_id}"),
        shows=_marker,
        admin=True,
    ),
    Case(
        ("POST", "/calibration/fits"),
        _at("/calibration/fits"),
        body=lambda s: {"backtest_id": s.backtest_id, "tune": False},
        owner_status=202,
        why="the new fit holds nothing seeded: the rows are compared",
        admin=True,
        prepare=_FINISH_THE_RUN,
    ),
    Case(
        ("GET", "/road-maps"),
        _at("/road-maps"),
        other="own",
        shows=_marker,
        own=_own_road_maps,
    ),
    Case(("GET", "/road-maps/{road_map_id}"), _at("/road-maps/{road_map_id}"), shows=_marker),
    Case(
        ("GET", "/road-maps/{road_map_id}/agreement"),
        _at("/road-maps/{road_map_id}/agreement"),
        why="numbers, counts and keys only: the owner's same call succeeds",
    ),
    Case(
        ("POST", "/road-maps"),
        _at("/road-maps?key={question_key}"),
        body=lambda s: {
            "name": "new",
            "instrument": s.instrument_key,
            "stages": [{"direction": "up", "low": 200.0}],
        },
        other="own",
        owner_status=201,
        why="the answer holds what was just sent: the rows are compared",
    ),
    Case(
        ("PUT", "/road-maps/{road_map_id}"),
        _at("/road-maps/{road_map_id}"),
        body=lambda _: {"name": "renamed", "reversal": 0.1, "stages": _STAGES, "revision": 1},
        why="the answer holds what was just sent: the rows are compared",
    ),
    Case(
        ("PUT", "/road-maps/{road_map_id}/stage"),
        _at("/road-maps/{road_map_id}/stage"),
        body=lambda _: {"stage": 2},
        shows=_marker,
    ),
    Case(
        ("DELETE", "/road-maps/{road_map_id}"),
        _at("/road-maps/{road_map_id}"),
        owner_status=204,
        why=_OWNER_WORKS,
    ),
    Case(("GET", "/account"), _at("/account"), other="own", shows=_marker),
    Case(
        ("GET", "/positions"),
        _at("/positions"),
        other="own",
        shows=lambda s: s.symbol,
        own=_own_positions,
    ),
    Case(("GET", "/executions"), _at("/executions"), other="own", shows=_marker),
    Case(("GET", "/matches"), _at("/matches"), other="own", shows=_marker),
    Case(
        ("POST", "/matches"),
        _at("/matches"),
        body=lambda s: {"fills": [f"{s.marker}-fill"], "plan_id": s.plan_id, "fill_price": 103.8},
        shows=_marker,
    ),
    Case(
        ("PUT", "/account/key"),
        _at("/account/key"),
        body=lambda _: {"api_key": "TESTKEY0000000001", "api_secret": "TESTSECRET" + "0" * 26},
        other="own",
        owner_status=202,
        why="the caller's own connection, without the label sent: the rows are compared",
    ),
    Case(("DELETE", "/account"), _at("/account"), other="own", owner_status=204, why=_NO_BODY),
    Case(
        ("POST", "/calibration/fits/{fit_id}/apply"),
        _at("/calibration/fits/{fit_id}/apply"),
        body=lambda _: {"weights": False, "expected_current": None},
        # The seeded fit failed, so the owner is told that: proof that it was found. Applying a
        # real one would change the calibration every test shares.
        owner_status=409,
        why="refused with the fit's own state: the rows are compared",
        admin=True,
    ),
)

SHARED_TABLES: frozenset[str] = frozenset(
    f"public.{name}"
    for name in (
        "alert_cursor",
        "alert_event_done",
        "analysis_settings",
        "backfill_progress",
        "backtest_service",
        "bar_order",
        "brief_section",
        "calibration",
        "candle",
        "candle_archive",
        "candle_change",
        "candle_compaction",
        "candle_fill",
        "candle_hole",
        "candle_version",
        "contract_roll",
        "databento_cost",
        "dispatch_watermark",
        "feed_status",
        "funding_rate",
        "futures_contract",
        "gap",
        "gap_fill",
        "gap_fill_watermark",
        "instrument",
        "market_cap_sample",
        "market_cap_source",
        "price_move",
        "price_move_headline",
        "market_metric",
        "market_metric_source",
        "news_headline",
        "news_source",
        "perp_quote",
        "pivot",
        "release_event",
        "release_source",
        "risk_tier",
        "scenario",
        "scenario_event",
        "scenario_head",
        "session_break",
        "session_holiday",
        "session_profile",
        "session_window",
        "swing_checkpoint",
        "swing_state",
        "telegram_bot_state",
        "trend_filter_day",
        "wave_state",
    )
)
MIXED_TABLES: frozenset[str] = frozenset({"public.event"})  # a row has a user or none
# Personal tables without a user_id column: table -> the condition naming a member's rows, with
# %(user)s (for example `account_id in (select id from exchange_account where user_id = %(user)s)`).
OWNER_WHERE: dict[str, str] = {
    f"public.{table}": "account_id in (select id from exchange_account where user_id = %(user)s)"
    for table in ("account_snapshot", "position")
}

# The functions of `public` and `private` a browser role may execute, each with the reason.
BROWSER_FUNCTIONS: dict[str, str] = {
    "private.is_member()": "the RLS policy on `event` asks it: it answers only about the caller",
}

PERSONAL_EVENTS: frozenset[EventType] = frozenset(
    {EventType.PLAN, EventType.ALERT, EventType.BACKTEST, EventType.ACCOUNT, EventType.ROAD_MAP}
)
SHARED_EVENTS: frozenset[EventType] = frozenset(
    {EventType.SCENARIO, EventType.GAP, EventType.HEALTH, EventType.TREND_FILTER}
)

PERSONAL_TOOLS: frozenset[str] = frozenset(
    {"get_trade_plan", "list_plans", "compute_sizing", "get_account_summary"}
)
SHARED_TOOLS: frozenset[str] = frozenset(
    {
        "get_analysis_summary",
        "get_scenario",
        "list_scenarios",
        "list_gaps",
        "get_gap_stats",
        "get_candles",
    }
)

_SIGN_IN = (require_signed_in, require_user, require_admin)
_DOCS = frozenset({"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"})


def app_routes(app: FastAPI) -> dict[Route, APIRoute]:
    """Every route the app serves. A mount, websocket or plain Starlette route cannot be
    classified, so it is refused."""
    out: dict[Route, APIRoute] = {}
    for context in iter_route_contexts(app.routes):
        if context.path in _DOCS:
            continue
        route = context.original_route
        if not isinstance(route, APIRoute) or context.path is None or context.methods is None:
            raise AssertionError(f"{context.path} is not an API route: isolation cannot check it")
        for method in context.methods:
            out[method, context.path] = route
    return out


def member_parameter(route: APIRoute) -> tuple[str, Callable[..., Any]] | None:
    """The name and dependency of the endpoint's signed-in member, if it takes one."""
    hints = get_type_hints(route.endpoint, include_extras=True)
    for name, hint in hints.items():
        for meta in get_args(hint)[1:]:
            if isinstance(meta, params.Depends) and meta.dependency in _SIGN_IN:
                assert meta.dependency is not None
                return name, meta.dependency
    return None


_CATALOG = """
with recursive fk as (
  select c.conrelid, c.confrelid,
    (select bool_and(a.attnotnull) from unnest(c.conkey) k
       join pg_attribute a on a.attrelid = c.conrelid and a.attnum = k) as required
  from pg_constraint c where c.contype = 'f' and c.confdeltype = 'c'
), owned(rel) as (
  select 'private.app_user'::regclass::oid
  union
  select fk.conrelid from fk join owned on fk.confrelid = owned.rel where fk.required
)
select n.nspname || '.' || c.relname,
  exists (select 1 from pg_attribute a where a.attrelid = c.oid and a.attname = 'user_id'
          and not a.attisdropped)
from owned
join pg_class c on c.oid = owned.rel
join pg_namespace n on n.oid = c.relnamespace
where not c.relispartition
"""


def owned_tables(conn: Connection[Any]) -> dict[str, bool]:
    """Tables whose every row belongs to one member, by the catalog: a required, cascading foreign
    key path to `private.app_user`. The value: whether it has a `user_id` column."""
    return {name: has_user for name, has_user in conn.execute(_CATALOG).fetchall()}


def rows_of(conn: Connection[Any], user_id: UUID) -> dict[str, tuple[int, str]]:
    """The member's rows, per table: how many, and a digest of their content."""
    tables = owned_tables(conn) | {t: True for t in MIXED_TABLES}
    out: dict[str, tuple[int, str]] = {}
    for table, has_user in sorted(tables.items()):
        where = OWNER_WHERE.get(table, "user_id = %(user)s" if has_user else None)
        assert where is not None, f"{table} has no user_id: add it to OWNER_WHERE"
        query = sql.SQL(
            "select count(*), md5(coalesce(string_agg(t::text, ',' order by t::text), '')) "
            "from {} t where {}"
        ).format(sql.Identifier(*table.split(".")), sql.SQL(where))
        row = conn.execute(query, {"user": user_id}).fetchone()
        assert row is not None
        out[table] = (row[0], row[1])
    return out


def _one(conn: Connection[Any], query: str, values: list[Any]) -> int:
    row = conn.execute(query, values).fetchone()
    assert row is not None
    return int(row[0])


def add_instrument(conn: Connection[Any], symbol: str) -> tuple[int, str]:
    row = conn.execute(
        "insert into instrument (symbol, venue, kind, tick_size, watched) "
        "values (%s, 'test', 'perp', 0.1, true) returning id, key",
        [symbol],
    ).fetchone()
    assert row is not None
    return int(row[0]), str(row[1])


def insert_count(conn: Connection[Any], count: Snapshot) -> None:
    """A current, active 1h count with its head: without one, the scenario routes and tools find
    nothing."""
    row = count.to_row()
    conn.execute(
        sql.SQL("insert into scenario ({}) values ({})").format(
            sql.SQL(", ").join(map(sql.Identifier, row)),
            sql.SQL(", ").join(sql.Placeholder() * len(row)),
        ),
        [Jsonb(v) if isinstance(v, dict) or k == "targets" else v for k, v in row.items()],
    )
    conn.execute(
        "insert into scenario_head (id, instrument_id, tf, status, rank, current, first_as_of, "
        "as_of, fingerprint) values (%s, %s, '1h', 'active', 1, true, %s, %s, %s)",
        [count.id, count.instrument_id, count.as_of, count.as_of, count.id[-64:]],
    )


def seed_shared(conn: Connection[Any]) -> SharedSeeds:
    tag = uuid4().hex[:8]
    instrument_id, _ = add_instrument(conn, f"ISO{tag}")
    as_of = T0 + 3 * HOUR
    count = snapshot(
        Pattern.IMPULSE,
        Direction.UP,
        (100, 110, 104, 116),
        scenario_id=f"ISO-{tag}",
        as_of=as_of,
    )
    insert_count(conn, replace(count, instrument_id=instrument_id, engine_version="test"))
    gap_id = _one(
        conn,
        "insert into gap (instrument_id, kind, tier, tf, formed_at, direction, zone_low, "
        "zone_high, fill_target) values (%s, 'fvg', 'primary', '1h', %s, 'up', 100, 101, 100) "
        "returning id",
        [instrument_id, T0],
    )
    return SharedSeeds(instrument_id, f"ISO-{tag}", as_of, gap_id)


def seed_member(
    pool: ConnectionPool,
    name: str,
    role: Literal["admin", "trader"],
    shared: SharedSeeds,
    created: Created,
) -> Seeded:
    """A member who has set their password, signed in, with at least one row in every personal
    table. `test_every_personal_table_is_seeded` fails when a new one is missing here."""
    user_id, session_id, question_key = uuid4(), uuid4(), uuid4()
    marker = f"{name}-{uuid4().hex[:12]}"
    symbol = f"{name.upper()}{uuid4().hex[:8].upper()}USDT"
    email = f"{marker}@example.test"
    equity, messages, risk = _NUMBERS[name]
    now = datetime.now(UTC)
    with pool.connection() as conn:
        conn.execute(
            "insert into auth.users (id, instance_id, aud, role, email) values "
            "(%s, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', %s)",
            [user_id, email],
        )
        conn.execute(
            "insert into private.app_user (user_id, role, display_name, must_change_password, "
            "created_at) values (%s, %s, %s, false, %s)",
            [user_id, role, marker, _MEMBER_SINCE[name]],
        )
        conn.execute(
            "insert into auth.sessions (id, user_id) values (%s, %s)", [session_id, user_id]
        )
        instrument_id, instrument_key = add_instrument(conn, f"ISO{uuid4().hex[:10]}")
    created.users.append(user_id)
    created.instruments.append(instrument_id)

    plans = PostgresPlanStore(pool)
    made = draft()
    made = replace(
        made,
        instrument_id=shared.instrument_id,
        analysis_instrument_id=shared.instrument_id,
        scenario=replace(made.scenario, id=shared.scenario_id, as_of=shared.scenario_as_of),
        # In the plan itself (`stop.rule`), not only in its journal, which is read separately.
        invalidation_rule=marker,
        armed_on_creation=False,  # so that only the taken plan counts in the portfolio risk
    )
    assert made.setup_type is not SetupType.WAVE_5  # one plan per scenario, setup and entry kind
    # Other prices: the same ones would be one trade, whatever the setup.
    second = shifted_plan(made, 10.0)
    second = replace(
        second, setup_type=SetupType.WAVE_5, sizing=replace(made.sizing, risk_usd=risk)
    )
    plan_id, taken_plan_id = plans.apply(user_id, [], [made, second], T0 + 40 * HOUR, None).inserted
    plans.add_journal(
        user_id,
        taken_plan_id,
        taken=True,
        fill_price=103.8,
        exit_price=None,
        notes=marker,
        guard=None,
    )
    plans.add_journal(
        user_id,
        plan_id,
        taken=False,
        fill_price=None,
        exit_price=None,
        notes=marker,
        guard=None,
        key=uuid4(),
    )

    with pool.connection() as conn:
        conn.execute(
            "insert into user_settings (user_id, data) values (%s, %s)",
            [user_id, Jsonb({"risk": {"account_equity_usd": equity}})],
        )
        conn.execute(
            "insert into user_watchlist (user_id, instrument_id) values (%s, %s)",
            [user_id, instrument_id],
        )
        conn.execute(
            "insert into alert (user_id, type, dedupe_key, summary, message) "
            "values (%s, 'new_plan', %s, %s, %s)",
            [user_id, marker, marker, marker],
        )
        conn.execute(
            "insert into alert_gap_proximity (user_id, gap_id, fired_at, distance) "
            "values (%s, %s, %s, 0.01)",
            [user_id, shared.gap_id, now],
        )
        conn.execute(
            "insert into telegram_link (user_id, chat_id, username, first_name) "
            "values (%s, %s, %s, %s)",
            [user_id, secrets.randbits(50), marker, marker],
        )
        conn.execute(
            "insert into telegram_link_code (code_digest, user_id, expires_at) values (%s, %s, %s)",
            [secrets.token_bytes(32), user_id, now + timedelta(minutes=10)],
        )
        conn.execute(
            "insert into daily_brief (user_id, last_due_at) values (%s, %s)", [user_id, now]
        )
        conversation_id = _one(
            conn,
            "insert into copilot_conversation (user_id, title) values (%s, %s) returning id",
            [user_id, marker],
        )
        conn.execute(
            "insert into copilot_message (conversation_id, user_id, role, content, question_key) "
            "values (%s, %s, 'user', %s, %s)",
            [conversation_id, user_id, marker, question_key],
        )
        conn.execute(
            "insert into copilot_message (conversation_id, user_id, role, content, status, "
            "number_check) values (%s, %s, 'assistant', %s, 'answered', %s)",
            [
                conversation_id,
                user_id,
                marker,
                Jsonb({"status": "passed", "removed": [], "note": None}),
            ],
        )
        conn.execute(
            "insert into copilot_usage (user_id, day, messages) values (%s, %s, %s)",
            [user_id, now.date(), messages],
        )
        run_id = _one(
            conn,
            "insert into backtest_run (user_id, status, instrument_id, plan_instrument_id, "
            "range_start, range_end, equity_usd, analysis_settings, user_settings, "
            "engine_version, error, finished_at) values (%s, 'failed', %s, %s, '2025-01-01', "
            "'2025-06-01', %s, '{}', '{}', %s, %s, %s) returning id",
            [
                user_id,
                shared.instrument_id,
                shared.instrument_id,
                equity,
                ENGINE_VERSION,
                marker,
                now,
            ],
        )
        conn.execute(
            "insert into backtest_chunk (run_id, user_id, year, record_start, record_end, error) "
            "values (%s, %s, 2025, '2025-01-01', '2025-06-01', %s)",
            [run_id, user_id, marker],
        )
        conn.execute(
            "insert into backtest_trade (run_id, user_id, year, plan_id, scenario_id, tf, "
            "setup_type, side, entry_kind, counter_trend, confidence, proxy, made_at, window_end, "
            "entry, stop, target, rr_planned, qty, risk_usd, outcome) values (%s, %s, 2025, 1, "
            "%s, '1h', 'wave_3', 'long', 'limit', false, 0.5, false, %s, %s, 100, 90, 120, 2, 1, "
            "10, 'missed')",
            [run_id, user_id, marker, T0, T0 + HOUR],
        )
        conn.execute(
            "insert into backtest_scenario (run_id, user_id, year, scenario_id, tf, degree, "
            "pattern, direction, created_at, shown_at, confidence, best_rank, open) values (%s, "
            "%s, 2025, %s, '1h', 'Minor', 'impulse', 'up', %s, %s, 0.5, 1, true)",
            [run_id, user_id, marker, T0, T0],
        )
        conn.execute(
            "insert into backtest_features (run_id, user_id, year, object_path, sha256, "
            "byte_size, set_count, row_count) values (%s, %s, 2025, %s, %s, 1, 1, 1)",
            [run_id, user_id, f"{marker}/2025.parquet", "0" * 64],
        )
        fit_id = _one(
            conn,
            "insert into calibration_fit (user_id, run_id, tune, status, engine_version, "
            "settings_hash, error, finished_at) values (%s, %s, false, 'failed', %s, %s, %s, %s) "
            "returning id",
            [user_id, run_id, ENGINE_VERSION, marker, marker, now],
        )
        # The connected Bybit account. The sealed key is noise: nothing here opens it.
        account_id = _one(
            conn,
            "insert into exchange_account (user_id, label, sealed_key, seal_key_id, "
            "key_saved_at) values (%s, %s, %s, 'seed', %s) returning id",
            [user_id, marker, secrets.token_bytes(60), now - timedelta(hours=1)],
        )
        conn.execute(
            "insert into account_snapshot (account_id, ts, read_at, equity_usd, coins) "
            "values (%s, %s, %s, 1, '{}')",
            [account_id, now.replace(minute=0, second=0, microsecond=0), now],
        )
        conn.execute(
            "insert into position (account_id, symbol, position_idx, ts, side, qty, "
            "entry_price, settle_coin, auto_add_margin) "
            "values (%s, %s, 0, %s, 'long', 1, 100, 'USDT', false)",
            [account_id, symbol, now],
        )
        conn.execute(
            "insert into execution (account_id, user_id, exec_id, order_id, symbol, ts, side, "
            "kind, qty, price, fee, fee_coin, maker) "
            "values (%s, %s, %s, %s, %s, %s, 'buy', 'trade', 1, 100, 0.1, 'USDT', false)",
            [account_id, user_id, marker, marker, symbol, now],
        )
        # A fill on the plans' instrument, for the journal match.
        conn.execute(
            "insert into execution (account_id, user_id, exec_id, order_id, symbol, instrument_id, "
            "ts, side, kind, qty, price, fee, fee_coin, maker) values (%s, %s, %s, %s, %s, %s, %s, "
            "'buy', 'trade', 1, 103.8, 0.1, 'USDT', false)",
            [
                account_id,
                user_id,
                f"{marker}-fill",
                f"{marker}-order",
                symbol,
                shared.instrument_id,
                T0 + 41 * HOUR,
            ],
        )
    road_map = PostgresRoadMapStore(pool).create(
        user_id,
        instrument_id,
        RoadMapDraft(marker, 0.1, (Stage(Direction.DOWN, 90.0, 100.0, note=marker),), (None,)),
        now,
        uuid4(),
    )
    return Seeded(
        user_id=user_id,
        session_id=session_id,
        marker=marker,
        email=email,
        member_since=_MEMBER_SINCE[name],
        equity=equity,
        messages=messages,
        risk=risk,
        plan_id=plan_id,
        taken_plan_id=taken_plan_id,
        conversation_id=conversation_id,
        question_key=question_key,
        backtest_id=run_id,
        fit_id=fit_id,
        instrument_id=instrument_id,
        instrument_key=instrument_key,
        symbol=symbol,
        road_map_id=road_map.id,
    )
