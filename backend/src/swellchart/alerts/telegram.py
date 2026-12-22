"""The Telegram Bot API, as little of it as Swellchart needs.

The bot token is part of every request URL, so nothing here may let a URL out: httpx errors are
turned into `TelegramError` without their cause (their text and traceback hold the URL),
descriptions are redacted, and the httpx loggers are set to warnings (`protect_token_in_logs`).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx

API_BASE = "https://api.telegram.org"  # tests point it at an address that cannot resolve

ErrorKind = Literal[
    "retry_after", "forbidden", "bad_request", "unauthorized", "conflict", "transient"
]


@dataclass(frozen=True, slots=True)
class Update:
    update_id: int
    chat_id: int | None = None
    chat_type: str | None = None  # "private", "group", ...
    text: str | None = None
    username: str | None = None
    first_name: str | None = None
    member_status: str | None = None  # my_chat_member.new_chat_member.status ("kicked", "member")


class TelegramError(Exception):
    def __init__(
        self, kind: ErrorKind, description: str, *, retry_after: float | None = None
    ) -> None:
        super().__init__(f"{kind}: {description}")
        self.kind: ErrorKind = kind
        self.description = description  # Telegram's own text, redacted; never the URL
        self.retry_after = retry_after


class TelegramClient(Protocol):
    def get_me(self) -> str:
        """The bot's username."""
        ...

    def delete_webhook(self) -> None: ...

    def get_updates(self, offset: int, timeout: int) -> list[Update]: ...

    def send_message(self, chat_id: int, text: str) -> int:
        """The sent message's id."""
        ...


def redact(text: str, token: str) -> str:
    return text.replace(token, "<token>") if token else text


def protect_token_in_logs() -> None:
    """httpx and httpcore log request URLs below warnings; those hold the token."""
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def _parse_update(raw: Mapping[str, Any]) -> Update:
    update_id = int(raw["update_id"])
    member = raw.get("my_chat_member")
    message = raw.get("message")
    body: Mapping[str, Any] = member or message or {}
    chat: Mapping[str, Any] = body.get("chat") or {}
    sender: Mapping[str, Any] = body.get("from") or {}
    status = (member.get("new_chat_member") or {}).get("status") if member else None
    return Update(
        update_id=update_id,
        chat_id=chat.get("id"),
        chat_type=chat.get("type"),
        text=message.get("text") if message else None,
        username=sender.get("username") or chat.get("username"),
        first_name=sender.get("first_name") or chat.get("first_name"),
        member_status=status,
    )


class HttpTelegramClient:
    def __init__(
        self,
        token: str,
        *,
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._token = token
        self._timeout = timeout
        self._client = httpx.Client(transport=transport, timeout=timeout)

    def __repr__(self) -> str:
        return "HttpTelegramClient(<token>)"

    def _call(self, method: str, body: Mapping[str, Any], timeout: float | None = None) -> Any:
        url = f"{API_BASE}/bot{self._token}/{method}"
        try:
            response = self._client.post(url, json=dict(body), timeout=timeout or self._timeout)
        except Exception as exc:  # HTTPError, or InvalidURL for a malformed token
            # `from None`: the chained httpx exception would carry the URL.
            raise TelegramError("transient", type(exc).__name__) from None
        try:
            data = response.json()
        except ValueError:
            data = None
        if response.is_success and isinstance(data, dict) and data.get("ok"):
            return data.get("result")
        raise self._error(response.status_code, data if isinstance(data, dict) else {})

    def _error(self, status: int, data: Mapping[str, Any]) -> TelegramError:
        code = data.get("error_code") or status
        description = redact(str(data.get("description") or f"HTTP {status}"), self._token)
        parameters = data.get("parameters") or {}
        if code == 429:
            retry = float(parameters.get("retry_after", 30))
            return TelegramError("retry_after", description, retry_after=retry)
        if code == 401:
            return TelegramError("unauthorized", description)
        if code == 403:
            return TelegramError("forbidden", description)
        if code == 409:
            return TelegramError("conflict", description)
        if code == 400:
            kind: ErrorKind = (
                "forbidden" if "chat not found" in description.lower() else "bad_request"
            )
            return TelegramError(kind, description)
        return TelegramError("transient", description)

    def get_me(self) -> str:
        return str(self._call("getMe", {})["username"])

    def delete_webhook(self) -> None:
        self._call("deleteWebhook", {})

    def get_updates(self, offset: int, timeout: int) -> list[Update]:
        result = self._call(
            "getUpdates",
            {
                "offset": offset,
                "timeout": timeout,
                "allowed_updates": ["message", "my_chat_member"],
            },
            timeout=timeout + 10,
        )
        return [_parse_update(u) for u in result]

    def send_message(self, chat_id: int, text: str) -> int:
        result = self._call(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            },
        )
        return int(result["message_id"])
