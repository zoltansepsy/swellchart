from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from swellchart.data_cli import main
from swellchart.domain import GapStatus
from swellchart.gaps.cli import GapsCliDeps
from swellchart.gaps.seed import SEED_GAPS, SeedGap, SeedRow, diff_seed, seed_rows
from swellchart.settings import AnalysisSettings
from tests.data_fakes import CME_ES, MemoryCandleStore
from tests.gap_fakes import MemoryGapStore
from tests.gap_read_fakes import MemorySeedStore
from tests.session_fakes import CME_BTC_P, calendar

NOW = datetime(2026, 12, 21, 12, tzinfo=UTC)


def test_seed_rows_follow_the_list() -> None:
    rows = seed_rows()
    assert len(rows) == 14
    assert all(r.formed_at.weekday() == 0 for r in rows)
    assert all((r.formed_at.hour, r.formed_at.minute) == (0, 0) for r in rows)
    assert rows[0] == SeedRow(
        datetime(2018, 12, 17, tzinfo=UTC), 3145.0, GapStatus.OPEN, 0.0, "Seed list: open"
    )
    filled = [r for r in rows if r.status is GapStatus.FILLED]
    assert [r.fill_target for r in filled] == [47_770.0, 53_695.0]
    assert all(r.fill_pct == 1.0 and "marked no longer valid" in r.notes for r in filled)


def stored(rows: list[SeedRow]) -> dict[datetime, tuple[int, SeedRow]]:
    return {r.formed_at: (i + 1, r) for i, r in enumerate(rows)}


def test_diff_seed() -> None:
    desired = seed_rows()
    assert len(diff_seed({}, desired).insert) == 14
    assert not diff_seed(stored(desired), desired).changed
    edited = [replace(desired[0], fill_target=3000.0), *desired[1:]]
    d = diff_seed(stored(edited), desired)
    assert d.update == ((1, desired[0]),)
    assert not d.insert
    assert not d.delete
    stray = SeedRow(datetime(2020, 1, 6, tzinfo=UTC), 1.0, GapStatus.OPEN, 0.0, "x")
    existing = stored([*desired, stray])
    assert diff_seed(existing, desired).delete == (15,)


def make(seeds: MemorySeedStore, *, with_btc: bool = True) -> GapsCliDeps:
    candles = MemoryCandleStore([CME_BTC_P if with_btc else CME_ES])
    return GapsCliDeps(
        calendar,
        candles,
        lambda cal: pytest.fail("no detector"),
        MemoryGapStore(),
        AnalysisSettings,
        lambda: NOW,
        seeds=lambda: seeds,
    )


def run(deps: GapsCliDeps, *argv: str) -> int:
    return main(["gaps", *argv], gaps_deps=lambda: deps)


def test_seed_command_is_idempotent(capsys: pytest.CaptureFixture[str]) -> None:
    store = MemorySeedStore()
    deps = make(store)
    assert run(deps, "seed") == 0
    assert (
        capsys.readouterr().out.strip()
        == "seed BTC@cme-continuous: 14 rows (14 inserted, 0 updated, 0 deleted)"
    )
    assert run(deps, "seed") == 0
    assert "(0 inserted, 0 updated, 0 deleted)" in capsys.readouterr().out
    assert len(store.rows) == 14


def test_seed_dry_run_writes_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    store = MemorySeedStore()
    assert run(make(store), "seed", "--dry-run") == 0
    assert capsys.readouterr().out.startswith("dry run: seed BTC@cme-continuous: 14 rows (14 ins")
    assert not store.rows


def test_seed_without_the_btc_instrument_is_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(make(MemorySeedStore(), with_btc=False), "seed") == 2
    assert "no instrument BTC@cme-continuous" in capsys.readouterr().err


def test_seed_store_failure_exits_one(capsys: pytest.CaptureFixture[str]) -> None:
    store = MemorySeedStore()
    store.error = RuntimeError("db down")
    assert run(make(store), "seed") == 1
    assert "db down" in capsys.readouterr().err


def test_the_list_itself_is_unchanged() -> None:
    assert len(SEED_GAPS) == 14
    assert SEED_GAPS[0] == SeedGap(date(2018, 12, 17), 3_145, "open")
