"""One copilot turn: the model calls tools until it answers, then the number check runs.

Within a turn the message list is append-only and the model's content goes back unchanged
(thinking blocks and their signatures included). Earlier turns are replayed as plain text.
Free of request state, so the worker can use it too.
"""

from __future__ import annotations

import re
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
from swellchart.copilot.tools import TOOL_PARAMS, ToolBox
from swellchart.domain import ChatRole, TurnStatus
from swellchart.settings import CopilotSettings

MAX_TOOL_ROUNDS = 8
MAX_CALLS = MAX_TOOL_ROUNDS + 2  # every call is a tool round or a final answer (at most two)
TURN_DEADLINE_S = 150.0
MIN_CALL_S = 15.0  # no model call with less left
REGEN_MIN_S = 30.0  # no regeneration with less left: strip instead
HISTORY_TURNS = 10
HISTORY_CHARS = 40_000
MAX_REPLY_CHARS = 20_000  # what a stored message can hold
FINISHED = ("end_turn", "stop_sequence")
# compute_sizing answers with its own arguments and figures worked out from them.
SIZING_TOOL = "compute_sizing"
SIZING_ECHOES = {
    "entry": "entry",
    "stop": "stop",
    "equity": "equity_usd",
    "risk_pct": "requested_risk_pct",
    "leverage_cap": None,
}
# Its figures that come from settings and the exchange, whatever the arguments.
SIZING_INDEPENDENT = (
    "equity_usd",
    "requested_risk_pct",
    "funding_rate",
    "funding_interval_hours",
    "holding_hours",
)

CheckStatus = Literal["passed", "regenerated", "stripped", "skipped"]


@dataclass(frozen=True)
class TurnInput:
    question: str
    history: Sequence[tuple[ChatRole, str]]  # earlier messages, oldest first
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


def _text_message(role: ChatRole, text: str) -> dict[str, Any]:
    return {"role": role, "content": [{"type": "text", "text": text}]}


def _history(history: Sequence[tuple[ChatRole, str]]) -> list[dict[str, Any]]:
    """The newest turns as plain text, within the limits, starting with a user message."""
    kept = list(history)[-HISTORY_TURNS * 2 :]
    if kept and kept[0][0] == ChatRole.ASSISTANT:
        del kept[0]
    while kept and sum(len(text) for _, text in kept) > HISTORY_CHARS:
        del kept[:2]
    return [_text_message(role, text) for role, text in kept]


_WORDS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
_SPOKEN = re.compile(
    rf"\b(?:(?P<three>three[ -]quarters)(?: of)?(?: a| one)?|"
    rf"(?P<part>half|(?:a )?quarter)(?: of)?(?: a| one)?|"
    rf"(?P<whole>{'|'.join(_WORDS)}|a)(?: and (?:a )?(?P<and>half|quarter))?)"
    rf"[ -](?:per[ -]?cent(?:age points?)?\b|%)",
    re.IGNORECASE,
)


def _spoken_percents(text: str) -> list[float]:
    """Risks written in words, in percent: "half a percent", "one and a half percent"."""
    out = []
    for m in _SPOKEN.finditer(text):
        if m["three"]:
            out.append(0.75)
        elif m["part"]:
            out.append(0.5 if m["part"].lower() == "half" else 0.25)
        else:
            word = m["whole"].lower()
            whole = 1 if word == "a" else _WORDS.index(word) + 1
            extra = {"half": 0.5, "quarter": 0.25}.get((m["and"] or "").lower(), 0.0)
            out.append(whole + extra)
    return out


class _Figures:
    """What the turn's answer may quote. The question and the tool results support figures; the
    arguments the model chose for a sizing do not support themselves."""

    def __init__(self, turn: TurnInput, earlier: Sequence[str]) -> None:
        self._base = NumberPool()
        self._base.add_text(turn.question)
        topic = turn.context.topic
        if topic is not None and topic.id.isdigit():
            self._base.add(int(topic.id))  # the id the user asked from
        for percent in _spoken_percents(turn.question):
            self._base.add_text(f"{percent}%")
        # Where a sizing argument may come from, besides tool results: every number the user
        # wrote, now or in an `earlier` message ("5" in "5x at most" included). Never the
        # assistant's: a price the model once made up must not come to support itself.
        self._asked = NumberPool()
        for text in (turn.question, *earlier):
            self._asked.add_text(text, counts=True)
            for percent in _spoken_percents(text):
                self._asked.add_text(f"{percent}%")
        self._sizings: list[tuple[dict[str, Any], dict[str, Any]]] = []

    def add(self, tool: str, args: object, data: object) -> None:
        if tool == SIZING_TOOL and isinstance(args, dict) and isinstance(data, dict):
            self._sizings.append((args, data))  # judged once every other result is in
        else:
            self._base.add_json(data)

    def pool(self) -> NumberPool:
        """A sizing's figures count when every argument the model passed is in the user's messages
        or in another tool's result. Otherwise only its figures that no argument touched do: a
        made-up entry must not yield a supported size or liquidation price. Another sizing's
        values support no argument, or a price could be walked away from the data step by
        step."""
        pool = self._base.copy()
        for args, data in self._sizings:
            given = {name: value for name, value in args.items() if value is not None}
            if all(
                isinstance(value, int | float)
                and (self._base.supports(value) or self._asked.supports(value))
                for value in given.values()
            ):
                pool.add_json(data)
                continue
            echoed = {SIZING_ECHOES.get(name) for name in given}
            pool.add_json({k: data[k] for k in SIZING_INDEPENDENT if k in data and k not in echoed})
        return pool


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
        self.spent = Usage()  # the last turn's tokens, also when it failed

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
        earlier = [m["content"][0]["text"] for m in messages[:-1] if m["role"] == ChatRole.USER]
        figures = _Figures(turn, earlier)
        tool_rounds = calls = 0
        self.spent = Usage()
        log: list[ToolCallLog] = []
        first_failures: tuple[str, ...] = ()
        answered_by = self._settings.model

        def result(status: TurnStatus, text: str, checked: NumberCheck) -> TurnResult:
            return TurnResult(status, text, checked, tuple(log), self.spent, answered_by, calls)

        def unfinished(
            status: TurnStatus = TurnStatus.INCOMPLETE, text: str = INCOMPLETE_TEXT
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
            except TurnDeadlineError as exc:
                self.spent += exc.usage
                return unfinished()
            except ModelUnavailableError as exc:
                self.spent += exc.usage
                raise
            calls += 1
            self.spent += reply.usage
            answered_by = reply.model
            messages.append({"role": "assistant", "content": reply.content})

            if reply.stop_reason == "tool_use" and reply.tool_uses:
                if out_of_rounds:  # cannot happen with tool_choice none
                    return unfinished()
                content: list[dict[str, Any]] = []
                for use in reply.tool_uses:
                    outcome = self._tools.run(use.name, use.input)
                    if outcome.data is not None:
                        figures.add(use.name, use.input, outcome.data)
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
                return unfinished(TurnStatus.REFUSED, REFUSED_TEXT)
            text = reply.text.replace("\x00", "").strip()[:MAX_REPLY_CHARS]  # Postgres has no NUL
            # Only a reply the model ended itself is an answer: not one cut off or unexplained.
            if reply.stop_reason not in FINISHED or not text:
                return unfinished()
            failures = check(text, figures.pool(), year=turn.context.now.year)
            if not failures:
                status: Literal["passed", "regenerated"] = (
                    "regenerated" if first_failures else "passed"
                )
                return result(
                    TurnStatus.ANSWERED, text, NumberCheck(status, first_failures=first_failures)
                )
            failed = tuple(f.text for f in failures)
            if not first_failures and deadline - self._clock() >= REGEN_MIN_S and calls < MAX_CALLS:
                first_failures = failed
                messages.append(_text_message(ChatRole.USER, regeneration_note(failed)))
                continue
            return result(
                TurnStatus.ANSWERED,
                strip(text, failures)[:MAX_REPLY_CHARS],
                NumberCheck("stripped", failed, NOTE_STRIPPED, first_failures or failed),
            )
