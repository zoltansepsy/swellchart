"""Data for the end-to-end run (`web/e2e`, README "Checks") and the runbook's restore exercise:

    uv run python -m tests.e2e_seed prepare|plan --email X|shared-event|rows --user-id X|cleanup

It writes synthetic candles, a wave count and accounts `e2e-*@example.com`, so every command first
refuses any database but the local one. Each prints one line of JSON."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import polars as pl
from psycopg import Connection, ProgrammingError
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb

from swellchart import ENGINE_VERSION
from swellchart.data.store import PostgresCandleStore
from swellchart.data.timeframes import DURATION, bucket_start
from swellchart.db import PostgresMemberStore, get_pool
from swellchart.domain import Direction, EventType, Pattern, Timeframe
from swellchart.env import Env, get_env
from swellchart.planner.store import PostgresPlanStore
from swellchart.users import SupabaseAuthAdmin, invite
from swellchart.waves.snapshot import Snapshot
from tests.isolation import insert_count, rows_of
from tests.plan_fakes import HOUR, btc_draft, snapshot

_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost"})
_DB_PORT = "54322"  # supabase/config.jsonc
EMAILS = "e2e-%@example.com"
ADMIN_EMAIL = "e2e-admin@example.com"
COUNT_ID = "e2e:BTCUSDT@binance-spot:1h"
SPOT, PERP = "BTCUSDT@binance-spot", "BTCUSDT@bybit-perp"
# Every seeded bar has this volume, and clean-up deletes the bars that have it, and no others.
SEED_VOLUME = 1234.5625
SHARED_MARK = "e2e-shared-event"
_BARS = {Timeframe.H1: 400, Timeframe.H4: 300, Timeframe.D1: 200}


BTC_POINTS = (90_000.0, 99_000.0, 93_600.0)


def btc_count(now: datetime, instrument_id: int) -> Snapshot:
    """The count the seeded plan came from, on the spot series."""
    hour = bucket_start(now, Timeframe.H1)
    count = snapshot(
        Pattern.IMPULSE,
        Direction.UP,
        BTC_POINTS,
        t0=hour - 6 * HOUR,
        as_of=hour,
        scenario_id=COUNT_ID,
    )
    return replace(count, instrument_id=instrument_id, engine_version=ENGINE_VERSION)


class NotLocalError(Exception):
    pass


def check_local(env: Env) -> None:
    """Refuses, before any connection, settings that do not point at the local Supabase stack."""
    # libpq reads these beside the URL: PGHOSTADDR alone moves the connection to another host.
    redirects = [name for name in ("PGHOSTADDR", "PGSERVICE") if os.environ.get(name)]
    if redirects:
        raise NotLocalError(f"unset {' and '.join(redirects)}")
    url = None if env.database_url is None else env.database_url.get_secret_value()
    if url is None:
        raise NotLocalError("DATABASE_URL is not set")
    try:
        info = conninfo_to_dict(url)
    except ProgrammingError:
        raise NotLocalError("DATABASE_URL cannot be read") from None
    if info.get("host") not in _LOCAL_HOSTS or str(info.get("port")) != _DB_PORT:
        raise NotLocalError(f"DATABASE_URL is not the local database (127.0.0.1:{_DB_PORT})")
    if "hostaddr" in info or "service" in info:
        raise NotLocalError("DATABASE_URL may not set hostaddr or service")
    if urlsplit(env.supabase_url or "").hostname not in _LOCAL_HOSTS:
        raise NotLocalError("SUPABASE_URL is not the local stack")


def _instrument(conn: Connection[Any], key: str) -> int:
    row = conn.execute("select id from instrument where key = %s", [key]).fetchone()
    assert row is not None, f"no instrument {key}: apply the migrations"
    return int(row[0])


def _bars(tf: Timeframe, n: int, now: datetime) -> pl.DataFrame:
    """A gentle wave around the plan's price level, ending with the last closed bar."""
    step = DURATION[tf]
    first = bucket_start(now, tf) - n * step
    times = [first + i * step for i in range(n)]
    opens = [BTC_POINTS[-1] + 1_500 * ((i % 40) / 40 - 0.5) for i in range(n)]
    closes = [o + (120 if i % 3 else -180) for i, o in enumerate(opens)]
    return pl.DataFrame(
        {
            "ts_open": times,
            "o": opens,
            "h": [max(o, c) + 90 for o, c in zip(opens, closes, strict=True)],
            "l": [min(o, c) - 90 for o, c in zip(opens, closes, strict=True)],
            "c": closes,
            "v": [SEED_VOLUME] * n,
            "contract_symbol": [None] * n,
            "is_spike": [False] * n,
        },
        schema_overrides={"ts_open": pl.Datetime("us", "UTC"), "contract_symbol": pl.String},
    )


def cleanup() -> None:
    with get_pool().connection() as conn, conn.transaction():
        conn.execute("delete from auth.users where email like %s", [EMAILS])
        conn.execute("delete from event where payload->>'e2e' = %s", [SHARED_MARK])
        conn.execute("delete from scenario_head where id = %s", [COUNT_ID])
        conn.execute("delete from scenario where id = %s", [COUNT_ID])
        conn.execute("delete from candle where v = %s", [SEED_VOLUME])


def prepare() -> dict[str, str]:
    cleanup()
    now = datetime.now(UTC)
    with get_pool().connection() as conn:
        ids = {key: _instrument(conn, key) for key in (SPOT, PERP)}
    store = PostgresCandleStore()
    for instrument_id in ids.values():
        for tf, n in _BARS.items():
            with store.session() as session:
                # A developer's own history stays as it is.
                if session.latest_ts(instrument_id, tf) is None:
                    session.upsert(instrument_id, tf, _bars(tf, n, now))
    with get_pool().connection() as conn, conn.transaction():
        insert_count(conn, btc_count(now - timedelta(hours=1), ids[SPOT]))
    env = get_env()
    auth_admin = SupabaseAuthAdmin(env)
    try:
        made = invite(ADMIN_EMAIL, "admin", "E2E admin", auth_admin, PostgresMemberStore())
    finally:
        auth_admin.close()
    return {"email": ADMIN_EMAIL, "password": made.temporary_password}


def _user_id(email: str) -> UUID:
    with get_pool().connection() as conn:
        row = conn.execute("select id from auth.users where email = %s", [email]).fetchone()
    assert row is not None, f"no account {email}"
    return UUID(str(row[0]))


def plan(email: str) -> dict[str, object]:
    """A proposed plan for this member, as the planner stores it: with its `plan` event."""
    user_id = _user_id(email)
    now = datetime.now(UTC)
    with get_pool().connection() as conn:
        spot, perp = _instrument(conn, SPOT), _instrument(conn, PERP)
        head = conn.execute("select as_of from scenario_head where id = %s", [COUNT_ID]).fetchone()
    assert head is not None, "run `prepare` first"
    made = btc_draft(now)
    made = replace(
        made,
        instrument_id=perp,
        analysis_instrument_id=spot,
        scenario=replace(made.scenario, id=COUNT_ID, as_of=head[0]),
    )
    applied = PostgresPlanStore().apply(user_id, [], [made], now, None)
    (plan_id,) = applied.inserted
    return {"plan_id": plan_id, "user_id": str(user_id)}


def shared_event() -> dict[str, str]:
    """An event for every member, to show that a page that got nothing else was listening."""
    with get_pool().connection() as conn:
        conn.execute(
            "insert into event (type, payload) values (%s, %s)",
            [EventType.HEALTH.value, Jsonb({"e2e": SHARED_MARK})],
        )
    return {"mark": SHARED_MARK}


def rows(user_id: UUID) -> dict[str, int]:
    with get_pool().connection() as conn:
        return {table: count for table, (count, _) in rows_of(conn, user_id).items()}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare")
    commands.add_parser("plan").add_argument("--email", required=True)
    commands.add_parser("shared-event")
    commands.add_parser("rows").add_argument("--user-id", type=UUID, required=True)
    commands.add_parser("cleanup")
    args = parser.parse_args(argv)
    try:
        check_local(get_env())
    except NotLocalError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        match args.command:
            case "prepare":
                out: object = prepare()
            case "plan":
                out = plan(args.email)
            case "shared-event":
                out = shared_event()
            case "rows":
                out = rows(args.user_id)
            case _:
                cleanup()
                out = {}
    finally:
        get_pool().close()
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
