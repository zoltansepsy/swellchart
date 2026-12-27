"""The websocket to Tree News: one address, a login when there is a key, and our own pings.

The library would follow redirects, use a proxy from the environment and, at DEBUG, log every
frame, the login with the key in it included. All three are switched off, as for the account
stream. A `TreeError` carries a kind and numbers, never text from the other side, and is raised
outside every `except`.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Final, Literal

from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import ClientConnection, reconnect

# Fixed in code. The other address Tree names is for paying subscribers and is not used.
URL: Final = "wss://news.treeofalpha.com/ws"
PING_EVERY_S: Final = 20.0
PONG_WITHIN_S: Final = 45.0
OPEN_TIMEOUT_S: Final = 10.0
MAX_MESSAGE: Final = 2**20

Kind = Literal["connect", "refused", "closed", "no_pong"]
_REFUSED_STATUS: Final = frozenset({401, 403})


class TreeError(Exception):
    """`code` is the HTTP status of a refused handshake, or the websocket's close code."""

    def __init__(self, kind: Kind, code: int | None = None) -> None:
        super().__init__(f"tree: {kind}" + ("" if code is None else f" ({code})"))
        self.kind: Kind = kind
        self.code = code


def _refused(close_code: int) -> bool:
    """Policy violation, or a code of the application's own."""
    return close_code == 1008 or 4000 <= close_code < 5000


class _NoRedirects(reconnect):
    def process_redirect(self, exc: Exception) -> Exception | str:
        return exc


def _wire_logger() -> logging.Logger:
    """The library's own lines go nowhere. Set before each connection, which reads the level."""
    logger = logging.getLogger("swellchart.news.tree.wire")
    logger.setLevel(logging.CRITICAL + 1)
    logger.propagate = False
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    return logger


class Socket:
    """One connection. Not shared between threads."""

    def __init__(self, *, url: str = URL, clock: Callable[[], float] = time.monotonic) -> None:
        self._url = url
        self._clock = clock
        self._connection: ClientConnection | None = None
        self._pings: list[tuple[float, threading.Event]] = []
        self._pinged = 0.0
        self.alive_at = 0.0  # when the other side was last heard: handshake, message or pong
        self.measure = False  # tree-check alone wants every round trip
        self.round_trips: list[float] = []  # seconds, one per answered ping, when measured

    def open(self, key: str | None) -> None:
        connection = None
        failure: TreeError | None = None
        try:
            connector = _NoRedirects(
                self._url,
                proxy=None,
                open_timeout=OPEN_TIMEOUT_S,
                close_timeout=2,
                ping_interval=None,  # our own, below
                max_size=MAX_MESSAGE,
                max_queue=1024,
                logger=_wire_logger(),
            )
            connection = connector.connect()
            connection.pending_legacy_warning = False  # closed by `close`, not by a `with`
            if key:
                connection.send(f"login {key}")
        except InvalidStatus as error:
            status = error.response.status_code
            failure = TreeError("refused" if status in _REFUSED_STATUS else "connect", status)
        except Exception:
            failure = TreeError("connect")
        if connection is None or failure is not None:
            if connection is not None:  # the login did not go out
                connection.close()
            raise failure or TreeError("connect")
        self._connection = connection
        self._pings = []
        self.alive_at = self._pinged = self._clock()

    def receive(self, timeout: float) -> str | bytes | None:
        """The next message, or None when none came in time. Pings when one is due."""
        connection = self._connection
        if connection is None:
            raise TreeError("closed")
        message: str | bytes | None = None
        failure: TreeError | None = None
        try:
            message = connection.recv(timeout)
        except TimeoutError:
            pass
        except ConnectionClosed as error:
            received = error.rcvd
            code = None if received is None else received.code
            failure = TreeError("refused" if code and _refused(code) else "closed", code)
        except Exception:
            failure = TreeError("closed")
        if failure is not None:
            raise failure
        if message is not None:
            self.alive_at = self._clock()
        self._keep_alive(connection)
        return message

    def _keep_alive(self, connection: ClientConnection) -> None:
        now = self._clock()
        answered = [sent for sent, pong in self._pings if pong.is_set()]
        if answered:
            if self.measure:
                self.round_trips.append(connection.latency)
            self.alive_at = now
            # A pong answers every ping before it too.
            self._pings = [(s, p) for s, p in self._pings if s > max(answered)]
        if self._pings and now - self._pings[0][0] >= PONG_WITHIN_S:
            raise TreeError("no_pong")
        if now - self._pinged >= PING_EVERY_S:
            pong: threading.Event | None = None
            try:
                pong = connection.ping()
            except Exception:
                pong = None
            if pong is None:
                raise TreeError("closed")
            self._pings.append((now, pong))
            self._pinged = now

    def close(self) -> None:
        connection, self._connection = self._connection, None
        if connection is None:
            return
        try:
            connection.close()
        except Exception as error:
            logging.getLogger("swellchart.worker").debug("tree: closing: %s", type(error).__name__)
