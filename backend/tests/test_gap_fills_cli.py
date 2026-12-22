"""`swellchart-data gaps fills` and `gaps fvg` through the real parser, over in-memory stores."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from swellchart.data_cli import main
from swellchart.domain import GapStatus, Timeframe
from swellchart.gaps.cli import GapsCliDeps
from swellchart.gaps.fill_cli import FillCliDeps
from swellchart.settings import AnalysisSettings
from tests.data_fakes import BINANCE, BYBIT, MemoryCandleStore, minute_bars
from tests.fill_fakes import MemoryFillStore, MemoryFvgStore, MonthSplitter
from tests.session_fakes import CME_ES_P, calendar
from tests.test_fvg_step import LEVELS, level_rows

T0 = datetime(2026, 12, 1, tzinfo=UTC)
NOW = T0 + timedelta(hours=124)
HOUR = timedelta(hours=1)


class Rig:
    def __init__(self, *, storage: bool = True) -> None:
        self.candles = MemoryCandleStore([CME_ES_P, BINANCE, BYBIT])
        self.fills = MemoryFillStore()
        self.fvgs = MemoryFvgStore(self.fills)
        rows = level_rows(LEVELS)
        with self.candles.session() as s:
            s.upsert(BINANCE.id, Timeframe.H1, minute_bars(T0, rows, tf=Timeframe.H1))
            s.upsert(
                BINANCE.id, Timeframe.M1, minute_bars(T0, [r for r in rows for _ in range(60)])
            )
            s.upsert(
                CME_ES_P.id,
                Timeframe.M1,
                minute_bars(T0, [(111.0, 112.0, 110.5, 111.0)] * 600, contract="ESZ6"),
            )
        self.fills.add_session_gap(CME_ES_P, T0 + timedelta(minutes=1), contract="ESZ6")
        self.months = MonthSplitter(self.candles)
        self.deps = FillCliDeps(
            self.candles, self.fills, self.fvgs, lambda: self.months, storage,
            AnalysisSettings, lambda: NOW,
        )  # fmt: skip

    def run(self, *argv: str) -> int:
        gaps = GapsCliDeps(
            calendar, self.candles, None, None, AnalysisSettings, lambda: NOW,  # type: ignore[arg-type]
            fills=lambda: self.deps,
        )  # fmt: skip
        return main(["gaps", *argv], gaps_deps=lambda: gaps)


def test_fvg_prints_a_line_per_series_and_timeframe(capsys: pytest.CaptureFixture[str]) -> None:
    rig = Rig()
    assert rig.run("fvg", BINANCE.key, "--tf", "1h") == 0
    out = capsys.readouterr().out
    assert f"{BINANCE.key} 1h: 3 FVGs (0 hidden); +3 ~0 -0" in out
    assert "Run `gaps fills` next." in out
    assert len([g for g in rig.fills.gaps.values() if g.tf is Timeframe.H1]) == 3
    rig.run("fvg", BINANCE.key, "--tf", "1h")
    assert "+0 ~0 -0" in capsys.readouterr().out


def test_fvg_defaults_to_the_fvg_instruments_and_timeframes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rig = Rig()
    assert rig.run("fvg", "--dry-run") == 0
    out = capsys.readouterr().out
    for tf in ("15m", "1h", "4h", "1d"):
        assert f"{BINANCE.key} {tf}:" in out
        assert f"{BYBIT.key} {tf}:" in out
    assert "dry run" in out
    assert rig.fvgs.calls == []


def test_fills_tracks_every_gap_and_prints_a_line_per_series(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rig = Rig()
    rig.run("fvg", BINANCE.key, "--tf", "1h")
    capsys.readouterr()
    assert rig.run("fills") == 0
    out = capsys.readouterr().out
    assert f"{CME_ES_P.key}: 1 gaps to 2026-12-01 10:00Z: 0 filled, 0 partial, 1 open" in out
    assert f"{BINANCE.key}: 3 gaps to" in out
    assert "2 filled, 0 partial, 1 open" in out
    assert f"{BYBIT.key}: no 1m data, nothing to do" in out
    statuses = [g.status for g in rig.fills.gaps.values()]
    assert statuses.count(GapStatus.FILLED) == 2
    assert rig.fills.events == []


def test_fills_dry_run_writes_nothing_and_start_filters(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rig = Rig()
    rig.run("fvg", BINANCE.key, "--tf", "1h")
    capsys.readouterr()
    assert rig.run("fills", BINANCE.key, "--dry-run") == 0
    assert "dry run" in capsys.readouterr().out
    assert rig.fills.saves == []
    assert rig.run("fills", BINANCE.key, "--start", "2026-12-04") == 0
    assert f"{BINANCE.key}: 1 gaps" in capsys.readouterr().out  # the one formed on Dec 4


def test_usage_errors(capsys: pytest.CaptureFixture[str]) -> None:
    rig = Rig()
    assert rig.run("fills", "NOPE@x-spot") == 2
    assert rig.run("fvg", CME_ES_P.key) == 2
    assert rig.run("fvg", "NOPE@x-spot") == 2
    assert capsys.readouterr().err.count("swellchart-data:") == 3


def test_one_failing_series_exits_1_and_the_rest_still_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rig = Rig()
    real: Any = rig.fills.computed

    def computed(instrument_id: int, since: datetime | None) -> Any:
        if instrument_id == CME_ES_P.id:
            raise RuntimeError("boom")
        return real(instrument_id, since)

    rig.fills.computed = computed  # type: ignore[method-assign]
    rig.run("fvg", BINANCE.key, "--tf", "1h")
    capsys.readouterr()
    assert rig.run("fills") == 1
    captured = capsys.readouterr()
    assert "boom" in captured.err
    assert f"{BINANCE.key}: 3 gaps" in captured.out


def test_a_missing_archive_is_warned_about(capsys: pytest.CaptureFixture[str]) -> None:
    rig = Rig(storage=False)
    assert rig.run("fills", BINANCE.key) == 0
    assert "only the 1m bars in Postgres" in capsys.readouterr().err
    rig2 = Rig(storage=True)
    rig2.run("fills", BINANCE.key)
    assert "archive" not in capsys.readouterr().err


def test_without_the_archive_gaps_older_than_the_postgres_bars_are_left_alone(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rig = Rig(storage=False)
    old = rig.fills.add_session_gap(CME_ES_P, T0 - timedelta(days=5), contract="ESZ6")
    assert rig.run("fills", CME_ES_P.key) == 0
    assert "1 older than Postgres's 1m bars, need the archive" in capsys.readouterr().out
    assert old not in rig.fills.checkpoints
    with_archive = Rig(storage=True)
    with_archive.fills.add_session_gap(CME_ES_P, T0 - timedelta(days=5), contract="ESZ6")
    with_archive.run("fills", CME_ES_P.key)
    assert "need the archive" not in capsys.readouterr().out
