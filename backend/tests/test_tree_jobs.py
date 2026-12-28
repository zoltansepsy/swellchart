"""The worker's and the command line's side of Tree News."""

from __future__ import annotations

import logging
import signal
import subprocess
import sys
import threading
from datetime import timedelta

import pytest
from apscheduler.schedulers.background import BackgroundScheduler

from swellchart.data_cli import main
from swellchart.domain import ContextSourceError, NewsHeldBack, NewsSource
from swellchart.env import Env, WorkerSecrets
from swellchart.news.cli import NewsCliDeps
from swellchart.news.model import SourceState
from swellchart.news.store import MemoryNewsStore
from swellchart.news.tree import intake, parse
from swellchart.news.tree.state import TreeState, tree_state
from swellchart.worker import tree_jobs
from swellchart.worker.tree_jobs import (
    add_tree_jobs,
    note_article_hosts,
    note_unseen_accounts,
    prune,
)
from tests.news_fakes import NOW, Clock, all_fixtures
from tests.test_news_store import pushed
from tests.tree_fakes import article

DAY = timedelta(days=1)
TREE = NewsSource.TREE


@pytest.fixture(autouse=True)
def no_env_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing from a developer's own `.env`."""
    for model in (Env, WorkerSecrets):
        monkeypatch.setitem(model.model_config, "env_file", None)
    monkeypatch.delenv("TREE_NEWS_ENABLED", raising=False)
    monkeypatch.delenv("TREE_NEWS_API_KEY", raising=False)


def names() -> set[str]:
    return {t.name for t in threading.enumerate() if t.name.startswith("tree-")}


@pytest.mark.parametrize("value", [None, "", "false", "0"])
def test_switched_off_nothing_starts(value: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    if value is not None:
        monkeypatch.setenv("TREE_NEWS_ENABLED", value)

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("no connection when switched off")

    monkeypatch.setattr(intake, "start", refuse)
    scheduler = BackgroundScheduler()
    assert add_tree_jobs(scheduler, Env(), store=MemoryNewsStore()) is None
    assert [job.id for job in scheduler.get_jobs()] == ["tree_prune"]
    assert names() == set()


def test_the_worker_notes_whether_it_is_in_use(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(intake, "start", lambda _store, *, key: None)
    store = MemoryNewsStore()
    add_tree_jobs(BackgroundScheduler(), Env(), store=store, clock=lambda: NOW)
    assert store.states()[TREE].switched_off
    add_tree_jobs(BackgroundScheduler(), Env(tree_news_enabled=True), store=store)
    # The row said nothing else, so it is gone.
    assert TREE not in store.states()


def test_switching_on_and_off_keeps_what_was_heard() -> None:
    store = MemoryNewsStore()
    store.save_read(TREE, [], received_at=NOW, etag=None, last_modified=None, next_try_at=NOW)
    store.switch_tree(off=True, at=NOW + DAY)
    assert (store.states()[TREE].read_at, store.states()[TREE].switched_off) == (NOW, True)
    store.switch_tree(off=False, at=NOW + DAY)
    assert (store.states()[TREE].read_at, store.states()[TREE].switched_off) == (NOW, False)


def test_a_switch_that_could_not_be_stored_is_tried_again(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    store = MemoryNewsStore()
    real = store.switch_tree
    monkeypatch.setattr(store, "switch_tree", lambda **_: 1 / 0)
    scheduler = BackgroundScheduler()
    add_tree_jobs(scheduler, Env(), store=store, clock=lambda: NOW)
    assert "tree: its switch was not stored: ZeroDivisionError" in caplog.text
    jobs = {job.id: job for job in scheduler.get_jobs()}
    assert set(jobs) == {"tree_prune", "tree_switch"}
    assert jobs["tree_switch"].misfire_grace_time is None
    monkeypatch.setattr(store, "switch_tree", real)
    jobs["tree_switch"].func()
    assert store.states()[TREE].switched_off


def test_the_worker_does_not_load_the_connection_when_off() -> None:
    code = (
        "import sys; import swellchart.worker.tree_jobs as t; "
        "sys.exit(any(m.startswith('swellchart.news.tree.') and not m.endswith('.state') "
        "for m in sys.modules))"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0  # noqa: S603


def test_switched_on_it_starts_with_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TREE_NEWS_ENABLED", "true")
    monkeypatch.setenv("TREE_NEWS_API_KEY", " a-key\n")
    started: list[str | None] = []

    def start(_store: object, *, key: str | None) -> str:
        started.append(key)
        return "running"

    monkeypatch.setattr(intake, "start", start)
    found: object = add_tree_jobs(BackgroundScheduler(), Env(), store=MemoryNewsStore())
    assert found == "running"
    assert started == ["a-key"]


def test_a_start_that_fails_leaves_the_worker_up(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("a-key")

    monkeypatch.setattr(intake, "start", broken)
    env = Env(tree_news_enabled=True)
    assert add_tree_jobs(BackgroundScheduler(), env, store=MemoryNewsStore()) is None
    assert "tree: not started: RuntimeError" in caplog.text
    assert "a-key" not in caplog.text


def test_the_nightly_job(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tree_jobs, "_ITEMS", 2)
    store = MemoryNewsStore()
    old = [pushed(str(n), f"t{n}", after=-31 * DAY, held=NewsHeldBack.WORDS) for n in range(5)]
    young = pushed("young", "y", after=-29 * DAY, held=NewsHeldBack.WORDS)
    store.save_pushed([*old, young])
    scheduler = BackgroundScheduler()
    add_tree_jobs(scheduler, Env(), store=store, clock=lambda: NOW)
    scheduler.get_job("tree_prune").func()
    assert [r.key for r in store.stored] == ["young"]
    assert prune(store, NOW) == 0


def test_unseen_accounts_are_noted_once_enough_was_collected(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="swellchart.worker")
    store = MemoryNewsStore()
    store.save_pushed([pushed("a", author="wublockchain", after=-29 * DAY)])
    note_unseen_accounts(store, NOW)
    assert caplog.text == ""
    note_unseen_accounts(store, NOW + DAY)
    assert "no post stored for 30 days of: SECGov" in caplog.text
    assert "WuBlockchain" not in caplog.text


def test_the_note_comes_before_the_deletion(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Held back posts are all that was collected: after the deletion there is nothing to tell."""
    caplog.set_level(logging.INFO, logger="swellchart.worker")
    store = MemoryNewsStore()
    store.save_pushed([pushed("a", after=-31 * DAY, held=NewsHeldBack.WORDS)])
    monkeypatch.setattr(intake, "start", lambda *_a, **_k: None)
    scheduler = BackgroundScheduler()
    add_tree_jobs(scheduler, Env(tree_news_enabled=True), store=store, clock=lambda: NOW)
    scheduler.get_job("tree_prune").func()
    assert "no post stored for 30 days of" in caplog.text
    assert store.stored == []


@pytest.mark.parametrize(
    ("value", "on"),
    [("true ", True), (" true", True), ("ON", True), ("1", True), (" ", False), ("off", False)],
)
def test_the_switch_reads_loosely(value: str, on: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TREE_NEWS_ENABLED", value)
    assert Env().tree_news_enabled is on


@pytest.mark.parametrize("value", ["enabled", "ture", "2"])
def test_a_slip_in_the_switch_is_off_and_said(
    value: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("TREE_NEWS_ENABLED", value)
    assert Env().tree_news_enabled is False
    assert caplog.text.count("TREE_NEWS_ENABLED is neither true nor false") == 1


def test_the_articles_of_a_day_are_counted_by_host(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="swellchart.worker")
    store = MemoryNewsStore()

    def stored(n: int, host: str, *, after: timedelta = -DAY / 2) -> None:
        message = article(f"Invented {n}", f"https://{host}/{n}", ident=f"a{n}")
        item = parse.read(message)
        assert isinstance(item, parse.Parsed)
        received = NOW + after
        store.save_pushed([intake.pushed(item, received_at=received, seen_after=None, live=False)])

    stored(1, "news.example.com")
    stored(2, "www.coindesk.com")
    stored(3, "news.example.com")
    stored(4, "old.example.com", after=-2 * DAY)
    note_article_hosts(store, NOW)
    assert "by host: news.example.com 2, coindesk.com 1" in caplog.text
    assert "old.example.com" not in caplog.text


def test_sigterm_stops_the_threads_and_then_does_what_it_did() -> None:
    stop = threading.Event()
    thread = threading.Thread(target=lambda: stop.wait(10), daemon=True)
    thread.start()
    seen: list[tuple[bool, bool]] = []
    before = signal.signal(
        signal.SIGTERM, lambda *_: seen.append((stop.is_set(), thread.is_alive()))
    )
    try:
        tree_jobs.stop_on_sigterm(stop, [thread])
        signal.raise_signal(signal.SIGTERM)
    finally:
        signal.signal(signal.SIGTERM, before)
    assert seen == [(True, False)]


def run(argv: list[str], store: MemoryNewsStore) -> int:
    deps = NewsCliDeps(lambda: store, all_fixtures().transport, Clock())
    return main(["news", *argv], news_deps=lambda: deps)


def test_forget(capsys: pytest.CaptureFixture[str]) -> None:
    store = MemoryNewsStore()
    store.save_pushed([pushed("a")])
    assert run(["tree-forget"], store) == 2
    assert len(store.stored) == 1
    assert run(["tree-forget", "--yes"], store) == 0
    assert store.stored == []
    assert "1 Tree News rows deleted" in capsys.readouterr().out


def test_status(capsys: pytest.CaptureFixture[str]) -> None:
    store = MemoryNewsStore()
    assert run(["status"], store) == 0
    assert "tree" not in capsys.readouterr().out
    store.save_pushed([pushed("a")])
    store.save_unchanged(TREE, at=NOW, next_try_at=NOW)
    assert run(["status"], store) == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "tree: connected; last heard 2026-12-25 12:00Z; newest item 2026-12-25 12:00Z"
    )
    store.save_failure(TREE, ContextSourceError.REFUSED, "tree: refused", at=NOW, next_try_at=NOW)
    run(["status"], store)
    assert "tree: not allowed since 2026-12-25 12:00Z" in capsys.readouterr().out
    store.switch_tree(off=True, at=NOW)
    run(["status"], store)
    assert capsys.readouterr().out.splitlines()[-1] == (
        "tree: switched off; newest item 2026-12-25 12:00Z"
    )


@pytest.mark.parametrize("minutes", ["0", "61"])
def test_the_check_takes_up_to_an_hour(minutes: str) -> None:
    assert run(["tree-check", "--minutes", minutes], MemoryNewsStore()) == 2


@pytest.mark.parametrize(
    ("heard", "error", "newest", "state"),
    [
        (0, None, 0, TreeState.CONNECTED),
        (0, None, 181, TreeState.SILENT),
        (0, None, None, TreeState.CONNECTED),
        (4, None, 0, TreeState.LOST),
        (None, ContextSourceError.UNREACHABLE, 0, TreeState.LOST),
        (0, ContextSourceError.UNREACHABLE, 0, TreeState.LOST),
        (None, ContextSourceError.REFUSED, None, TreeState.NOT_ALLOWED),
    ],
)
def test_the_state(
    heard: int | None,
    error: ContextSourceError | None,
    newest: int | None,
    state: TreeState,
) -> None:
    minute = timedelta(minutes=1)
    read_at = None if heard is None else NOW - heard * minute
    stored = SourceState(TREE, NOW, read_at, NOW, error=error)
    last = None if newest is None else NOW - newest * minute
    assert tree_state(stored, last, NOW)[0] is state


@pytest.mark.parametrize(
    ("since", "newest", "state"),
    [
        (10, None, TreeState.CONNECTED),
        (181, None, TreeState.SILENT),
        (10, 600, TreeState.CONNECTED),  # up again after a long break
        (600, 10, TreeState.CONNECTED),
        (600, 181, TreeState.SILENT),
    ],
)
def test_silence_counts_from_the_connection(
    since: int, newest: int | None, state: TreeState
) -> None:
    minute = timedelta(minutes=1)
    stored = SourceState(TREE, NOW, NOW, NOW, etag=(NOW - since * minute).isoformat())
    last = None if newest is None else NOW - newest * minute
    assert tree_state(stored, last, NOW)[0] is state
