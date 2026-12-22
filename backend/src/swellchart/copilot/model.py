"""The copilot's model: one streamed Claude call behind a small protocol, so the agent loop and
the tests never touch the SDK.

Content blocks are plain dicts, appended back verbatim: within a turn, thinking blocks and their
signatures must reach the API unchanged.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import anthropic
from pydantic import SecretStr

logger = logging.getLogger(__name__)

EffortLevel = Literal["low", "medium", "high", "xhigh", "max"]
ToolChoice = Literal["auto", "none"]

MAX_TOKENS_PER_CALL = 16_000  # thinking and text of one call
READ_TIMEOUT_S = 45.0  # per chunk of the stream
CONNECT_TIMEOUT_S = 10.0
_RETRY_IF_LEFT_S = 60.0
# The models that offer a server-side fallback when a safety classifier declines a request.
REFUSAL_FALLBACK_MODELS = frozenset(
    {
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-sonnet-5-5",
        "claude-fable-5-2",
        "claude-fable-5-1",
    }
)
FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
        )


@dataclass(frozen=True)
class ModelRequest:
    model: str
    effort: EffortLevel
    system: str
    tools: Sequence[Mapping[str, Any]]  # identical on every call of a turn
    messages: Sequence[Mapping[str, Any]]  # MessageParam-shaped dicts
    tool_choice: ToolChoice
    deadline: float  # monotonic seconds: the turn's deadline
    max_tokens: int = MAX_TOKENS_PER_CALL


@dataclass(frozen=True)
class ToolUse:
    id: str
    name: str
    input: object


@dataclass(frozen=True)
class ModelReply:
    content: list[dict[str, Any]]  # param-shaped blocks, to append as the assistant message
    stop_reason: str
    usage: Usage
    model: str  # the model that answered (another one after a fallback)
    request_id: str | None

    @property
    def text(self) -> str:
        return "".join(b["text"] for b in self.content if b["type"] == "text")

    @property
    def tool_uses(self) -> list[ToolUse]:
        return [
            ToolUse(b["id"], b["name"], b["input"]) for b in self.content if b["type"] == "tool_use"
        ]


class ChatModel(Protocol):
    def create(self, request: ModelRequest) -> ModelReply: ...


class TurnDeadlineError(Exception):
    """The turn's deadline passed during a model call."""


class ModelUnavailableError(Exception):
    """The model service could not answer. `message` is safe to show; `usage` is what the turn
    spent before the failure (the agent fills it in)."""

    def __init__(self, status_code: int, message: str, usage: Usage = Usage()) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.usage = usage


def _block(block: Any) -> dict[str, Any]:
    match block.type:
        case "text":
            return {"type": "text", "text": block.text}
        case "thinking":
            return {"type": "thinking", "thinking": block.thinking, "signature": block.signature}
        case "redacted_thinking":
            return {"type": "redacted_thinking", "data": block.data}
        case "tool_use":
            return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
        case _:  # such as a fallback marker: echoed back as it came
            out: dict[str, Any] = block.to_dict(mode="json", exclude_none=True)
            return out


def _unavailable(exc: anthropic.APIError) -> ModelUnavailableError:
    """The failure as the API reports it. Order matters: the specific classes first."""
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return ModelUnavailableError(503, "The copilot's API key was refused.")
    if isinstance(exc, anthropic.NotFoundError):
        return ModelUnavailableError(
            503, "The copilot model was not found. Check the copilot model setting."
        )
    if isinstance(exc, anthropic.BadRequestError):
        return ModelUnavailableError(502, "The model rejected the request.")
    if isinstance(exc, anthropic.RateLimitError):
        return ModelUnavailableError(503, "The copilot is busy. Try again in a minute.")
    if isinstance(exc, anthropic.APIStatusError):
        return ModelUnavailableError(503, "The model service is unavailable. Try again shortly.")
    if isinstance(exc, anthropic.APIConnectionError):
        return ModelUnavailableError(503, "Could not reach the model service.")
    return ModelUnavailableError(502, "The model service sent an unexpected response.")


class AnthropicChatModel:
    """Claude through the official SDK. The key lives only inside the SDK client."""

    def __init__(
        self,
        api_key: SecretStr,
        *,
        clock: Callable[[], float] = time.monotonic,
        client: Any | None = None,
    ) -> None:
        self._client = client or anthropic.Anthropic(
            api_key=api_key.get_secret_value(),
            max_retries=1,
            timeout=anthropic.Timeout(READ_TIMEOUT_S, connect=CONNECT_TIMEOUT_S),
        )
        self._clock = clock

    def create(self, request: ModelRequest) -> ModelReply:
        remaining = request.deadline - self._clock()
        if remaining <= 0:
            raise TurnDeadlineError
        client = self._client.with_options(
            timeout=anthropic.Timeout(min(READ_TIMEOUT_S, remaining), connect=CONNECT_TIMEOUT_S),
            max_retries=1 if remaining > _RETRY_IF_LEFT_S else 0,
        )
        # No sampling parameters: the current API rejects them.
        params: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "system": [
                {"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}
            ],
            "tools": list(request.tools),
            "tool_choice": {"type": request.tool_choice},
            "messages": list(request.messages),
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": request.effort},
            "cache_control": {"type": "ephemeral"},  # auto-caches the growing prefix
        }
        if request.model in REFUSAL_FALLBACK_MODELS:
            params |= {"betas": [FALLBACK_BETA], "fallbacks": "default"}
        try:
            with client.beta.messages.stream(**params) as stream:
                for _event in stream:
                    if self._clock() > request.deadline:
                        stream.close()
                        raise TurnDeadlineError
                message = stream.get_final_message()
                request_id = stream.request_id
        except anthropic.APIError as exc:
            # Never the exception text or the request body: only its class, status and id.
            logger.warning(
                "copilot model call failed: %s status=%s request_id=%s",
                type(exc).__name__,
                getattr(exc, "status_code", None),
                getattr(exc, "request_id", None),
            )
            raise _unavailable(exc) from None
        u = message.usage
        return ModelReply(
            content=[_block(b) for b in message.content],
            stop_reason=str(message.stop_reason),
            usage=Usage(
                u.input_tokens,
                u.output_tokens,
                u.cache_read_input_tokens or 0,
                u.cache_creation_input_tokens or 0,
            ),
            model=message.model,
            request_id=request_id,
        )
