"""The Bot API client, against a mock transport. The token must never reach a log or an error."""

from __future__ import annotations

import json
import logging
import traceback
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from swellchart.alerts import telegram
from swellchart.alerts.telegram import (
    HttpTelegramClient,
    TelegramError,
    Update,
    protect_token_in_logs,
    redact,
)

TOKEN = "123456:TEST-TOKEN-abc"  # noqa: S105


def client(handler: Callable[[httpx.Request], httpx.Response]) -> HttpTelegramClient:
    return HttpTelegramClient(TOKEN, transport=httpx.MockTransport(handler))


def ok(result: Any) -> httpx.Response:
    return httpx.Response(200, json={"ok": True, "result": result})


def recorder(results: dict[str, Any]) -> tuple[list[tuple[str, Any]], HttpTelegramClient]:
    seen: list[tuple[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        assert request.url.path == f"/bot{TOKEN}/{method}"
        assert request.url.host == "telegram.invalid"
        seen.append((method, json.loads(request.content)))
        return ok(results[method])

    return seen, client(handler)


def test_requests() -> None:
    seen, api = recorder(
        {
            "getMe": {"username": "SwellBot"},
            "deleteWebhook": True,
            "getUpdates": [],
            "sendMessage": {"message_id": 42},
        }
    )
    assert api.get_me() == "SwellBot"
    api.delete_webhook()
    assert api.get_updates(7, 25) == []
    assert api.send_message(99, "<b>hi</b>") == 42
    assert seen == [
        ("getMe", {}),
        ("deleteWebhook", {}),
        (
            "getUpdates",
            {"offset": 7, "timeout": 25, "allowed_updates": ["message", "my_chat_member"]},
        ),
        (
            "sendMessage",
            {
                "chat_id": 99,
                "text": "<b>hi</b>",
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            },
        ),
    ]


def test_updates_are_parsed() -> None:
    raw = [
        {
            "update_id": 1,
            "message": {
                "chat": {"id": 5, "type": "private"},
                "from": {"username": "ann", "first_name": "Ann"},
                "text": "/start@SwellBot abc",
            },
        },
        {
            "update_id": 2,
            "my_chat_member": {
                "chat": {"id": 5, "type": "private"},
                "from": {"first_name": "Ann"},
                "new_chat_member": {"status": "kicked"},
            },
        },
        {"update_id": 3, "edited_message": {}},
    ]
    _, api = recorder({"getUpdates": raw})
    assert api.get_updates(0, 0) == [
        Update(1, 5, "private", "/start@SwellBot abc", "ann", "Ann"),
        Update(2, 5, "private", None, None, "Ann", "kicked"),
        Update(3),
    ]


def failing(status: int, body: dict[str, Any]) -> HttpTelegramClient:
    return client(lambda _: httpx.Response(status, json={"ok": False, **body}))


@pytest.mark.parametrize(
    ("status", "description", "kind"),
    [
        (403, "Forbidden: bot was blocked by the user", "forbidden"),
        (400, "Bad Request: chat not found", "forbidden"),
        (400, "Bad Request: message is too long", "bad_request"),
        (401, "Unauthorized", "unauthorized"),
        (409, "Conflict: terminated by other getUpdates request", "conflict"),
        (502, "Bad Gateway", "transient"),
    ],
)
def test_errors_map_to_kinds(status: int, description: str, kind: str) -> None:
    api = failing(status, {"error_code": status, "description": description})
    with pytest.raises(TelegramError) as info:
        api.send_message(1, "x")
    assert info.value.kind == kind
    assert info.value.description == description


def test_too_many_requests_says_when_to_retry() -> None:
    api = failing(429, {"error_code": 429, "parameters": {"retry_after": 12}})
    with pytest.raises(TelegramError) as info:
        api.send_message(1, "x")
    assert (info.value.kind, info.value.retry_after) == ("retry_after", 12.0)


def test_a_non_json_answer_is_transient() -> None:
    api = client(lambda _: httpx.Response(502, text="<html>"))
    with pytest.raises(TelegramError) as info:
        api.get_me()
    assert info.value.kind == "transient"


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
def test_the_token_never_reaches_an_error_or_a_log(
    error: type[httpx.HTTPError], caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error(f"failed: {request.url}")

    caplog.set_level(logging.DEBUG)
    protect_token_in_logs()
    with pytest.raises(TelegramError) as info:
        client(handler).send_message(1, "x")
    exc = info.value
    assert exc.kind == "transient"
    assert exc.__cause__ is None
    assert exc.__suppress_context__
    text = "".join(traceback.format_exception(exc)) + repr(exc) + str(exc.args)
    assert TOKEN not in text
    assert TOKEN not in caplog.text


def test_an_echoed_token_is_redacted() -> None:
    api = failing(400, {"error_code": 400, "description": f"bad url /bot{TOKEN}/x"})
    with pytest.raises(TelegramError) as info:
        api.get_me()
    assert TOKEN not in info.value.description
    assert redact(f"a {TOKEN} b", TOKEN) == "a <token> b"


def test_the_client_hides_the_token_in_repr() -> None:
    assert TOKEN not in repr(HttpTelegramClient(TOKEN))
    assert telegram.API_BASE == "http://telegram.invalid"
