"""The agent loop, with a fake model over the in-memory world."""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest

from swellchart.copilot.agent import (
    HISTORY_CHARS,
    MAX_REPLY_CHARS,
    Copilot,
    TurnInput,
    TurnResult,
)
from swellchart.copilot.model import (
    ModelRequest,
    ModelUnavailableError,
    TurnDeadlineError,
    Usage,
)
from swellchart.copilot.prompt import (
    BUDGET_NOTE,
    INCOMPLETE_TEXT,
    NOTE_STRIPPED,
    REFUSED_TEXT,
    Topic,
    TurnContext,
)
from swellchart.copilot.store import Role
from swellchart.settings import CopilotSettings
from tests.copilot_fakes import (
    NOW,
    FakeModel,
    Reply,
    World,
    copilot_world,
    text_reply,
    tool_reply,
)
from tests.data_fakes import BINANCE

CONTEXT = TurnContext(NOW, [BINANCE.key], [BINANCE.key], "BTCUSDT@bybit-perp")
LIST = ("list_scenarios", {"instrument": BINANCE.key, "timeframe": "1d"})


@pytest.fixture
def world() -> World:
    return copilot_world()


def turn(
    world: World,
    replies: Sequence[Reply],
    question: str = "What is the daily count?",
    history: Sequence[tuple[Role, str]] = (),
    context: TurnContext = CONTEXT,
    **kw: Any,
) -> tuple[TurnResult, FakeModel]:
    model = FakeModel(replies)
    copilot = Copilot(model, world.toolbox(), CopilotSettings(), **kw)
    return copilot.run_turn(TurnInput(question, history, context)), model


def last_text(request: ModelRequest) -> str:
    return str(request.messages[-1]["content"][-1]["text"])


def test_an_answer_without_numbers(world: World) -> None:
    result, model = turn(world, [text_reply("The count is impulsive.")])
    assert (result.status, result.number_check.status, result.calls) == ("answered", "passed", 1)
    assert result.tool_calls == ()
    request = model.requests[0]
    assert request.tool_choice == "auto"
    assert request.effort == "medium"


def test_a_tool_round_then_a_quote(world: World) -> None:
    result, _ = turn(world, [tool_reply(LIST), text_reply("Targets 102,300 and 102,900.")])
    assert result.number_check.status == "passed"
    assert [(c.name, c.ok) for c in result.tool_calls] == [("list_scenarios", True)]
    assert result.calls == 2
    assert result.usage == Usage(20, 10)


def test_two_calls_in_one_reply_get_one_message(world: World) -> None:
    summary = ("get_analysis_summary", {"instrument": BINANCE.key})
    _, model = turn(world, [tool_reply(LIST, summary), text_reply("Fine.")])
    message = model.requests[1].messages[-1]
    assert message["role"] == "user"
    assert [b["type"] for b in message["content"]] == ["tool_result", "tool_result"]
    assert [b["tool_use_id"] for b in message["content"]] == ["toolu_0_0", "toolu_0_1"]


def test_the_turn_is_append_only(world: World) -> None:
    replies = [
        tool_reply(LIST, n=1),
        tool_reply(LIST, n=2),
        text_reply("95,300", n=3),
        text_reply("Fine.", n=4),
    ]
    _, model = turn(world, replies)
    requests = model.requests
    for before, after in itertools.pairwise(requests):
        assert list(after.messages[: len(before.messages)]) == list(before.messages)
        assert (after.system, after.tools) == (before.system, before.tools)
    thinking = requests[2].messages[-2]["content"][0]
    assert thinking == {"type": "thinking", "thinking": "…", "signature": "sig-2"}
    assert requests[1].messages[-2]["content"] == replies[0].content


def test_the_tool_budget(world: World) -> None:
    replies: list[Reply] = [tool_reply(LIST, n=i) for i in range(8)]
    result, model = turn(world, [*replies, text_reply("Done.")])
    assert [r.tool_choice for r in model.requests] == ["auto"] * 8 + ["none"]
    content = model.requests[8].messages[-1]["content"]
    assert [b["type"] for b in content] == ["tool_result", "text"]
    assert content[-1]["text"] == BUDGET_NOTE
    assert (result.status, result.calls) == ("answered", 9)


def test_a_model_that_keeps_calling_tools_is_stopped(world: World) -> None:
    replies: list[Reply] = [tool_reply(LIST, n=i) for i in range(9)]
    result, _ = turn(world, replies)
    assert (result.status, result.text, result.number_check.status) == (
        "incomplete",
        INCOMPLETE_TEXT,
        "skipped",
    )


def test_a_bad_number_is_regenerated(world: World) -> None:
    result, model = turn(world, [text_reply("It is 95,300."), text_reply("No level to give.")])
    assert result.number_check.status == "regenerated"
    assert result.number_check.first_failures == ("95,300",)
    assert '"95,300"' in last_text(model.requests[1])
    assert result.text == "No level to give."


def test_two_bad_answers_are_stripped(world: World) -> None:
    result, model = turn(world, [text_reply("It is 95,300."), text_reply("Or 95,200.")])
    assert result.status == "answered"
    assert result.number_check.status == "stripped"
    assert result.number_check.removed == ("95,200",)
    assert result.number_check.note == NOTE_STRIPPED
    assert result.text == "Or [removed]."
    assert len(model.requests) == 2


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_no_regeneration_near_the_deadline(world: World) -> None:
    clock = Clock()

    def slow(_: ModelRequest) -> Any:
        clock.now = 130.0
        return text_reply("It is 95,300.")

    result, model = turn(world, [slow], clock=clock)
    assert result.number_check.status == "stripped"
    assert len(model.requests) == 1


def test_no_call_near_the_deadline(world: World) -> None:
    clock = Clock()

    def slow(_: ModelRequest) -> Any:
        clock.now = 140.0
        return tool_reply(LIST)

    result, model = turn(world, [slow], clock=clock)
    assert result.status == "incomplete"
    assert len(model.requests) == 1


def test_a_refusal(world: World) -> None:
    result, _ = turn(world, [text_reply("", stop="refusal")])
    assert (result.status, result.text) == ("refused", REFUSED_TEXT)
    assert result.number_check.status == "skipped"


@pytest.mark.parametrize(
    "reply",
    [
        text_reply("Half an", stop="max_tokens"),
        text_reply("Half an", stop="model_context_window_exceeded"),
        text_reply("Half an", stop="pause_turn"),
        text_reply("  "),
        TurnDeadlineError(),
    ],
)
def test_incomplete(world: World, reply: Reply) -> None:
    result, _ = turn(world, [reply])
    assert (result.status, result.text) == ("incomplete", INCOMPLETE_TEXT)


def test_a_failure_carries_what_was_spent(world: World) -> None:
    with pytest.raises(ModelUnavailableError) as raised:
        turn(world, [tool_reply(LIST), ModelUnavailableError(503, "down")])
    assert (raised.value.status_code, raised.value.message) == (503, "down")
    assert raised.value.usage == Usage(10, 5)


def test_usage_and_model(world: World) -> None:
    final = replace(text_reply("Fine."), model="claude-opus-5", usage=Usage(1, 2, 3, 4))
    result, _ = turn(world, [tool_reply(LIST), final])
    assert result.usage == Usage(11, 7, 3, 4)
    assert result.model == "claude-opus-5"


def test_history_is_the_last_ten_turns_as_text(world: World) -> None:
    history: list[tuple[Role, str]] = []
    for i in range(12):
        history += [("user", f"q{i}"), ("assistant", f"a{i}")]
    _, model = turn(world, [text_reply("Fine.")], history=history)
    messages = model.requests[0].messages
    assert len(messages) == 21  # 20 earlier messages and the question
    assert messages[0] == {"role": "user", "content": [{"type": "text", "text": "q2"}]}


def test_long_history_is_trimmed_in_pairs(world: World) -> None:
    big = "x" * (HISTORY_CHARS // 4)
    history: list[tuple[Role, str]] = [("assistant", "orphan")]
    for i in range(4):
        history += [("user", f"{i}{big}"), ("assistant", big)]
    _, model = turn(world, [text_reply("Fine.")], history=history)
    messages = model.requests[0].messages
    assert messages[0]["role"] == "user"
    assert messages[0]["content"][0]["text"].startswith("3")
    assert len(messages) == 3  # the newest pair and the question


def test_the_current_message_has_the_context(world: World) -> None:
    context = replace(CONTEXT, topic=Topic("scenario", "btc-1d-000001"))
    _, model = turn(world, [text_reply("Fine.")], context=context)
    block, question = model.requests[0].messages[0]["content"]
    assert block["text"].startswith("<context>\nNow: ")
    assert "scenario btc-1d-000001" in block["text"]
    assert question["text"] == "What is the daily count?"


def test_the_questions_numbers_may_be_repeated(world: World) -> None:
    result, _ = turn(
        world, [text_reply("Below 90,000 is another case.")], question="And below 90,000?"
    )
    assert result.number_check.status == "passed"


def test_failed_tool_results_support_nothing(world: World) -> None:
    missing = ("get_scenario", {"id": "95,300"})
    result, _ = turn(world, [tool_reply(missing), text_reply("95,300"), text_reply("95,300")])
    assert result.tool_calls[0].ok is False
    assert result.number_check.status == "stripped"


def test_a_very_long_answer_is_cut(world: World) -> None:
    result, _ = turn(world, [text_reply("word " * 10_000)])
    assert len(result.text) == MAX_REPLY_CHARS


def test_a_nul_character_is_dropped(world: World) -> None:
    result, _ = turn(world, [text_reply("Fine\x00.")])
    assert result.text == "Fine."
