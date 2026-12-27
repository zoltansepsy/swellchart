"""The copilot's tools: schemas, results, errors, isolation and candle downsampling."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest

from swellchart.copilot import tools
from swellchart.copilot.numbers import NumberPool, check
from swellchart.copilot.prompt import SYSTEM_PROMPT
from swellchart.copilot.tools import TOOL_PARAMS, input_model
from swellchart.domain import MarginMode, ScenarioEventType, Timeframe
from swellchart.waves.lifecycle import EventRow
from swellchart.waves.store import MemoryScenarioStore
from tests.account_figure_fakes import worked_positions
from tests.conftest import ADMIN_ID, TRADER_ID, MemoryUserSettingsStore
from tests.copilot_fakes import NOW, World, connect_account, copilot_world, iso
from tests.data_fakes import BINANCE, CME_BTC, MemoryCandleStore, minute_bars
from tests.gap_read_fakes import MemoryGapReader
from tests.plan_fakes import THRUST_AS_OF, thrust_draft

KEY = BINANCE.key
NAMES = {
    "get_analysis_summary",
    "get_scenario",
    "list_scenarios",
    "list_gaps",
    "get_gap_stats",
    "get_trade_plan",
    "list_plans",
    "get_candles",
    "get_account_summary",
    "compute_sizing",
}


@pytest.fixture
def world() -> World:
    return copilot_world()


def run(world: World, name: str, args: object, member: Any = None) -> Any:
    out = world.toolbox(member).run(name, args)
    assert not out.is_error, out.content
    assert json.loads(out.content) == out.data
    return out.data


def error(world: World, name: str, args: object, member: Any = None) -> str:
    out = world.toolbox(member).run(name, args)
    assert out.is_error, out.content
    assert out.data is None
    return str(json.loads(out.content)["error"])


def _walk(node: object) -> Any:
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def test_the_tools_are_the_specs() -> None:
    assert {t["name"] for t in TOOL_PARAMS} == NAMES


def test_schemas_are_strict() -> None:
    for tool in TOOL_PARAMS:
        assert tool["strict"] is True
        for node in _walk(tool["input_schema"]):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False, tool["name"]
            assert not {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"} & set(node)
            assert not {"user", "user_id", "member"} & set(node.get("properties", {}))


@pytest.mark.parametrize("tool", TOOL_PARAMS, ids=lambda t: t["name"])
def test_schema_and_input_model_agree(tool: dict[str, Any]) -> None:
    fields = input_model(tool["name"]).model_fields
    schema = tool["input_schema"]
    assert set(schema["properties"]) == set(fields)
    assert set(schema["required"]) == {n for n, f in fields.items() if f.is_required()}


def test_summary_and_scenarios(world: World) -> None:
    summary = run(world, "get_analysis_summary", {"instrument": KEY})
    assert summary["analysed"] is True
    listed = run(world, "list_scenarios", {"instrument": KEY, "timeframe": "1d"})
    ids = [s["scenario_id"] for s in listed["scenarios"]]
    assert ids == ["btc-1d-000001", "btc-1d-000002"]
    one = run(world, "get_scenario", {"id": "btc-1d-000001"})
    assert one["scenario"]["scenario_id"] == "btc-1d-000001"
    assert len(one["history"]) <= 5
    assert len(one["events"]) <= 20


def test_scenario_events_keep_the_newest(world: World) -> None:
    store = world.data.scenarios
    assert isinstance(store, MemoryScenarioStore)
    store.event_rows = [
        EventRow("btc-1d-000001", NOW + timedelta(minutes=i), ScenarioEventType.CREATED, {"i": i})
        for i in range(30)
    ]
    got = run(world, "get_scenario", {"id": "btc-1d-000001"})
    assert [e["payload"]["i"] for e in got["events"]] == list(range(10, 30))


def test_gaps_default_to_unfilled(world: World) -> None:
    got = run(world, "list_gaps", {"instrument": "BTC@cme-continuous"})
    assert sorted(g["id"] for g in got["gaps"]) == [4512, 4520]
    got = run(world, "list_gaps", {"instrument": "BTC@cme-continuous", "status": "filled"})
    assert [g["id"] for g in got["gaps"]] == [4400]
    got = run(world, "list_gaps", {"instrument": KEY, "status": "unfilled"})
    assert [g["id"] for g in got["gaps"]] == [4600]


def test_a_market_without_gap_data_says_so(world: World) -> None:
    """Never `total: 0`, which would read as "there are no gaps"."""
    reader = world.data.gaps
    assert isinstance(reader, MemoryGapReader)
    reader.observations = []  # the fake does not filter them by instrument
    for name in ("list_gaps", "get_gap_stats"):
        for key in ("ES@cme-continuous", "BTCUSD@bitstamp-spot"):  # nothing computed; hidden
            assert error(world, name, {"instrument": key}) == "no data for this market yet"


def test_a_computed_market_without_a_matching_gap_says_zero(world: World) -> None:
    reader = world.data.gaps
    assert isinstance(reader, MemoryGapReader)
    reader.rows, reader.observations = [], []
    es = next(i for i in world.data.market.instruments() if i.key == "ES@cme-continuous")
    reader.marks = {es.id: NOW}
    assert run(world, "list_gaps", {"instrument": es.key})["total"] == 0
    assert run(world, "get_gap_stats", {"instrument": es.key})["groups"] == []


def test_the_gap_tool_names_no_market_that_may_be_hidden() -> None:
    assert "ETH" not in json.dumps(TOOL_PARAMS)


def test_gap_stats_give_times_in_words(world: World) -> None:
    got = run(world, "get_gap_stats", {"instrument": "BTC@cme-continuous", "kind": "cme_session"})
    (group,) = got["groups"]
    assert "size_buckets" not in got
    assert group["median_time_to_fill"] == "20 hours"
    assert "median_seconds" not in group
    assert all("seconds" not in r for r in group["rates"])
    longest = {r["horizon"]: r.get("longest_followed") for r in group["rates"]}
    assert longest == {"24h": None, "7d": None, "30d": None, "90d": None, "to_date": "16.7 days"}


@pytest.mark.parametrize(
    ("seconds", "words"),
    [
        (0, "0 minutes"),
        (60, "1 minute"),
        (45 * 60, "45 minutes"),
        (89 * 60, "89 minutes"),
        (90 * 60, "1.5 hours"),
        (72_000, "20 hours"),
        (47 * 3600, "47 hours"),
        (48 * 3600, "2 days"),
        (1_440_000, "16.7 days"),
        (2015 * 86_400, "2,015 days"),
    ],
)
def test_durations(seconds: int, words: str) -> None:
    assert tools._duration(seconds) == words


def test_a_gap_beyond_an_invalidation_says_what_its_distance_is_from(world: World) -> None:
    got = run(world, "list_scenarios", {"instrument": KEY, "timeframe": "1d"})
    (gap,) = got["scenarios"][0]["invalidation"]["gaps_beyond"]
    assert gap["distance_beyond_invalidation_pct"] == 0.0136
    assert "distance_pct" not in gap
    ladder = run(world, "get_analysis_summary", {"instrument": KEY})["invalidations"]
    assert [g for level in ladder for g in level["gaps_beyond"]]
    for level in ladder:
        assert "distance_pct" in level  # from the latest price: the name stays
        assert all("distance_pct" not in g for g in level["gaps_beyond"])
    # Elsewhere a gap's distance is from the price, and keeps its name.
    listed = run(world, "list_gaps", {"instrument": "BTC@cme-continuous"})
    assert all("distance_pct" in g for g in listed["gaps"])


def test_listed_gaps_give_their_age_and_fill_time_in_words(world: World) -> None:
    args = {"instrument": "BTC@cme-continuous", "status": "filled"}
    (gap,) = run(world, "list_gaps", args)["gaps"]
    assert (gap["age"], gap["time_to_fill"]) == ("10 days", "10 days")
    (open_gap, _) = run(world, "list_gaps", {"instrument": "BTC@cme-continuous"})["gaps"]
    assert open_gap["age"] == "10 days"
    assert "time_to_fill" not in open_gap


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("get_analysis_summary", {"instrument": KEY}),
        ("get_scenario", {"id": "btc-1d-000001"}),
        ("list_scenarios", {"instrument": KEY, "timeframe": "1d"}),
        ("list_gaps", {"instrument": "BTC@cme-continuous", "status": "filled"}),
        ("get_gap_stats", {"instrument": "BTC@cme-continuous"}),
        ("get_trade_plan", {"id": 1}),
        ("list_plans", {}),
        ("get_candles", {"instrument": KEY, "timeframe": "1d"}),
        ("compute_sizing", {"entry": 95_000, "stop": 93_500}),
    ],
)
def test_no_tool_gives_the_model_seconds(world: World, name: str, args: object) -> None:
    for node in _walk(run(world, name, args)):
        assert not [k for k in node if "seconds" in k]


def test_fees_say_they_hold_the_slippage(world: World) -> None:
    sized = run(world, "compute_sizing", {"entry": 95_000, "stop": 93_500})
    assert sized["fees_and_slippage_usd"] > 0
    assert "fees_usd" not in sized
    plan = run(world, "get_trade_plan", {"id": world.ids["trader_armed"]})
    assert "fees_usd" not in json.dumps(plan)
    assert "fees_and_slippage_usd" in json.dumps(plan)


def test_errors(world: World) -> None:
    assert "Unknown instrument" in error(world, "get_analysis_summary", {"instrument": "X@y"})
    assert "Unknown instrument" in error(
        world, "get_candles", {"instrument": "X@y", "timeframe": "1d"}
    )
    assert error(world, "list_gaps", {}).startswith("Invalid input: instrument")
    assert error(world, "list_gaps", {"instrument": KEY, "x": 1}).startswith("Invalid input: x")
    assert error(world, "list_scenarios", {"instrument": KEY, "timeframe": "2h"}).startswith(
        "Invalid input: timeframe"
    )
    assert error(world, "nope", {}) == "Unknown tool"
    assert error(world, "get_scenario", {"id": "missing"}) == "Unknown scenario"


def test_an_unexpected_error_leaks_nothing(world: World) -> None:
    def boom() -> Any:
        raise RuntimeError("secret connection string")

    world.data = replace(world.data, perp_facts=boom)
    assert error(world, "compute_sizing", {"entry": 2, "stop": 1}) == "The tool failed"


def test_plans_are_the_askers_only(world: World) -> None:
    mine = run(world, "list_plans", {})
    assert {p["id"] for p in mine["plans"]} == {
        world.ids["trader_armed"],
        world.ids["trader_proposed"],
    }
    assert error(world, "get_trade_plan", {"id": world.ids["admin"]}) == "Plan not found"
    one = run(world, "get_trade_plan", {"id": world.ids["trader_armed"]})
    assert one["id"] == world.ids["trader_armed"]
    armed = run(world, "list_plans", {"status": "armed"})
    assert [p["id"] for p in armed["plans"]] == [world.ids["trader_armed"]]
    assert set(world.plans.user_ids) == {TRADER_ID}
    world.plans.user_ids.clear()
    theirs = run(world, "list_plans", {}, world.admin)
    assert [p["id"] for p in theirs["plans"]] == [world.ids["admin"]]
    for name in ("trader_armed", "trader_proposed"):
        assert error(world, "get_trade_plan", {"id": world.ids[name]}, world.admin)
    assert set(world.plans.user_ids) == {ADMIN_ID}


def test_a_thrust_plans_tools_give_the_current_and_the_next_level(world: World) -> None:
    applied = world.plans.apply(TRADER_ID, [], [thrust_draft()], THRUST_AS_OF, None)
    (plan_id,) = applied.inserted
    one = run(world, "get_trade_plan", {"id": plan_id})
    listed = run(world, "list_plans", {})["plans"]
    (mine,) = [p for p in listed if p["id"] == plan_id]
    for plan in (one, mine):
        line = plan["entry"]["line"]
        assert 1 <= len(line["levels"]) <= 2
        assert line["levels"][0]["at"] == line["at"]
        assert line["levels"][0]["price"] == plan["entry"]["price"]
    others = [p for p in listed if p["id"] != plan_id]
    assert all(p["entry"].get("line") is None for p in others)


class Recording(MemoryUserSettingsStore):
    def __init__(self, source: MemoryUserSettingsStore) -> None:
        super().__init__()
        self.overrides = source.overrides
        self.read: list[UUID] = []

    def load_overrides(self, user_id: UUID) -> dict[str, Any]:
        self.read.append(user_id)
        return super().load_overrides(user_id)


def test_sizing_uses_the_askers_settings(world: World) -> None:
    store = Recording(world.users)
    world.data = replace(world.data, users=store)
    long = run(world, "compute_sizing", {"entry": 95_000, "stop": 93_500})
    assert long["side"] == "long"
    assert long["equity_usd"] == 10_000
    short = run(world, "compute_sizing", {"entry": 95_000, "stop": 96_500})
    assert short["side"] == "short"
    assert set(store.read) == {TRADER_ID}


def test_sizing_refusals(world: World) -> None:
    assert "differ" in error(world, "compute_sizing", {"entry": 10, "stop": 10})
    assert "risk_per_trade" in error(
        world, "compute_sizing", {"entry": 95_000, "stop": 93_500, "risk_pct": 0.5}
    )
    assert "equity" in error(
        world, "compute_sizing", {"entry": 95_000, "stop": 93_500}, world.admin
    )
    assert run(
        world, "compute_sizing", {"entry": 95_000, "stop": 93_500, "equity": 5000}, world.admin
    )


def _with_candles(world: World, n: int, *, spikes: tuple[int, ...] = ()) -> None:
    candles = MemoryCandleStore()
    rows = [(i + 1.0, i + 2.0, i + 0.5, i + 1.5, 1.0) for i in range(n)]
    with candles.session() as s:
        s.upsert(
            BINANCE.id,
            Timeframe.H1,
            minute_bars(NOW - n * timedelta(hours=1), rows, spikes=spikes, tf=Timeframe.H1),
        )
    world.data = replace(world.data, market=candles)


def candles(world: World, **args: Any) -> Any:
    return run(world, "get_candles", {"instrument": KEY, "timeframe": "1h", **args})


def test_candles_without_a_range_are_the_latest(world: World) -> None:
    _with_candles(world, 1000)
    got = candles(world)
    assert (got["bars"], got["bars_per_row"], len(got["rows"])) == (300, 1, 300)
    assert got["rows"][-1][1] == 1000.0
    assert got["truncated"] is False


def test_candles_are_merged_from_the_newest(world: World) -> None:
    _with_candles(world, 1000)
    got = candles(world, range={"start": iso(NOW - timedelta(hours=1000))})
    assert (got["bars"], got["bars_per_row"], len(got["rows"])) == (1000, 4, 250)
    newest = got["rows"][-1]
    assert newest[1:] == [997.0, 1001.0, 996.5, 1000.5, 4.0]
    assert got["rows"][0][5] == 4.0


def test_only_the_oldest_row_is_short(world: World) -> None:
    _with_candles(world, 10)
    world.data.analysis.overrides = {"copilot": {"max_candles_per_tool_call": 3}}  # type: ignore[attr-defined]
    got = candles(world, range={"start": "2000-01-01"})
    assert got["bars_per_row"] == 4
    assert [r[5] for r in got["rows"]] == [2.0, 4.0, 4.0]
    # o, h, l, c of the short oldest row
    assert got["rows"][0][1:5] == [1.0, 3.0, 0.5, 2.5]


def test_spikes_are_left_out(world: World) -> None:
    _with_candles(world, 5, spikes=(2,))
    got = candles(world, range={"start": "2000-01-01"})
    assert (got["bars"], got["spikes_excluded"]) == (4, 1)
    assert 3.0 not in [r[1] for r in got["rows"]]


def test_a_long_range_is_truncated(world: World) -> None:
    _with_candles(world, 5100)
    got = candles(world, range={"start": "2000-01-01"})
    assert got["truncated"] is True
    assert got["bars"] == 5000
    assert "5000" in got["note"]


def test_range_dates(world: World) -> None:
    _with_candles(world, 48)
    day = (NOW - timedelta(days=1)).strftime("%Y-%m-%d")
    got = candles(world, range={"start": day, "end": iso(NOW)})
    assert got["rows"][0][0] == f"{day}T00:00:00Z"
    assert "start must be before end" in error(
        world,
        "get_candles",
        {"instrument": KEY, "timeframe": "1h", "range": {"start": day, "end": day}},
    )
    assert error(
        world,
        "get_candles",
        {"instrument": KEY, "timeframe": "1h", "range": {"start": "soon"}},
    ).startswith("Invalid input")


def test_floats_are_rounded_and_big_results_refused(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert tools._round({"a": [0.1 + 0.2, 1, True]}) == {"a": [0.3, 1, True]}
    monkeypatch.setattr(tools, "MAX_RESULT_CHARS", 10)
    assert "too large" in error(world, "list_plans", {})


def test_the_turn_budget(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    size = len(world.toolbox().run("list_plans", {}).content)
    monkeypatch.setattr(tools, "MAX_TURN_RESULT_CHARS", size * 2 + 10)
    box = world.toolbox()
    assert [box.run("list_plans", {}).is_error for _ in range(2)] == [False, False]
    for _ in range(2):
        out = box.run("list_plans", {})
        assert out.is_error
        assert "budget" in out.content


def test_the_prompt_says_how_to_word_a_calibrated_figure() -> None:
    said = next(line for line in SYSTEM_PROMPT.splitlines() if "`calibrated`" in line)
    assert "when present" in said
    assert "calibrated probability, always with its sample_size in the same sentence" in said
    assert "name no confidence level" in said
    assert "Without that field, say relative likelihood." in said
    assert 'Say "relative likelihood" for uncalibrated confidence' in SYSTEM_PROMPT


@pytest.mark.parametrize("level", [0.0, -26_820.57])
def test_an_invalidation_at_or_below_zero_is_no_number(world: World, level: float) -> None:
    store = world.data.scenarios
    assert isinstance(store, MemoryScenarioStore)
    sid = "btc-1d-000001"
    for key, s in list(store.snapshots.items()):
        if s.id == sid:
            moved = replace(s.invalidation, price=level)
            store.snapshots[key] = replace(s, invalidation=moved)

    one = run(world, "get_scenario", {"id": sid})
    listed = run(world, "list_scenarios", {"instrument": KEY, "timeframe": "1d"})
    summary = run(world, "get_analysis_summary", {"instrument": KEY})
    shown = [one["scenario"], *one["history"], listed["scenarios"][0]]
    shown += [s for t in summary["timeframes"] for s in t["scenarios"] if s["scenario_id"] == sid]
    assert len(shown) >= 4
    for scenario in shown:
        inv = scenario["invalidation"]
        assert inv["level"] == "no level above zero: price cannot break this count"
        assert set(inv) == {"rule", "trigger", "level"}
    assert sid not in {lv["scenario_id"] for lv in summary["invalidations"]}
    assert listed["scenarios"][1]["invalidation"]["price"] > 0


def test_a_late_market_says_so_in_every_market_tool(world: World) -> None:
    market = world.data.market
    assert isinstance(market, MemoryCandleStore)
    calls = [
        ("get_analysis_summary", {"instrument": "BTC@cme-continuous"}),
        ("list_gaps", {"instrument": "BTC@cme-continuous"}),
        ("get_gap_stats", {"instrument": "BTC@cme-continuous"}),
        ("get_candles", {"instrument": "BTC@cme-continuous", "timeframe": "1m"}),
    ]
    for name, args in calls:
        assert "data_delay" not in run(world, name, args)
    market.record_bar(CME_BTC.id, NOW, timedelta(minutes=15), NOW, timedelta(hours=8))
    for name, args in calls:
        got = run(world, name, args)
        assert got["data_delay"].startswith("about 8 h late")
        pool = NumberPool()
        pool.add_json(got)
        assert check("CME data is about 8 hours late", pool) == []
    assert "data_delay" not in run(world, "list_gaps", {"instrument": KEY})


def test_cme_gaps_in_another_markets_result_say_how_late_the_cme_feed_is(world: World) -> None:
    calls = [
        ("get_analysis_summary", {"instrument": KEY}),
        ("get_scenario", {"id": world.ids["scenario"]}),
        ("list_scenarios", {"instrument": KEY, "timeframe": "1d"}),
    ]
    plan_id = world.ids["trader_armed"]
    stored = world.plans.plans[plan_id]
    target = replace(
        stored.draft.targets[0], confluence=("CME gap fill target, 2025-03-03 (gap 4512)",)
    )
    world.plans.plans[plan_id] = replace(stored, draft=replace(stored.draft, targets=(target,)))
    calls += [("get_trade_plan", {"id": plan_id}), ("list_plans", {})]
    for name, args in calls:
        assert "cme_data_delay" not in run(world, name, args), name
    market = world.data.market
    assert isinstance(market, MemoryCandleStore)
    market.record_bar(CME_BTC.id, NOW, timedelta(minutes=15), NOW, timedelta(hours=8))
    for name, args in calls:
        got = run(world, name, args)
        assert got["cme_data_delay"].startswith("about 8 h late"), name
        assert "data_delay" not in got
        said = next(t for t in TOOL_PARAMS if t["name"] == name)["description"]
        assert "cme_data_delay" in said
    # A spot series' own gaps are not CME's, and a result without a CME gap says nothing.
    assert "cme_data_delay" not in run(world, "list_gaps", {"instrument": KEY})
    other = run(world, "list_scenarios", {"instrument": KEY, "timeframe": "15m"})
    assert "cme_data_delay" not in other


# The Bybit account --------------------------------------------------------------------------------


def test_the_account_summary(world: World) -> None:
    connect_account(world, read_at=NOW - timedelta(minutes=3))
    out = run(world, "get_account_summary", {})
    assert set(out) == {
        "connected",
        "status",
        "old",
        "last_sync_at",
        "last_sync_age",
        "equity",
        "margin_mode",
        "fees",
        "positions",
        "portfolio",
    }
    assert (out["connected"], out["status"], out["old"], out["last_sync_age"]) == (
        True,
        "ok",
        False,
        "3 minutes",
    )
    assert out["equity"] == {
        "in_use": "manual",
        "in_use_usd": 10_000.0,
        "problem": None,
        "bybit_usd": 20_000.0,
        "manual_usd": 10_000.0,
        "bybit_age": "3 minutes",
    }
    assert out["fees"] == {"maker_pct": 0.0002, "taker_pct": 0.00055, "in_use_pct": 0.00055}
    btc, eth, sol = out["positions"]
    assert (btc["symbol"], btc["stop"], btc["stop_covers_all"], btc["risk_basis"]) == (
        "BTCUSDT",
        93_000.0,
        True,
        "stop",
    )
    assert btc["risk_usd"] == pytest.approx(212.2)
    assert (eth["risk_basis"], sol["margin_usd"]) == ("liquidation", 150.0)
    # Armed: the trader's one plan counts by its own risk, beside the positions.
    assert out["portfolio"]["positions_risk_usd"] == pytest.approx(1_071.825)
    assert out["portfolio"]["total_risk_usd"] == pytest.approx(
        out["portfolio"]["plans_risk_usd"] + 1_071.825
    )
    text = json.dumps(out)
    for hidden in ("my secret label", "read_only", "ip_bound", "key_", "account_id", "coins"):
        assert hidden not in text, hidden


def test_the_account_summary_when_old_or_without_a_limit(world: World) -> None:
    connect_account(
        world,
        read_at=NOW - timedelta(hours=2),
        positions=worked_positions(NOW, eth_auto_add=True),
    )
    out = run(world, "get_account_summary", {})
    assert (out["old"], out["last_sync_age"], out["equity"]["bybit_age"]) == (
        True,
        "2 hours",
        "2 hours",
    )
    assert out["positions"][1]["risk_usd"] is None
    assert (out["portfolio"]["unlimited"], out["portfolio"]["total_risk_usd"]) == (True, None)
    assert "Positions as read on" in out["portfolio"]["warning"]


def test_the_account_summary_without_a_connection(world: World) -> None:
    out = run(world, "get_account_summary", {})
    assert out == {
        "connected": False,
        "equity": {
            "in_use": "manual",
            "in_use_usd": 10_000.0,
            "problem": None,
            "manual_usd": 10_000.0,
        },
        "note": "No Bybit account is connected.",
    }


def test_the_account_summary_is_the_askers_only(world: World) -> None:
    connect_account(world)
    admin = run(world, "get_account_summary", {}, world.admin)
    assert admin["connected"] is False


@pytest.mark.parametrize(
    ("answer", "passes"),
    [
        ("The taker fee is 0.055%.", True),
        ("Leverage is 10x and the position risks $212.20 on 0.1 BTC.", True),
        ("Your open positions risk $1,071.83, 6.4% of equity.", False),
        ("The position risks $500.", False),
    ],
)
def test_the_accounts_figures_support_numbers(world: World, answer: str, passes: bool) -> None:
    connect_account(world, positions=[replace(worked_positions(NOW)[0], leverage=Decimal(10))])
    pool = NumberPool()
    pool.add_json(run(world, "get_account_summary", {}))
    assert (check(answer, pool) == []) is passes, check(answer, pool)


def test_the_prompt_says_what_the_copilot_must_never_say_about_the_account() -> None:
    assert "Never tell the user to open, close, add to or reduce a position" in SYSTEM_PROMPT
    assert "say so and estimate nothing" in SYSTEM_PROMPT


def test_sizing_and_plans_use_the_askers_account(world: World) -> None:
    connect_account(world)
    sized = run(world, "compute_sizing", {"entry": 95_000, "stop": 93_500})
    assert sized["equity_usd"] == 10_000.0  # the member's own figure, as chosen
    # The account's taker fee, not the default.
    without = sized["fees_and_slippage_usd"] / sized["qty"]
    connect_account(world, taker="0.002")
    dearer = run(world, "compute_sizing", {"entry": 95_000, "stop": 93_500})
    assert dearer["fees_and_slippage_usd"] / dearer["qty"] > 2 * without
    connect_account(world, mode=MarginMode.CROSS)
    codes = [w["code"] for p in run(world, "list_plans", {})["plans"] for w in p["warnings"]]
    assert "account_not_isolated" in codes
