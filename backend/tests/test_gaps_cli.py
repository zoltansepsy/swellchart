from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import polars as pl
import pytest

from swellchart.data_cli import main
from swellchart.domain import Timeframe
from swellchart.gaps.cli import GapsCliDeps
from swellchart.gaps.job import SessionGapDetector, StoreMinutes
from swellchart.settings import AnalysisSettings
from tests.data_fakes import MemoryCandleStore
from tests.databento_fakes import MemoryCmeStore
from tests.gap_fakes import MemoryGapStore
from tests.session_fakes import CME_ES_P, calendar, open_minutes

NOW = datetime(2026, 12, 21, 12, tzinfo=UTC)


def z(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


def make() -> tuple[GapsCliDeps, MemoryGapStore, MemoryCandleStore]:
    candles = MemoryCandleStore(
        [CME_ES_P, replace(CME_ES_P, id=9, key="NQ@cme-continuous", symbol="NQ")]
    )
    cme = MemoryCmeStore(candles)
    store = MemoryGapStore()
    s = calendar().schedule("cme-equity-index")
    frame = pl.concat(
        [
            open_minutes(s, z(2026, 11, 29, 23), z(2026, 12, 11, 22), 100, "ESZ6"),
            open_minutes(s, z(2026, 12, 13, 23), z(2026, 12, 18, 22), 101, "ESZ6"),
        ]
    ).sort("ts_open")
    candles.bars[(CME_ES_P.id, Timeframe.M1)] = frame
    deps = GapsCliDeps(
        calendar,
        candles,
        lambda cal: SessionGapDetector(
            cal, StoreMinutes(candles), cme, store, AnalysisSettings, candles.instruments
        ),
        store,
        AnalysisSettings,
        lambda: NOW,
    )
    return deps, store, candles


def run(deps: GapsCliDeps, *argv: str) -> int:
    return main(["gaps", *argv], gaps_deps=lambda: deps)


def test_history_prints_months_and_totals(capsys: pytest.CaptureFixture[str]) -> None:
    deps, store, _ = make()
    assert (
        run(deps, "history", "ES@cme-continuous", "--start", "2026-11-29", "--end", "2026-12-19")
        == 0
    )
    out = capsys.readouterr().out
    assert "ES@cme-continuous 2026-11:" in out
    assert "ES@cme-continuous 2026-12:" in out
    assert "weekend" in out
    assert "total:" in out
    assert store.breaks
    assert not store.events


def test_dry_run_writes_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    deps, store, _ = make()
    assert (
        run(
            deps,
            "history",
            "ES@cme-continuous",
            "--start",
            "2026-11-29",
            "--end",
            "2026-12-19",
            "--dry-run",
        )
        == 0
    )
    assert "dry run" in capsys.readouterr().out
    assert not store.applied


def test_usage_errors(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _, _ = make()
    assert run(deps, "history", "NOPE@cme-continuous") == 2
    assert run(deps, "history", "MBT@cme-continuous") == 2
    assert "only a fill-in source for BTC" in capsys.readouterr().err


def test_sessions_prints_the_thanksgiving_closures(capsys: pytest.CaptureFixture[str]) -> None:
    deps, store, _ = make()
    assert (
        run(deps, "sessions", "ES@cme-continuous", "--start", "2026-11-25", "--end", "2026-11-30")
        == 0
    )
    out = capsys.readouterr().out
    assert "Thu 2026-11-26 12:00 CST → Thu 2026-11-26 17:00 CST  holiday  5.00 h" in out
    assert "Thanksgiving Day [broker]" in out
    assert "Fri 2026-11-27 12:15 CST → Sun 2026-11-29 17:00 CST" in out
    assert not store.applied


def test_status_prints_counts(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _, _ = make()
    run(deps, "history", "ES@cme-continuous", "--start", "2026-11-29", "--end", "2026-12-19")
    capsys.readouterr()
    assert run(deps, "status", "ES@cme-continuous") == 0
    out = capsys.readouterr().out
    assert "ES@cme-continuous: breaks" in out
    assert "weekend" in out
    assert "1d_session bars" in out
