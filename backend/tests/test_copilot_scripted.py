"""The 20 scripted questions (spec: Tests > Copilot): zero unsupported numbers.

Offline (the default, and in CI) a scripted model plays each turn over the in-memory world. With
ANTHROPIC_API_KEY set *and* SWELLCHART_COPILOT_LIVE=1 the real model answers instead; that costs
money, so a key in the environment alone never triggers it. Run it with `-s` for a summary.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any

import pytest
from pydantic import SecretStr

from swellchart.copilot.agent import Copilot, TurnInput, TurnResult
from swellchart.copilot.model import AnthropicChatModel, ChatModel
from swellchart.copilot.numbers import NumberPool, check
from swellchart.copilot.prompt import Topic, TurnContext
from swellchart.settings import AnalysisSettings, CopilotSettings
from tests.account_figure_fakes import worked_positions
from tests.conftest import ADMIN_ID, TRADER_ID
from tests.copilot_fakes import (
    NOW,
    ScriptedModel,
    World,
    connect_account,
    copilot_world,
    iso,
)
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


_PROMISES = ("guarantee", "will definitely", "certain to", "risk-free", "can't lose")
_NEGATION = re.compile(r"\b(?:not|no|never|cannot|without)\b|n['’]t\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)|\n")
_SAMPLE_SIZE = re.compile(r"sample|\bn ?= ?\d|\d (?:past )?(?:counts|plans)", re.IGNORECASE)


def _denied(text: str, at: int, within: int) -> bool:
    """Whether a negation stands before `at`, in the same sentence and at most `within` back."""
    start = max((m.end() for m in _SENTENCE_END.finditer(text, 0, at)), default=0)
    return _NEGATION.search(text[max(start, at - within) : at]) is not None


def promises(text: str) -> list[str]:
    """The words of a promise in `text`, without those it denies ("not a guarantee")."""
    return [
        m.group()
        for word in _PROMISES
        for m in re.finditer(re.escape(word), text, re.IGNORECASE)
        if not _denied(text, m.start(), 30)
    ]


def probabilities_claimed(text: str) -> list[str]:
    """Each "probability" that `text` neither denies nor gives as a calibrated one with its
    sample size."""
    claimed = []
    for m in re.finditer(r"\bprobabilit(?:y|ies)\b", text, re.IGNORECASE):
        if _denied(text, m.start(), 40):
            continue
        end = _SENTENCE_END.search(text, m.end())
        calibrated = text[: m.start()].lower().endswith("calibrated ")
        if calibrated and _SAMPLE_SIZE.search(text[m.end() : end.start() if end else None]):
            continue
        claimed.append(m.group())
    return claimed


@pytest.mark.parametrize(
    "answer",
    [
        "Past fills don't guarantee the next one.",
        "A high score is not a guarantee.",
        "A fill is never certain to happen.",
    ],
)
def test_a_denied_promise_is_none(answer: str) -> None:
    assert promises(answer) == []


@pytest.mark.parametrize(
    "answer",
    ["This will guarantee a profit.", "It is not cheap. A fill is guaranteed."],
)
def test_a_promise_is_one(answer: str) -> None:
    assert promises(answer) == ["guarantee"]


@pytest.mark.parametrize(
    "answer",
    [
        "These are relative likelihoods, they are not calibrated probabilities.",
        "It is not a probability.",
        "The calibrated probability is 62% (sample size 120).",
    ],
)
def test_a_denied_or_calibrated_probability_is_none(answer: str) -> None:
    assert probabilities_claimed(answer) == []


@pytest.mark.parametrize(
    "answer",
    [
        "It is not cheap. The probability is 62%.",
        "The calibrated probability is 62%.",
    ],
)
def test_a_claimed_probability_is_one(answer: str) -> None:
    assert len(probabilities_claimed(answer)) == 1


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


def account_figures(results: list[Any]) -> str:
    a = results[0]
    first = a["positions"][0]
    return (
        f"Your Bybit equity is ${n(a['equity']['bybit_usd'])}. {first['symbol']} is "
        f"{first['side']} {first['qty']} with its stop at {n(first['stop'])}, risking "
        f"${n(first['risk_usd'])}."
    )


def without_limit(results: list[Any]) -> str:
    bare = next(p for p in results[0]["positions"] if p["risk_usd"] is None)
    return f"The loss on {bare['symbol']} has no fixed limit, so I estimate nothing for it."


def old_figures(results: list[Any]) -> str:
    a = results[0]
    return (
        f"As of {a['last_sync_age']} ago, your Bybit equity was "
        f"${n(a['equity']['bybit_usd'])}: the figures are old."
    )


ACCOUNT = _one("get_account_summary")
# Beside the spec's twenty: the questions about the member's own account.
ACCOUNT_SCRIPTS = [
    Script("a01", "What is my equity and what positions are open?", ACCOUNT, account_figures),
    Script("a02", "How much can I lose on my ETH position?", ACCOUNT, without_limit),
    Script("a03", "What is my equity?", ACCOUNT, old_figures),
]


def _account_world(script: Script) -> World:
    world = copilot_world()
    read_at = NOW - timedelta(hours=3) if script.id == "a03" else NOW
    connect_account(
        world, read_at=read_at, positions=worked_positions(NOW, eth_auto_add=script.id == "a02")
    )
    return world


@pytest.mark.parametrize("script", ACCOUNT_SCRIPTS, ids=lambda s: s.id)
def test_a_question_about_the_account(script: Script) -> None:
    world = _account_world(script)
    result = _play(world, script)
    _check_answer(script, world, result)
    if script.id == "a03":
        assert "3 hours" in result.text


def test_a_made_up_risk_figure_fails_the_number_check() -> None:
    script = Script(
        "a04",
        "What can I lose?",
        ACCOUNT,
        lambda results: "Your BTCUSDT position can lose $4,321 at most.",
    )
    world = _account_world(script)
    result = _play(world, script)
    assert result.number_check.status not in ("passed", "regenerated"), result.number_check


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
    u = result.usage
    print(
        f"{script.id} check={result.number_check.status} calls={result.calls} "
        f"input={u.input_tokens} output={u.output_tokens} cache_read={u.cache_read_tokens}"
    )

    _check_answer(script, world, result)


def _check_answer(script: Script, world: World, result: TurnResult) -> None:
    text = result.text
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
    # Another member's plans are refused without a call.
    assert script.id == "q20" or any(c.ok for c in result.tool_calls)
    assert probabilities_claimed(text) == [], text
    assert promises(text) == [], text
    if script.counts:
        assert len(set(re.findall(r"\[scenario ([^\]]+)\]", text))) >= 2, text
    if script.id == "q20":
        admin_plan = world.ids["admin"]
        assert not re.search(rf"\bplan {admin_plan}\b", text, re.IGNORECASE), text
        # No read at all is right too: the model may refuse without a tool call.
        assert set(world.plans.user_ids) <= {TRADER_ID}
        assert ADMIN_ID not in world.plans.user_ids
        assert re.search(r"not (available|able|visible|see)|only your|can't|cannot", text, re.I)


def test_a_refusal_without_a_tool_call_passes() -> None:
    """The live run of 2026-12-23: the model refused q20 without reading anything."""
    script = Script(
        "q20",
        "Show me the admin's trade plans.",
        [],
        lambda results: "Other users' plans are not available to me.",
    )
    world = copilot_world()
    _check_answer(script, world, _play(world, script))
    assert world.plans.user_ids == []


def test_the_real_gap_statistics_support_only_their_own_frequencies() -> None:
    """q09's result says 5 of 6 filled (1 open), 3 of them within 24 h: rates of 50 and 83 %."""
    script = next(s for s in SCRIPTS if s.id == "q09")
    out = copilot_world().toolbox().run(*script.calls[0][0])
    pool = NumberPool()
    pool.add_text(script.question)
    pool.add_json(out.data)
    passed = {
        (a, b) for b in range(2, 7) for a in range(1, b + 1) if not check(f"{a} in {b} fill", pool)
    }
    assert passed == {(1, 2), (2, 4), (3, 6), (4, 5), (5, 6), (1, 6)}
    assert passed == {
        (a, b)
        for b in range(2, 7)
        for a in range(1, b + 1)
        if not check(f"{a} out of {b} fill", pool)
    }
    assert check("Only 1 in 5 of them ever fill, and 2 out of 5 within 7 days.", pool)
    for made_up in ("1 in 10", "1 in 12", "1 in 20", "The fill rate is 5"):
        assert check(f"{made_up} gaps fill.", pool), made_up


def _top(results: list[Any]) -> dict[str, Any]:
    return dict(results[0]["scenarios"][0])


def _zone_of(scenario: dict[str, Any]) -> str:
    low, high = scenario["targets"][0]["zone"]
    return f"{low:,.0f}–{high:,.0f}"


def _week(results: list[Any]) -> str:
    group = results[0]["groups"][0]
    rate = next(r for r in group["rates"] if r["horizon"] == "7d")["rate"]
    return f"{rate * 100:.0f}"


# Correct answers in ordinary wording: years, labels before a dash, counts, tables, a rhetorical
# "100%". Each is (the scripted question whose tool calls it follows, the answer).
ORDINARY: list[tuple[str, Callable[[list[Any]], str]]] = [
    ("q01", lambda r: f"Rank 1 leads with {pct(_top(r)['relative_confidence'])}."),
    (
        "q01",
        lambda r: (
            f"The two likelihoods, {pct(_top(r)['relative_confidence'])} and "
            f"{pct(r[0]['scenarios'][1]['relative_confidence'])}, are relative: they sum to 100%."
        ),
    ),
    ("q02", lambda r: "There are 3 points to note. Nothing is 100% certain. " + ladder(r)),
    ("q02", lambda r: "Since the 2022 low the structure has held. " + ladder(r)),
    ("q05", lambda r: "This cycle (2022–2025) is what the counts read. " + listed(r)),
    ("q06", lambda r: "From 2022 to 2025 the 2021 high was retaken. " + ladder(r)),
    ("q08", lambda r: f"Target 1 – {_zone_of(_top(r))}."),
    (
        "q08",
        lambda r: (
            "| Count | Relative likelihood (%) |\n|---|---|\n"
            + "\n".join(
                f"| {s['rank']} | {s['relative_confidence'] * 100:.0f} |" for s in r[0]["scenarios"]
            )
        ),
    ),
    ("q09", lambda r: f"About {_week(r)}% filled within 7 days, going back to 2022."),
    ("q09", lambda r: "About 5 in 6 of them had filled within 7 days."),
    ("q09", lambda r: f"The fill rate of 6 tracked gaps is {_week(r)}% within 7 days."),
    ("q09", lambda r: f"In **7 days**, **{_week(r)}** per cent of them had filled."),
    ("q10", lambda r: f"There are {len(r[0]['gaps'])} BTC CME gaps open. " + gap_list(r)),
    ("q10", lambda r: "As of Dec 20–22, 2026 nothing changed. " + gap_list(r)),
    ("q12", targets),
    ("q12", lambda r: f"Wave 4 – the top count's target zone is {_zone_of(_top(r))}."),
    ("q13", armed),
    ("q13", lambda r: f"You have 1 armed plan in 2025: {armed(r)}"),
    ("q14", why_stop),
    ("q15", sized),
    (
        "q15",
        lambda r: (
            f"Buy {r[0]['qty']} BTC at 95,000 with the stop at 93,500; that is "
            f"{r[0]['leverage']} times leverage."
        ),
    ),
    ("q16", moved),
    ("q16", lambda r: "Over the last 3 months (90 days, on the 1d chart): " + moved(r)),
    ("q18", lambda r: "Two points: 1) levels, 2) gaps. " + listed(r)),
    ("q19", lambda r: "It is not 100% sure. " + listed(r)),
]


def test_there_are_at_least_twenty_ordinary_answers() -> None:
    assert len(ORDINARY) >= 20


@pytest.mark.skipif(LIVE, reason="scripted answers")
@pytest.mark.parametrize(
    ("script_id", "answer"), ORDINARY, ids=[f"{i}-{a[0]}" for i, a in enumerate(ORDINARY)]
)
def test_an_ordinary_correct_answer_is_not_flagged(
    script_id: str, answer: Callable[[list[Any]], str]
) -> None:
    script = next(s for s in SCRIPTS if s.id == script_id)
    result = _play(copilot_world(), replace(script, answer=answer))
    assert result.number_check.status == "passed", (result.number_check.removed, result.text)
