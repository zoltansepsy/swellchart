"""Two members against the real app on the local database: who sees and changes what (spec: Users
and access > Isolation). What each route, table, event type and tool is, `tests/isolation.py` says.

Set SWELLCHART_TEST_DATABASE_URL (see the README) or these are skipped."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal
from uuid import UUID

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import Connection
from psycopg.errors import CheckViolation
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart import ENGINE_VERSION
from swellchart.account.seal import generate_seal_keys
from swellchart.account.store import get_account_store
from swellchart.api import auth
from swellchart.api.app import create_app
from swellchart.api.backtests import get_coverage_reader, get_today
from swellchart.api.copilot import get_chat_model, get_copilot_data
from swellchart.api.gaps import get_now, get_stats_cache
from swellchart.api.routes import get_auth_admin
from swellchart.calibration.serve import NO_CALIBRATION
from swellchart.copilot.model import ModelReply, ModelRequest
from swellchart.copilot.tools import ToolBox, ToolContext, ToolOutcome
from swellchart.data.perps import get_perp_reader
from swellchart.data.store import get_market_reader
from swellchart.db import (
    PostgresMemberStore,
    get_analysis_settings_store,
    get_pool,
    get_user_settings_store,
)
from swellchart.domain import EventType
from swellchart.env import get_env
from swellchart.gaps.read_store import get_gap_reader
from swellchart.planner.store import get_plan_store
from swellchart.settings import AnalysisSettings, WaveSettings
from swellchart.waves.as_of import get_as_of_reader
from swellchart.waves.nest_store import get_nest_reader
from swellchart.waves.store import get_scenario_store
from tests.backtest_fakes import MemoryCoverageReader, month_spans
from tests.conftest import SIGNING_KEY, SUPABASE_URL, FakeJwksClient, Headers
from tests.copilot_fakes import text_reply
from tests.isolation import (
    BROWSER_FUNCTIONS,
    CASES,
    MIXED_TABLES,
    OWNER_WHERE,
    PERSONAL_EVENTS,
    SHARED_CALLS,
    SHARED_EVENTS,
    SHARED_POSTS,
    SHARED_TABLES,
    SHARED_TOOLS,
    Case,
    Created,
    Seeded,
    SharedSeeds,
    own_plans,
    owned_tables,
    rows_of,
    seed_member,
    seed_shared,
)

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

TODAY = date(2026, 12, 22)


class _Model:
    """Answers every question, without figures to check."""

    def create(self, request: ModelRequest) -> ModelReply:
        return text_reply("Nothing new.")


class _AuthAdmin:
    """Deletes the account as Supabase Auth does: the database cascades from there."""

    def __init__(self, pool: ConnectionPool) -> None:
        self.pool = pool

    def create_user(self, email: str, password: str) -> UUID:
        raise AssertionError("no test here invites anyone")

    def reset_sign_in(self, user_id: UUID, password: str) -> None:
        raise AssertionError("no test here resets anyone")

    def delete_user(self, user_id: UUID) -> None:
        with self.pool.connection() as conn:
            conn.execute("delete from auth.users where id = %s", [user_id])


def _headers(member: Seeded) -> Headers:
    token = jwt.encode(
        {
            "sub": str(member.user_id),
            "aud": "authenticated",
            "iss": f"{SUPABASE_URL}/auth/v1",
            "exp": int(time.time()) + 300,
            "aal": "aal2",
            "session_id": str(member.session_id),
        },
        SIGNING_KEY,
        algorithm="ES256",
        headers={"kid": "test"},
    )
    return {"Authorization": f"Bearer {token}"}


@dataclass
class World:
    client: TestClient
    pool: ConnectionPool
    shared: SharedSeeds
    alice: Seeded  # traders
    bob: Seeded
    ada: Seeded  # admins
    abe: Seeded

    def rows(self, member: Seeded) -> dict[str, tuple[int, str]]:
        with self.pool.connection() as conn:
            return rows_of(conn, member.user_id)

    def run(self, statement: str, params: list[Any] | dict[str, Any]) -> None:
        with self.pool.connection() as conn:
            conn.execute(statement, params)

    @property
    def members(self) -> tuple[Seeded, ...]:
        return (self.alice, self.bob, self.ada, self.abe)

    def leave_only(self, member: Seeded) -> None:
        """Every other member and all their rows are gone, as after removing them."""
        others = [m.user_id for m in self.members if m.user_id != member.user_id]
        self.run("delete from auth.users where id = any(%s)", [others])
        get_stats_cache.cache_clear()

    def call(self, case: Case, owner: Seeded, caller: Seeded) -> Any:
        method, _ = case.route
        body = None if case.body is None else case.body(owner)
        return self.client.request(method, case.path(owner), json=body, headers=_headers(caller))


def _analyse(conn: Connection[Any], instrument_id: int) -> dict[str, Any] | None:
    """Has the wave engine's settings name the seeded instrument: for any other the analysis
    summary answers early, with nothing in it. Returns the settings to put back."""
    row = conn.execute("select data from analysis_settings where id = 1").fetchone()
    key = conn.execute("select key from instrument where id = %s", [instrument_id]).fetchone()
    assert key is not None
    before = None if row is None else dict(row[0])
    waves = dict((before or {}).get("waves", {}))
    # Added to the list, not replacing it: backtests run on the first instrument named.
    waves["instruments"] = [*waves.get("instruments", WaveSettings().instruments), key[0]]
    conn.execute(
        "insert into analysis_settings (id, data) values (1, %s) "
        "on conflict (id) do update set data = excluded.data",
        [Jsonb({**(before or {}), "waves": waves})],
    )
    return before


def _restore_settings(conn: Connection[Any], before: dict[str, Any] | None) -> None:
    if before is None:
        conn.execute("delete from analysis_settings where id = 1")
    else:
        conn.execute("update analysis_settings set data = %s where id = 1", [Jsonb(before)])


def _clean_up(
    pool: ConnectionPool, bot: str | None, shared: SharedSeeds | None, created: Created
) -> None:
    with pool.connection() as conn:
        conn.execute("update telegram_bot_state set bot_username = %s", [bot])
        conn.execute("delete from auth.users where id = any(%s)", [created.users])
        instruments = list(created.instruments)
        if shared is not None:
            conn.execute("delete from event where payload->>'isolation' = %s", [shared.scenario_id])
            conn.execute("delete from gap where id = %s", [shared.gap_id])
            conn.execute("delete from scenario_head where id = %s", [shared.scenario_id])
            conn.execute("delete from scenario where id = %s", [shared.scenario_id])
            instruments.append(shared.instrument_id)
        conn.execute("delete from instrument where id = any(%s)", [instruments])


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    assert URL is not None
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("SUPABASE_URL", SUPABASE_URL)
    monkeypatch.setenv("REQUIRE_MFA", "true")
    # So that PUT /account/key takes a key.
    monkeypatch.setenv("BYBIT_KEY_SEAL_PUBLIC_KEY", generate_seal_keys().public)
    get_env.cache_clear()
    get_pool.cache_clear()
    get_stats_cache.cache_clear()
    monkeypatch.setattr(auth, "_jwks_client", lambda url: FakeJwksClient())
    pool = get_pool()
    try:
        app = create_app()
        app.dependency_overrides[get_auth_admin] = lambda: _AuthAdmin(pool)
        app.dependency_overrides[get_chat_model] = _Model
        app.dependency_overrides[get_today] = lambda: TODAY
        spans = month_spans(datetime(2017, 8, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC))
        series = ("BTCUSDT@binance-spot", "BTCUSDT@bybit-perp")
        coverage = MemoryCoverageReader(spans={key: spans for key in series})
        app.dependency_overrides[get_coverage_reader] = lambda: coverage
        with pool.connection() as conn:
            row = conn.execute("select bot_username from telegram_bot_state").fetchone()
        assert row is not None
        bot, created, shared = row[0], Created(), None
        settings_before: dict[str, Any] | None = None
        try:
            with pool.connection() as conn:
                conn.execute("update telegram_bot_state set bot_username = 'isolation_bot'")
                shared = seed_shared(conn)
                settings_before = _analyse(conn, shared.instrument_id)
            roles: tuple[tuple[str, Literal["admin", "trader"]], ...] = (
                ("alice", "trader"),
                ("bob", "trader"),
                ("ada", "admin"),
                ("abe", "admin"),
            )
            members = [seed_member(pool, name, role, shared, created) for name, role in roles]
            with TestClient(app) as client:
                yield World(client, pool, shared, *members)
        finally:
            _clean_up(pool, bot, shared, created)
            if shared is not None:
                with pool.connection() as conn:
                    _restore_settings(conn, settings_before)
    finally:
        pool.close()
        get_pool.cache_clear()
        get_env.cache_clear()
        get_stats_cache.cache_clear()


# Routes -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES, ids=lambda c: " ".join(c.route))
def test_the_other_member_gets_nothing(world: World, case: Case) -> None:
    owner, other = (world.ada, world.abe) if case.admin else (world.alice, world.bob)
    if case.prepare is not None:
        world.run(case.prepare, {"backtest_id": owner.backtest_id, "engine": ENGINE_VERSION})
    before = world.rows(owner)

    theirs = world.call(case, owner, other)
    expected = 404 if case.other == "404" else case.owner_status
    assert theirs.status_code == expected, theirs.text
    secrets = [owner.marker, owner.email, str(owner.user_id), owner.symbol]
    if case.shows is not None:
        secrets.append(case.shows(owner))
    assert not [s for s in secrets if s in theirs.text], theirs.text
    if case.own is not None:
        case.own(other, theirs.json())
    assert world.rows(owner) == before

    # The same call by the owner: the ids were right, so what the other got was about ownership.
    mine = world.call(case, owner, owner)
    assert mine.status_code == case.owner_status, mine.text
    if case.shows is not None:
        assert case.shows(owner) in mine.text
    if case.own is not None:
        case.own(owner, mine.json())


@pytest.mark.parametrize("path", SHARED_CALLS)
def test_a_shared_route_answers_every_member_the_same(world: World, path: str) -> None:
    app = world.client.app
    assert isinstance(app, FastAPI)
    now = datetime.now(UTC)
    app.dependency_overrides[get_now] = lambda: now  # one moment, so that ages agree
    with world.pool.connection() as conn:
        row = conn.execute(
            "select key from instrument where id = %s", [world.shared.instrument_id]
        ).fetchone()
    assert row is not None
    url = SHARED_CALLS[path] % {"instrument": row[0], "scenario": world.shared.scenario_id}

    hers = world.client.get(url, headers=_headers(world.alice))
    his = world.client.get(url, headers=_headers(world.bob))
    assert (hers.status_code, his.status_code) == (200, 200), hers.text
    assert hers.json() == his.json()
    if path == "/analysis/summary":
        assert hers.json()["analysed"], "the early answer for an unanalysed instrument"
    assert not [v for m in world.members for v in m.traces_in(hers.text)], hers.text

    # Without the other members the answer must not change: one that shows everyone's entries,
    # stops or sizes would be the same for two members, and would name nobody.
    world.leave_only(world.alice)
    alone = world.client.get(url, headers=_headers(world.alice))
    assert alone.status_code == 200, alone.text
    assert alone.json() == hers.json(), "the answer held other members' rows"


@pytest.mark.parametrize("path", SHARED_POSTS)
def test_a_shared_post_answers_every_member_the_same(world: World, path: str) -> None:
    body = SHARED_POSTS[path]
    hers = world.client.post(path, json=body, headers=_headers(world.alice))
    his = world.client.post(path, json=body, headers=_headers(world.bob))
    assert (hers.status_code, his.status_code) == (200, 200), hers.text
    assert hers.json() == his.json()
    assert not [v for m in world.members for v in m.traces_in(hers.text)], hers.text

    world.leave_only(world.alice)
    alone = world.client.post(path, json=body, headers=_headers(world.alice))
    assert alone.status_code == 200, alone.text
    assert alone.json() == hers.json(), "the answer held other members' rows"


def test_an_admin_cancel_shows_only_the_status(world: World) -> None:
    run = world.alice.backtest_id
    world.run("update backtest_run set status = 'queued', finished_at = null where id = %s", [run])
    response = world.client.post(f"/backtests/{run}/cancel", headers=_headers(world.abe))
    assert response.status_code == 200
    assert set(response.json()) == {"id", "status"}


# The database -------------------------------------------------------------------------------------


def _tables(conn: Connection[Any]) -> set[str]:
    rows = conn.execute(
        "select n.nspname || '.' || c.relname from pg_class c "
        "join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname in ('public', 'private') and c.relkind in ('r', 'p') "
        "and not c.relispartition"
    ).fetchall()
    return {r[0] for r in rows}


def test_every_table_is_shared_or_owned(world: World) -> None:
    with world.pool.connection() as conn:
        tables = _tables(conn)
        owned = owned_tables(conn)
        links = conn.execute(
            "select n.nspname || '.' || c.relname, a.attname from pg_constraint k "
            "join pg_class c on c.oid = k.conrelid join pg_namespace n on n.oid = c.relnamespace "
            "join pg_attribute a on a.attrelid = c.oid and a.attnum = any(k.conkey) "
            "where k.contype = 'f' "
            "and k.confrelid in ('private.app_user'::regclass, 'auth.users'::regclass)"
        ).fetchall()
        with_user = conn.execute(
            "select n.nspname || '.' || c.relname from pg_attribute a "
            "join pg_class c on c.oid = a.attrelid join pg_namespace n on n.oid = c.relnamespace "
            "where a.attname = 'user_id' and not a.attisdropped"
        ).fetchall()
    for table in sorted(tables):
        groups = [table in SHARED_TABLES, table in MIXED_TABLES, table in owned]
        assert sum(groups) == 1, (
            f"{table} is {'not classified' if not any(groups) else 'classified twice'}. A "
            "member's table needs a required, cascading foreign key path to private.app_user (and "
            "a row in seed_member); a shared one goes in SHARED_TABLES, in tests/isolation.py."
        )
    assert not (SHARED_TABLES | MIXED_TABLES) - tables, "remove the tables that are gone"
    assert not {t for t, _ in links} & SHARED_TABLES - {"public.calibration"}
    assert {c for t, c in links if t == "public.calibration"} == {"applied_by"}
    assert not {r[0] for r in with_user} & SHARED_TABLES
    missing = {t for t, has_user in owned.items() if not has_user} - set(OWNER_WHERE)
    assert not missing, f"Say in OWNER_WHERE whose rows these are: {sorted(missing)}"


def test_browsers_read_only_events(world: World) -> None:
    with world.pool.connection() as conn:
        unprotected = conn.execute(
            "select c.oid::regclass::text from pg_class c "
            "join pg_namespace n on n.oid = c.relnamespace "
            "where n.nspname in ('public', 'private') and c.relkind in ('r', 'p') "
            "and not c.relispartition and not c.relrowsecurity"
        ).fetchall()
        granted = conn.execute(
            "select r.role, n.nspname || '.' || c.relname, p.privilege from pg_class c "
            "join pg_namespace n on n.oid = c.relnamespace "
            "cross join unnest(array['anon', 'authenticated']) as r(role) "
            "cross join unnest(array['select', 'insert', 'update', 'delete', 'truncate', "
            "'references', 'trigger']) as p(privilege) "
            "where n.nspname in ('public', 'private') and c.relkind in ('r', 'p', 'v', 'm', 'f') "
            "and (has_table_privilege(r.role, c.oid, p.privilege) or "
            "case when p.privilege in ('select', 'insert', 'update', 'references') "
            "then has_any_column_privilege(r.role, c.oid, p.privilege) else false end)"
        ).fetchall()
        policies = conn.execute(
            "select schemaname || '.' || tablename from pg_policies where policyname = 'own rows'"
        ).fetchall()
        owned = owned_tables(conn)
        executable = conn.execute(
            "select distinct p.oid::regprocedure::text from pg_proc p "
            "join pg_namespace n on n.oid = p.pronamespace "
            "cross join unnest(array['anon', 'authenticated']) as r(role) "
            "where n.nspname in ('public', 'private') "
            "and has_function_privilege(r.role, p.oid, 'execute')"
        ).fetchall()
    assert unprotected == []
    assert sorted(f for (f,) in executable) == sorted(BROWSER_FUNCTIONS)
    assert sorted(granted) == [("authenticated", "public.event", "select")]
    needs = {t for t, has_user in owned.items() if has_user} - {"private.app_user"}
    assert not needs - {p[0] for p in policies}, "these need the 'own rows' policy"


def test_every_personal_table_is_seeded(world: World) -> None:
    empty = [table for table, (count, _) in world.rows(world.alice).items() if count == 0]
    assert not empty, f"seed_member in tests/isolation.py adds no row to: {empty}"


def test_removing_a_member_removes_every_row(world: World) -> None:
    def shared_rows() -> list[Any]:
        with world.pool.connection() as conn:
            return [
                conn.execute(q, [v]).fetchone()
                for q, v in (
                    ("select i::text from instrument i where id = %s", world.shared.instrument_id),
                    ("select s::text from scenario s where id = %s", world.shared.scenario_id),
                    ("select g::text from gap g where id = %s", world.shared.gap_id),
                )
            ]

    bob, shared = world.rows(world.bob), shared_rows()
    response = world.client.delete(
        f"/admin/users/{world.alice.user_id}", headers=_headers(world.ada)
    )
    assert response.status_code == 204, response.text
    assert {t: c for t, (c, _) in world.rows(world.alice).items() if c} == {}
    assert PostgresMemberStore().get(world.alice.user_id) is None
    assert world.rows(world.bob) == bob
    assert shared_rows() == shared
    assert world.client.get("/me", headers=_headers(world.alice)).status_code in (401, 403)


def test_events_reach_only_their_member(world: World) -> None:
    tag = world.shared.scenario_id
    insert = "insert into event (type, payload, user_id) values (%s, %s, %s)"
    payload = Jsonb({"isolation": tag})
    for kind in SHARED_EVENTS:
        world.run(insert, [kind.value, payload, None])
    for kind in PERSONAL_EVENTS:
        for member in (world.alice, world.bob):
            world.run(insert, [kind.value, payload, member.user_id])
        with pytest.raises(CheckViolation):
            world.run(insert, [kind.value, payload, None])

    claims = {
        "sub": str(world.bob.user_id),
        "role": "authenticated",
        "aal": "aal2",
        "session_id": str(world.bob.session_id),
    }
    with world.pool.connection() as conn, conn.transaction():
        conn.execute("set local role authenticated")
        conn.execute("select set_config('request.jwt.claims', %s, true)", [json.dumps(claims)])
        seen = conn.execute(
            "select type, user_id from event where payload->>'isolation' = %s", [tag]
        ).fetchall()
        leaked = conn.execute(
            "select count(*) from event where user_id = %s", [world.alice.user_id]
        ).fetchone()
    expected = [(k, None) for k in SHARED_EVENTS] + [
        (k, world.bob.user_id) for k in PERSONAL_EVENTS
    ]
    assert sorted((EventType(t), u) for t, u in seen) == sorted(expected, key=lambda e: e[0])
    assert leaked == (0,)


# The copilot --------------------------------------------------------------------------------------


def _toolbox(member: Seeded, now: datetime | None = None) -> ToolBox:
    found = PostgresMemberStore().get(member.user_id)
    assert found is not None
    data = get_copilot_data(
        market=get_market_reader(),
        scenarios=get_scenario_store(),
        nest=get_nest_reader(),
        gaps=get_gap_reader(),
        analysis=get_analysis_settings_store(),
        users=get_user_settings_store(),
        plans=get_plan_store(),
        perp=get_perp_reader(),
        stats=get_stats_cache(),
        now=now or datetime.now(UTC),
        as_of=get_as_of_reader(),
        account=get_account_store(),
        calibrator=NO_CALIBRATION,
    )
    settings = AnalysisSettings.from_overrides(data.analysis.load_overrides())
    return ToolBox(ToolContext(found, data, settings))


def _data(outcome: ToolOutcome) -> Any:
    assert not outcome.is_error, outcome.content
    return outcome.data


def test_copilot_tools_serve_only_the_asker(world: World) -> None:
    alice, bob = world.alice, world.bob
    hers, his = _toolbox(alice), _toolbox(bob)

    refused = his.run("get_trade_plan", {"id": alice.plan_id})
    assert refused.is_error
    assert alice.marker not in refused.content
    assert alice.marker in hers.run("get_trade_plan", {"id": alice.plan_id}).content
    listed = his.run("list_plans", {}).content
    assert bob.marker in listed
    assert alice.marker not in listed
    assert alice.marker in hers.run("list_plans", {}).content
    own_plans(bob, _data(his.run("list_plans", {})))
    own_plans(alice, _data(hers.run("list_plans", {})))
    mine, theirs = _toolbox(alice), _toolbox(bob)
    account = mine.run("get_account_summary", {})
    assert [p["symbol"] for p in _data(account)["positions"]] == [alice.symbol]
    assert not bob.traces_in(account.content), account.content
    assert alice.symbol not in theirs.run("get_account_summary", {}).content
    sizing = {"entry": 100.0, "stop": 90.0}
    assert _data(his.run("compute_sizing", sizing))["equity_usd"] == bob.equity
    assert _data(hers.run("compute_sizing", sizing))["equity_usd"] == alice.equity

    with world.pool.connection() as conn:
        row = conn.execute(
            "select key from instrument where id = %s", [world.shared.instrument_id]
        ).fetchone()
    assert row is not None
    key = row[0]
    inputs: dict[str, dict[str, object]] = {
        "get_analysis_summary": {"instrument": key},
        "get_scenario": {"id": world.shared.scenario_id},
        "list_scenarios": {"instrument": key, "timeframe": "1h"},
        "list_gaps": {"instrument": key},
        "get_gap_stats": {"instrument": key},
        "get_candles": {"instrument": key, "timeframe": "1h"},
    }
    assert set(inputs) == SHARED_TOOLS, "give every shared tool an input here"
    now = datetime.now(UTC)  # one moment, so that ages in the answers agree
    answers: dict[str, ToolOutcome] = {}
    for name, asked in inputs.items():
        answer = _toolbox(alice, now).run(name, asked)
        assert not answer.is_error, f"{name}: {answer.content}"
        assert answer == _toolbox(bob, now).run(name, asked), name
        found = [v for m in world.members for v in m.traces_in(answer.content)]
        assert not found, f"{name}: {answer.content}"
        answers[name] = answer
    assert _data(answers["get_analysis_summary"])["analysed"]

    world.leave_only(alice)
    for name, asked in inputs.items():
        assert _toolbox(alice, now).run(name, asked) == answers[name], (
            f"{name} answered with other members' rows"
        )
