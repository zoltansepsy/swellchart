"""How account traffic reaches Bybit (M9·1). The only module of the account sync that opens a
connection: `client` and `stream` are handed a `Route` and cannot make one up, so a member's key
has no way out but the one chosen here."""

from __future__ import annotations

import socket
from typing import Protocol

import httpx

from swellchart.account import hosts

HOST = hosts.BYBIT  # looked up at call time, so that tests can point it nowhere


class Route(Protocol):
    def ready(self) -> bool:
        """Whether a call may be made now. May wait a little for a connection that is starting."""

    def transport(self) -> httpx.BaseTransport: ...

    def stream_socket(self, timeout: float) -> socket.socket:
        """Connected, no TLS yet, blocking."""


class DirectRoute:
    """From the worker's own address."""

    def ready(self) -> bool:
        return True

    def transport(self) -> httpx.BaseTransport:
        return httpx.HTTPTransport(trust_env=False)

    def stream_socket(self, timeout: float) -> socket.socket:
        sock = socket.create_connection((HOST.stream, 443), timeout)
        sock.settimeout(None)  # websockets does this only for the sockets it opens
        return sock
