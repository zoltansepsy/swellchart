"""The tunnel to a relay with a fixed address (M9·1): the OpenSSH client as one supervised child.

`ssh` forwards two unix sockets to Bybit's REST and stream hosts. TLS runs from this process to
Bybit inside, so the relay sees only encrypted traffic. The host key is pinned. The child gets
none of the worker's environment, and nothing it prints is logged: only the cause it is read as.
"""

from __future__ import annotations

import atexit
import base64
import contextlib
import ipaddress
import logging
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, Literal

from swellchart.env import RelaySecrets

log = logging.getLogger(__name__)

End = Literal["rest", "stream"]
Cause = Literal["host_key", "refused", "forbidden", "unreachable", "lost", "no_ssh"]

CAUSES: Final[Mapping[Cause, str]] = {
    "host_key": "its host key is not the pinned one",
    "refused": "it refuses the key or the user",
    "forbidden": "it does not allow the connection to Bybit",
    "unreachable": "it cannot be reached",
    "lost": "the connection was lost",
    "no_ssh": "the ssh program is missing",
}
SLOW: Final = frozenset({"host_key", "refused", "forbidden", "no_ssh"})
RETRY_S: Final = (1.0, 5.0, 15.0, 60.0)
SLOW_RETRY_S: Final = 300.0  # somebody has to act; faster tries look like an attack
STABLE_S: Final = 300.0  # up this long: the retries start again at 1 s
START_WITHIN_S: Final = 20.0  # ssh's own ConnectTimeout does not cover the sign-in
TICK_S: Final = 0.25
ALIAS: Final = "swellchart-relay"  # the relay's name in our known_hosts, whatever its address
DEFAULT_PORT: Final = 22
DEFAULT_USER: Final = "swellchart-relay"
_PRINTED_KEPT: Final = 4096

_BEGIN: Final = "-----BEGIN OPENSSH PRIVATE KEY-----"
_END: Final = "-----END OPENSSH PRIVATE KEY-----"
_NO_PASSPHRASE: Final = b"openssh-key-v1\0" + b"\0\0\0\x04none" * 2  # cipher and key derivation
_NAME: Final = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
_USER: Final = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,31}")
_HOST_KEY: Final = re.compile(r"(ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43})( .*)?")


class RelaySettingsError(Exception):
    """Names a variable, never its value."""


@dataclass(frozen=True, slots=True)
class RelaySettings:
    address: str
    port: int
    user: str
    host_key: str
    private_key: str = field(repr=False)


def _is_address(value: str) -> bool:
    if _NAME.fullmatch(value):
        return True
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return "%" not in value


def _private_key(value: str) -> str | None:
    """The file's text, from itself or from its base64; None for anything else."""
    text = value
    if not value.startswith(_BEGIN):
        try:
            text = base64.b64decode(value, validate=True).decode("ascii")
        except ValueError:
            return None
    text = text.replace("\r\n", "\n").strip()
    if not (text.startswith(_BEGIN) and text.endswith(_END)):
        return None
    body = "".join(text.removeprefix(_BEGIN).removesuffix(_END).split())
    try:
        raw = base64.b64decode(body, validate=True)
    except ValueError:
        return None
    # ssh refuses a key file without the final newline.
    return text + "\n" if raw.startswith(_NO_PASSPHRASE) and b"ssh-ed25519" in raw else None


def relay_settings(secrets: RelaySecrets) -> RelaySettings | None:
    """None when no variable is set: Bybit is called directly. Otherwise all of it, or an error:
    half a setting never means "directly"."""
    private = secrets.bybit_relay_private_key
    values = {
        "ADDRESS": secrets.bybit_relay_address,
        "PORT": secrets.bybit_relay_port,
        "USER": secrets.bybit_relay_user,
        "HOST_KEY": secrets.bybit_relay_host_key,
        "PRIVATE_KEY": private.get_secret_value() if private else None,
    }
    given = {name: (value or "").strip() for name, value in values.items()}
    if not any(given.values()):
        return None
    for name in ("ADDRESS", "HOST_KEY", "PRIVATE_KEY"):
        if not given[name]:
            raise RelaySettingsError(f"BYBIT_RELAY_{name} is not set")

    if not _is_address(given["ADDRESS"]):
        raise RelaySettingsError("BYBIT_RELAY_ADDRESS is not an address")
    port = given["PORT"] or str(DEFAULT_PORT)
    if not (re.fullmatch(r"[0-9]{1,5}", port) and 1 <= int(port) <= 65535):
        raise RelaySettingsError("BYBIT_RELAY_PORT is not a port")
    user = given["USER"] or DEFAULT_USER
    if not _USER.fullmatch(user):
        raise RelaySettingsError("BYBIT_RELAY_USER is not a user name")
    host_key = _HOST_KEY.fullmatch(given["HOST_KEY"])
    if host_key is None:
        raise RelaySettingsError("BYBIT_RELAY_HOST_KEY is not an ssh-ed25519 public key")
    private_key = _private_key(given["PRIVATE_KEY"])
    if private_key is None:
        raise RelaySettingsError(
            "BYBIT_RELAY_PRIVATE_KEY is not an Ed25519 key without a passphrase"
        )
    # The host key's comment can name the server: it is dropped.
    return RelaySettings(given["ADDRESS"], int(port), user, host_key[1], private_key)


def cause_of(printed: str, *, was_up: bool) -> Cause:
    text = printed.lower()
    if "host key verification failed" in text or "no matching host key type" in text:
        return "host_key"
    if "administratively prohibited" in text:
        return "forbidden"
    if "permission denied" in text or "too many authentication failures" in text:
        return "refused"
    return "lost" if was_up else "unreachable"


def retry_after(cause: Cause, failures: int, jitter: float) -> float:
    base = SLOW_RETRY_S if cause in SLOW else RETRY_S[min(failures, len(RETRY_S)) - 1]
    return base * jitter


class RelayTunnel:
    """`ssh`, restarted by one thread for as long as the worker runs."""

    def __init__(
        self,
        settings: RelaySettings,
        targets: Mapping[End, str],
        *,
        ssh: str = "ssh",
        alive_every: int = 15,
    ) -> None:
        self.problem: str | None = None  # why it is down; None while up or not tried yet
        self._settings = settings
        self._targets = targets
        self._ssh = ssh
        self._alive_every = alive_every
        memory = "/dev/shm" if os.access("/dev/shm", os.W_OK) else None  # noqa: S108
        self._dir = tempfile.mkdtemp(prefix="swellchart-relay-", dir=memory)  # mode 0700
        with open(f"{self._dir}/known_hosts", "w", encoding="ascii") as known:
            known.write(f"{ALIAS} {settings.host_key}\n")
        self._up = threading.Event()
        self._stopping = threading.Event()
        self._process: subprocess.Popen[bytes] | None = None
        self._thread = threading.Thread(target=self._run, name="bybit-relay", daemon=True)

    def command(self) -> list[str]:
        folder, settings = self._dir, self._settings
        options = (
            "BatchMode=yes",
            "IdentitiesOnly=yes",
            "IdentityAgent=none",
            "PreferredAuthentications=publickey",
            "StrictHostKeyChecking=yes",
            f"HostKeyAlias={ALIAS}",
            "HostKeyAlgorithms=ssh-ed25519",
            f"UserKnownHostsFile={folder}/known_hosts",
            "GlobalKnownHostsFile=/dev/null",
            "UpdateHostKeys=no",
            "ExitOnForwardFailure=yes",
            "ConnectTimeout=10",
            "ConnectionAttempts=1",
            f"ServerAliveInterval={self._alive_every}",
            "ServerAliveCountMax=3",
            "ControlMaster=no",
            "ControlPath=none",
            "LogLevel=INFO",  # "open failed" and "not responding" are printed at this level
        )
        return [
            self._ssh,
            *("-F", "none", "-N", "-T", "-i", f"{folder}/key"),
            *(part for option in options for part in ("-o", option)),
            *("-L", f"{self.path('rest')}:{self._targets['rest']}"),
            *("-L", f"{self.path('stream')}:{self._targets['stream']}"),
            *("-p", str(settings.port), "-l", settings.user, "--", settings.address),
        ]

    def path(self, end: End) -> str:
        return f"{self._dir}/{end}"

    def start(self) -> None:
        atexit.register(self.stop)
        self._thread.start()

    def ready(self, within: float = 0.0) -> bool:
        """Whether the tunnel is up, waiting up to `within` seconds for it. The process is asked
        too: the thread may be a tick behind."""
        deadline = time.monotonic() + within
        while not self._stopping.is_set():
            up = self._up.is_set()
            process = self._process
            if up and process is not None and process.poll() is None:
                return True
            if time.monotonic() >= deadline:
                break
            self._stopping.wait(0.05)
        return False

    def stop(self) -> None:
        """Ends ssh and removes the directory. Twice is fine."""
        self._stopping.set()
        atexit.unregister(self.stop)
        if self._thread.is_alive():
            self._thread.join(5)
        shutil.rmtree(self._dir, ignore_errors=True)

    # The thread -----------------------------------------------------------------------------------

    def _run(self) -> None:
        failures = 0
        while not self._stopping.is_set():
            cause: Cause
            up_for = 0.0
            try:
                cause, up_for = self._connection()
            except Exception as error:  # the thread never ends by accident
                log.warning("Bybit relay: %s", type(error).__name__)
                cause = "unreachable"
            if self._stopping.is_set():
                break
            failures = 1 if up_for >= STABLE_S else failures + 1
            delay = retry_after(cause, failures, random.uniform(0.8, 1.2))  # noqa: S311
            self.problem = CAUSES[cause]
            log.warning("Bybit relay down: %s; next try in %.0f s", CAUSES[cause], delay)
            self._stopping.wait(delay)

    def _connection(self) -> tuple[Cause, float]:
        """One run of ssh: why it ended and how long it was up."""
        for name in ("rest", "stream", "key"):  # ssh leaves its sockets behind
            _remove(f"{self._dir}/{name}")
        try:
            # The key is a file only from here until ssh has signed in.
            key = os.open(f"{self._dir}/key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(key, "w", encoding="ascii") as file:
                file.write(self._settings.private_key)
            try:
                process = subprocess.Popen(  # noqa: S603 - no shell, and checked settings
                    self.command(),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    env={"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C"},
                )
            except FileNotFoundError:
                return "no_ssh", 0.0
            return self._watch(process)
        finally:
            _remove(f"{self._dir}/key")

    def _watch(self, process: subprocess.Popen[bytes]) -> tuple[Cause, float]:
        assert process.stderr is not None  # noqa: S101
        errors = process.stderr.fileno()
        printed = bytearray()
        started = time.monotonic()
        up_since: float | None = None
        try:
            os.set_blocking(errors, False)
            self._process = process
            while not self._stopping.wait(TICK_S):
                _drain(errors, printed)
                if process.poll() is not None:
                    break
                if up_since is None:
                    if all(os.path.exists(self.path(end)) for end in ("rest", "stream")):
                        up_since = time.monotonic()
                        _remove(f"{self._dir}/key")
                        self.problem = None
                        self._up.set()
                        log.info("Bybit relay up")
                    elif time.monotonic() - started >= START_WITHIN_S:
                        break
                elif cause_of(_text(printed), was_up=True) == "forbidden":
                    break  # a tunnel that may not reach Bybit is broken
                elif not all(os.path.exists(self.path(end)) for end in ("rest", "stream")):
                    break  # ssh still runs, but nothing can reach it
        finally:
            self._up.clear()
            _end(process)
            _drain(errors, printed)
            process.stderr.close()
        up_for = 0.0 if up_since is None else time.monotonic() - up_since
        return cause_of(_text(printed), was_up=up_since is not None), up_for


def _remove(path: str) -> None:
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)


def _text(printed: bytearray) -> str:
    return printed.decode("utf-8", "replace")


def _drain(fd: int, printed: bytearray) -> None:
    """What ssh has said so far, without waiting; only the end of it is kept."""
    with contextlib.suppress(BlockingIOError):
        while chunk := os.read(fd, 4096):
            printed += chunk
            del printed[:-_PRINTED_KEPT]


def _end(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(2)
        except subprocess.TimeoutExpired:
            process.kill()
    process.wait()
