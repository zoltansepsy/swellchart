"""Bybit's private stream (M9·1). A message only says "something changed, read again": nothing in
it is kept, so a lost, repeated or reordered message cannot leave a wrong row.

The library would follow redirects, use a proxy from the environment and, at DEBUG, log every
frame, the auth message with the key in it included. All three are switched off here. A
`StreamError` carries a kind and no cause, and is raised outside every `except`.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from typing import Any, Final, Literal, Protocol

from websockets.exceptions import InvalidStatus
from websockets.sync.client import ClientConnection, reconnect

from swellchart.account import hosts
from swellchart.account.route import Route
from swellchart.account.seal import ApiKey

HOST = hosts.BYBIT  # looked up at call time, so that tests can point it nowhere

TOPICS: Final = ("position.linear", "execution.linear", "order.linear", "wallet")
PING_EVERY_S: Final = 20.0
SILENT_AFTER_S: Final = 45.0
PONG_WITHIN_S: Final = 5.0
OPEN_TIMEOUT_S: Final = 10.0
AUTH_VALID_MS: Final = 10_000
_CHANGES: Final = frozenset({"position", "execution", "order", "wallet"})

StreamKind = Literal["connect", "auth", "subscribe", "silent", "closed"]


class StreamError(Exception):
    """`status` is the HTTP status of a handshake that was answered and refused."""

    def __init__(self, kind: StreamKind, status: int | None = None) -> None:
        super().__init__(f"private stream: {kind}")
        self.kind: StreamKind = kind
        self.status = status


class Stream(Protocol):
    def connect(self) -> None: ...

    def wait(self, timeout: float) -> bool: ...

    def close(self) -> None: ...


def _url() -> str:
    return f"wss://{HOST.stream}/v5/private"


class _NoRedirects(reconnect):
    def process_redirect(self, exc: Exception) -> Exception | str:
        return exc


def _wire_logger() -> logging.Logger:
    """The library's own lines go nowhere. Set before each connection, which reads the level."""
    logger = logging.getLogger("swellchart.account.stream.wire")
    logger.setLevel(logging.WARNING)
    logger.propagate = False
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    return logger


def _open(route: Route) -> ClientConnection:
    """The websocket handshake, TLS to Bybit's name included, on a socket of the route's."""
    connection = None
    status: int | None = None
    try:
        connector = _NoRedirects(
            _url(),
            sock=route.stream_socket(OPEN_TIMEOUT_S),
            proxy=None,
            open_timeout=OPEN_TIMEOUT_S,
            close_timeout=2,
            ping_interval=None,  # Bybit's own ping, below
            max_size=4 * 2**20,
            max_queue=1024,
            logger=_wire_logger(),
        )
        connection = connector.connect()
    except InvalidStatus as error:
        status = error.response.status_code
    except Exception as error:
        logging.getLogger(__name__).debug("connecting: %s", type(error).__name__)
    if connection is None:
        raise StreamError("connect", status)
    connection.pending_legacy_warning = False  # closed by `close`, not by a `with`
    return connection


def try_stream(route: Route) -> None:
    """The handshake without a key: whether the way to the stream works."""
    _open(route).close()


class PrivateStream:
    def __init__(
        self,
        key: ApiKey,
        *,
        now_ms: Callable[[], int],
        route: Route,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._key = key
        self._now_ms = now_ms
        self._route = route
        self._clock = clock
        self._socket: ClientConnection | None = None
        self._pinged = self._heard = 0.0

    def connect(self) -> None:
        """TLS, auth, subscribe."""
        self.close()
        self._open()
        try:
            self._ask(self._key.stream_auth(self._now_ms() + AUTH_VALID_MS), "auth")
            self._ask(json.dumps({"op": "subscribe", "args": list(TOPICS)}), "subscribe")
        except StreamError:
            self.close()
            raise

    def wait(self, timeout: float) -> bool:
        """Whether something about the account changed within `timeout` seconds."""
        deadline = self._clock() + timeout
        while True:
            now = self._clock()
            if now - self._pinged >= PING_EVERY_S:
                self._send(json.dumps({"op": "ping"}))
                self._pinged = now
            message = self._receive(max(0.0, min(deadline - now, 1.0)))
            if message is not None:
                topic = message.get("topic")
                if isinstance(topic, str) and topic.split(".", 1)[0] in _CHANGES:
                    return True
            elif self._silent():
                raise StreamError("silent")
            if self._clock() >= deadline:
                return False

    def _silent(self) -> bool:
        """Nothing for 45 seconds, a ping sent just now included. After a long round nothing was
        listened to for a while, so the ping gets its time to be answered first."""
        now = self._clock()
        return now - self._heard >= SILENT_AFTER_S and now - self._pinged >= PONG_WITHIN_S

    def close(self) -> None:
        socket, self._socket = self._socket, None
        if socket is None:
            return
        try:
            socket.close()
        except Exception as error:
            logging.getLogger(__name__).debug("closing the stream: %s", type(error).__name__)

    def _open(self) -> None:
        self._socket = _open(self._route)
        self._pinged = self._heard = self._clock()

    def _ask(self, message: str, op: Literal["auth", "subscribe"]) -> None:
        """Sends and waits for Bybit to say yes."""
        self._send(message)
        deadline = self._clock() + OPEN_TIMEOUT_S
        while self._clock() < deadline:
            answer = self._receive(1.0)
            if answer is not None and answer.get("op") == op:
                if answer.get("success") is True:
                    return
                break
        raise StreamError(op)

    def _send(self, message: str) -> None:
        sent = False
        if self._socket is not None:
            try:
                self._socket.send(message)
                sent = True
            except Exception as error:
                logging.getLogger(__name__).debug("sending: %s", type(error).__name__)
        if not sent:
            raise StreamError("closed")

    def _receive(self, timeout: float) -> dict[str, Any] | None:
        """The next message, or None when none came in time or it is not a JSON object."""
        raw: str | bytes | None = None
        failed = self._socket is None
        if self._socket is not None:
            try:
                raw = self._socket.recv(timeout)
            except TimeoutError:
                return None
            except Exception:
                failed = True
        if failed:
            raise StreamError("closed")
        self._heard = self._clock()
        try:
            message = json.loads(raw or "")
        except (ValueError, RecursionError):
            return None
        return message if isinstance(message, dict) else None
