"""`swellchart-admin bybit` (M9·1). The keys here are obviously fake."""

from __future__ import annotations

import getpass
import sys
import warnings
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from swellchart import admin_cli
from swellchart.account import route as route_module
from swellchart.account.client import PublicCallError
from swellchart.account.model import Snapshot
from swellchart.account.relay import CAUSES
from swellchart.account.seal import KeyOpener, KeySealer, generate_seal_keys
from swellchart.account.stream import StreamError
from swellchart.domain import AccountReason, AccountStatus, MarginMode
from swellchart.env import RelaySecrets, get_env
from swellchart.users import Member
from tests.account_fakes import MemoryAccountStore, connection

KEY = "TESTKEY0000000001"
SECRET = "TESTSECRET000000000000000000000001"
PAIR = generate_seal_keys()
USER = UUID("22222222-2222-4222-8222-222222222222")
NOW = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)


class Members:
    def get(self, user_id: UUID) -> Member | None:
        if user_id != USER:
            return None
        return Member(USER, "trader", "Friend", False, "friend@example.com")


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[MemoryAccountStore]:
    found = MemoryAccountStore()
    monkeypatch.setattr(admin_cli, "PostgresMemberStore", Members)
    monkeypatch.setattr(admin_cli, "get_account_store", lambda: found)
    monkeypatch.setenv("BYBIT_KEY_SEAL_PUBLIC_KEY", PAIR.public)
    get_env.cache_clear()
    yield found
    get_env.cache_clear()


def answers(monkeypatch: pytest.MonkeyPatch, *typed: str) -> list[str]:
    asked: list[str] = []
    values = iter(typed)
    terminal(monkeypatch, "y")

    def fake(prompt: str = "Password: ") -> str:
        asked.append(prompt)
        return next(values)

    monkeypatch.setattr(getpass, "getpass", fake)
    return asked


def terminal(monkeypatch: pytest.MonkeyPatch, answer: str | None, tty: bool = True) -> list[str]:
    """What the confirmation is asked, answered with `answer` (None: end of input)."""
    asked: list[str] = []

    def fake(prompt: str = "") -> str:
        asked.append(prompt)
        if answer is None:
            raise EOFError
        return answer

    monkeypatch.setattr("builtins.input", fake)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: tty)
    return asked


def test_connect_says_whose_account_it_is_before_asking_for_the_key(
    store: MemoryAccountStore,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    asked = answers(monkeypatch, KEY, SECRET)
    confirmations = terminal(monkeypatch, "n")
    assert admin_cli.main(["bybit", "connect", str(USER)]) == 1
    out = capsys.readouterr().out
    assert "Member: friend@example.com\nNo account is connected.\n" in out
    assert len(confirmations) == 1
    assert asked == []
    assert store.keys == {}

    store.connections[USER] = connection("Main", NOW)
    assert admin_cli.main(["bybit", "connect", str(USER)]) == 1
    assert "already connected (label 'Main'): its key will be replaced" in capsys.readouterr().out


@pytest.mark.parametrize("answer", ["", "no", "yess", None])
def test_only_yes_confirms(
    store: MemoryAccountStore, monkeypatch: pytest.MonkeyPatch, answer: str | None
) -> None:
    asked = answers(monkeypatch, KEY, SECRET)
    terminal(monkeypatch, answer)
    assert admin_cli.main(["bybit", "connect", str(USER)]) == 1
    assert asked == []
    assert store.keys == {}


def test_without_a_terminal_connect_needs_yes(
    store: MemoryAccountStore,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    asked = answers(monkeypatch, KEY, SECRET)
    confirmations = terminal(monkeypatch, "y", tty=False)
    assert admin_cli.main(["bybit", "connect", str(USER)]) == 1
    assert "--yes" in capsys.readouterr().err
    assert (asked, store.keys) == ([], {})

    assert admin_cli.main(["bybit", "connect", str(USER), "--yes"]) == 0
    assert "Member: friend@example.com" in capsys.readouterr().out
    assert confirmations == []
    assert set(store.keys) == {USER}


def test_keygen_needs_no_environment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def forbidden() -> None:
        raise AssertionError("keygen must not touch the database or the environment")

    monkeypatch.setattr(admin_cli, "PostgresMemberStore", forbidden)
    monkeypatch.setattr(admin_cli, "get_env", forbidden)
    assert admin_cli.main(["bybit", "keygen"]) == 0
    values = dict(
        line.split("=", 1) for line in capsys.readouterr().out.splitlines() if "=" in line
    )
    sealed = KeySealer(values["BYBIT_KEY_SEAL_PUBLIC_KEY"]).seal(USER, KEY, SECRET)
    KeyOpener(values["BYBIT_KEY_SEAL_PRIVATE_KEY"]).open(USER, sealed)


def test_connect_reads_the_key_hidden_and_prints_none_of_it(
    store: MemoryAccountStore,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    asked = answers(monkeypatch, f" {KEY} ", SECRET)
    assert admin_cli.main(["bybit", "connect", str(USER)]) == 0
    assert len(asked) == 2
    out = "".join(capsys.readouterr())
    for part in (KEY, KEY[:6], SECRET, SECRET[:6]):
        assert part not in out
    opened = KeyOpener(PAIR.private).open(USER, store.keys[USER])
    assert opened.headers(0, 0, "")["X-BAPI-API-KEY"] == KEY


def test_connect_refuses_what_is_not_a_key(
    store: MemoryAccountStore,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    answers(monkeypatch, "my-secret-word", SECRET)
    assert admin_cli.main(["bybit", "connect", str(USER)]) == 1
    out = "".join(capsys.readouterr())
    assert "my-secret-word" not in out
    assert SECRET not in out
    assert store.keys == {}


def test_connect_never_reads_a_key_that_would_be_shown(
    store: MemoryAccountStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    read: list[str] = []

    def echoing(prompt: str = "Password: ") -> str:
        warnings.warn("Can not control echo", getpass.GetPassWarning, stacklevel=2)
        read.append(prompt)
        return KEY

    monkeypatch.setattr(getpass, "getpass", echoing)
    terminal(monkeypatch, "y")
    assert admin_cli.main(["bybit", "connect", str(USER)]) == 1
    assert read == []
    assert store.keys == {}


@pytest.mark.parametrize("public", ["", "nonsense", PAIR.private])
def test_connect_needs_the_public_key(
    store: MemoryAccountStore,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    public: str,
) -> None:
    monkeypatch.setenv("BYBIT_KEY_SEAL_PUBLIC_KEY", public)
    get_env.cache_clear()
    asked = answers(monkeypatch, KEY, SECRET)
    assert admin_cli.main(["bybit", "connect", str(USER)]) == 1
    assert asked == []  # not asked for what could not be stored
    assert PAIR.private not in "".join(capsys.readouterr())


def test_connect_takes_no_key_as_an_argument(store: MemoryAccountStore) -> None:
    with pytest.raises(SystemExit):
        admin_cli.main(["bybit", "connect", str(USER), KEY])
    assert store.keys == {}


@pytest.mark.parametrize("command", ["connect", "status"])
def test_an_unknown_member(store: MemoryAccountStore, command: str) -> None:
    assert admin_cli.main(["bybit", command, str(uuid4())]) == 1


def test_status_shows_no_amounts(
    store: MemoryAccountStore, capsys: pytest.CaptureFixture[str]
) -> None:
    assert admin_cli.main(["bybit", "status", str(USER)]) == 0
    assert capsys.readouterr().out == "Not connected\n"
    store.connections[USER] = replace(
        connection("Main", NOW),
        status=AccountStatus.BLOCKED,
        reason=AccountReason.IP_MISMATCH,
        read_only=True,
        margin_mode=MarginMode.CROSS,
        snapshot=Snapshot(NOW, Decimal("98765.4321"), ()),
    )
    assert admin_cli.main(["bybit", "status", str(USER)]) == 0
    out = capsys.readouterr().out
    assert "status: blocked\nreason: ip_mismatch\n" in out
    assert "read only: yes" in out
    assert "IP bound: not checked" in out
    assert "margin" not in out
    assert "cross" not in out
    assert "position" not in out
    assert "98765" not in out


def test_status_names_a_fee_rate_that_cannot_be_read(
    store: MemoryAccountStore, capsys: pytest.CaptureFixture[str]
) -> None:
    synced = replace(connection(None, NOW), status=AccountStatus.OK, last_sync_at=NOW)
    for fees_at, problem in (
        (None, True),
        (NOW - timedelta(hours=3), True),
        (NOW - timedelta(minutes=50), False),
    ):
        store.connections[USER] = replace(synced, fees_at=fees_at)
        assert admin_cli.main(["bybit", "status", str(USER)]) == 0
        out = capsys.readouterr().out
        assert "fee rate read: " in out
        assert ("problem: the fee rate cannot be read" in out) is problem, fees_at


class Tunnel:
    def __init__(self, problem: str | None = None) -> None:
        self.problem = problem
        self.stopped = False

    def ready(self, within: float = 0.0) -> bool:
        return self.problem is None

    def stop(self) -> None:
        self.stopped = True


class Relayed:
    def __init__(self, tunnel: Tunnel) -> None:
        self.tunnel = tunnel


@pytest.fixture
def relay_set(monkeypatch: pytest.MonkeyPatch) -> None:
    def never() -> None:
        raise AssertionError("relay-check needs no database")

    monkeypatch.setattr(admin_cli, "PostgresMemberStore", never)
    monkeypatch.setattr(admin_cli, "get_account_store", never)
    monkeypatch.setattr(admin_cli, "relay_settings", lambda secrets: "settings")


def check(monkeypatch: pytest.MonkeyPatch, tunnel: Tunnel) -> int:
    monkeypatch.setattr(route_module, "relay_route", lambda settings: Relayed(tunnel))
    code = admin_cli.main(["bybit", "relay-check"])
    assert tunnel.stopped
    return code


def test_relay_check_without_a_relay(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(admin_cli, "RelaySecrets", lambda: RelaySecrets(_env_file=None))
    assert admin_cli.main(["bybit", "relay-check"]) == 1
    assert "no relay is set" in capsys.readouterr().err
    monkeypatch.setattr(
        admin_cli,
        "RelaySecrets",
        lambda: RelaySecrets(_env_file=None, bybit_relay_address="relay.example"),
    )
    assert admin_cli.main(["bybit", "relay-check"]) == 1
    assert "BYBIT_RELAY_HOST_KEY is not set" in capsys.readouterr().err


def test_relay_check_names_why_the_tunnel_does_not_open(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], relay_set: None
) -> None:
    assert check(monkeypatch, Tunnel(CAUSES["refused"])) == 1
    assert "the tunnel does not open: it refuses the key or the user" in capsys.readouterr().err


@pytest.mark.parametrize("broken", [None, "rest", "stream"])
def test_relay_check_reaches_both_of_bybits_hosts(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    relay_set: None,
    broken: str | None,
) -> None:
    def server_time(route: object) -> datetime:
        if broken == "rest":
            raise PublicCallError("/v5/market/time", None)
        return datetime.now(UTC)

    def try_stream(route: object) -> None:
        if broken == "stream":
            raise StreamError("connect")

    monkeypatch.setattr(admin_cli, "server_time", server_time)
    monkeypatch.setattr(admin_cli, "try_stream", try_stream)
    assert check(monkeypatch, Tunnel()) == (0 if broken is None else 1)
    out, err = capsys.readouterr()
    assert "tunnel: open, host key as pinned" in out
    assert ("The relay works." in out) is (broken is None)
    if broken:
        assert "does not answer through it" in err
    else:
        assert "answers through the relay (its clock differs by 0.0 s)" in out


@pytest.mark.parametrize(
    ("end", "status", "why"),
    [
        ("rest", 403, "Bybit refuses this server's address"),
        ("rest", 200, "not the answer expected"),
        ("stream", 403, "Bybit refuses this server's address"),
    ],
)
def test_relay_check_tells_an_answer_from_no_answer(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    relay_set: None,
    end: str,
    status: int,
    why: str,
) -> None:
    def server_time(route: object) -> datetime:
        if end == "rest":
            raise PublicCallError("/v5/market/time", status)
        return datetime.now(UTC)

    def try_stream(route: object) -> None:
        raise StreamError("connect", status)

    monkeypatch.setattr(admin_cli, "server_time", server_time)
    monkeypatch.setattr(admin_cli, "try_stream", try_stream)
    assert check(monkeypatch, Tunnel()) == 1
    err = capsys.readouterr().err
    assert f"answered with HTTP {status}: {why}" in err
    assert "PermitOpen" not in err


@pytest.mark.parametrize("reason", [AccountReason.RELAY_DOWN, AccountReason.UNAVAILABLE])
def test_status_points_to_the_log_when_the_relay_is_down(
    store: MemoryAccountStore, capsys: pytest.CaptureFixture[str], reason: AccountReason
) -> None:
    store.connections[USER] = replace(
        connection("Main", NOW), status=AccountStatus.FAILING, reason=reason
    )
    assert admin_cli.main(["bybit", "status", str(USER)]) == 0
    out = capsys.readouterr().out
    assert f"reason: {reason.value}\n" in out
    assert ('search for "Bybit relay"' in out) is (reason is AccountReason.RELAY_DOWN)
