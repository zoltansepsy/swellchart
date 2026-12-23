"""swellchart-archive, the worker job and the new settings."""

from __future__ import annotations

import logging
from datetime import date

import pytest
from apscheduler.schedulers.blocking import BlockingScheduler
from pydantic import ValidationError

from swellchart.archive_cli import ArchiveCliDeps, main, parse_when
from swellchart.data.archive import content_digest
from swellchart.data.history import OneMinuteHistory
from swellchart.env import Env
from swellchart.settings import AnalysisSettings, DataSettings
from swellchart.worker.archive_job import (
    ARCHIVE_JOB_ID,
    add_archive_job,
    run_archive,
)
from tests.archive_fakes import NOW, MemoryStorage, utc
from tests.data_fakes import BINANCE
from tests.test_archiver import Scene, make_scene


def deps_for(scene: Scene) -> ArchiveCliDeps:
    return ArchiveCliDeps(
        archiver=scene.archiver,
        history=OneMinuteHistory(scene.store, scene.storage),
        store=scene.store,
        candles=scene.candles,
        settings=lambda: scene.settings,
        clock=lambda: NOW,
    )


def cli(scene: Scene, *argv: str) -> int:
    return main(list(argv), deps=lambda: deps_for(scene))


def test_run_prints_a_line_per_month(capsys: pytest.CaptureFixture[str]) -> None:
    scene = make_scene()
    assert cli(scene, "run", BINANCE.key) == 0
    out = capsys.readouterr().out.splitlines()
    assert f"{BINANCE.key} 2026-07 archived rows=744 deleted=744" in out
    assert "compacted 2026-07" in out
    assert len([line for line in out if "archived" in line]) == 5


def test_run_fails_when_a_month_fails(capsys: pytest.CaptureFixture[str]) -> None:
    scene = make_scene()
    assert isinstance(scene.storage, MemoryStorage)
    scene.storage.fail_puts = 1
    assert cli(scene, "run") == 1
    assert "failed" in capsys.readouterr().out


def test_run_with_the_lock_held(capsys: pytest.CaptureFixture[str]) -> None:
    scene = make_scene()
    scene.store.run_lock_free = False
    assert cli(scene, "run") == 1
    assert "another archive run is in progress" in capsys.readouterr().out


def test_run_options(capsys: pytest.CaptureFixture[str]) -> None:
    scene = make_scene()
    assert cli(scene, "run", "--no-delete", "--no-compact") == 0
    assert scene.minutes().height == scene.original.height
    assert scene.store.compactions == []


def test_unknown_key_is_exit_two(capsys: pytest.CaptureFixture[str]) -> None:
    scene = make_scene()
    for argv in (
        ["run", "NOPE"],
        ["status", "NOPE"],
        ["verify", "NOPE"],
        ["read", "NOPE", "--start", "2026-08-01", "--end", "2026-08-02"],
    ):
        assert cli(scene, *argv) == 2
    assert "unknown instrument NOPE" in capsys.readouterr().err


def test_status(capsys: pytest.CaptureFixture[str]) -> None:
    scene = make_scene()
    cli(scene, "run")
    capsys.readouterr()
    assert cli(scene, "status") == 0
    out = capsys.readouterr().out
    assert BINANCE.key in out
    assert "5 months, 2026-07 to 2026-11" in out
    assert "0 older than 2026-09-21" in out


def test_verify_and_a_corrupt_file(capsys: pytest.CaptureFixture[str]) -> None:
    scene = make_scene()
    cli(scene, "run")
    capsys.readouterr()
    assert cli(scene, "verify", "--month", "2026-10") == 0
    assert capsys.readouterr().out.strip() == f"{BINANCE.key} 2026-10 ok"
    assert isinstance(scene.storage, MemoryStorage)
    scene.storage.corrupt_parts = {"2026-10"}
    assert cli(scene, "verify") == 1
    out = capsys.readouterr().out
    assert f"{BINANCE.key} 2026-10 FAILED:" in out
    assert f"{BINANCE.key} 2026-11 ok" in out


def test_read_prints_a_digest_that_survives_the_delete(capsys: pytest.CaptureFixture[str]) -> None:
    scene = make_scene()
    args = ("read", BINANCE.key, "--start", "2026-08-01", "--end", "2026-10-15")
    cli(scene, "run", "--no-delete")
    capsys.readouterr()
    assert cli(scene, *args) == 0
    before = capsys.readouterr().out
    cli(scene, "run")
    capsys.readouterr()
    assert cli(scene, *args) == 0
    after = capsys.readouterr().out
    assert before == after
    expected = scene.original.filter(
        (scene.original["ts_open"] >= utc(2026, 8, 1))
        & (scene.original["ts_open"] < utc(2026, 10, 15))
    )
    assert f"digest: {content_digest(expected)}" in after
    assert f"rows: {expected.height}" in after
    assert "first: 2026-08-01 00:00" in after


def test_read_limits(capsys: pytest.CaptureFixture[str]) -> None:
    scene = make_scene()
    assert cli(scene, "read", BINANCE.key, "--start", "2025-01-01", "--end", "2026-12-01") == 1
    assert cli(scene, "read", BINANCE.key, "--start", "2026-08-02", "--end", "2026-08-01") == 1
    assert "at most 400 days" in capsys.readouterr().err
    assert cli(scene, "read", BINANCE.key, "--start", "2020-01-01", "--end", "2020-01-02") == 0
    assert "rows: 0" in capsys.readouterr().out


def test_parse_when() -> None:
    assert parse_when("2026-08-01") == utc(2026, 8, 1)
    assert parse_when("2026-08-01T12:30") == utc(2026, 8, 1, 12, 30)
    assert parse_when("2026-08-01T12:30+02:00") == utc(2026, 8, 1, 10, 30)


# The worker job ---------------------------------------------------------------------------------


def env(**values: str | None) -> Env:
    base: dict[str, str | None] = {
        "database_url": None,
        "supabase_url": None,
        "supabase_service_role_key": None,
    }
    return Env(_env_file=None, **{**base, **values})  # type: ignore[arg-type]


def test_the_job_needs_all_three_variables(caplog: pytest.LogCaptureFixture) -> None:
    full = {
        "database_url": "postgresql://x:y@localhost/db",
        "supabase_url": "http://localhost:54321",
        "supabase_service_role_key": "key",
    }
    for missing in full:
        scheduler = BlockingScheduler(timezone="UTC")
        with caplog.at_level(logging.WARNING):
            assert not add_archive_job(
                scheduler, env(**{k: v for k, v in full.items() if k != missing})
            )
        assert scheduler.get_job(ARCHIVE_JOB_ID) is None
    assert "1m archive job off" in caplog.text
    scheduler = BlockingScheduler(timezone="UTC")
    assert add_archive_job(scheduler, env(**full))
    job = scheduler.get_job(ARCHIVE_JOB_ID)
    assert job is not None
    assert job.max_instances == 1
    assert job.coalesce is True
    fields = {f.name: str(f) for f in job.trigger.fields}
    assert fields["hour"] == "3"
    assert fields["minute"] == "30"


def test_run_archive_logs_a_summary_and_never_raises(caplog: pytest.LogCaptureFixture) -> None:
    scene = make_scene()
    with caplog.at_level(logging.INFO, logger="swellchart.archive"):
        run_archive(scene.archiver)
    assert "1m archive: 5 archived, 0 updated, 0 unchanged, 0 skipped, 0 failed" in caplog.text
    assert "2 partitions compacted" in caplog.text
    broken = make_scene(MemoryStorage(public=True))
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="swellchart.archive"):
        run_archive(broken.archiver)
    assert "1m archive run failed" in caplog.text


# Settings ---------------------------------------------------------------------------------------


def test_new_settings_have_defaults_and_bounds() -> None:
    data = DataSettings()
    assert data.archive_after_days == 7
    assert data.archive_backfill_quiet_minutes == 60
    for override in (
        {"archive_after_days": 0},
        {"archive_after_days": 29},
        {"archive_backfill_quiet_minutes": 1441},
    ):
        with pytest.raises(ValidationError):
            AnalysisSettings.from_overrides({"data": override})


def test_run_and_status_end_with_the_database_size(capsys: pytest.CaptureFixture[str]) -> None:
    scene = make_scene()
    for command in ("run", "status"):
        assert cli(scene, command) == 0
        assert capsys.readouterr().out.splitlines()[-1] == "database: 123 MB"


def test_a_skipped_delete_fails_only_after_a_backfill(capsys: pytest.CaptureFixture[str]) -> None:
    scene = make_scene()
    scene.store.busy = {BINANCE.id}
    assert cli(scene, "run", BINANCE.key) == 0
    assert cli(scene, "run", BINANCE.key, "--after-backfill") == 1
    assert "backfill running" in capsys.readouterr().out


def test_after_backfill_retries_a_busy_partition(capsys: pytest.CaptureFixture[str]) -> None:
    scene = make_scene()
    scene.store.busy_partitions = {date(2026, 7, 1)}
    deps = deps_for(scene)
    deps.sleep = lambda seconds: scene.store.busy_partitions.clear()
    assert main(["run", "--after-backfill"], deps=lambda: deps) == 0
    out = capsys.readouterr().out
    assert "compacted 2026-07" in out
    assert "compacted 2026-08" in out
    assert "postponed" not in out


def test_after_backfill_exits_one_when_a_partition_stays_busy(
    capsys: pytest.CaptureFixture[str],
) -> None:
    scene = make_scene()
    scene.store.busy_partitions = {date(2026, 7, 1)}
    deps = deps_for(scene)
    deps.sleep = lambda seconds: None
    assert main(["run", "--after-backfill"], deps=lambda: deps) == 1
    out = capsys.readouterr().out
    assert "compaction of 2026-07 postponed: partition busy" in out
    assert "compaction of 2026-08 postponed" in out  # a try stops at the first busy month
