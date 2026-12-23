"""The tunnel to the relay (M9·1): its settings, the child it runs, and what the runbook's service
lets the tunnel's key do. `sshd` runs as the current user on 127.0.0.1."""

from __future__ import annotations

import base64
import json
import os
import socket
import stat
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from swellchart.account import hosts
from swellchart.account import relay as relay_module
from swellchart.account.relay import (
    CAUSES,
    Cause,
    End,
    RelaySettings,
    RelaySettingsError,
    RelayTunnel,
    cause_of,
    relay_settings,
    retry_after,
)
from swellchart.env import RelaySecrets
from tests.relay_fakes import Cable, FakeRelay, keypair, runbook, wait_until

HOST_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "A" * 43


@pytest.fixture(scope="module")
def key(tmp_path_factory: pytest.TempPathFactory) -> str:
    return keypair(tmp_path_factory.mktemp("key") / "key")[0]


def secrets(**values: str) -> RelaySecrets:
    given: dict[str, Any] = {f"bybit_relay_{k}": v for k, v in values.items()}
    return RelaySecrets(_env_file=None, **given)


@pytest.fixture(autouse=True)
def no_relay_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.upper().startswith("BYBIT_RELAY_"):
            monkeypatch.delenv(name)


# Settings -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("blank", ["", "  ", "\n"])
def test_nothing_set_means_directly(blank: str) -> None:
    assert relay_settings(secrets()) is None
    names = ("address", "port", "user", "host_key", "private_key")
    assert relay_settings(secrets(**dict.fromkeys(names, blank))) is None


def complete(key: str) -> dict[str, str]:
    return {"address": "relay.example", "host_key": HOST_KEY, "private_key": key}


@pytest.mark.parametrize("name", ["address", "host_key", "private_key"])
def test_each_required_variable_is_named_when_missing(key: str, name: str) -> None:
    values = complete(key)
    del values[name]
    with pytest.raises(RelaySettingsError, match=f"^BYBIT_RELAY_{name.upper()} is not set$"):
        relay_settings(secrets(**values))


@pytest.mark.parametrize("name", ["port", "user"])
def test_any_variable_alone_is_an_error_not_directly(name: str) -> None:
    with pytest.raises(RelaySettingsError, match="BYBIT_RELAY_ADDRESS is not set"):
        relay_settings(secrets(**{name: "22"}))


def test_the_defaults_and_the_host_keys_comment(key: str) -> None:
    found = relay_settings(secrets(**complete(key) | {"host_key": HOST_KEY + " root@name"}))
    assert found == RelaySettings("relay.example", 22, "swellchart-relay", HOST_KEY, key)
    assert "OPENSSH" not in repr(found)


@pytest.mark.parametrize("address", ["192.0.2.7", "2001:db8::7", "a", "Relay-1.example"])
def test_addresses(key: str, address: str) -> None:
    found = relay_settings(secrets(**complete(key) | {"address": address}))
    assert found is not None
    assert found.address == address


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("address", "-oProxyCommand=x"),
        ("address", "relay example"),
        ("address", "user@relay"),
        ("address", "relay.example."),
        ("address", "fe80::1%eth0"),
        ("port", "0"),
        ("port", "65536"),
        ("port", "22x"),
        ("port", "-1"),
        ("user", "-root"),
        ("user", "a b"),
        ("user", "u" * 33),
        ("host_key", "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQ"),
        ("host_key", HOST_KEY[:-1]),
        ("host_key", "ssh-ed25519 short"),
        ("private_key", "not a key"),
        ("private_key", HOST_KEY),
        ("private_key", "-----BEGIN OPENSSH PRIVATE KEY-----"),
    ],
)
def test_a_bad_value_is_named_and_never_quoted(key: str, name: str, value: str) -> None:
    with pytest.raises(RelaySettingsError) as caught:
        relay_settings(secrets(**complete(key) | {name: value}))
    assert str(caught.value).startswith(f"BYBIT_RELAY_{name.upper()} is not ")
    assert value not in str(caught.value)
    assert (caught.value.__cause__, caught.value.__context__) == (None, None)


@pytest.mark.parametrize(("kind", "passphrase"), [("ed25519", "secret phrase"), ("rsa", "")])
def test_a_key_that_ssh_could_not_use_is_refused(
    tmp_path: Path, kind: str, passphrase: str
) -> None:
    private, _ = keypair(tmp_path / "key", kind=kind, passphrase=passphrase)
    with pytest.raises(RelaySettingsError, match="PRIVATE_KEY is not an Ed25519 key"):
        relay_settings(secrets(**complete(private)))


def test_half_a_key_is_refused(key: str) -> None:
    lines = key.strip().split("\n")
    half = "\n".join([*lines[:2], lines[-1]])
    for value in (half[: len(half) // 2], base64.b64encode(key[:100].encode()).decode()):
        with pytest.raises(RelaySettingsError):
            relay_settings(secrets(**complete(value)))


@pytest.mark.parametrize(
    "change",
    [
        lambda key: key,
        lambda key: key.rstrip("\n"),
        lambda key: key.replace("\n", "\r\n"),
        lambda key: base64.b64encode(key.encode()).decode(),
        lambda key: base64.b64encode(key.rstrip("\n").encode()).decode() + "\n",
    ],
)
def test_the_key_is_taken_as_a_file_or_as_one_line(key: str, change: Any) -> None:
    found = relay_settings(secrets(**complete(change(key))))
    assert found is not None
    assert found.private_key == key


# The causes ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("printed", "was_up", "cause"),
    [
        ("Host key verification failed.\r\n", False, "host_key"),
        (
            "Unable to negotiate with 192.0.2.7 port 22: no matching host key type found.",
            False,
            "host_key",
        ),
        ("channel 1: open failed: administratively prohibited: open failed", True, "forbidden"),
        ("relay@192.0.2.7: Permission denied (publickey).", False, "refused"),
        ("Received disconnect: Too many authentication failures", False, "refused"),
        ("Timeout, server swellchart-relay not responding.", True, "lost"),
        ("ssh: connect to host 192.0.2.7 port 22: Connection refused", False, "unreachable"),
        ("", False, "unreachable"),
        ("", True, "lost"),
    ],
)
def test_causes(printed: str, was_up: bool, cause: Cause) -> None:
    assert cause_of(printed, was_up=was_up) == cause


def test_the_retries() -> None:
    assert [retry_after("lost", n, 1.0) for n in range(1, 6)] == [1, 5, 15, 60, 60]
    for cause in ("host_key", "refused", "forbidden", "no_ssh"):
        assert retry_after(cause, 1, 1.0) == 300
    assert retry_after("unreachable", 2, 1.2) == pytest.approx(6)


# The child ----------------------------------------------------------------------------------------


def a_tunnel(settings: RelaySettings, **options: Any) -> RelayTunnel:
    targets = {"rest": f"{hosts.BYBIT.rest}:443", "stream": f"{hosts.BYBIT.stream}:443"}
    return RelayTunnel(settings, options.pop("targets", targets), **options)


def test_the_command_for_bybits_hosts(key: str) -> None:
    tunnel = a_tunnel(RelaySettings("192.0.2.7", 2222, "relay", HOST_KEY, key))
    try:
        rest, stream = tunnel.path("rest"), tunnel.path("stream")
        folder = os.path.dirname(rest)
        options = [
            "BatchMode=yes",
            "IdentitiesOnly=yes",
            "IdentityAgent=none",
            "PreferredAuthentications=publickey",
            "StrictHostKeyChecking=yes",
            "HostKeyAlias=swellchart-relay",
            "HostKeyAlgorithms=ssh-ed25519",
            f"UserKnownHostsFile={folder}/known_hosts",
            "GlobalKnownHostsFile=/dev/null",
            "UpdateHostKeys=no",
            "ExitOnForwardFailure=yes",
            "ConnectTimeout=10",
            "ConnectionAttempts=1",
            "ServerAliveInterval=15",
            "ServerAliveCountMax=3",
            "ControlMaster=no",
            "ControlPath=none",
            "LogLevel=INFO",
        ]
        assert tunnel.command() == [
            *("ssh", "-F", "none", "-N", "-T", "-i", f"{folder}/key"),
            *(part for option in options for part in ("-o", option)),
            *("-L", f"{rest}:api.bybit.com:443"),
            *("-L", f"{stream}:stream.bybit.com:443"),
            *("-p", "2222", "-l", "relay", "--", "192.0.2.7"),
        ]
        assert max(len(rest), len(stream)) < 100
    finally:
        tunnel.stop()


STUB = """\
#!{python}
import json, os, socket, stat, sys, time
folder = os.path.dirname(sys.argv[sys.argv.index("-i") + 1])
key = os.path.join(folder, "key")
with open(key) as file:
    text = file.read()
record = {{
    "environment": dict(os.environ),
    "key": text,
    "key_mode": stat.S_IMODE(os.stat(key).st_mode),
    "folder_mode": stat.S_IMODE(os.stat(folder).st_mode),
}}
with open({record!r}, "w") as file:
    json.dump(record, file)
if {fail}:
    sys.stderr.write("Permission denied (publickey).\\n")
    sys.exit(255)
made = []
for i, part in enumerate(sys.argv):
    if part == "-L":
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(sys.argv[i + 1].split(":")[0])
        made.append(sock)
time.sleep(60)
"""


@pytest.mark.parametrize("fail", [False, True])
def test_what_the_child_is_given(
    tmp_path: Path, key: str, fail: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://a-secret")
    record = tmp_path / "record.json"
    stub = tmp_path / "ssh"
    stub.write_text(STUB.format(python=sys.executable, record=str(record), fail=fail))
    stub.chmod(0o700)
    tunnel = a_tunnel(RelaySettings("192.0.2.7", 22, "relay", HOST_KEY, key), ssh=str(stub))
    folder = Path(tunnel.path("rest")).parent
    try:
        tunnel.start()
        if fail:
            wait_until(lambda: tunnel.problem)
            assert tunnel.problem == CAUSES["refused"]
            assert not tunnel.ready()
        else:
            assert tunnel.ready(10)
        assert not (folder / "key").exists()  # gone once up, and after a failed start
        seen = json.loads(record.read_text())
        assert set(seen["environment"]) == {"PATH", "LC_ALL"}
        assert seen["key"] == key
        assert (seen["key_mode"], seen["folder_mode"]) == (0o600, 0o700)
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    finally:
        tunnel.stop()
    assert not folder.exists()


# Against a real sshd ------------------------------------------------------------------------------


class Listener:
    """Something behind the relay that counts who reaches it."""

    def __init__(self, path: str | None = None) -> None:
        if path is None:
            self.sock = socket.create_server(("127.0.0.1", 0))
            self.address = f"127.0.0.1:{self.sock.getsockname()[1]}"
        else:
            self.sock = socket.socket(socket.AF_UNIX)
            self.sock.bind(path)
            self.sock.listen()
            self.address = path

    def reached(self, within: float = 0.3) -> bool:
        self.sock.settimeout(within)
        try:
            connection, _ = self.sock.accept()
        except TimeoutError:
            return False
        connection.close()
        return True


@pytest.fixture
def short_folder() -> Iterator[Path]:
    """For unix sockets, whose paths may have 107 characters."""
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        yield Path(folder)


@pytest.fixture
def relay(tmp_path: Path) -> Iterator[FakeRelay]:
    rest, stream = Listener(), Listener()
    found = FakeRelay(tmp_path / "relay", rest.address, stream.address)
    yield found
    found.close()
    rest.sock.close()
    stream.sock.close()


@pytest.fixture
def cable(relay: FakeRelay) -> Iterator[Cable]:
    found = Cable(relay.port)
    yield found
    found.close()


@pytest.fixture
def tunnels() -> Iterator[list[RelayTunnel]]:
    found: list[RelayTunnel] = []
    yield found
    for tunnel in found:
        tunnel.stop()


def started(tunnels: list[RelayTunnel], settings: RelaySettings, **options: Any) -> RelayTunnel:
    tunnel = a_tunnel(settings, **options)
    tunnels.append(tunnel)
    tunnel.start()
    return tunnel


def never_up(tunnel: RelayTunnel, cause: Cause) -> None:
    def failed() -> bool:
        assert not tunnel.ready()
        assert not os.path.exists(tunnel.path("rest"))
        return tunnel.problem is not None

    wait_until(failed, 15)
    assert tunnel.problem == CAUSES[cause]


def test_a_dead_ssh_is_not_ready_before_the_thread_notices(key: str) -> None:
    class Ended:
        def poll(self) -> int:
            return 255

    tunnel = RelayTunnel(RelaySettings("127.0.0.1", 2222, "u", HOST_KEY, key), {})
    try:
        tunnel._up.set()
        tunnel._process = Ended()  # type: ignore[assignment]
        assert not tunnel.ready()
    finally:
        tunnel.stop()


def test_the_runbooks_unit_keeps_what_it_needs() -> None:
    """Each of these was found by running the unit: none may be tidied away."""
    lines = runbook("/etc/systemd/system/swellchart-relay.service").splitlines()
    assert {
        "Type=notify",
        "SyslogIdentifier=swellchart-relay",
        "RuntimeDirectory=swellchart-relay",
        "TemporaryFileSystem=/run:mode=0755",
        "BindReadOnlyPaths=/run/swellchart-relay:/run/sshd -/run/systemd/resolve "
        "-/run/resolvconf -/run/NetworkManager",
        "BindPaths=/run/systemd/notify",
        "TasksMax=64",
        "MemoryMax=128M",
    } <= set(lines)
    (start,) = [line for line in lines if line.startswith("ExecStart=")]
    assert "-E /proc/self/fd/2" in start
    assert "-e" not in start.replace("'", " ").split()


def test_it_comes_up(relay: FakeRelay, tunnels: list[RelayTunnel]) -> None:
    tunnel = started(tunnels, relay.settings())
    assert tunnel.ready(10), tunnel.problem
    assert tunnel.problem is None


def test_another_host_key_is_never_accepted(
    relay: FakeRelay, tunnels: list[RelayTunnel], tmp_path: Path
) -> None:
    other = " ".join(keypair(tmp_path / "other")[1].split()[:2])
    never_up(started(tunnels, relay.settings(host_key=other)), "host_key")


def test_a_key_the_relay_does_not_know(
    relay: FakeRelay, tunnels: list[RelayTunnel], tmp_path: Path
) -> None:
    other = keypair(tmp_path / "other")[0]
    never_up(started(tunnels, relay.settings(private_key=other)), "refused")


def test_without_the_ssh_program(relay: FakeRelay, tunnels: list[RelayTunnel]) -> None:
    never_up(started(tunnels, relay.settings(), ssh="/nonexistent/ssh"), "no_ssh")


def test_a_relay_that_never_speaks(
    relay: FakeRelay, tunnels: list[RelayTunnel], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(relay_module, "START_WITHIN_S", 1.0)
    silent = socket.create_server(("127.0.0.1", 0))
    try:
        began = time.monotonic()
        tunnel = started(tunnels, relay.settings(port=silent.getsockname()[1]))
        never_up(tunnel, "unreachable")
        assert time.monotonic() - began < 8
        assert tunnel._process is not None
        assert tunnel._process.poll() is not None
    finally:
        silent.close()


def test_a_cut_is_noticed_and_it_comes_back(
    relay: FakeRelay, cable: Cable, tunnels: list[RelayTunnel]
) -> None:
    tunnel = started(tunnels, relay.settings(port=cable.port))
    assert tunnel.ready(10), tunnel.problem
    cable.unplug()
    wait_until(lambda: not tunnel.ready(), 2)
    wait_until(lambda: tunnel.problem, 5)
    cable.mend()
    assert tunnel.ready(20), tunnel.problem


def test_a_hung_connection_is_found_and_replaced(
    relay: FakeRelay, cable: Cable, tunnels: list[RelayTunnel]
) -> None:
    tunnel = started(tunnels, relay.settings(port=cable.port), alive_every=1)
    assert tunnel.ready(10), tunnel.problem
    cable.freeze()
    wait_until(lambda: tunnel.problem, 6)
    assert tunnel.problem == CAUSES["lost"]
    assert not tunnel.ready()
    cable.mend()
    assert tunnel.ready(20), tunnel.problem


def test_stop_ends_the_process_and_removes_everything(
    relay: FakeRelay, tunnels: list[RelayTunnel]
) -> None:
    tunnel = started(tunnels, relay.settings())
    assert tunnel.ready(10), tunnel.problem
    process = tunnel._process
    folder = Path(tunnel.path("rest")).parent
    tunnel.stop()
    tunnel.stop()
    assert process is not None
    assert process.poll() is not None
    assert not folder.exists()
    assert not tunnel.ready(1)


def test_a_target_the_relay_does_not_permit_ends_the_tunnel(
    relay: FakeRelay, tunnels: list[RelayTunnel]
) -> None:
    other = Listener()
    try:
        targets = {"rest": other.address, "stream": other.address}
        tunnel = started(tunnels, relay.settings(), targets=targets)
        assert tunnel.ready(10), tunnel.problem
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(tunnel.path("rest"))
            wait_until(lambda: tunnel.problem, 5)
        assert tunnel.problem == CAUSES["forbidden"]
        assert not tunnel.ready()
        assert not other.reached()
    finally:
        other.sock.close()


@pytest.mark.parametrize("end", ["rest", "stream"])
def test_a_socket_that_disappears_ends_the_tunnel_and_it_comes_back(
    relay: FakeRelay, tunnels: list[RelayTunnel], end: End
) -> None:
    tunnel = started(tunnels, relay.settings())
    assert tunnel.ready(10), tunnel.problem
    os.unlink(tunnel.path(end))
    wait_until(lambda: tunnel.problem, 5)
    assert tunnel.problem == CAUSES["lost"]
    wait_until(lambda: tunnel.ready() and os.path.exists(tunnel.path(end)), 10)


def test_idle_connections_from_one_address_do_not_keep_the_worker_out(
    relay: FakeRelay, tunnels: list[RelayTunnel], caplog: pytest.LogCaptureFixture
) -> None:
    """120 from another address of this machine, more than `MaxStartups` allows in all: only five
    are let in to sign in, and the tunnel comes up at its first try."""
    idle = []
    try:
        for _ in range(120):
            sock = socket.socket()
            idle.append(sock)
            sock.settimeout(10)
            sock.bind(("127.0.0.2", 0))
            sock.connect(("127.0.0.1", relay.port))
        assert sum(sock.recv(4) == b"SSH-" for sock in idle) == 5
        tunnel = started(tunnels, relay.settings())
        assert tunnel.ready(10), tunnel.problem
        assert "Bybit relay down" not in caplog.text
    finally:
        for sock in idle:
            sock.close()


# The key can do nothing else ----------------------------------------------------------------------


@pytest.fixture
def behind(short_folder: Path) -> Iterator[dict[str, Listener]]:
    found = {
        "rest": Listener(),
        "stream": Listener(),
        "other": Listener(),
        "unix": Listener(str(short_folder / "db.sock")),
    }
    yield found
    for listener in found.values():
        listener.sock.close()


def refused(relay: FakeRelay, *args: str) -> str:
    process = relay.attempt(*args)
    _, printed = process.communicate(timeout=20)
    assert process.returncode == 255, printed.decode()
    return printed.decode()


def test_the_key_gets_no_terminal_command_or_other_target(
    tmp_path: Path, behind: dict[str, Listener]
) -> None:
    relay = FakeRelay(tmp_path / "relay", behind["rest"].address, behind["stream"].address)
    try:
        other = behind["other"].address
        assert "open failed" in refused(relay, "-tt", "127.0.0.1")
        assert "open failed" in refused(relay, "127.0.0.1", "id")
        assert "administratively prohibited" in refused(relay, "-W", other, "127.0.0.1")
        assert "administratively prohibited" in refused(relay, "-W", "example.com:443", "127.0.0.1")
        assert "remote port forwarding failed" in refused(
            relay, "-N", "-R", f"0:{other}", "127.0.0.1"
        )
        assert not behind["other"].reached()
        assert not through_a_unix_forward(relay, tmp_path, behind["unix"])
        # The control: the permitted target works.
        process = relay.attempt("-W", behind["rest"].address, "127.0.0.1")
        try:
            assert behind["rest"].reached(10)
        finally:
            process.kill()
            process.communicate()
    finally:
        relay.close()


def through_a_unix_forward(relay: FakeRelay, tmp_path: Path, target: Listener) -> bool:
    """Whether a forward to a unix socket on the relay reaches it."""
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        local = f"{folder}/local.sock"
        process = relay.attempt("-N", "-L", f"{local}:{target.address}", "127.0.0.1")
        try:
            wait_until(lambda: os.path.exists(local))
            with socket.socket(socket.AF_UNIX) as client:
                client.connect(local)
                return target.reached(3)
        finally:
            process.kill()
            process.communicate()


@pytest.mark.parametrize("unlisted", ["key", "config"])
def test_each_list_of_targets_is_enough_on_its_own(
    tmp_path: Path, behind: dict[str, Listener], unlisted: str
) -> None:
    """The key's `permitopen` without the config's `PermitOpen`, and the other way round."""
    relay = FakeRelay(
        tmp_path / "relay",
        behind["rest"].address,
        behind["stream"].address,
        unlisted=(unlisted,),
    )
    try:
        printed = refused(relay, "-W", behind["other"].address, "127.0.0.1")
        assert "administratively prohibited" in printed
        assert not behind["other"].reached()
    finally:
        relay.close()


@pytest.mark.parametrize("allowed", [False, True])
def test_unix_sockets_are_closed_without_the_permitted_targets_too(
    tmp_path: Path, behind: dict[str, Listener], allowed: bool
) -> None:
    """A second lock: OpenSSH refuses a unix path while `permitopen` names targets, which its
    documentation does not say. `AllowStreamLocalForwarding no` holds without that. The control:
    with neither, the socket is reached."""
    relay = FakeRelay(
        tmp_path / "relay",
        behind["rest"].address,
        behind["stream"].address,
        first="AllowStreamLocalForwarding yes\n" if allowed else "",
        unlisted=("key", "config"),
    )
    try:
        assert through_a_unix_forward(relay, tmp_path, behind["unix"]) is allowed
    finally:
        relay.close()


@pytest.mark.parametrize("without", ["", "AddressFamily inet"])
def test_the_relay_connects_out_over_ipv4_only(tmp_path: Path, without: str) -> None:
    try:
        listener = socket.create_server(("::1", 0), family=socket.AF_INET6)
    except OSError:
        pytest.skip("no IPv6 loopback here")
    address = f"[::1]:{listener.getsockname()[1]}"
    relay = FakeRelay(tmp_path / "relay", address, "127.0.0.1:1", without=without)
    process = relay.attempt("-W", address, "127.0.0.1")
    try:
        listener.settimeout(3)
        try:
            listener.accept()[0].close()
            reached = True
        except TimeoutError:
            reached = False
        assert reached is bool(without)
    finally:
        process.kill()
        process.communicate()
        relay.close()
        listener.close()
