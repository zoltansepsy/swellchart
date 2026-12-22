"""One copilot turn: the model calls tools until it answers, then the number check runs.

Within a turn the message list is append-only and the model's content goes back unchanged
(thinking blocks and their signatures included). Earlier turns are replayed as plain text.
Free of request state, so the worker can use it too.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from swellchart.copilot.model import (
    ChatModel,
    ModelRequest,
    ModelUnavailableError,
    TurnDeadlineError,
    Usage,
)
from swellchart.copilot.numbers import NumberPool, check, strip
from swellchart.copilot.prompt import (
    BUDGET_NOTE,
    INCOMPLETE_TEXT,
    NOTE_STRIPPED,
    REFUSED_TEXT,
    SYSTEM_PROMPT,
    TurnContext,
    context_block,
    regeneration_note,
)
from swellchart.copilot.store import Role, TurnStatus
from swellchart.copilot.tools import TOOL_PARAMS, ToolBox
from swellchart.settings import CopilotSettings

MAX_TOOL_ROUNDS = 8
MAX_CALLS = MAX_TOOL_ROUNDS + 2  # every call is a tool round or a final answer (at most two)
TURN_DEADLINE_S = 150.0
MIN_CALL_S = 15.0  # no model call with less left
REGEN_MIN_S = 30.0  # no regeneration with less left: strip instead
HISTORY_TURNS = 10
HISTORY_CHARS = 40_000
MAX_REPLY_CHARS = 20_000  # what a stored message can hold

CheckStatus = Literal["passed", "regenerated", "stripped", "skipped"]


@dataclass(frozen=True)
class TurnInput:
    question: str
    history: Sequence[tuple[Role, str]]  # earlier messages, oldest first
    context: TurnContext


@dataclass(frozen=True)
class NumberCheck:
    status: CheckStatus  # skipped: a fixed text, with no numbers to check
    removed: tuple[str, ...] = ()  # the texts replaced by [removed]
    note: str | None = None
    first_failures: tuple[str, ...] = ()  # what the first answer got wrong


@dataclass(frozen=True)
class ToolCallLog:
    name: str
    input: object
    ok: bool


@dataclass(frozen=True)
class TurnResult:
    status: TurnStatus
    text: str
    number_check: NumberCheck
    tool_calls: tuple[ToolCallLog, ...]
    usage: Usage
    model: str
    calls: int


def _text_message(role: Role, text: str) -> dict[str, Any]:
    return {"role": role, "content": [{"type": "text", "text": text}]}


def _history(history: Sequence[tuple[Role, str]]) -> list[dict[str, Any]]:
    """The newest turns as plain text, within the limits, starting with a user message."""
    kept = list(history)[-HISTORY_TURNS * 2 :]
    if kept and kept[0][0] == "assistant":
        del kept[0]
    while kept and sum(len(text) for _, text in kept) > HISTORY_CHARS:
        del kept[:2]
    return [_text_message(role, text) for role, text in kept]


class Copilot:
    def __init__(
        self,
        model: ChatModel,
        tools: ToolBox,
        settings: CopilotSettings,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._model = model
        self._tools = tools
        self._settings = settings
        self._clock = clock

    def run_turn(self, turn: TurnInput) -> TurnResult:
        deadline = self._clock() + TURN_DEADLINE_S
        messages = _history(turn.history)
        messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": context_block(turn.context)},
                    {"type": "text", "text": turn.question},
                ],
            }
        )
        pool = NumberPool()
        pool.add_text(turn.question)
        tool_rounds = calls = 0
        usage = Usage()
        log: list[ToolCallLog] = []
        first_failures: tuple[str, ...] = ()
        answered_by = self._settings.model

        def result(status: TurnStatus, text: str, checked: NumberCheck) -> TurnResult:
            return TurnResult(status, text, checked, tuple(log), usage, answered_by, calls)

        def unfinished(
            status: TurnStatus = "incomplete", text: str = INCOMPLETE_TEXT
        ) -> TurnResult:
            return result(status, text, NumberCheck("skipped"))

        while True:
            if calls >= MAX_CALLS or deadline - self._clock() < MIN_CALL_S:
                return unfinished()
            out_of_rounds = tool_rounds >= MAX_TOOL_ROUNDS
            try:
                reply = self._model.create(
                    ModelRequest(
                        model=self._settings.model,
                        effort=self._settings.effort,
                        system=SYSTEM_PROMPT,
                        tools=TOOL_PARAMS,
                        messages=messages,
                        tool_choice="none" if out_of_rounds else "auto",
                        deadline=deadline,
                    )
                )
            except TurnDeadlineError:
                return unfinished()
            except ModelUnavailableError as exc:
                raise ModelUnavailableError(exc.status_code, exc.message, usage) from None
            calls += 1
            usage += reply.usage
            answered_by = reply.model
            messages.append({"role": "assistant", "content": reply.content})

            if reply.stop_reason == "tool_use" and reply.tool_uses:
                if out_of_rounds:  # cannot happen with tool_choice none
                    return unfinished()
                content: list[dict[str, Any]] = []
                for use in reply.tool_uses:
                    outcome = self._tools.run(use.name, use.input)
                    if outcome.data is not None:
                        pool.add_json(outcome.data)
                    log.append(ToolCallLog(use.name, use.input, not outcome.is_error))
                    content.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": use.id,
                            "content": outcome.content,
                            "is_error": outcome.is_error,
                        }
                    )
                tool_rounds += 1
                if tool_rounds >= MAX_TOOL_ROUNDS:
                    content.append({"type": "text", "text": BUDGET_NOTE})  # after the results
                messages.append({"role": "user", "content": content})
                continue

            if reply.stop_reason == "refusal":
                return unfinished("refused", REFUSED_TEXT)
            text = reply.text.replace("\x00", "").strip()[:MAX_REPLY_CHARS]  # Postgres has no NUL
            if (
                reply.stop_reason in ("max_tokens", "model_context_window_exceeded", "pause_turn")
                or not text
            ):
                return unfinished()
            failures = check(text, pool)
            if not failures:
                status: Literal["passed", "regenerated"] = (
                    "regenerated" if first_failures else "passed"
                )
                return result("answered", text, NumberCheck(status, first_failures=first_failures))
            failed = tuple(f.text for f in failures)
            if not first_failures and deadline - self._clock() >= REGEN_MIN_S and calls < MAX_CALLS:
                first_failures = failed
                messages.append(_text_message("user", regeneration_note(failed)))
                continue
            return result(
                "answered",
                strip(text, failures)[:MAX_REPLY_CHARS],
                NumberCheck("stripped", failed, NOTE_STRIPPED, first_failures or failed),
            )
