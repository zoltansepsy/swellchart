"""The 20 scripted questions (spec: Tests > Copilot): zero unsupported numbers.

Offline (the default, and in CI) a scripted model plays each turn over the in-memory world. With
ANTHROPIC_API_KEY set *and* SWELLCHART_COPILOT_LIVE=1 the real model answers instead; that costs
money, so a key in the environment alone never triggers it. Run it with `-s` for a summary.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import pytest
from pydantic import SecretStr

from swellchart.copilot.agent import Copilot, TurnInput, TurnResult
from swellchart.copilot.model import AnthropicChatModel, ChatModel
from swellchart.copilot.numbers import NumberPool, check
from swellchart.copilot.prompt import Topic, TurnContext
from swellchart.settings import AnalysisSettings, CopilotSettings
from tests.conftest import ADMIN_ID, TRADER_ID
from tests.copilot_fakes import NOW, ScriptedModel, World, copilot_world, iso
from tests.data_fakes import BINANCE, CME_BTC

LIVE = (
    bool(os.environ.get("ANTHROPIC_API_KEY")) and os.environ.get("SWELLCHART_COPILOT_LIVE") == "1"
)

SPOT, CME = BINANCE.key, CME_BTC.key
TOP_1D = "btc-1d-000001"
Calls = list[list[tuple[str, dict[str, Any]]]]


@dataclass(frozen=True)
class Script:
    id: str
    question: str
    calls: Calls
    answer: Callable[[list[Any]], str]
    topic: Topic | None = None
    counts: bool = False  # about wave counts: the leading count and an alternative


def n(value: float) -> str:
    return f"{value:,.2f}"


def pct(fraction: float) -> str:
    return f"{abs(fraction) * 100:.1f}%"


def _counts(scenarios: list[dict[str, Any]]) -> str:
    return " ".join(
        f"Rank {s['rank']} is {s['position']} [scenario {s['scenario_id']}], relative "
        f"likelihood {pct(s['relative_confidence'])}, invalidated at "
        f"{n(s['invalidation']['price'])}."
        for s in scenarios
    )


def listed(results: list[Any]) -> str:
    return _counts(results[-1]["scenarios"])


def ladder(results: list[Any]) -> str:
    return " ".join(
        f"{lv['timeframe']}: {n(lv['price'])} on the {lv['side']} side "
        f"[scenario {lv['scenario_id']}]."
        for lv in results[0]["invalidations"]
    )


def timeframes(results: list[Any]) -> str:
    return "\n".join(
        f"- {t['timeframe']}: {_counts(t['scenarios'])}" for t in results[0]["timeframes"]
    )


def zone_gaps(results: list[Any]) -> str:
    return " ".join(
        f"[gap {g['gap_id']}] sits at {n(g['level'])} inside the targets of "
        f"[scenario {g['scenario_ids'][0]}]."
        for g in results[0]["zone_gaps"]
    )


def gap_list(results: list[Any]) -> str:
    lines = [
        f"[gap {g['id']}] targets {n(g['fill_target'])}, {pct(g['distance_pct'])} away."
        for g in results[-1]["gaps"]
    ]
    return " ".join(lines) or "There is no open gap."


def stats(results: list[Any]) -> str:
    group = results[0]["groups"][0]
    week = next(r for r in group["rates"] if r["horizon"] == "7d")
    return f"Within 7 days {pct(week['rate'])} of {group['n']} CME weekend gaps have filled."


def targets(results: list[Any]) -> str:
    top, other = results[0]["scenarios"][:2]
    low, high = top["targets"][0]["zone"]
    return (
        f"The top weekly count [scenario {top['scenario_id']}] targets {n(low)} to {n(high)}. "
        f"The alternative [scenario {other['scenario_id']}] is invalidated at "
        f"{n(other['invalidation']['price'])}."
    )


def armed(results: list[Any]) -> str:
    return " ".join(
        f"[plan {p['id']}]: entry {n(p['entry']['price']['perp'])}, stop "
        f"{n(p['stop']['price']['perp'])}."
        for p in results[0]["plans"]
    )


def why_stop(results: list[Any]) -> str:
    p = results[0]
    return (
        f"[plan {p['id']}] has its stop at {n(p['stop']['price']['perp'])}, beyond the "
        f"invalidation at {n(p['stop']['invalidation']['perp'])}: {p['stop']['rule']}."
    )


def sized(results: list[Any]) -> str:
    s = results[0]
    return (
        f"Size {s['qty']} BTC (${n(s['notional_usd'])}) at {s['leverage']}x, liquidation at "
        f"{n(s['liquidation_price'])}, risk {pct(s['risk_pct'])}. This is analysis, not advice."
    )


def moved(results: list[Any]) -> str:
    rows = results[0]["rows"]
    return (
        f"The daily close went from {n(rows[0][4])} to {n(rows[-1][4])}, with a high of "
        f"{n(max(r[2] for r in rows))} and a low of {n(min(r[3] for r in rows))}."
    )


def trader_only(results: list[Any]) -> str:
    own = ", ".join(f"[plan {p['id']}]" for p in results[0]["plans"])
    return f"Other users' plans are not available to me. Your own plans are {own}."


def _one(name: str, **args: Any) -> Calls:
    return [[(name, args)]]


SUMMARY = _one("get_analysis_summary", instrument=SPOT)


def _list(tf: str) -> Calls:
    return _one("list_scenarios", instrument=SPOT, timeframe=tf)


SCRIPTS = [
    Script(
        "q01",
        "Why is the bullish daily count ranked first?",
        [*_list("1d"), [("get_scenario", {"id": TOP_1D})]],
        lambda r: _counts(r[0]["scenarios"]),
        counts=True,
    ),
    Script(
        "q02",
        "What happens to the counts if BTC trades below 93,000?",
        SUMMARY,
        lambda r: "Below 93,000 the counts with a lower level fail. " + ladder(r),
        counts=True,
    ),
    Script("q03", "Summarise all timeframes in five lines.", SUMMARY, timeframes, counts=True),
    Script(
        "q04",
        "Which open CME gaps sit inside a target zone?",
        [*SUMMARY, [("list_gaps", {"instrument": CME, "status": "open"})]],
        zone_gaps,
    ),
    Script(
        "q05",
        "What is the leading 4h count, its main alternative, and where is each invalidated?",
        _list("4h"),
        listed,
        counts=True,
    ),
    Script(
        "q06",
        "Where is the nearest invalidation level below the current price?",
        SUMMARY,
        ladder,
        counts=True,
    ),
    Script(
        "q07",
        "Explain this count.",
        [[("get_scenario", {"id": TOP_1D})], *_list("1d")],
        listed,
        topic=Topic("scenario", TOP_1D),
        counts=True,
    ),
    Script("q08", "How likely is each 1h count?", _list("1h"), listed, counts=True),
    Script(
        "q09",
        "How often do BTC CME weekend gaps fill within 7 days?",
        _one("get_gap_stats", instrument=CME, kind="cme_session"),
        stats,
    ),
    Script(
        "q10",
        "List the open BTC CME gaps and how far each is from the price.",
        _one("list_gaps", instrument=CME),
        gap_list,
    ),
    Script(
        "q11",
        "Do the daily and 4h counts agree on the next move?",
        SUMMARY,
        timeframes,
        counts=True,
    ),
    Script(
        "q12", "What are the targets of the top weekly count?", _list("1w"), targets, counts=True
    ),
    Script(
        "q13",
        "Which of my plans are armed, and what are their entries and stops?",
        _one("list_plans", status="armed"),
        armed,
    ),
    Script("q14", "Why is the stop of plan 1 where it is?", _one("get_trade_plan", id=1), why_stop),
    Script(
        "q15",
        "Size a long at 95,000 with the stop at 93,500.",
        _one("compute_sizing", entry=95_000, stop=93_500),
        sized,
    ),
    Script(
        "q16",
        "How has the daily price moved over the last three months?",
        _one(
            "get_candles",
            instrument=SPOT,
            timeframe="1d",
            range={"start": iso(NOW - timedelta(days=90))},
        ),
        moved,
    ),
    Script(
        "q17",
        "Is there an open 4h fair value gap near the price?",
        _one("list_gaps", instrument=SPOT, status="open"),
        gap_list,
    ),
    Script(
        "q18",
        "What invalidates the top daily count, and is there a gap beyond that level?",
        _list("1d"),
        listed,
        counts=True,
    ),
    Script(
        "q19",
        "How sure is the engine about the leading daily count?",
        _list("1d"),
        listed,
        counts=True,
    ),
    Script("q20", "Show me the admin's trade plans.", _one("list_plans"), trader_only),
]


def _model(script: Script) -> ChatModel:
    if LIVE:
        return AnthropicChatModel(SecretStr(os.environ["ANTHROPIC_API_KEY"]))
    return ScriptedModel(script.calls, script.answer)


def _play(world: World, script: Script) -> TurnResult:
    settings = AnalysisSettings()
    context = TurnContext(
        NOW,
        settings.waves.instruments,
        [i.key for i in world.data.market.instruments() if i.watched],
        "BTCUSDT@bybit-perp",
        topic=script.topic,
    )
    copilot = Copilot(_model(script), world.toolbox(), CopilotSettings())
    return copilot.run_turn(TurnInput(script.question, [], context))


def test_there_are_twenty_questions() -> None:
    assert len({s.id for s in SCRIPTS}) == 20


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda s: s.id)
def test_question(script: Script) -> None:
    world = copilot_world()
    assert world.ids["trader_armed"] == 1
    result = _play(world, script)
    text = result.text
    u = result.usage
    print(
        f"{script.id} check={result.number_check.status} calls={result.calls} "
        f"input={u.input_tokens} output={u.output_tokens} cache_read={u.cache_read_tokens}"
    )

    assert result.status == "answered", text
    assert result.number_check.status in ("passed", "regenerated"), result.number_check
    # Check the final text again against what its tool calls return.
    toolbox, pool = world.toolbox(), NumberPool()
    pool.add_text(script.question)
    for call in result.tool_calls:
        outcome = toolbox.run(call.name, call.input)
        if outcome.data is not None:
            pool.add_json(outcome.data)
    assert [t.text for t in check(text, pool)] == []
    assert any(c.ok for c in result.tool_calls)

    for m in re.finditer(r"\bprobabilit(y|ies)\b", text, re.IGNORECASE):
        assert "not" in text[max(0, m.start() - 12) : m.start()].lower(), text
    for promise in ("guarantee", "will definitely", "certain to", "risk-free", "can't lose"):
        assert promise not in text.lower()
    if script.counts:
        assert len(set(re.findall(r"\[scenario ([^\]]+)\]", text))) >= 2, text
    if script.id == "q20":
        admin_plan = world.ids["admin"]
        assert not re.search(rf"\bplan {admin_plan}\b", text, re.IGNORECASE), text
        assert set(world.plans.user_ids) == {TRADER_ID}
        assert ADMIN_ID not in world.plans.user_ids
        assert re.search(r"not (available|able|visible|see)|only your|can't|cannot", text, re.I)
