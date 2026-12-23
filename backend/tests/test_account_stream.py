"""The private stream, against a websocket server in this process (M9·1)."""

from __future__ import annotations

import json
import logging
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http import HTTPStatus
from typing import Any
from urllib.parse import urlsplit

import pytest
from websockets.http11 import Request, Response
from websockets.sync.client import reconnect
from websockets.sync.server import ServerConnection, serve

from swellchart.account import hosts
from swellchart.account import stream as stream_module
from swellchart.account.route import DirectRoute
from swellchart.account.seal import ApiKey
from swellchart.account.stream import PrivateStream, StreamError
from tests.bybit_fakes import KEY, SECRET

Handler = Callable[[ServerConnection], None]


class Server:
    def __init__(self) -> None:
        self.received: list[dict[str, Any]] = []
        self.refuse: set[str] = set()
        self.push: list[str] = []
        self.mute = False  # no answer to a ping

    def handle(self, connection: ServerConnection) -> None:
        for raw in connection:
            message = json.loads(raw)
            self.received.append(message)
            op = message["op"]
            if op == "ping" and self.mute:
                continue
            connection.send(json.dumps({"op": op, "success": op not in self.refuse}))
            if op == "subscribe":
                for text in self.push:
                    connection.send(text)


@contextmanager
def serving(handler: Handler, **options: Any) -> Iterator[int]:
    with serve(handler, "127.0.0.1", 0, **options) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.socket.getsockname()[1]
        finally:
            server.shutdown()
            thread.join(5)


def point_at(monkeypatch: pytest.MonkeyPatch, port: int) -> None:
    monkeypatch.setattr(stream_module, "_url", lambda: f"ws://127.0.0.1:{port}/v5/private")


class LocalRoute(DirectRoute):
    """Connects to wherever `point_at` says the stream is."""

    def stream_socket(self, timeout: float) -> socket.socket:
        url = urlsplit(stream_module._url())
        sock = socket.create_connection((url.hostname, url.port or 443), timeout)
        sock.settimeout(None)
        return sock


def private_stream(**options: Any) -> PrivateStream:
    return PrivateStream(
        ApiKey(KEY, SECRET), now_ms=lambda: 1_000_000, route=LocalRoute(), **options
    )


def test_the_address_is_bybits_and_encrypted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stream_module, "HOST", hosts.BYBIT)
    assert stream_module._url() == "wss://stream.bybit.com/v5/private"


def test_auth_then_the_topics_then_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    server = Server()
    server.push = [
        "not json",
        "[1]",
        json.dumps({"op": "pong"}),
        json.dumps({"topic": "position.linear", "data": [{"size": "1"}]}),
    ]
    with serving(server.handle) as port:
        point_at(monkeypatch, port)
        stream = private_stream()
        stream.connect()
        assert stream.wait(5) is True
        assert stream.wait(0.2) is False
        stream.close()
    auth, subscribe = server.received[:2]
    assert auth["op"] == "auth"
    assert auth["args"][:2] == [KEY, 1_010_000]
    assert subscribe["args"] == [
        "position.linear",
        "execution.linear",
        "order.linear",
        "wallet",
    ]


@pytest.mark.parametrize("op", ["auth", "subscribe"])
def test_a_refusal_is_an_error(monkeypatch: pytest.MonkeyPatch, op: str) -> None:
    server = Server()
    server.refuse = {op}
    with serving(server.handle) as port:
        point_at(monkeypatch, port)
        with pytest.raises(StreamError) as caught:
            private_stream().connect()
    assert caught.value.kind == op
    assert (caught.value.__cause__, caught.value.__context__) == (None, None)


def test_a_redirect_is_not_followed(monkeypatch: pytest.MonkeyPatch) -> None:
    server = Server()

    def redirect(connection: ServerConnection, request: Request) -> Response:
        response = connection.respond(HTTPStatus.FOUND, "moved")
        response.headers["Location"] = f"ws://127.0.0.1:{target}/v5/private"
        return response

    with (
        serving(server.handle) as target,
        serving(server.handle, process_request=redirect) as port,
    ):
        point_at(monkeypatch, port)
        with pytest.raises(StreamError) as caught:
            private_stream().connect()
    assert caught.value.kind == "connect"
    assert server.received == []


def test_proxy_variables_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        nobody = closed.getsockname()[1]
    for name in ("http_proxy", "https_proxy", "ws_proxy", "wss_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, f"http://127.0.0.1:{nobody}")
    server = Server()
    with serving(server.handle) as port:
        point_at(monkeypatch, port)
        stream = private_stream()
        stream.connect()
        stream.close()
    assert server.received


def test_silence_is_noticed_and_a_ping_goes_out(monkeypatch: pytest.MonkeyPatch) -> None:
    server = Server()
    server.mute = True
    offset = [0.0]

    with serving(server.handle) as port:
        point_at(monkeypatch, port)
        stream = private_stream(clock=lambda: time.monotonic() + offset[0])
        stream.connect()
        offset[0] = 21
        assert stream.wait(0.5) is False
        assert server.received[-1] == {"op": "ping"}
        offset[0] = 100  # after a long round: the ping first gets its time
        assert stream.wait(0.2) is False
        offset[0] = 106
        with pytest.raises(StreamError) as caught:
            stream.wait(1)
        stream.close()
    assert caught.value.kind == "silent"


def test_a_closed_connection_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def hang_up(connection: ServerConnection) -> None:
        for raw in connection:
            op = json.loads(raw)["op"]
            connection.send(json.dumps({"op": op, "success": True}))
            if op == "subscribe":
                return

    with serving(hang_up) as port:
        point_at(monkeypatch, port)
        stream = private_stream()
        stream.connect()
        with pytest.raises(StreamError) as caught:
            stream.wait(5)
    assert caught.value.kind == "closed"


def test_nothing_secret_is_logged_at_debug(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    server = Server()
    with serving(server.handle, logger=_silent()) as port:
        point_at(monkeypatch, port)
        stream = private_stream()
        stream.connect()
        stream.wait(0.1)
        stream.close()
    auth = server.received[0]["args"]
    for record in caplog.records:
        text = record.getMessage()
        assert KEY not in text, record.name
        assert SECRET not in text, record.name
        assert str(auth[2]) not in text, record.name


def _silent() -> logging.Logger:
    """The test server's own frames are not what is being tested."""
    logger = logging.getLogger("tests.account_stream.server")
    logger.setLevel(logging.CRITICAL)
    logger.propagate = False
    return logger


def test_the_guard_refuses_another_host() -> None:
    with pytest.raises(AssertionError):
        reconnect("ws://example.com/v5/private", proxy=None).connect()
