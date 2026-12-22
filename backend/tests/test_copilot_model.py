"""The Claude adapter, against a stub client: no network."""

from __future__ import annotations

import logging
from typing import Any

import anthropic
import httpx2
import pytest
from anthropic.types.beta import BetaMessage
from pydantic import SecretStr

from swellchart.copilot.model import (
    AnthropicChatModel,
    ModelRequest,
    ModelUnavailableError,
    TurnDeadlineError,
    Usage,
)

KEY = "sk-ant-test-secret-key-000"
TOOL = {"name": "get_scenario", "input_schema": {"type": "object"}}


def message(content: list[dict[str, Any]] | None = None, **usage: Any) -> BetaMessage:
    return BetaMessage.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "content": content if content is not None else [{"type": "text", "text": "hi"}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 5, **usage},
        }
    )


class StubStream:
    def __init__(self, final: BetaMessage, events: int, on_event: Any) -> None:
        self.final, self.events, self.on_event = final, events, on_event
        self.closed = self.started = False
        self.request_id = "req_1"

    def __enter__(self) -> StubStream:
        return self

    def __exit__(self, *exc: object) -> None:
        self.closed = True

    def __iter__(self) -> Any:
        for i in range(self.events):
            self.on_event(i)
            self.started = True
            yield i

    def get_final_message(self) -> BetaMessage:
        return self.final

    @property
    def current_message_snapshot(self) -> BetaMessage:
        assert self.started
        return self.final

    def close(self) -> None:
        self.closed = True


class StubClient:
    def __init__(
        self,
        final: BetaMessage | None = None,
        *,
        error: Exception | None = None,
        events: int = 2,
        on_event: Any = lambda i: None,
    ) -> None:
        self.error = error
        self.final = final or message()
        self.events, self.on_event = events, on_event
        self.options: dict[str, Any] = {}
        self.params: dict[str, Any] = {}
        self.last: StubStream | None = None
        self.beta = self
        self.messages = self

    def with_options(self, **kw: Any) -> StubClient:
        self.options = kw
        return self

    def stream(self, **params: Any) -> StubStream:
        if self.error is not None:
            raise self.error
        self.params = params
        self.last = StubStream(self.final, self.events, self.on_event)
        return self.last


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def request(model: str = "claude-opus-5-5", *, deadline: float = 1150.0, **kw: Any) -> ModelRequest:
    return ModelRequest(
        model=model,
        effort="medium",
        system="rules",
        tools=[TOOL],
        messages=[{"role": "user", "content": "q"}],
        tool_choice=kw.pop("tool_choice", "auto"),
        deadline=deadline,
        **kw,
    )


def adapter(client: StubClient, clock: Clock | None = None) -> AnthropicChatModel:
    return AnthropicChatModel(SecretStr(KEY), client=client, clock=clock or Clock())


def test_request_parameters() -> None:
    client = StubClient()
    adapter(client).create(request())
    p = client.params
    assert p["thinking"] == {"type": "adaptive"}
    assert p["output_config"] == {"effort": "medium"}
    assert p["tool_choice"] == {"type": "auto"}
    assert p["system"] == [
        {"type": "text", "text": "rules", "cache_control": {"type": "ephemeral"}}
    ]
    assert p["cache_control"] == {"type": "ephemeral"}
    assert p["max_tokens"] == 16_000
    assert p["tools"] == [TOOL]
    assert p["betas"] == ["server-side-fallback-2026-07-01"]
    assert p["fallbacks"] == "default"
    assert not {"temperature", "top_p", "top_k"} & p.keys()


def test_no_fallback_for_a_model_without_one() -> None:
    client = StubClient()
    adapter(client).create(request("claude-haiku-5-5", tool_choice="none"))
    assert "betas" not in client.params
    assert "fallbacks" not in client.params
    assert client.params["tool_choice"] == {"type": "none"}


@pytest.mark.parametrize(("left", "read", "retries"), [(150, 45, 1), (60, 45, 0), (20, 20, 0)])
def test_timeouts_follow_the_deadline(left: int, read: int, retries: int) -> None:
    client = StubClient()
    adapter(client).create(request(deadline=1000.0 + left))
    assert client.options["timeout"].read == read
    assert client.options["timeout"].connect == 10
    assert client.options["max_retries"] == retries


BLOCKS: list[dict[str, Any]] = [
    {"type": "thinking", "thinking": "t", "signature": "sig"},
    {"type": "redacted_thinking", "data": "blob"},
    {"type": "text", "text": "Level "},
    {"type": "tool_use", "id": "toolu_1", "name": "get_scenario", "input": {"id": "a"}},
    {"type": "text", "text": "95"},
]


def switch(source: str, to: str) -> dict[str, Any]:
    return {
        "type": "fallback",
        "from": {"model": source},
        "to": {"model": to},
        "trigger": {"type": "refusal", "category": "cyber"},
    }


def test_content_is_converted_to_params() -> None:
    reply = adapter(StubClient(message(BLOCKS))).create(request())
    assert reply.content == BLOCKS
    assert reply.text == "Level 95"
    assert [(u.id, u.name, u.input) for u in reply.tool_uses] == [
        ("toolu_1", "get_scenario", {"id": "a"})
    ]
    assert reply.stop_reason == "end_turn"
    assert reply.request_id == "req_1"
    assert reply.model == "claude-opus-5-5"


def test_what_came_before_a_model_switch_is_dropped() -> None:
    first = switch("claude-opus-5-5", "claude-opus-5")
    last = switch("claude-opus-5", "claude-opus-4-8")
    after: list[dict[str, Any]] = [
        {"type": "thinking", "thinking": "u", "signature": "sig2"},
        {"type": "tool_use", "id": "toolu_2", "name": "list_plans", "input": {}},
    ]
    final = message([*BLOCKS, first, *BLOCKS, last, *after])
    reply = adapter(StubClient(final)).create(request())
    assert [b["type"] for b in reply.content] == [
        "text",
        "text",
        "fallback",
        "text",
        "text",
        "fallback",
        "thinking",
        "tool_use",
    ]
    assert reply.content[2]["from"] == {"model": "claude-opus-5-5"}
    assert [u.id for u in reply.tool_uses] == ["toolu_2"]


def test_every_attempt_after_a_fallback_is_counted() -> None:
    attempt = {"cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    final = message(
        iterations=[
            {
                "type": "message",
                "model": "claude-opus-5-5",
                "input_tokens": 50_000,
                "output_tokens": 4_000,
                **attempt,
            },
            {
                "type": "fallback_message",
                "model": "claude-opus-5",
                "input_tokens": 10,
                "output_tokens": 5,
                **attempt,
            },
        ]
    )
    assert adapter(StubClient(final)).create(request()).usage == Usage(50_010, 4_005)


@pytest.mark.parametrize(
    "model",
    ["claude-fable-5", "claude-opus-5-6", "claude-sonnet-5-6", "claude-sonnet-5-5"],
)
def test_the_fallback_is_asked_for_where_documented(model: str) -> None:
    client = StubClient()
    adapter(client).create(request(model))
    assert client.params["fallbacks"] == "default"


def test_a_model_without_a_fallback_is_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    model = adapter(StubClient())
    with caplog.at_level(logging.WARNING):
        model.create(request("claude-haiku-5-5"))
        model.create(request("claude-haiku-5-5"))
        model.create(request("claude-opus-5-5"))
    assert caplog.text.count("has no server-side refusal fallback") == 1
    assert "claude-haiku-5-5" in caplog.text


def test_usage_maps_missing_cache_fields_to_zero() -> None:
    reply = adapter(StubClient()).create(request())
    assert reply.usage == Usage(10, 5, 0, 0)
    reply = adapter(
        StubClient(message(cache_read_input_tokens=7, cache_creation_input_tokens=3))
    ).create(request())
    assert reply.usage == Usage(10, 5, 7, 3)
    assert reply.usage + Usage(1, 1, 1, 1) == Usage(11, 6, 8, 4)


def test_the_deadline_stops_a_running_stream() -> None:
    clock = Clock()

    def later(i: int) -> None:
        clock.now += 100

    client = StubClient(message(cache_read_input_tokens=120_000), events=3, on_event=later)
    with pytest.raises(TurnDeadlineError) as raised:
        adapter(client, clock).create(request(deadline=1150.0))
    assert raised.value.usage == Usage(10, 5, 120_000)
    assert client.last is not None
    assert client.last.closed


def test_a_passed_deadline_makes_no_call() -> None:
    client = StubClient()
    with pytest.raises(TurnDeadlineError):
        adapter(client).create(request(deadline=999.0))
    assert client.last is None


REQ = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def status_error(cls: type[anthropic.APIStatusError], code: int) -> anthropic.APIStatusError:
    return cls("x", response=httpx2.Response(code, request=REQ), body=None)


ERRORS: list[tuple[Exception, int, str]] = [
    (status_error(anthropic.AuthenticationError, 401), 503, "key was refused"),
    (status_error(anthropic.PermissionDeniedError, 403), 503, "key was refused"),
    (status_error(anthropic.NotFoundError, 404), 503, "model was not found"),
    (status_error(anthropic.BadRequestError, 400), 502, "rejected"),
    (status_error(anthropic.RateLimitError, 429), 503, "busy"),
    (status_error(anthropic.InternalServerError, 500), 503, "unavailable"),
    (anthropic.APIConnectionError(request=REQ), 503, "Could not reach"),
    (anthropic.APITimeoutError(request=REQ), 503, "Could not reach"),
]


@pytest.mark.parametrize(("error", "code", "text"), ERRORS)
def test_errors(error: Exception, code: int, text: str) -> None:
    with pytest.raises(ModelUnavailableError) as raised:
        adapter(StubClient(error=error)).create(request())
    assert raised.value.status_code == code
    assert text in raised.value.message
    assert KEY not in raised.value.message


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (status_error(anthropic.InternalServerError, 529), 503),
        (anthropic.APIConnectionError(request=REQ), 503),
        (ValueError("a stream the SDK cannot read"), 502),
    ],
)
@pytest.mark.parametrize(("at", "spent"), [(0, Usage()), (1, Usage(10, 5))])
def test_an_error_in_mid_stream_keeps_what_was_reported(
    error: Exception, code: int, at: int, spent: Usage
) -> None:
    def fail(i: int) -> None:
        if i == at:
            raise error

    with pytest.raises(ModelUnavailableError) as raised:
        adapter(StubClient(events=3, on_event=fail)).create(request())
    assert (raised.value.status_code, raised.value.usage) == (code, spent)


def test_the_key_never_shows(caplog: pytest.LogCaptureFixture) -> None:
    error = anthropic.AuthenticationError(
        f"bad key {KEY}", response=httpx2.Response(401, request=REQ), body=None
    )
    model = adapter(StubClient(error=error))
    with caplog.at_level(logging.DEBUG), pytest.raises(ModelUnavailableError):
        model.create(request())
    assert "AuthenticationError" in caplog.text
    assert KEY not in caplog.text
    assert KEY not in repr(model)
    assert KEY not in str(vars(model))
    real = AnthropicChatModel(SecretStr(KEY))
    assert KEY not in repr(real)


def test_a_request_without_tools_sends_no_tool_or_cache_parameters() -> None:
    client = StubClient()
    adapter(client).create(
        ModelRequest(
            model="claude-opus-5-5",
            effort="low",
            system="rules",
            tools=(),
            messages=[{"role": "user", "content": "q"}],
            tool_choice="none",
            deadline=1150.0,
        )
    )
    p = client.params
    assert "tools" not in p
    assert "tool_choice" not in p
    assert "cache_control" not in p
    assert p["system"] == [{"type": "text", "text": "rules"}]
