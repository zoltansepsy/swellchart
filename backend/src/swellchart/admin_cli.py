"""`swellchart-admin`: manage members from a terminal (spec: Users and access).

Needs DATABASE_URL, SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY. Typical first run:

    uv run swellchart-admin invite you@example.com --admin
    uv run swellchart-admin invite friend@example.com --name "Friend"

Each invite or reset prints a one-time password, once. Pass it on privately; at the next sign-in
the user enrolls TOTP and replaces it.
"""

from __future__ import annotations

import argparse
import sys
from uuid import UUID

from swellchart.db import PostgresMemberStore
from swellchart.env import get_env
from swellchart.users import SupabaseAuthAdmin, UserError, invite, remove, reset_sign_in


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

    args = parser.parse_args(argv)
    members = PostgresMemberStore()
    try:
        if args.command == "invite":
            invitation = invite(
                args.email,
                "admin" if args.admin else "trader",
                args.name,
                SupabaseAuthAdmin(get_env()),
                members,
            )
            print(f"Created {invitation.member.role} {args.email} ({invitation.member.user_id})")
            print(f"One-time password, shown once: {invitation.temporary_password}")
        elif args.command == "list":
            for m in members.list():
                pending = "  (has not set a password yet)" if m.must_change_password else ""
                print(f"{m.user_id}  {m.role:<6}  {m.email}{pending}")
        elif args.command == "reset":
            password = reset_sign_in(args.user_id, None, SupabaseAuthAdmin(get_env()), members)
            print(f"Reset {args.user_id}: they enroll TOTP again and choose a new password")
            print(f"One-time password, shown once: {password}")
        elif args.command == "remove":
            remove(args.user_id, None, SupabaseAuthAdmin(get_env()))
            print(f"Removed {args.user_id} and all of its personal data")
    except UserError as exc:
        print(f"swellchart-admin: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
