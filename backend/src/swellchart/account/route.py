"""How account traffic reaches Bybit (M9·1). The only module of the account sync that opens a
connection: `client` and `stream` are handed a `Route` and cannot make one up, so a member's key
has no way out but the one chosen here."""

from __future__ import annotations

import socket
from typing import Final, Protocol

import httpx

from swellchart.account import hosts
from swellchart.account.relay import RelaySettings, RelayTunnel, relay_settings
from swellchart.env import RelaySecrets

HOST = hosts.BYBIT  # looked up at call time, so that tests can point it nowhere
READY_WAIT_S: Final = 15.0  # a tunnel that is just starting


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


class RelayRoute:
    """Through the tunnel's unix sockets. A client built on one never looks up a name or opens a
    TCP connection, so there is no way past the tunnel."""

    def __init__(self, tunnel: RelayTunnel) -> None:
        self.tunnel = tunnel

    def ready(self) -> bool:
        return self.tunnel.ready(READY_WAIT_S)

    def transport(self) -> httpx.BaseTransport:
        return httpx.HTTPTransport(uds=self.tunnel.path("rest"), trust_env=False)

    def stream_socket(self, timeout: float) -> socket.socket:
        if not self.ready():
            raise ConnectionError("the relay is down")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout)
            sock.connect(self.tunnel.path("stream"))
        except OSError:
            sock.close()
            raise
        sock.settimeout(None)
        return sock


def relay_route(settings: RelaySettings) -> RelayRoute:
    """A started tunnel to `HOST`'s two hosts and nothing else."""
    tunnel = RelayTunnel(settings, {"rest": f"{HOST.rest}:443", "stream": f"{HOST.stream}:443"})
    tunnel.start()
    return RelayRoute(tunnel)


def route_from(secrets: RelaySecrets) -> Route:
    """Directly only when no relay variable is set; half a setting raises."""
    settings = relay_settings(secrets)
    return DirectRoute() if settings is None else relay_route(settings)
