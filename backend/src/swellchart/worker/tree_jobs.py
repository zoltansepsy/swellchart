"""The worker's side of Tree News (#140): the connection, only with TREE_NEWS_ENABLED, and the
nightly deletion of held back items, which runs also when the connection is switched off."""

from __future__ import annotations

import logging
import signal
import threading
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta
from types import FrameType

from apscheduler.schedulers.base import BaseScheduler
from psycopg import Error as DatabaseError

from swellchart import db
from swellchart.data.backfill import utcnow
from swellchart.domain import NewsSource
from swellchart.env import Env, WorkerSecrets
from swellchart.news.sources import link_host
from swellchart.news.store import NewsStore, PostgresNewsStore

log = logging.getLogger("swellchart.worker")

KEPT = timedelta(days=30)  # a held back item, after its last version arrived
UNSEEN = KEPT  # a listed account without a post for this long is noted: held back posts are gone
_ITEMS = 500  # items per transaction
_SWITCH_RETRY = timedelta(minutes=10)
_STOP_S = 10.0  # per thread, on SIGTERM


def prune(store: NewsStore, now: datetime) -> int:
    """The number of items deleted, a batch at a time."""
    total = 0
    while True:
        found = store.prune_held_back(now - KEPT, limit=_ITEMS)
        total += found
        if found < _ITEMS:
            return total


def note_unseen_accounts(store: NewsStore, now: datetime) -> None:
    """Handles change. Only once enough was collected to tell."""
    since = store.collecting_since([NewsSource.TREE])
    if since is None or now - since < UNSEEN:
        return
    from swellchart.news.tree.accounts import ACCOUNTS

    seen = {a.lower() for a in store.authors(now - UNSEEN)}
    if unseen := [a.handle for a in ACCOUNTS if a.handle.lower() not in seen]:
        log.info("tree: no post stored for %d days of: %s", UNSEEN.days, ", ".join(unseen))


def note_article_hosts(store: NewsStore, now: datetime) -> None:
    """So that a noisy outlet can be seen."""
    counted = Counter(link_host(link) for link in store.article_links(now - timedelta(days=1)))
    if counted:
        named = ", ".join(f"{host} {n}" for host, n in counted.most_common(30))
        log.info("tree: articles of the last day by host: %s", named)


def stop_on_sigterm(stop: threading.Event, threads: list[threading.Thread]) -> None:
    """A deployment stops the worker with SIGTERM: the connection closes and what waits is stored.
    Then the signal does what it did before. From the main thread only."""
    previous = signal.getsignal(signal.SIGTERM)

    def handle(_signum: int, _frame: FrameType | None) -> None:
        stop.set()
        for thread in threads:
            thread.join(_STOP_S)
        signal.signal(signal.SIGTERM, signal.SIG_DFL if previous is None else previous)
        signal.raise_signal(signal.SIGTERM)

    signal.signal(signal.SIGTERM, handle)


def add_tree_jobs(
    scheduler: BaseScheduler,
    env: Env,
    *,
    store: NewsStore | None = None,
    clock: Callable[[], datetime] = utcnow,
) -> tuple[threading.Event, list[threading.Thread]] | None:
    """The stop event and threads of the connection; None when it is off or did not start."""
    used = store or PostgresNewsStore()

    def note_switch() -> None:
        try:
            used.switch_tree(off=not env.tree_news_enabled, at=clock())
            return
        except DatabaseError as exc:  # before the migration
            log.error("tree: its switch was not stored: %s", db.why(exc))
        except Exception as exc:
            log.error("tree: its switch was not stored: %s", type(exc).__name__)
        at = clock() + _SWITCH_RETRY
        scheduler.add_job(
            note_switch,
            "date",
            run_date=at,
            id="tree_switch",
            replace_existing=True,
            misfire_grace_time=None,  # however late: it must not be dropped
        )

    def nightly() -> None:
        try:
            if env.tree_news_enabled:  # before the deletion, which shortens what was collected
                note_unseen_accounts(used, clock())
                note_article_hosts(used, clock())
            if count := prune(used, clock()):
                log.info("tree: %d held back items deleted", count)
        except DatabaseError as exc:  # before the migration
            log.error("tree prune job failed: %s", db.why(exc))
        except Exception:
            log.exception("tree prune job failed")

    scheduler.add_job(
        nightly,
        "cron",
        hour=3,
        minute=40,
        second=20,
        id="tree_prune",
        name="tree_prune",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    note_switch()  # before the connection writes anything
    if not env.tree_news_enabled:
        return None
    try:
        from swellchart.news.tree import intake

        secret = WorkerSecrets().tree_news_api_key
        key = None if secret is None else secret.get_secret_value().strip() or None
        return intake.start(used, key=key)
    except Exception as error:  # the rest of the worker runs without it
        log.error("tree: not started: %s", type(error).__name__)
        return None
