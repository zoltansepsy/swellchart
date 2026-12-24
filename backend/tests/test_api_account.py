"""The member's Bybit account routes (M9·1). The keys here are obviously fake."""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.account.model import (
    CoinBalance,
    Exit,
    Snapshot,
    StoredFill,
    StoredPosition,
)
from swellchart.account.seal import PRIVATE_PREFIX, KeyOpener, generate_seal_keys
from swellchart.account.store import get_account_store
from swellchart.api.account import BAD_KEY, NOT_SET_UP, get_now
from swellchart.api.app import create_app
from swellchart.domain import AccountReason, AccountStatus, FillKind, FillSide, MarginMode, Side
from swellchart.env import Env, WorkerSecrets
from tests.account_fakes import MemoryAccountStore, connection
from tests.account_figure_fakes import synced
from tests.conftest import ADMIN_ID, TRADER_ID, Headers, MemoryUserSettingsStore

KEY = "TESTKEY0000000001"
SECRET = "TESTSECRET000000000000000000000001"
NOW = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
PAIR = generate_seal_keys()


@pytest.fixture
def store(client: TestClient, env: Env) -> MemoryAccountStore:
    env.bybit_key_seal_public_key = PAIR.public
    env.worker_outbound_ips = ["203.0.113.7"]
    found = MemoryAccountStore()
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_account_store] = lambda: found
    app.dependency_overrides[get_now] = lambda: NOW
    return found


def put(client: TestClient, headers: Headers, **body: Any) -> Any:
    return client.put(
        "/account/key", json={"api_key": KEY, "api_secret": SECRET} | body, headers=headers
    )


def test_nothing_connected(client: TestClient, store: MemoryAccountStore, trader: Headers) -> None:
    assert client.get("/account", headers=trader).json() == {
        "available": True,
        "worker_ips": ["203.0.113.7"],
        "connection": None,
        "figures": {
            "equity_source": "manual",
            "equity_usd": None,
            "equity_problem": "no_manual_figure",
            "equity_message": "No account equity: set it in Settings",
            "manual_equity_usd": None,
            "bybit_equity_usd": None,
            "bybit_equity_read_at": None,
            "bybit_equity_old": False,
            "fee_per_side": 0.0005,
            "fee_source": "default",
            "fee_read_at": None,
            "fee_old": False,
        },
        "as_of": "2026-12-23T10:00:00Z",
    }
    assert client.get("/positions", headers=trader).json() == {"positions": []}
    assert client.get("/executions", headers=trader).json() == {"executions": [], "next": None}
    assert client.delete("/account", headers=trader).status_code == 204


def test_a_key_is_stored_sealed(
    client: TestClient, store: MemoryAccountStore, trader: Headers
) -> None:
    response = put(client, trader, api_key=f"  {KEY} ", api_secret=f"{SECRET}\n", label=" Main ")
    assert response.status_code == 202, response.text
    found = response.json()["connection"]
    assert (found["status"], found["label"], found["stale"], found["needs_new_key"]) == (
        "checking",
        "Main",
        True,
        False,
    )
    assert set(found["checks"].values()) == {None}
    assert KEY not in response.text
    assert SECRET not in response.text

    sealed = store.keys[TRADER_ID]
    assert KEY.encode() not in sealed.ciphertext
    assert SECRET.encode() not in sealed.ciphertext
    opened = KeyOpener(PAIR.private).open(TRADER_ID, sealed)
    assert opened.headers(0, 0, "")["X-BAPI-API-KEY"] == KEY


@pytest.mark.parametrize(
    "body",
    [
        {"api_key": "short"},
        {"api_secret": "tooshort"},
        {"api_key": KEY + " " + KEY},
        {"api_secret": "-----BEGIN PRIVATE KEY-----\nMIIEvQ\n-----END PRIVATE KEY-----"},
        {"api_key": 12345},
        {"api_secret": None},
        {"label": "x" * 61},
        {"label": "a\nb"},
        {"label": f"my {KEY.lower()}"},
        {"label": SECRET},
        {"extra": SECRET},
    ],
)
def test_a_rejected_key_is_not_echoed_or_stored(
    client: TestClient,
    store: MemoryAccountStore,
    trader: Headers,
    body: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        response = put(client, trader, **body)
    assert response.status_code == 422, response.text
    for secret in (KEY, KEY.lower(), SECRET, "MIIEvQ", "tooshort"):
        assert secret not in response.text
        assert secret not in caplog.text
    assert store.keys == {}


def test_a_secret_sent_as_a_field_name_is_not_echoed(
    client: TestClient, store: MemoryAccountStore, trader: Headers
) -> None:
    response = put(client, trader, **{SECRET: "x", KEY: "y"})
    assert response.status_code == 422
    assert SECRET not in response.text
    assert KEY not in response.text
    assert [(e["type"], e["loc"]) for e in response.json()["detail"]] == [
        ("extra_forbidden", ["body"])
    ] * 2
    assert store.keys == {}


@pytest.mark.parametrize("name", ["BYBIT_KEY_SEAL_PRIVATE_KEY", "bybit_key_seal_private_key"])
def test_the_api_reports_the_private_sealing_key_without_its_value(
    name: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(name, PAIR.private)
    create_app()
    [record] = [r for r in caplog.records if r.name == "swellchart.api.app"]
    assert record.levelno == logging.ERROR
    assert "BYBIT_KEY_SEAL_PRIVATE_KEY is set on the API" in record.getMessage()
    assert PAIR.private not in caplog.text
    assert PAIR.private.removeprefix(PRIVATE_PREFIX) not in caplog.text


def test_the_api_reports_the_relays_key_without_its_value(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("BYBIT_RELAY_PRIVATE_KEY", "a-private-key-that-must-not-show")
    create_app()
    [record] = [r for r in caplog.records if r.name == "swellchart.api.app"]
    assert "BYBIT_RELAY_PRIVATE_KEY is set on the API" in record.getMessage()
    assert "a-private-key-that-must-not-show" not in caplog.text


@pytest.mark.parametrize("value", [None, ""])
def test_the_api_says_nothing_without_it(
    value: str | None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("BYBIT_KEY_SEAL_PRIVATE_KEY", raising=False)
    if value is not None:
        monkeypatch.setenv("BYBIT_KEY_SEAL_PRIVATE_KEY", value)
    create_app()
    assert not [r for r in caplog.records if r.name == "swellchart.api.app"]


def test_only_the_workers_settings_load_the_private_sealing_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BYBIT_KEY_SEAL_PRIVATE_KEY", PAIR.private)
    env = Env(_env_file=None)
    assert not hasattr(env, "bybit_key_seal_private_key")
    assert PAIR.private not in str(env.model_dump())
    secrets = WorkerSecrets(_env_file=None)
    assert secrets.bybit_key_seal_private_key is not None
    assert secrets.bybit_key_seal_private_key.get_secret_value() == PAIR.private
    assert PAIR.private not in repr(secrets)


def test_the_message_for_a_bad_key(
    client: TestClient, store: MemoryAccountStore, trader: Headers
) -> None:
    assert put(client, trader, api_key="short").json() == {"detail": BAD_KEY}


def test_a_body_that_is_not_json_is_not_echoed(
    client: TestClient, store: MemoryAccountStore, trader: Headers
) -> None:
    response = client.put(
        "/account/key",
        content=f'{{"api_key": "{KEY}", "api_secret": "{SECRET}"',
        headers=trader | {"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert KEY not in response.text
    assert SECRET not in response.text


@pytest.mark.parametrize("public", [None, "", "nonsense", PAIR.private])
def test_without_a_public_key_no_key_is_taken(
    client: TestClient,
    env: Env,
    store: MemoryAccountStore,
    trader: Headers,
    public: str | None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    env.bybit_key_seal_public_key = public
    response = put(client, trader)
    assert response.status_code == 503
    assert response.json() == {"detail": NOT_SET_UP}
    assert store.keys == {}
    read = client.get("/account", headers=trader)
    assert read.status_code == 200
    assert read.json()["available"] is False
    assert PAIR.private not in caplog.text
    assert "nonsense" not in caplog.text


def test_replacing_and_disconnecting(
    client: TestClient, store: MemoryAccountStore, trader: Headers, admin: Headers
) -> None:
    put(client, trader)
    put(client, admin)
    assert put(client, trader, api_key="TESTKEY0000000002").status_code == 202
    assert store.versions == {TRADER_ID: 2, ADMIN_ID: 1}
    assert client.delete("/account", headers=trader).status_code == 204
    assert client.delete("/account", headers=trader).status_code == 204
    assert set(store.keys) == {ADMIN_ID}
    assert client.get("/account", headers=trader).json()["connection"] is None


def test_a_synced_account(client: TestClient, store: MemoryAccountStore, trader: Headers) -> None:
    store.connections[TRADER_ID] = replace(
        connection("Main", NOW),
        status=AccountStatus.OK,
        checked_at=NOW,
        read_only=True,
        personal_key=True,
        can_withdraw=False,
        ip_bound=True,
        account_type=5,
        margin_mode=MarginMode.ISOLATED,
        maker_fee_rate=Decimal("0"),
        taker_fee_rate=Decimal("0.00055"),
        fees_at=NOW,
        last_sync_at=NOW - timedelta(minutes=15),
        snapshot=Snapshot(
            NOW,
            Decimal("10.5"),
            (CoinBalance("USDT", Decimal("10"), None, None, Decimal("0"), None),),
        ),
    )
    found = client.get("/account", headers=trader).json()["connection"]
    assert found["checks"] == {
        "read_only": True,
        "personal_key": True,
        "no_withdraw": True,
        "ip_bound": True,
        "unified": True,
    }
    assert found["stale"] is False
    assert found["equity"]["usd"] == 10.5
    assert found["equity"]["coins"][0]["position_im"] == 0.0
    assert found["fees"] == {"maker": 0.0, "taker": 0.00055, "read_at": "2026-12-23T10:00:00Z"}

    store.connections[TRADER_ID] = replace(
        store.connections[TRADER_ID], last_sync_at=NOW - timedelta(minutes=16)
    )
    assert client.get("/account", headers=trader).json()["connection"]["stale"] is True

    store.connections[TRADER_ID] = replace(
        store.connections[TRADER_ID],
        status=AccountStatus.STOPPED,
        reason=AccountReason.CAN_WITHDRAW,
    )
    found = client.get("/account", headers=trader).json()["connection"]
    assert (found["needs_new_key"], found["reason"]) == (True, "can_withdraw")


def position(**changes: Any) -> StoredPosition:
    return replace(
        StoredPosition(
            symbol="BTCUSDT",
            position_idx=0,
            instrument_id=1,
            instrument="BTCUSDT@bybit-perp",
            read_at=NOW,
            opened_at=None,
            side=Side.LONG,
            qty=Decimal("0.02"),
            entry_price=Decimal("43000.5"),
            mark_price=None,
            liq_price=None,
            leverage=Decimal("5"),
            margin=None,
            settle_coin="USDT",
            auto_add_margin=False,
            unrealised_pnl=None,
            stop=Decimal("41000"),
            stop_qty=Decimal("0.01"),
            take_profit=None,
            trailing_stop=None,
            exits=(Exit("stop", Decimal("41000"), Decimal("0.01"), "order"),),
            no_stop_since=None,
            no_stop_alerted_at=None,
            near_liq_at=None,
        ),
        **changes,
    )


def test_positions(client: TestClient, store: MemoryAccountStore, trader: Headers) -> None:
    store.open_positions[TRADER_ID] = [
        position(),
        position(position_idx=1, stop_qty=Decimal("0.02")),
        position(position_idx=2, stop=None, stop_qty=None),
    ]
    found = client.get("/positions", headers=trader).json()["positions"]
    assert [p["stop_covers_all"] for p in found] == [False, True, False]
    assert found[0]["exits"] == [{"kind": "stop", "price": 41000.0, "qty": 0.01, "source": "order"}]
    assert (found[0]["entry_price"], found[0]["instrument"]) == (43000.5, "BTCUSDT@bybit-perp")


def fill(n: int, symbol: str = "BTCUSDT") -> StoredFill:
    return StoredFill(
        exec_id=f"e~{n}",
        order_id="o",
        symbol=symbol,
        instrument_id=None,
        instrument=None,
        trade_plan_id=None,
        ts=NOW - timedelta(minutes=n // 2),  # pairs at one time
        side=FillSide.BUY,
        kind=FillKind.TRADE,
        qty=Decimal("1"),
        price=Decimal("100"),
        closed_qty=Decimal("0"),
        fee=Decimal("0.1"),
        fee_coin="USDT",
        maker=False,
    )


def test_executions_are_paged_newest_first(
    client: TestClient, store: MemoryAccountStore, trader: Headers
) -> None:
    store.fills[TRADER_ID] = [fill(n) for n in range(5)] + [fill(9, "ETHUSDT")]
    seen: list[str] = []
    before = ""
    for _ in range(4):
        page = client.get(f"/executions?limit=2&symbol=BTCUSDT{before}", headers=trader).json()
        seen += [f["exec_id"] for f in page["executions"]]
        if page["next"] is None:
            break
        assert re.fullmatch(r"[0-9T:.-]+Z~e~[0-9]", page["next"])
        before = f"&before={page['next']}"
    assert seen == ["e~1", "e~0", "e~3", "e~2", "e~4"]


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=201",
        "symbol=a%00",
        "symbol=" + "A" * 61,
        "before=x",
        "before=2026-12-23T10:00:00Z",
        "before=2026-12-23T10:00:00~a",
        "before=2026-12-23T10:00:00Z~a%00",
        "before=0001-01-01T00:00:00%2B14:00~a",
    ],
)
def test_bad_executions_queries(
    client: TestClient, store: MemoryAccountStore, trader: Headers, query: str
) -> None:
    assert client.get(f"/executions?{query}", headers=trader).status_code == 422


def test_no_response_has_a_key_field(client: TestClient) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    api = app.openapi()
    components = api["components"]["schemas"]
    seen: set[str] = set()

    def names(schema: Any) -> set[str]:
        if isinstance(schema, list):
            return set().union(*[names(v) for v in schema])
        if not isinstance(schema, dict):
            return set()
        found = set(schema.get("properties", {}))
        if ref := schema.get("$ref"):
            name = ref.rsplit("/", 1)[1]
            if name not in seen:
                seen.add(name)
                found |= names(components[name])
        return found.union(*[names(v) for v in schema.values()])

    fields: set[str] = set()
    for path, method in (
        ("/account", "get"),
        ("/account/key", "put"),
        ("/positions", "get"),
        ("/executions", "get"),
    ):
        fields |= names(api["paths"][path][method]["responses"])
    assert "read_only" in fields  # the walk reaches the nested models
    forbidden = re.compile(r"api_?key$|secret|seal|cipher|key_version|uid|digest")
    assert not sorted(f for f in fields if forbidden.search(f))


def test_the_figures_in_force_and_both_equity_figures(
    client: TestClient,
    store: MemoryAccountStore,
    trader: Headers,
    user_store: MemoryUserSettingsStore,
) -> None:
    user_store.overrides[TRADER_ID] = {"risk": {"account_equity_usd": 15_000}}
    read = NOW - timedelta(minutes=16)
    store.connections[TRADER_ID] = synced(read)
    found = client.get("/account", headers=trader).json()
    assert found["as_of"] == "2026-12-23T10:00:00Z"
    assert found["figures"] == {
        "equity_source": "manual",
        "equity_usd": 15_000.0,
        "equity_problem": None,
        "equity_message": None,
        "manual_equity_usd": 15_000.0,
        "bybit_equity_usd": 20_000.0,
        "bybit_equity_read_at": "2026-12-23T09:44:00Z",
        "bybit_equity_old": True,
        "fee_per_side": 0.00055,
        "fee_source": "account",
        "fee_read_at": "2026-12-23T09:44:00Z",
        "fee_old": False,
    }
    response = client.put("/settings", headers=trader, json={"risk": {"equity_source": "bybit"}})
    assert response.status_code == 200, response.text
    figures = client.get("/account", headers=trader).json()["figures"]
    assert (figures["equity_source"], figures["equity_usd"], figures["manual_equity_usd"]) == (
        "bybit",
        20_000.0,
        15_000.0,
    )


def test_an_old_fee_is_marked_and_the_message_is_for_the_member(
    client: TestClient, store: MemoryAccountStore, trader: Headers
) -> None:
    store.connections[TRADER_ID] = synced(datetime(2026, 12, 20, tzinfo=UTC))
    figures = client.get("/account", headers=trader).json()["figures"]
    assert figures["fee_old"] is True
    assert figures["equity_message"] == "No account equity: set it in Settings"
    sized = client.post(
        "/sizing", headers=trader, json={"side": "long", "entry": 95_000, "stop": 93_000}
    )
    assert sized.json()["detail"]["message"] == (
        "No account equity: set it in Settings or send equity_usd"
    )
