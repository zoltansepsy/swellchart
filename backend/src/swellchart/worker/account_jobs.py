"""The worker's Bybit account sync (M9·1): one thread per stored key, started and stopped every 15
seconds, a check for syncs that are overdue and a daily prune.

Without BYBIT_KEY_SEAL_PRIVATE_KEY none of it runs, and nothing else changes. With BYBIT_RELAY_*
set, Bybit is reached through the relay (`account.relay`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from apscheduler.schedulers.base import BaseScheduler

from swellchart.account.client import BybitReader, CallGate
from swellchart.account.model import AccountRef
from swellchart.account.relay import RelaySettingsError
from swellchart.account.route import RelayRoute, Route, route_from
from swellchart.account.seal import ApiKey, KeyOpener, SealError
from swellchart.account.session import AccountSession, Marks, where_it_failed
from swellchart.account.stream import PrivateStream
from swellchart.account.supervisor import AccountSupervisor
from swellchart.account.sync_store import AccountSyncStore, PostgresAccountSyncStore
from swellchart.data.backfill import utcnow
from swellchart.env import RelaySecrets, WorkerSecrets

log = logging.getLogger("swellchart.worker")

SYNC_SECONDS = 15
OVERDUE_SECOND = 40
OVERDUE_AFTER = timedelta(minutes=15)
PRUNE_HOUR, PRUNE_MINUTE = 3, 35
MISFIRE_GRACE = 30


@dataclass
class AccountWorker:
    store: AccountSyncStore
    supervisor: AccountSupervisor
    started_at: datetime


def shared_marks(store: AccountSyncStore) -> Marks:
    """Mark prices are the same for every member: each is read at most once a minute."""
    found: dict[int, tuple[datetime, Decimal | None]] = {}

    def mark(instrument_id: int, after: datetime) -> Decimal | None:
        minute = after.replace(second=0, microsecond=0)
        cached = found.get(instrument_id)
        if cached is None or cached[0] != minute:
            cached = found[instrument_id] = (minute, store.mark_price(instrument_id, after))
        return cached[1]

    return mark


def build_account_worker(
    *,
    secrets: WorkerSecrets | None = None,
    relay: RelaySecrets | None = None,
    store: AccountSyncStore | None = None,
    clock: Callable[[], datetime] = utcnow,
) -> AccountWorker | None:
    """None, with one line in the log, without a usable sealing key or with a relay setting that
    is missing or wrong."""
    private = (secrets or WorkerSecrets()).bybit_key_seal_private_key
    if private is None or not private.get_secret_value().strip():
        log.info("Bybit account sync off: BYBIT_KEY_SEAL_PRIVATE_KEY is not set")
        return None
    opener = None
    try:
        opener = KeyOpener(private.get_secret_value())
    except SealError as error:
        log.error("Bybit account sync off: BYBIT_KEY_SEAL_PRIVATE_KEY is %s", error)
    if opener is None:
        return None
    route: Route | None = None
    try:
        route = route_from(relay or RelaySecrets())
    except RelaySettingsError as error:  # it names the variable, never the value
        log.error("Bybit account sync off: %s", error)
    if route is None:
        return None

    store = store or PostgresAccountSyncStore()
    gate = CallGate()  # one for all: they share an address, and a ban is on the address
    marks = shared_marks(store)

    def session(ref: AccountRef, key: ApiKey) -> AccountSession:
        reader = BybitReader(key, gate, clock=clock, route=route)
        return AccountSession(
            ref,
            store=store,
            reader=reader,
            stream=PrivateStream(key, now_ms=reader.now_ms, route=route),
            marks=marks,
            clock=clock,
        )

    how = "through the relay" if isinstance(route, RelayRoute) else "directly"
    log.info("Bybit account sync on, %s", how)
    return AccountWorker(store, AccountSupervisor(store, opener, session, clock=clock), clock())


def register_account_jobs(
    scheduler: BaseScheduler, worker: AccountWorker, clock: Callable[[], datetime]
) -> None:
    def sync() -> None:
        worker.supervisor.sync()

    def overdue() -> None:
        # After a restart the sessions get the same 15 minutes a failing sync does.
        now = clock()
        if now - worker.started_at < OVERDUE_AFTER:
            return
        for ref in worker.store.overdue(now - OVERDUE_AFTER):
            worker.store.report_overdue(ref, now)

    def prune() -> None:
        worker.store.prune(clock())

    def quietly(name: str, work: Callable[[], None]) -> Callable[[], None]:
        def job() -> None:
            try:
                work()
            except Exception as error:  # its text may quote a row: not logged
                log.error("%s job failed: %s", name, where_it_failed(error))

        return job

    common = {
        "max_instances": 1,
        "coalesce": True,
        "misfire_grace_time": MISFIRE_GRACE,
        "replace_existing": True,
    }
    scheduler.add_job(
        quietly("accounts", sync),
        "interval",
        seconds=SYNC_SECONDS,
        id="accounts",
        name="accounts",
        **common,
    )
    scheduler.add_job(
        quietly("accounts_overdue", overdue),
        "cron",
        second=OVERDUE_SECOND,
        id="accounts_overdue",
        name="accounts_overdue",
        **common,
    )
    scheduler.add_job(
        quietly("accounts_prune", prune),
        "cron",
        hour=PRUNE_HOUR,
        minute=PRUNE_MINUTE,
        id="accounts_prune",
        name="accounts_prune",
        **common | {"misfire_grace_time": 3600},
    )


def add_account_jobs(scheduler: BaseScheduler, clock: Callable[[], datetime] = utcnow) -> None:
    """Account sync must never keep the worker from starting."""
    try:
        worker = build_account_worker(clock=clock)
        if worker is not None:
            register_account_jobs(scheduler, worker, clock)
    except Exception as error:  # a settings error would quote the values
        log.error("Bybit account sync off: it could not start: %s", where_it_failed(error))
