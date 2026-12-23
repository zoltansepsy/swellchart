"""The single way out (M9·1): account reads and the stream through a real tunnel to Bybit hosts that
exist only here, and nothing at all when the tunnel is not up."""

from __future__ import annotations

import ast
import inspect
import logging
import socket
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Any

import certifi
import httpx
import pytest
from websockets.http11 import Request, Response
from websockets.sync.server import ServerConnection, serve

from swellchart.account import client as client_module
from swellchart.account import relay as relay_module
from swellchart.account import route as route_module
from swellchart.account import stream as stream_module
from swellchart.account.client import BybitReader, CallGate, PublicCallError, server_time
from swellchart.account.errors import BybitError
from swellchart.account.relay import RelaySettings, RelayTunnel
from swellchart.account.route import DirectRoute, RelayRoute, route_from
from swellchart.account.seal import ApiKey
from swellchart.account.stream import PrivateStream, StreamError, try_stream
from swellchart.env import RelaySecrets
from tests.bybit_fakes import KEY, NOW, POSITION, SECRET, FakeBybit, Sleeps
from tests.relay_fakes import (
    Cable,
    FakeRelay,
    certificate,
    https_bybit,
    keypair,
    server_context,
    wait_until,
)
from tests.test_account_client import chain_text
from tests.test_account_stream import LocalRoute, Server, _silent, point_at, serving

NAME = "bybit.invalid"  # what `no_real_bybit` calls both of Bybit's hosts
READS = ("key_facts", "account_info", "wallet", "positions", "orders", "fee_rates")


@dataclass
class World:
    fake: FakeBybit
    stream: Server
    relay: FakeRelay
    cable: Cable
    routes: list[RelayRoute]
    cut_before_usdc: bool = False

    def answer(self, request: httpx.Request) -> httpx.Response:
        if self.cut_before_usdc and request.url.params.get("settleCoin") == "USDC":
            self.cut_before_usdc = False
            self.cable.cut()
        return self.fake(request)

    def settings(self, **changes: Any) -> RelaySettings:
        return self.relay.settings(**{"port": self.cable.port} | changes)

    def route(self, rest: str, stream: str, *, start: bool = True, **changes: Any) -> RelayRoute:
        tunnel = RelayTunnel(self.settings(**changes), {"rest": rest, "stream": stream})
        found = RelayRoute(tunnel)
        self.routes.append(found)
        if start:
            tunnel.start()
        return found


@dataclass
class Bybit:
    """The servers, a relay to them and a route through it."""

    world: World
    rest: str
    stream_target: str

    def route(self, **options: Any) -> RelayRoute:
        return self.world.route(self.rest, self.stream_target, **options)


@pytest.fixture
def trusted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    """A certificate for Bybit's name, and its CA trusted by httpx and by websockets."""
    paths = certificate(tmp_path / "tls", NAME)
    monkeypatch.setattr(certifi, "where", lambda: str(paths[0]))
    monkeypatch.setenv("SSL_CERT_FILE", str(paths[0]))
    return paths


@pytest.fixture
def bybit(tmp_path: Path, trusted: tuple[Path, Path, Path]) -> Iterator[Bybit]:
    yield from servers(tmp_path, trusted)


def servers(tmp_path: Path, paths: tuple[Path, Path, Path]) -> Iterator[Bybit]:
    _, leaf, key = paths
    fake, stream = FakeBybit(), Server()
    holder: list[World] = []
    with (
        https_bybit(lambda request: holder[0].answer(request), server_context(leaf, key)) as rest,
        serve(
            stream.handle, "127.0.0.1", 0, ssl=server_context(leaf, key), logger=_silent()
        ) as websocket,
    ):
        thread = threading.Thread(target=websocket.serve_forever, daemon=True)
        thread.start()
        targets = (f"127.0.0.1:{rest}", f"127.0.0.1:{websocket.socket.getsockname()[1]}")
        relay = FakeRelay(tmp_path / "relay", *targets)
        cable = Cable(relay.port)
        holder.append(World(fake, stream, relay, cable, []))
        try:
            yield Bybit(holder[0], *targets)
        finally:
            for route in holder[0].routes:
                route.tunnel.stop()
            cable.close()
            relay.close()
            websocket.shutdown()
            thread.join(5)


@pytest.fixture
def no_way_out(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Records and refuses every connection of this process that is not to a unix socket, and
    every name lookup. The client swallows errors, so the list is what a test checks."""
    attempts: list[object] = []
    connect = socket.socket.connect

    def guarded(sock: socket.socket, address: Any) -> None:
        if sock.family != socket.AF_UNIX:
            attempts.append(address)
            raise OSError("no way out")
        connect(sock, address)

    def lookup(host: Any, *args: Any, **kwargs: Any) -> Any:
        attempts.append(host)
        raise OSError("no way out")

    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    return attempts


def a_reader(route: Any, gate: CallGate | None = None) -> BybitReader:
    gate = gate or CallGate(spacing=0, sleep=Sleeps())
    return BybitReader(ApiKey(KEY, SECRET), gate, clock=lambda: NOW, route=route)


def a_stream(route: Any) -> PrivateStream:
    return PrivateStream(ApiKey(KEY, SECRET), now_ms=lambda: 1_000_000, route=route)


def read_everything(reader: BybitReader) -> None:
    for name in READS:
        getattr(reader, name)()
    assert reader.fills(NOW, NOW, 3) is not None


def signing(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Records every use of the key."""
    used: list[str] = []
    headers, auth = ApiKey.headers, ApiKey.stream_auth

    def recorded_headers(key: ApiKey, *args: Any) -> dict[str, str]:
        used.append("headers")
        return headers(key, *args)

    def recorded_auth(key: ApiKey, expires: int) -> str:
        used.append("auth")
        return auth(key, expires)

    monkeypatch.setattr(ApiKey, "headers", recorded_headers)
    monkeypatch.setattr(ApiKey, "stream_auth", recorded_auth)
    return used


def test_every_read_and_the_stream_go_through_the_tunnel(
    bybit: Bybit, no_way_out: list[object]
) -> None:
    route = bybit.route()
    reader = a_reader(route)
    read_everything(reader)
    assert {r.url.host for r in bybit.world.fake.requests} == {NAME}

    bybit.world.stream.push = ['{"topic": "position.linear"}']
    stream = a_stream(route)
    stream.connect()
    assert stream.wait(5) is True
    stream.close()

    seen = len(bybit.world.fake.requests)
    assert server_time(route) == bybit.world.fake.server_time
    try_stream(route)
    [public] = bybit.world.fake.requests[seen:]
    assert not [name for name in public.headers if name.lower().startswith("x-bapi")]
    reader.close()
    assert no_way_out == []


def down_reads_nothing(route: RelayRoute, world: World) -> None:
    reader = a_reader(route)
    for name in READS:
        with pytest.raises(BybitError) as caught:
            getattr(reader, name)()
        assert caught.value.kind == "relay", name
    with pytest.raises(BybitError):
        reader.fills(NOW, NOW, 3)
    with pytest.raises(StreamError) as failed:
        a_stream(route).connect()
    assert failed.value.kind == "connect"
    assert world.fake.requests == []
    assert world.stream.received == []


@pytest.mark.parametrize("state", ["never started", "starting", "refused", "cut", "stopped"])
def test_without_a_tunnel_there_is_no_connection_at_all(
    bybit: Bybit,
    state: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    no_way_out: list[object],
) -> None:
    monkeypatch.setattr(route_module, "READY_WAIT_S", 0.2)
    world = bybit.world
    if state == "never started":
        route = bybit.route(start=False)
    elif state == "starting":
        world.cable.freeze()
        route = bybit.route()
    elif state == "refused":
        route = bybit.route(private_key=keypair(tmp_path / "other")[0])
        wait_until(lambda: route.tunnel.problem)
    elif state == "cut":
        route = bybit.route()
        assert route.tunnel.ready(10)
        world.cable.unplug()
        wait_until(lambda: not route.tunnel.ready())
    else:
        route = bybit.route()
        assert route.tunnel.ready(10)
        route.tunnel.stop()
    used = signing(monkeypatch)
    down_reads_nothing(route, world)
    assert used == []
    assert no_way_out == []


def test_the_guard_above_sees_a_direct_call(no_way_out: list[object]) -> None:
    """The control: a direct route is caught by it."""
    with pytest.raises(BybitError):
        a_reader(DirectRoute()).wallet()
    with pytest.raises(StreamError):
        a_stream(DirectRoute()).connect()
    assert no_way_out


def test_lost_in_the_middle_of_a_round_it_reads_on_through_the_new_tunnel(
    bybit: Bybit, monkeypatch: pytest.MonkeyPatch, no_way_out: list[object]
) -> None:
    monkeypatch.setattr(client_module, "RETRY_DELAY_S", (0.3, 0.3))
    world = bybit.world
    world.fake.pages["/v5/position/list"]["USDC"] = [[POSITION | {"symbol": "BTCPERP"}]]
    world.cut_before_usdc = True
    route = bybit.route()
    reader = a_reader(route, CallGate(spacing=0))
    assert [p.symbol for p in reader.positions()] == ["BTCUSDT", "BTCPERP"]
    assert not world.cut_before_usdc
    assert no_way_out == []


def test_a_hung_tunnel_holds_up_no_other_account(
    bybit: Bybit, monkeypatch: pytest.MonkeyPatch, no_way_out: list[object]
) -> None:
    monkeypatch.setattr(client_module, "TIMEOUT_S", 1.0)
    monkeypatch.setattr(client_module, "RETRY_DELAY_S", (0.1, 0.1))
    monkeypatch.setattr(route_module, "READY_WAIT_S", 0.5)
    world = bybit.world
    gate = CallGate(spacing=0)
    hung, free = bybit.route(), bybit.route(port=world.relay.port)  # the second past the cable
    first, second = a_reader(hung, gate), a_reader(free, gate)
    first.account_info()
    second.account_info()
    world.cable.freeze()

    errors: list[BaseException] = []

    def read() -> None:
        try:
            first.wallet()
        except BybitError as error:
            errors.append(error)

    thread = threading.Thread(target=read)
    began = time.monotonic()
    thread.start()
    time.sleep(0.2)
    second.wallet()
    assert time.monotonic() - began < 1.0
    thread.join(10)
    assert not thread.is_alive()
    assert time.monotonic() - began < 6
    assert [e.kind for e in errors] in (["unavailable"], ["relay"])  # type: ignore[attr-defined]
    assert no_way_out == []


@pytest.mark.parametrize("certified", ["unknown ca", "another name"])
def test_certificates_are_checked_through_the_tunnel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, certified: str
) -> None:
    name = NAME if certified == "unknown ca" else "other.invalid"
    paths = certificate(tmp_path / "tls", name)
    if certified == "another name":
        monkeypatch.setattr(certifi, "where", lambda: str(paths[0]))
        monkeypatch.setenv("SSL_CERT_FILE", str(paths[0]))
    monkeypatch.setattr(client_module, "RETRY_DELAY_S", (0.0, 0.0))
    for bybit in servers(tmp_path, paths):
        route = bybit.route()
        with pytest.raises(BybitError) as caught:
            a_reader(route).wallet()
        assert caught.value.kind == "unavailable"
        with pytest.raises(StreamError) as failed:
            a_stream(route).connect()
        assert failed.value.kind == "connect"
        assert bybit.world.fake.requests == []
        assert bybit.world.stream.received == []


def test_nothing_secret_is_logged_at_debug(
    bybit: Bybit,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(route_module, "READY_WAIT_S", 0.2)
    monkeypatch.setattr(client_module, "RETRY_DELAY_S", (0.0, 0.0))
    errors: list[BaseException] = []
    route = bybit.route()
    assert route.tunnel.ready(10)
    reader = a_reader(route)
    read_everything(reader)
    stream = a_stream(route)
    stream.connect()
    signatures = [r.headers["x-bapi-sign"] for r in bybit.world.fake.requests]
    signatures.append(str(bybit.world.stream.received[0]["args"][2]))
    bybit.world.cable.unplug()
    wait_until(lambda: route.tunnel.problem)
    for call in (reader.wallet, a_stream(route).connect):
        try:
            call()
        except (BybitError, StreamError) as error:
            errors.append(error)
    stream.close()
    bybit.world.cable.mend()
    other = keypair(tmp_path / "other")[0]
    refused = bybit.route(private_key=other)
    wait_until(lambda: refused.tunnel.problem)

    assert len(errors) == 2
    text = "\n".join(
        [record.getMessage() + str(record.exc_info or "") for record in caplog.records]
        + [chain_text(error) for error in errors]
    )
    assert "Bybit relay down" in text
    private = [
        line for key in (bybit.world.relay.private_key, other) for line in key.splitlines()[1:-1]
    ]
    for secret in (KEY, SECRET, *signatures, *private):
        assert secret not in text


@pytest.mark.parametrize(("answer", "status"), [(403, 403), (200, 200), (None, None)])
def test_a_public_call_says_what_answered(
    bybit: Bybit, answer: int | None, status: int | None
) -> None:
    """What `relay-check` reports: Bybit's HTTP status, or that nothing came."""
    route = bybit.route()
    assert route.tunnel.ready(10)
    if answer is None:
        bybit.world.cable.unplug()
    else:
        bybit.world.fake.script["/v5/market/time"] = [httpx.Response(answer, text="not JSON")]
    with pytest.raises(PublicCallError) as caught:
        server_time(route)
    assert caught.value.status == status


def test_a_refused_handshake_keeps_its_status(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbid(connection: ServerConnection, request: Request) -> Response:
        return connection.respond(HTTPStatus.FORBIDDEN, "no")

    with serving(Server().handle, process_request=forbid, logger=_silent()) as port:
        point_at(monkeypatch, port)
        with pytest.raises(StreamError) as caught:
            try_stream(LocalRoute())
    assert caught.value.status == 403


# Only one module opens connections ----------------------------------------------------------------

SOURCE = Path(client_module.__file__).parent
CHECKED = [
    *sorted(SOURCE.glob("*.py")),
    SOURCE.parent / "worker" / "account_jobs.py",
    SOURCE.parent / "admin_cli.py",
]
ONLY_IN = {
    "httpx.HTTPTransport": "route.py",
    "HTTPTransport": "route.py",
    "socket.create_connection": "route.py",
    "create_connection": "route.py",
    "socket.socket": "route.py",
    "httpx.Client": "client.py",
    "subprocess": "relay.py",
    "subprocess.Popen": "relay.py",
}
NOWHERE = {"httpx.get", "httpx.request", "httpx.stream", "httpx.post", "httpx.AsyncClient"}


def names_used(tree: ast.AST) -> Iterator[str]:
    """What a module calls, and what it imports from the modules that can connect."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            yield ast.unparse(node.func)
        elif isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names if alias.name == "subprocess")
        elif isinstance(node, ast.ImportFrom) and node.module in ("httpx", "socket", "subprocess"):
            yield from (f"{node.module}.{alias.name}" for alias in node.names)


def test_only_the_route_opens_connections() -> None:
    assert {path.name for path in CHECKED} >= {"route.py", "client.py", "relay.py", "stream.py"}
    for path in CHECKED:
        for name in names_used(ast.parse(path.read_text(encoding="utf-8"))):
            assert name not in NOWHERE, (path.name, name)
            assert ONLY_IN.get(name, path.name) == path.name, (path.name, name)


@pytest.mark.parametrize("cls", [BybitReader, PrivateStream])
def test_a_route_is_never_left_out(cls: type) -> None:
    assert inspect.signature(cls).parameters["route"].default is inspect.Parameter.empty


def test_the_route_that_is_chosen(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert isinstance(route_from(RelaySecrets(_env_file=None)), DirectRoute)
    monkeypatch.setattr(relay_module.RelayTunnel, "start", lambda self: None)
    route = route_from(
        RelaySecrets(
            _env_file=None,
            bybit_relay_address="192.0.2.7",
            bybit_relay_host_key="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "A" * 43,
            bybit_relay_private_key=keypair(tmp_path / "key")[0],
        )
    )
    assert isinstance(route, RelayRoute)
    command = route.tunnel.command()
    assert any(part.endswith(f"/rest:{NAME}:443") for part in command)
    route.tunnel.stop()
    assert stream_module.HOST.stream == NAME
