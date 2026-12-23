"""A relay and a Bybit on this machine: the system's `sshd`, run as the current user on 127.0.0.1
with the README's own config, a cable that can be cut, and TLS servers with a test CA. The
machine's own SSH server, its config and its keys are never touched."""

from __future__ import annotations

import datetime as dt
import getpass
import ipaddress
import os
import re
import shutil
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from swellchart.account import hosts
from swellchart.account.relay import RelaySettings

README = Path(__file__).parents[2] / "README.md"
_connect = socket.socket.connect  # the real one: `no_way_out` replaces the class's


def sshd() -> str:
    found = shutil.which("sshd", path=os.environ.get("PATH", os.defpath) + ":/usr/sbin")
    if found is None:
        missing = "no sshd on this machine (package openssh-server)"
        if os.environ.get("CI"):
            pytest.fail(missing)
        pytest.skip(missing)
    return found


def runbook(path: str) -> str:
    """The body of the README's `sudo tee <path>` block: what the owner installs."""
    block = re.search(
        rf"^sudo tee {re.escape(path)} >/dev/null <<'EOF'\n(.*?)\nEOF$",
        README.read_text(encoding="utf-8"),
        re.MULTILINE | re.DOTALL,
    )
    assert block is not None, path
    return block[1] + "\n"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def keypair(path: Path, *, passphrase: str = "", kind: str = "ed25519") -> tuple[str, str]:
    """The private key file's text and the public line, made by `ssh-keygen`."""
    subprocess.run(  # noqa: S603
        ["ssh-keygen", "-q", "-t", kind, "-N", passphrase, "-C", "a comment", "-f", str(path)],  # noqa: S607
        check=True,
    )
    public = path.with_name(path.name + ".pub").read_text().strip()
    return path.read_text(), public


def wait_until(condition: Callable[[], object], seconds: float = 10.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "it did not happen in time"
        time.sleep(0.02)


def _replaced(text: str, old: str, new: str) -> str:
    assert old in text, old
    return text.replace(old, new)


class FakeRelay:
    """The second SSH service of the runbook, with `rest` and `stream` ("127.0.0.1:port") in the
    places of Bybit's two hosts. `first` goes on top of the config (sshd keeps the first value),
    `without` removes a line and `unlisted` takes the permitted targets out of the key's line
    ("key"), the config ("config") or both."""

    def __init__(
        self,
        folder: Path,
        rest: str,
        stream: str,
        *,
        first: str = "",
        without: str = "",
        unlisted: tuple[str, ...] = (),
    ) -> None:
        folder.mkdir()
        self.folder = folder
        self.user = getpass.getuser()
        _, host_public = keypair(folder / "host_key")
        self.host_key = " ".join(host_public.split()[:2])
        self.private_key, public = keypair(folder / "client_key")
        self.key_file = folder / "client_key"
        real = {f"{hosts.BYBIT.rest}:443": rest, f"{hosts.BYBIT.stream}:443": stream}

        config = runbook("/etc/swellchart-relay/sshd_config")
        config = _replaced(config, "/etc/swellchart-relay", str(folder))
        config = _replaced(config, "AllowUsers swellchart-relay", f"AllowUsers {self.user}")
        authorized = runbook("/etc/swellchart-relay/authorized_keys")
        authorized = _replaced(authorized, "<public key>", public)
        for bybit, target in real.items():
            config = _replaced(config, bybit, target)
            authorized = _replaced(authorized, bybit, target)
        if "key" in unlisted:
            authorized = re.sub(r',permitopen="[^"]*"', "", authorized)
        if "config" in unlisted:
            first = "PermitOpen any\n" + first
        if without:
            config = _replaced(config, without + "\n", "")
        # StrictModes: a test's temporary directory is below a world-writable one.
        config = f"ListenAddress 127.0.0.1\nStrictModes no\n{first}{config}"
        (folder / "sshd_config").write_text(config)
        (folder / "authorized_keys").write_text(authorized)
        (folder / "known_hosts").write_text(f"swellchart-relay {self.host_key}\n")

        self.port = free_port()
        self.log = folder / "sshd.log"
        # -E as in the runbook's unit: with -e, OpenSSH 9.6 does not keep its startup limits.
        with self.log.open("ab") as log:
            self.process = subprocess.Popen(  # noqa: S603
                [
                    *(sshd(), "-D", "-E", str(self.log)),
                    *("-f", str(folder / "sshd_config"), "-p", str(self.port)),
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
            )
        wait_until(self._listening)

    def _listening(self) -> bool:
        assert self.process.poll() is None, self.log.read_text()
        with socket.socket() as sock:
            try:
                _connect(sock, ("127.0.0.1", self.port))
            except OSError:
                return False
        return True

    def settings(self, **changes: Any) -> RelaySettings:
        found = RelaySettings("127.0.0.1", self.port, self.user, self.host_key, self.private_key)
        return replace(found, **changes)

    def attempt(self, *args: str) -> subprocess.Popen[bytes]:
        """An `ssh` of its own with the tunnel's key, as the runbook's `attempt`."""
        options = (
            "IdentitiesOnly=yes",
            "BatchMode=yes",
            "ConnectTimeout=10",
            "ExitOnForwardFailure=yes",
            "HostKeyAlias=swellchart-relay",
            f"UserKnownHostsFile={self.folder / 'known_hosts'}",
            "GlobalKnownHostsFile=/dev/null",
        )
        return subprocess.Popen(  # noqa: S603
            [
                *("ssh", "-F", "none", "-i", str(self.key_file)),
                *(part for option in options for part in ("-o", option)),
                *("-l", self.user, "-p", str(self.port), *args),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def close(self) -> None:
        self.process.terminate()
        self.process.wait(5)


class Cable:
    """A TCP pass-through in front of `sshd`."""

    def __init__(self, target: int) -> None:
        self._target = target
        self._flowing = threading.Event()
        self._flowing.set()
        self._plugged = True
        self._lock = threading.Lock()
        self._sockets: list[socket.socket] = []
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port = int(self._listener.getsockname()[1])
        threading.Thread(target=self._accept, daemon=True).start()

    def cut(self) -> None:
        """Ends the connections that exist; new ones pass."""
        with self._lock:
            ended, self._sockets = self._sockets, []
        for sock in ended:
            _shut(sock)

    def unplug(self) -> None:
        """Ends them, and every new one at once, until `mend`."""
        self._plugged = False
        self.cut()

    def freeze(self) -> None:
        """The sockets stay open and nothing passes."""
        self._flowing.clear()

    def mend(self) -> None:
        self._plugged = True
        self._flowing.set()

    def close(self) -> None:
        self._plugged = False
        _shut(self._listener)
        self.cut()
        self._flowing.set()

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self._listener.accept()
            except OSError:
                return
            if not self._plugged:
                _shut(client)
                continue
            server = socket.socket()
            try:
                _connect(server, ("127.0.0.1", self._target))
            except OSError:
                _shut(client)
                _shut(server)
                continue
            with self._lock:
                self._sockets += [client, server]
            for source, sink in ((client, server), (server, client)):
                threading.Thread(target=self._pump, args=(source, sink), daemon=True).start()

    def _pump(self, source: socket.socket, sink: socket.socket) -> None:
        try:
            while data := source.recv(65536):
                self._flowing.wait()
                sink.sendall(data)
        except OSError:
            pass
        _shut(source)
        _shut(sink)


def _shut(sock: socket.socket) -> None:
    with suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)
    sock.close()


def certificate(folder: Path, name: str) -> tuple[Path, Path, Path]:
    """A test CA and a certificate of its for `name`: the CA, the certificate and its key."""
    now = dt.datetime.now(dt.UTC)
    ca_key, leaf_key = (
        ec.generate_private_key(ec.SECP256R1()),
        ec.generate_private_key(ec.SECP256R1()),
    )
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "a test CA")])

    def builder(subject: x509.Name, key: ec.EllipticCurvePrivateKey) -> x509.CertificateBuilder:
        return (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=1))
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False
            )
        )

    ca = (
        builder(issuer, ca_key)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False), True
        )
        .sign(ca_key, hashes.SHA256())
    )
    try:
        alternative: x509.GeneralName = x509.IPAddress(ipaddress.ip_address(name))
    except ValueError:
        alternative = x509.DNSName(name)
    leaf = (
        builder(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]), leaf_key)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
        .add_extension(x509.SubjectAlternativeName([alternative]), False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
        .sign(ca_key, hashes.SHA256())
    )
    folder.mkdir(exist_ok=True)
    paths = (folder / "ca.pem", folder / "leaf.pem", folder / "leaf.key")
    paths[0].write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    paths[1].write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    paths[2].write_bytes(
        leaf_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return paths


def server_context(certificate_file: Path, key_file: Path) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate_file, key_file)
    return context


@contextmanager
def https_bybit(
    answer: Callable[[httpx.Request], httpx.Response], context: ssl.SSLContext
) -> Iterator[int]:
    """REST over real TLS: every request goes to `answer` as an `httpx.Request`."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:
            url = f"https://{self.headers['host']}{self.path}"
            response = answer(httpx.Request("GET", url, headers=list(self.headers.items())))
            self.send_response(response.status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response.content)))
            self.end_headers()
            self.wfile.write(response.content)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    class Server(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request: Any, client_address: Any) -> None:
            pass  # a cut cable and a refused certificate are what some tests do

        def get_request(self) -> tuple[Any, Any]:
            sock, address = self.socket.accept()
            # The handshake runs in the handler's thread, not in the accepting one.
            return context.wrap_socket(
                sock, server_side=True, do_handshake_on_connect=False
            ), address

    server = Server(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    try:
        yield int(server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
