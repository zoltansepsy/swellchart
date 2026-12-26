"""Every route, event type and copilot tool is named in `tests/isolation.py`, and is what it is
named as. No database: `test_isolation_pg.py` checks the answers and the tables."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from swellchart.api.app import create_app
from swellchart.api.auth import require_admin, require_signed_in, require_user
from swellchart.copilot.tools import TOOL_PARAMS, input_model, tool_names
from swellchart.domain import EventType
from tests.conftest import Headers
from tests.isolation import (
    ADMIN_ROUTES,
    CASES,
    NAMED_MEMBER,
    PERSONAL_EVENTS,
    PERSONAL_TOOLS,
    PUBLIC_ROUTES,
    SHARED_CALLS,
    SHARED_EVENTS,
    SHARED_POSTS,
    SHARED_ROUTES,
    SHARED_TOOLS,
    Case,
    Route,
    Seeded,
    app_routes,
    member_parameter,
)

ROUTES = app_routes(create_app())
PERSONAL_ROUTES = frozenset(case.route for case in CASES)
GROUPS = (PUBLIC_ROUTES, SHARED_ROUTES, ADMIN_ROUTES, PERSONAL_ROUTES)
_PATH_VALUES = {"key": str(uuid4()), "user_id": str(uuid4()), "scenario_id": "s"}


def _url(path: str) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: _PATH_VALUES.get(m[1], "1"), path)


def _name(route: Route) -> str:
    return " ".join(route)


def test_every_route_is_classified_once() -> None:
    for route in sorted(ROUTES):
        found = sum(route in group for group in GROUPS)
        assert found == 1, (
            f"{_name(route)} is {'not classified' if found == 0 else 'classified twice'}. If it "
            "reads or writes a member's own rows, add a Case to tests/isolation.py; if every "
            "member gets the same answer, add it to SHARED_ROUTES."
        )


def test_every_registry_entry_is_a_route() -> None:
    gone = sorted(frozenset().union(*GROUPS, NAMED_MEMBER) - set(ROUTES))
    assert not gone, f"No such routes, remove them from tests/isolation.py: {gone}"
    assert len(PERSONAL_ROUTES) == len(CASES), "one Case per route"
    assert set(NAMED_MEMBER) <= SHARED_ROUTES | ADMIN_ROUTES


@pytest.mark.parametrize("route", sorted(ROUTES), ids=_name)
def test_the_member_dependency_matches_the_classification(route: Route) -> None:
    member = member_parameter(ROUTES[route])
    if route in PUBLIC_ROUTES:
        assert member is None
        return
    assert member is not None, f"{_name(route)} takes no signed-in member"
    name, dependency = member
    if route in SHARED_ROUTES or route in ADMIN_ROUTES:
        assert dependency is (require_user if route in SHARED_ROUTES else require_admin)
        assert (name != "_") == (route in NAMED_MEMBER), (
            f"{_name(route)} is shared, yet names its member ({name}). Make the parameter `_`, "
            "or say in NAMED_MEMBER why it is read; if it is the member's own data, add a Case."
        )
    else:
        case = next((c for c in CASES if c.route == route), None)
        if case is None:
            return  # reported by the classification test
        assert name != "_", f"{_name(route)} is personal but ignores who asks"
        if case.admin:
            assert dependency is require_admin
        else:
            assert dependency in (require_user, require_signed_in)


@pytest.mark.parametrize("route", sorted(set(ROUTES) - PUBLIC_ROUTES), ids=_name)
def test_without_a_token_only_public_routes_answer(client: TestClient, route: Route) -> None:
    method, path = route
    assert client.request(method, _url(path)).status_code == 401


def test_a_trader_is_refused_every_admin_route(client: TestClient, trader: Headers) -> None:
    for method, path in sorted(ADMIN_ROUTES | {c.route for c in CASES if c.admin}):
        response = client.request(method, _url(path), headers=trader)
        assert response.status_code == 403, f"{method} {path}"


def _property_names(schema: Any) -> Iterator[str]:
    if isinstance(schema, dict):
        yield from schema.get("properties", {})
        for value in schema.values():
            yield from _property_names(value)
    elif isinstance(schema, list):
        for value in schema:
            yield from _property_names(value)


# A member comes from the session, never from what the caller or the model writes. This catches the
# usual names only: a member taken under another name passes.
_NAMES_A_MEMBER = re.compile(
    r"user|member|email|owner|trader|(?<![a-z])uid(?![a-z])|account(?!_equity)"
)


def _inputs(schema: Any, components: dict[str, Any]) -> Any:
    """`schema` with its references filled in."""
    if isinstance(schema, dict):
        if ref := schema.get("$ref"):
            return _inputs(components[ref.rsplit("/", 1)[1]], components)
        return {k: _inputs(v, components) for k, v in schema.items()}
    if isinstance(schema, list):
        return [_inputs(v, components) for v in schema]
    return schema


def test_no_route_outside_admin_takes_a_member() -> None:
    api = create_app().openapi()
    components = api.get("components", {}).get("schemas", {})
    for method, path in sorted(set(ROUTES) - ADMIN_ROUTES):
        operation = api["paths"][path][method.lower()]
        named = [p["name"] for p in operation.get("parameters", [])]
        body = _inputs(operation.get("requestBody", {}), components)
        named += list(_property_names(body))
        found = [n for n in named if _NAMES_A_MEMBER.search(n)]
        assert not found, f"{method} {path} takes {found} from the caller"


def test_every_shared_route_has_a_call() -> None:
    called = {("GET", path) for path in SHARED_CALLS} | {("POST", path) for path in SHARED_POSTS}
    assert called == SHARED_ROUTES


def test_every_copilot_tool_is_classified_and_takes_no_member() -> None:
    offered = {tool["name"] for tool in TOOL_PARAMS}
    named = PERSONAL_TOOLS | SHARED_TOOLS
    assert not PERSONAL_TOOLS & SHARED_TOOLS
    assert named == tool_names() == offered, (
        f"Add these tools to PERSONAL_TOOLS or SHARED_TOOLS in tests/isolation.py: "
        f"{sorted((tool_names() | offered) - named)}; remove: {sorted(named - tool_names())}"
    )
    schemas = [input_model(name).model_json_schema() for name in tool_names()]
    schemas += [tool["input_schema"] for tool in TOOL_PARAMS]
    assert not sorted({p for s in schemas for p in _property_names(s) if _NAMES_A_MEMBER.search(p)})


def test_every_event_type_is_classified() -> None:
    assert not PERSONAL_EVENTS & SHARED_EVENTS
    assert set(EventType) == PERSONAL_EVENTS | SHARED_EVENTS, (
        "Add the new event type to PERSONAL_EVENTS or SHARED_EVENTS in tests/isolation.py; a "
        "personal one also belongs in the database's event_personal_types_have_a_user."
    )


@pytest.mark.parametrize("case", CASES, ids=lambda c: _name(c.route))
def test_every_case_proves_the_owner_side(case: Case) -> None:
    assert case.shows is not None or case.why


def test_a_members_money_is_found_as_a_number_of_its_own() -> None:
    member = Seeded(
        user_id=uuid4(),
        session_id=uuid4(),
        marker="alice-0f",
        email="alice-0f@example.test",
        member_since=datetime(2025, 1, 3, tzinfo=UTC),
        equity=1_234_567.25,
        messages=1,
        risk=1_111.25,
        plan_id=1,
        taken_plan_id=2,
        conversation_id=3,
        question_key=uuid4(),
        backtest_id=4,
        fit_id=5,
        instrument_id=6,
        instrument_key="X",
        symbol="ALICE0FUSDT",
        road_map_id=7,
    )
    assert member.traces_in('{"level": 11110.0, "at": "09:00:00.111100Z"}') == []
    assert member.traces_in('{"risk_usd": 1111.25}') == ["1111"]
    assert member.traces_in("equity of $1,234,567, by alice-0f") == ["alice-0f", "1,234,567"]
