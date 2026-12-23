"""`swellchart-admin`: manage members from a terminal (spec: Users and access).

Needs DATABASE_URL, SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY. Typical first run:

    uv run swellchart-admin invite you@example.com --admin
    uv run swellchart-admin invite friend@example.com --name "Friend"

Each invite or reset prints a one-time password, once. Pass it on privately; at the next sign-in
the user enrolls TOTP and replaces it.

Bybit accounts (spec: Bybit account sync):

    uv run swellchart-admin bybit keygen            # the sealing keys, printed once
    uv run swellchart-admin bybit connect USER_ID   # asks for the key; BYBIT_KEY_SEAL_PUBLIC_KEY
    uv run swellchart-admin bybit status USER_ID
"""

from __future__ import annotations

import argparse
import getpass
import sys
import warnings
from datetime import UTC, datetime
from uuid import UUID

from swellchart.account.seal import KeySealer, SealError, generate_seal_keys
from swellchart.account.store import get_account_store
from swellchart.api.account import BAD_KEY, clean_key
from swellchart.db import PostgresMemberStore
from swellchart.env import get_env
from swellchart.users import Role, SupabaseAuthAdmin, UserError, invite, remove, reset_sign_in


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="swellchart-admin", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    invite_cmd = commands.add_parser("invite", help="create an account with a one-time password")
    invite_cmd.add_argument("email")
    invite_cmd.add_argument("--admin", action="store_true", help="make the user an admin")
    invite_cmd.add_argument("--name", help="display name")

    commands.add_parser("list", help="list members")

    reset_cmd = commands.add_parser(
        "reset", help="new one-time password and TOTP removed, for a locked-out member"
    )
    reset_cmd.add_argument("user_id", type=UUID)

    remove_cmd = commands.add_parser("remove", help="delete an account and all its personal data")
    remove_cmd.add_argument("user_id", type=UUID)

    bybit_cmd = commands.add_parser("bybit", help="members' Bybit accounts")
    bybit = bybit_cmd.add_subparsers(dest="bybit_command", required=True)
    bybit.add_parser("keygen", help="make a sealing key pair and print both halves, once")
    for name, text in (
        ("connect", "ask for a member's read-only API key, seal and store it"),
        ("status", "what the last check of a member's account found"),
    ):
        bybit.add_parser(name, help=text).add_argument("user_id", type=UUID)

    args = parser.parse_args(argv)
    if args.command == "bybit" and args.bybit_command == "keygen":
        return _keygen()  # needs no environment: it runs on any computer
    members = PostgresMemberStore()
    if args.command == "bybit":
        if members.get(args.user_id) is None:
            return _fail("no such member")
        if args.bybit_command == "connect":
            return _connect(args.user_id)
        return _status(args.user_id)
    if args.command == "list":
        for m in members.list():
            pending = "  (has not set a password yet)" if m.must_change_password else ""
            print(f"{m.user_id}  {m.role:<6}  {m.email}{pending}")
        return 0
    try:
        auth_admin = SupabaseAuthAdmin(get_env())
    except UserError as exc:
        print(f"swellchart-admin: {exc}", file=sys.stderr)
        return 1
    try:
        if args.command == "invite":
            role: Role = "admin" if args.admin else "trader"
            invitation = invite(args.email, role, args.name, auth_admin, members)
            print(f"Created {invitation.member.role} {args.email} ({invitation.member.user_id})")
            print(f"One-time password, shown once: {invitation.temporary_password}")
        elif args.command == "reset":
            # The command line may reset anyone, an admin included: it is how a locked-out admin
            # recovers, and it needs the production environment.
            password = reset_sign_in(args.user_id, None, auth_admin, members)
            print(f"Reset {args.user_id}: every session is signed out; they enroll TOTP again")
            print(f"and choose a new password. One-time password, shown once: {password}")
        elif args.command == "remove":
            remove(args.user_id, None, auth_admin, members)
            print(f"Removed {args.user_id} and all of its personal data")
    except UserError as exc:
        print(f"swellchart-admin: {exc}", file=sys.stderr)
        return 1
    finally:
        auth_admin.close()
    return 0


def _fail(message: str) -> int:
    print(f"swellchart-admin: {message}", file=sys.stderr)
    return 1


def _keygen() -> int:
    pair = generate_seal_keys()
    print("Shown once. Keep the private value in your password manager.")
    print()
    print("API service only:")
    print(f"BYBIT_KEY_SEAL_PUBLIC_KEY={pair.public}")
    print()
    print("Worker service only, never the API:")
    print(f"BYBIT_KEY_SEAL_PRIVATE_KEY={pair.private}")
    return 0


def _ask(prompt: str) -> str | None:
    """Typed without being shown; None when that cannot be promised or nothing came."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)  # else it echoes what is typed
        try:
            return getpass.getpass(prompt)
        except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
            return None


def _connect(user_id: UUID) -> int:
    public = get_env().bybit_key_seal_public_key
    if not public:
        return _fail("BYBIT_KEY_SEAL_PUBLIC_KEY is not set")
    try:
        sealer = KeySealer(public)
    except SealError as exc:
        return _fail(f"BYBIT_KEY_SEAL_PUBLIC_KEY: {exc}")
    key = _ask("Bybit API key (read-only): ")
    secret = None if key is None else _ask("API secret: ")
    if key is None or secret is None:
        return _fail("nothing read: run this in a terminal that can hide what you type")
    pair = clean_key(key, secret)
    if pair is None:
        return _fail(BAD_KEY)
    get_account_store().save_key(user_id, sealer.seal(user_id, *pair), None, datetime.now(UTC))
    print(f"Stored, sealed. The worker checks it within a minute: bybit status {user_id}")
    return 0


def _status(user_id: UUID) -> int:
    """No amounts: this may end up in a shared terminal or a log."""
    store = get_account_store()
    found = store.connection(user_id)
    if found is None:
        print("Not connected")
        return 0

    def shown(value: object) -> str:
        if value is None:
            return "not checked"
        if isinstance(value, bool):
            return "yes" if value else "no"
        if isinstance(value, datetime):
            return value.astimezone(UTC).isoformat(timespec="seconds")
        return str(value)

    for name, value in (
        ("status", found.status),
        ("reason", found.reason or "none"),
        ("checked", found.checked_at),
        ("read only", found.read_only),
        ("personal key", found.personal_key),
        ("can withdraw", found.can_withdraw),
        ("IP bound", found.ip_bound),
        ("account type", found.account_type),
        ("margin mode", found.margin_mode),
        ("key expires", found.key_expires_at or "never, or not checked"),
        ("last sync", found.last_sync_at or "never"),
        ("open positions", len(store.positions(user_id))),
    ):
        print(f"{name}: {shown(value)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
