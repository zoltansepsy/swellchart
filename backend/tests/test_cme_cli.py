from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from swellchart.data.backfill import Progress
from swellchart.data.cme_cli import CmeCliDeps
from swellchart.data.databento_client import DatabentoClient, DatabentoNotConfigured
from swellchart.data_cli import main
from swellchart.domain import CostOutcome, CostPurpose, Timeframe
from swellchart.settings import AnalysisSettings
from tests.crypto_fakes import MemoryProgressStore
from tests.databento_fakes import (
    ES_END,
    ES_START,
    NOW,
    FakeDatabento,
    MemoryCmeStore,
    cme_candles,
    cme_definitions,
    es_bars,
    es_client,
)

START = ["--start", "2026-12-07", "--end", "2026-12-16"]


def make(client: FakeDatabento | None = None) -> tuple[CmeCliDeps, FakeDatabento, MemoryCmeStore]:
    candles = cme_candles()
    cme = MemoryCmeStore(candles)
    fake = client or es_client(cost_per_row=0.001)

    def get_client() -> DatabentoClient:
        return fake

    deps = CmeCliDeps(
        get_client, candles, cme, MemoryProgressStore(), AnalysisSettings, lambda: NOW
    )
    return deps, fake, cme


def run(deps: CmeCliDeps, *argv: str) -> int:
    return main(["cme", *argv], cme_deps=lambda: deps)


def test_no_key(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _, _ = make()

    def refuse() -> DatabentoClient:
        raise DatabentoNotConfigured("DATABENTO_API_KEY is not set")

    deps.client = refuse
    assert run(deps, "backfill", "ES@cme-continuous") == 2
    assert "DATABENTO_API_KEY is not set" in capsys.readouterr().err
    assert run(deps, "check") == 2


def test_unknown_keys(capsys: pytest.CaptureFixture[str]) -> None:
    deps, fake, _ = make()
    assert run(deps, "backfill", "XX@cme-continuous") == 2
    assert "no CME product XX@cme-continuous" in capsys.readouterr().err
    assert run(deps, "backfill", "MBT@cme-continuous") == 2
    assert "only a fill-in source for BTC" in capsys.readouterr().err
    assert fake.requests == []


def test_estimate_prints_and_fetches_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    deps, fake, cme = make()
    assert run(deps, "backfill", "ES@cme-continuous", "--estimate", *START) == 0
    out = capsys.readouterr().out
    assert "ES@cme-continuous: 2026-12-07" in out
    assert "total $25.92" in out
    assert fake.fetches == 0
    assert cme.outcomes() == [CostOutcome.ESTIMATED]


def test_over_budget_needs_max_cost(capsys: pytest.CaptureFixture[str]) -> None:
    deps, fake, cme = make()
    # 25.92 USD of data against a default budget of 25.
    assert run(deps, "backfill", "ES@cme-continuous", *START) == 3
    err = capsys.readouterr().err
    assert "--max-cost 25.92" in err
    assert fake.fetches == 0
    assert cme.outcomes() == [CostOutcome.REFUSED]
    assert run(deps, "backfill", "ES@cme-continuous", "--max-cost", "25.92", *START) == 0
    assert fake.fetches > 0
    assert CostOutcome.FETCHED in cme.outcomes()
    row = deps.progress.progress(5, Timeframe.M1)
    assert isinstance(row, Progress)
    assert row.done_until == ES_END
    # Up to date now: nothing more is asked.
    asked = len(fake.requests)
    assert run(deps, "backfill", "ES@cme-continuous", "--max-cost", "25.92", *START) == 0
    assert len(fake.requests) == asked + 1  # only the dataset end
    assert "up to date" in capsys.readouterr().out


def test_a_small_run_fits_the_default_budget() -> None:
    deps, fake, _ = make(FakeDatabento(es_bars(), es_client().definitions, cost_per_row=0.0001))
    assert run(deps, "backfill", "ES@cme-continuous", *START) == 0
    assert fake.fetches > 0
    assert deps.cme.spent(CostPurpose.BACKFILL, ES_START) > 0  # type: ignore[attr-defined]


def test_without_keys_the_products_run_in_order(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _, _ = make()
    assert run(deps, "backfill", "--estimate", *START) == 0
    lines = [line.split(":")[0] for line in capsys.readouterr().out.splitlines() if "→" in line]
    assert lines == [
        "BTC@cme-continuous",
        "ES@cme-continuous",
        "NQ@cme-continuous",
        "GC@cme-continuous",
        "CL@cme-continuous",
    ]


def test_check(capsys: pytest.CaptureFixture[str]) -> None:
    ts = NOW - timedelta(days=1)
    exp = datetime(2026, 12, 18, tzinfo=UTC)
    bars = es_bars(NOW - timedelta(days=1, hours=12), NOW)
    defs = cme_definitions(
        [
            (101, "ESZ6", "F", exp, 2026, 12, 0.25, 50.0, ts),
            (102, "ESH7", "F", exp, 2027, 3, 0.25, 50.0, ts),
        ]
    )
    deps, _, _ = make(FakeDatabento(bars, defs, available=NOW))
    assert run(deps, "check") == 0
    out = capsys.readouterr().out
    assert "Databento's data ends" in out
    assert out.count(": OK") == 2
    assert "MISMATCH" not in out


def test_check_finds_a_mismatch(capsys: pytest.CaptureFixture[str]) -> None:
    ts = NOW - timedelta(days=1)
    exp = datetime(2026, 12, 18, tzinfo=UTC)
    bars = es_bars(NOW - timedelta(days=1, hours=12), NOW)
    defs = cme_definitions(
        [
            (101, "ESZ6", "F", exp, 2026, 12, 0.5, 50.0, ts),
            (102, "ESH7", "F", exp, 2027, 3, 0.25, 50.0, ts),
        ]
    )
    deps, _, _ = make(FakeDatabento(bars, defs, available=NOW))
    assert run(deps, "check") == 1
    assert "MISMATCH" in capsys.readouterr().out


def test_status_needs_no_client(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _, _ = make()

    def forbidden() -> DatabentoClient:
        raise AssertionError("status must not build a client")

    deps.client = forbidden
    assert run(deps, "status") == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert len(lines) == 6
    assert lines[0].startswith("BTC@cme-continuous; no backfill yet; no bars")
    assert "minutes filled from MBT" in lines[0]
    assert lines[-1].startswith("estimated Databento cost since 2026-12-01")
