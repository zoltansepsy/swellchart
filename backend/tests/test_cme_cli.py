from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import polars as pl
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
    cme_rows,
    es_bars,
    es_client,
)

START = ["--start", "2026-12-07", "--end", "2026-12-16"]


ALL = ["BTC", "ES", "NQ", "GC", "CL"]


def settings_of(products: list[str] | None = None) -> Callable[[], AnalysisSettings]:
    """The settings with these active products (None: the default)."""
    values = {} if products is None else {"data": {"cme_products": products}}
    return lambda: AnalysisSettings.model_validate(values)


def make(
    client: FakeDatabento | None = None, products: list[str] | None = None
) -> tuple[CmeCliDeps, FakeDatabento, MemoryCmeStore]:
    candles = cme_candles()
    cme = MemoryCmeStore(candles)
    fake = client or es_client(cost_per_row=0.001)

    def get_client() -> DatabentoClient:
        return fake

    deps = CmeCliDeps(
        get_client, candles, cme, MemoryProgressStore(), settings_of(products), lambda: NOW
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
    assert deps.cme.spent(CostPurpose.BACKFILL, ES_START) > 0


def test_without_keys_the_products_run_in_order(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _, _ = make(products=ALL[::-1])
    assert run(deps, "backfill", "--estimate", *START) == 0
    lines = [line.split(":")[0] for line in capsys.readouterr().out.splitlines() if "→" in line]
    assert lines == [
        "BTC@cme-continuous",
        "ES@cme-continuous",
        "NQ@cme-continuous",
        "GC@cme-continuous",
        "CL@cme-continuous",
    ]


SPECS = {  # root: (Databento id, tick, multiplier)
    "BTC": (201, 5.0, 5.0),
    "MBT": (301, 5.0, 0.1),
    "ES": (101, 0.25, 50.0),
    "NQ": (111, 0.25, 20.0),
    "GC": (121, 0.1, 100.0),
    "CL": (131, 0.01, 1000.0),
}


def check_deps(
    now: datetime,
    days: list[datetime],
    *,
    es_tick: float = 0.25,
    products: list[str] | None = ALL,
) -> tuple[CmeCliDeps, FakeDatabento]:
    """Every product has a few hours of v.0 bars on each of `days` (UTC midnights)."""
    exp = datetime(2026, 12, 18, tzinfo=UTC)
    frames = [
        cme_rows(f"{root}.v.0", day + timedelta(hours=10), 180, iid=iid)
        for root, (iid, _, _) in SPECS.items()
        for day in days
    ]
    ts = max(days) - timedelta(hours=1)
    defs = cme_definitions(
        [
            (iid, f"{root}Z6", "F", exp, 2026, 12, es_tick if root == "ES" else tick, mult, ts)
            for root, (iid, tick, mult) in SPECS.items()
        ]
    )
    fake = FakeDatabento(pl.concat(frames), defs, available=now)
    deps, _, _ = make(fake, products)
    deps.clock = lambda: now
    return deps, fake


def day(d: int) -> datetime:
    return datetime(2026, 12, d, tzinfo=UTC)


def test_check(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _ = check_deps(NOW, [day(20)])  # NOW is Monday 12-21 12:00; Sunday had bars
    assert run(deps, "check") == 0
    out = capsys.readouterr().out
    assert "Databento's data ends" in out
    assert out.count(": OK") == 6
    assert "MISMATCH" not in out


def test_check_finds_a_mismatch(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _ = check_deps(NOW, [day(20)], es_tick=0.5)
    assert run(deps, "check") == 1
    assert "MISMATCH" in capsys.readouterr().out


def test_check_on_a_sunday_looks_back_to_friday(capsys: pytest.CaptureFixture[str]) -> None:
    sunday = datetime(2026, 12, 20, 12, tzinfo=UTC)  # Saturday had no bars
    deps, fake = check_deps(sunday, [day(18)], es_tick=0.5)
    assert run(deps, "check") == 1
    out = capsys.readouterr().out
    assert "MISMATCH" in out
    assert "NOT CHECKED" not in out
    assert fake.fetches > 0
    deps, _ = check_deps(sunday, [day(18)])
    assert run(deps, "check") == 0


def test_check_the_day_after_a_holiday(capsys: pytest.CaptureFixture[str]) -> None:
    friday = datetime(2026, 12, 25, 12, tzinfo=UTC)  # the 24th had no bars
    deps, _ = check_deps(friday, [day(22), day(23)], es_tick=0.5)
    assert run(deps, "check") == 1
    assert "MISMATCH" in capsys.readouterr().out


def test_check_reports_a_product_it_could_not_check(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _ = check_deps(NOW, [day(1)])  # bars only three weeks back
    assert run(deps, "check") == 1
    assert "NOT CHECKED" in capsys.readouterr().out


def requested(fake: FakeDatabento) -> set[str]:
    return {s for r in fake.fetched() for s in r.symbols if "." in s}


def test_the_default_backfill_and_estimate_take_the_active_products(
    capsys: pytest.CaptureFixture[str],
) -> None:
    deps, fake = check_deps(NOW, [day(15)], products=None)
    assert run(deps, "backfill", "--estimate", *START) == 0
    out = capsys.readouterr().out
    assert "BTC@cme-continuous: 2026-12-07" in out
    assert "ES@" not in out
    assert run(deps, "backfill", "--max-cost", "100", *START) == 0
    costed = {s for k, r in fake.requests if k == "cost" and r for s in r.symbols if "." in s}
    assert costed == {"BTC.v.0", "BTC.v.1", "MBT.v.0"}
    assert requested(fake) == costed


def test_an_inactive_product_can_be_named(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _, _ = make()
    assert run(deps, "backfill", "ES@cme-continuous", "--estimate", *START) == 0
    assert "ES@cme-continuous: 2026-12-07" in capsys.readouterr().out


def test_no_active_product(capsys: pytest.CaptureFixture[str]) -> None:
    deps, fake, _ = make(products=[])
    assert run(deps, "backfill") == 2
    assert run(deps, "check") == 2
    assert "no active CME product (data.cme_products)" in capsys.readouterr().err
    assert fake.requests == []


def test_no_key_stops_before_the_settings_are_read() -> None:
    deps, _, _ = make()

    def refuse() -> DatabentoClient:
        raise DatabentoNotConfigured("DATABENTO_API_KEY is not set")

    def unread() -> AnalysisSettings:
        raise AssertionError("the settings must not be read without a key")

    deps.client, deps.settings = refuse, unread
    assert run(deps, "backfill") == 2
    assert run(deps, "check") == 2


def test_check_takes_keys_and_asks_for_mbt_only_with_btc(
    capsys: pytest.CaptureFixture[str],
) -> None:
    deps, fake = check_deps(NOW, [day(20)], products=None)
    assert run(deps, "check") == 0
    assert requested(fake) == {"BTC.v.0", "BTC.v.1", "MBT.v.0"}
    fake.requests.clear()
    assert run(deps, "check", "ES@cme-continuous") == 0
    assert requested(fake) == {"ES.v.0", "ES.v.1"}


def test_status_shows_the_delay_and_what_is_not_active(
    capsys: pytest.CaptureFixture[str],
) -> None:
    deps, _, _ = make()
    by_key = {i.key: i for i in deps.candles.instruments()}
    deps.candles.record_bar(
        by_key["BTC@cme-continuous"].id, NOW, timedelta(minutes=15), NOW, timedelta(hours=8)
    )
    assert run(deps, "status") == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].endswith("feed live, data about 8 h late")
    assert lines[1].startswith("ES@cme-continuous")
    assert lines[1].endswith("no feed; not active (data.cme_products)")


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
