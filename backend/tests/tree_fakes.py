"""Fakes for the Tree News tests: invented messages from invented handles, a local websocket
server, and one that completes the handshake and then says nothing. No test reaches Tree."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import socket as sockets
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from http import HTTPStatus
from typing import Any

from websockets.sync.server import ServerConnection, serve

from tests.news_fakes import NOW

_X_EPOCH_MS = 1288834974657


def millis(at: datetime) -> int:
    return int(at.timestamp() * 1000)


def number(at: datetime = NOW, serial: int = 1) -> str:
    """A post number that holds `at`."""
    return str(((millis(at) - _X_EPOCH_MS) << 22) + serial)


def post(
    handle: str = "WuBlockchain",
    text: str = "Bitcoin does something",
    *,
    at: datetime = NOW,
    serial: int = 1,
    **info: bool,
) -> dict[str, Any]:
    ident = number(at, serial)
    return {
        "_id": ident,
        "title": f"Invented Name (@{handle})",
        "body": text,
        "link": f"https://twitter.com/{handle}/status/{ident}",
        "info": info,
        "time": millis(at),
    }


def notice(
    title: str = "Invented exchange lists a bitcoin product",
    *,
    at: datetime = NOW,
    url: str = "https://www.okx.com/help/invented",
    ident: str = "n1",
) -> dict[str, Any]:
    return {
        "_id": ident,
        "title": title,
        "en": title,
        "source": "Exchanges",
        "sourceName": "OKX",
        "url": url,
        "time": millis(at),
    }


def article(title: str, url: str, *, at: datetime = NOW, ident: str = "a1") -> dict[str, Any]:
    return {"_id": ident, "title": title, "source": "Blogs", "url": url, "time": millis(at)}


def truth(
    handle: str = "realDonaldTrump", text: str = "Invented words on bitcoin", *, serial: int = 1
) -> dict[str, Any]:
    ident = str((millis(NOW) << 16) + serial)
    return {
        "_id": ident,
        "source": "Twitter",
        "title": f"Invented Name (@{handle}): {text}",
        "url": f"https://truthsocial.com/@{handle}/{ident}",
        "info": {"isReply": False, "isRetweet": False, "isQuote": False, "truthId": "1"},
        "time": millis(NOW),
    }


def quoting(text: str, quoted: str, *, handle: str = "WuBlockchain") -> dict[str, Any]:
    """A quoted post as it comes: the other account's words apart, the address ending in "#"."""
    message = post(handle, "", isQuote=True)
    message["title"] = f"Invented Name (@{handle}): {text}"
    del message["body"]
    message["url"] = message.pop("link") + "#"
    message["info"]["quotedUser"] = {"screen_name": "invented_other", "text": quoted}
    return message


def quiet_server_logger() -> logging.Logger:
    """The local server would log the login it receives: its lines go nowhere."""
    logger = logging.getLogger("tests.tree_server")
    logger.propagate = False
    logger.setLevel(logging.CRITICAL + 1)
    return logger


@contextmanager
def server(handler: Callable[[ServerConnection], None], *, refuse: bool = False) -> Iterator[str]:
    """A websocket server on this machine; `refuse`: the handshake is answered with 401."""

    def process(connection: ServerConnection, _request: Any) -> Any:
        return connection.respond(HTTPStatus.UNAUTHORIZED, "no\n") if refuse else None

    with serving(handler, process) as url:
        yield url


@contextmanager
def serving(
    handler: Callable[[ServerConnection], None], process: Callable[..., Any]
) -> Iterator[str]:
    """`process` sees the handshake first and may answer it."""
    with serve(
        handler, "127.0.0.1", 0, process_request=process, logger=quiet_server_logger()
    ) as running:
        thread = threading.Thread(target=running.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"ws://127.0.0.1:{running.socket.getsockname()[1]}"
        finally:
            running.shutdown()


def send(connection: ServerConnection, *messages: Any) -> None:
    for message in messages:
        connection.send(message if isinstance(message, str) else json.dumps(message))


@contextmanager
def deaf_server() -> Iterator[str]:
    """Accepts the websocket and then answers nothing, pings included."""
    listener = sockets.create_server(("127.0.0.1", 0))
    held: list[sockets.socket] = []

    def run() -> None:
        try:
            connection, _ = listener.accept()
        except OSError:
            return
        held.append(connection)
        request = b""
        while b"\r\n\r\n" not in request:
            request += connection.recv(4096)
        key = next(
            line.split(b":", 1)[1].strip()
            for line in request.split(b"\r\n")
            if line.lower().startswith(b"sec-websocket-key:")
        )
        digest = hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest()  # noqa: S324
        connection.sendall(
            b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            b"Sec-WebSocket-Accept: " + base64.b64encode(digest) + b"\r\n\r\n"
        )

    threading.Thread(target=run, daemon=True).start()
    try:
        yield f"ws://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        listener.close()
        for connection in held:
            connection.close()
