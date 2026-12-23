"""Starts and stops one session per stored key (M9·1). `sync` is the worker's 15-second job: it
never waits for a session, so a slow or hung one delays nothing else."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from swellchart.account.model import AccountRef
from swellchart.account.seal import ApiKey, KeyOpener, SealError
from swellchart.account.session import where_it_failed
from swellchart.account.sync_store import AccountSyncStore
from swellchart.domain import AccountReason, AccountStatus

log = logging.getLogger(__name__)

RESTART_EVERY = timedelta(minutes=1)


class Session(Protocol):
    def run(self, stop: threading.Event) -> None: ...


@dataclass
class _Running:
    ref: AccountRef
    thread: threading.Thread
    stop: threading.Event
    started_at: datetime


class AccountSupervisor:
    def __init__(
        self,
        store: AccountSyncStore,
        opener: KeyOpener,
        make_session: Callable[[AccountRef, ApiKey], Session],
        *,
        clock: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._opener = opener
        self._make_session = make_session
        self._clock = clock
        self._running: dict[int, _Running] = {}  # by account id

    def sync(self) -> None:
        """Compares the stored keys with the running sessions."""
        wanted = {ref.account_id: ref for ref in self._store.active()}
        for account_id, running in list(self._running.items()):
            if wanted.get(account_id) != running.ref:  # disconnected, refused or replaced
                running.stop.set()
                del self._running[account_id]
        for account_id, ref in wanted.items():
            found = self._running.get(account_id)
            if found is not None and (
                found.thread.is_alive() or self._clock() - found.started_at < RESTART_EVERY
            ):
                continue
            try:
                self._start(ref)
            except Exception as error:  # one account never keeps the others from starting
                log.error("account %s could not start: %s", account_id, where_it_failed(error))

    def stop_all(self) -> None:
        for running in self._running.values():
            running.stop.set()
        self._running.clear()

    def _start(self, ref: AccountRef) -> None:
        sealed = self._store.sealed_key(ref)
        if sealed is None:
            return
        key: ApiKey | None = None
        try:
            key = self._opener.open(ref.user_id, sealed)
        except SealError as error:
            log.error("account %s: the stored key was %s", ref.account_id, error)
        if key is None:
            self._store.problem(
                ref, AccountStatus.STOPPED, AccountReason.SEALING_KEY_CHANGED, self._clock()
            )
            return
        session = self._make_session(ref, key)
        stop = threading.Event()
        thread = threading.Thread(
            target=session.run, args=(stop,), name=f"bybit-account-{ref.account_id}", daemon=True
        )
        thread.start()
        self._running[ref.account_id] = _Running(ref, thread, stop, self._clock())
