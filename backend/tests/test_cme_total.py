"""`cme backfill --max-total`: one limit over all backfill runs ever, tried on the README's loop
that buys the Bitcoin history."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from swellchart.data.cme_cli import CmeCliDeps
from swellchart.data.cme_store import SPENT_OUTCOMES, CostEntry
from swellchart.data.databento_client import DatabentoRequest
from swellchart.data.service import CandleService
from swellchart.data_cli import main
from swellchart.domain import CostOutcome, CostPurpose, DatabentoSchema, DatabentoSType
from swellchart.settings import AnalysisSettings
from tests.crypto_fakes import MemoryProgressStore
from tests.databento_fakes import (
    NOW,
    FakeDatabento,
    MemoryCmeStore,
    cme_candles,
    cme_definitions,
    cme_rows,
)

README = Path(__file__).parents[2] / "README.md"
BTC = "BTC@cme-continuous"
TODAY = 14.80  # what the whole history was estimated at


@pytest.fixture(autouse=True)
def no_higher_bars(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nine years of weekly steps: the 15m to 1w rebuilds cost nothing and take most of the time."""
    monkeypatch.setattr(CandleService, "rebuild", lambda self, *args, **kwargs: None)


def day(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, tzinfo=UTC)


def history() -> tuple[pl.DataFrame, pl.DataFrame]:
    """Three bars a day of each series since it started, and its definitions."""
    series = (
        ("BTC.v.0", 1, day(2017, 12, 18), 12, 2029),
        ("BTC.v.1", 2, day(2017, 12, 18), 3, 2030),
        ("MBT.v.0", 3, day(2021, 5, 3), 12, 2029),
    )
    bars, definitions = [], []
    for symbol, iid, first, month, year in series:
        one = cme_rows(symbol, first, 1, iid=iid, price=1000.0)
        hours = pl.datetime_range(first, NOW - timedelta(days=1), "8h", eager=True, time_unit="us")
        stamps = pl.DataFrame({"ts_open": hours.dt.replace_time_zone("UTC")})
        bars.append(stamps.join(one.drop("ts_open"), how="cross").select(one.columns))
        raw = f"{symbol[:3]}{'Z' if month == 12 else 'H'}{year % 10}"
        expiry = day(2030, 12, 1)
        definitions.append((iid, raw, "F", expiry, year, month, 5.0, 5.0, first))
    return pl.concat(bars), cme_definitions(definitions)


BARS, DEFINITIONS = history()


def make(price: float = 1.0) -> tuple[CmeCliDeps, FakeDatabento, MemoryCmeStore]:
    """`price` times today's: the whole history costs about $14.80 times that."""
    candles = cme_candles()
    cme = MemoryCmeStore(candles)
    client = FakeDatabento(BARS, DEFINITIONS, cost_per_row=price * TODAY / BARS.height)
    deps = CmeCliDeps(
        lambda: client, candles, cme, MemoryProgressStore(), AnalysisSettings, lambda: NOW
    )
    return deps, client, cme


def backfill(deps: CmeCliDeps, *argv: str) -> int:
    return main(["cme", "backfill", BTC, *argv], cme_deps=lambda: deps)


def readme_ends() -> list[str | None]:
    """The `--end` of each command of the README's loop, the last one without."""
    found = re.search(r"for end in ([\d\- ]+); do", README.read_text())
    assert found is not None
    return [*found[1].split(), None]


def readme_loop(deps: CmeCliDeps, total: str = "20") -> int:
    """The loop, stopping at the first failure as `set -e` does (the archive runs cost nothing)."""
    for end in readme_ends():
        upto = [] if end is None else ["--end", end]
        code = backfill(deps, *upto, "--max-cost", "3", "--max-total", total)
        if code:
            return code
    return 0


def spent(cme: MemoryCmeStore) -> float:
    return sum(c["estimated_usd"] for c in cme.costs if c["outcome"] in SPENT_OUTCOMES)


def test_every_buying_command_of_the_readme_has_the_total() -> None:
    text = README.read_text()
    section = text[text.index("### Buying the Bitcoin history") : text.index("## 1m archive")]
    buying = [
        line
        for line in section.splitlines()
        if "cme backfill BTC" in line and "--estimate" not in line
    ]
    assert len(buying) == 2
    assert all("--max-total 20" in line for line in buying)


def test_the_loop_completes_at_todays_price(capsys: pytest.CaptureFixture[str]) -> None:
    deps, client, cme = make()
    assert readme_loop(deps) == 0
    assert spent(cme) == pytest.approx(TODAY, abs=0.1)
    out = capsys.readouterr().out
    assert "spent so far $0.00 of $20.00" in out
    assert f"spent so far ${spent(cme):.2f} of $20.00" in out
    # `--restart` would buy it all again: the total refuses it before anything is bought.
    fetched = len(client.fetched())
    assert backfill(deps, "--restart", "--max-cost", "100", "--max-total", "20") == 3
    assert len(client.fetched()) == fetched
    assert "would pass the total of $20.00" in capsys.readouterr().err


def test_a_30_percent_higher_price_stops_below_the_total(
    capsys: pytest.CaptureFixture[str],
) -> None:
    deps, client, cme = make(price=1.3)
    assert readme_loop(deps, "16") == 3
    assert 12 < spent(cme) <= 16
    assert "before raising anything" in capsys.readouterr().err
    fetched = len(client.fetched())
    assert readme_loop(deps, "16") == 3
    assert len(client.fetched()) == fetched


def logged(cme: MemoryCmeStore, purpose: CostPurpose, usd: float) -> None:
    """A row as a killed process leaves it: pending."""
    request = DatabentoRequest(
        DatabentoSchema.OHLCV_1M,
        ("BTC.v.0",),
        DatabentoSType.CONTINUOUS,
        day(2020, 1, 1),
        day(2020, 1, 2),
    )
    cme.log_cost(CostEntry(purpose, CostOutcome.PENDING, request, usd, 100.0, day(2026, 1, 1)))


def test_a_pending_row_of_a_crash_counts(capsys: pytest.CaptureFixture[str]) -> None:
    deps, client, cme = make()
    logged(cme, CostPurpose.BACKFILL, 15.9)
    assert backfill(deps, "--end", "2018-12-31", "--max-total", "16") == 3
    assert client.fetched() == []
    assert "spent so far $15.90 of $16.00" in capsys.readouterr().out


def test_live_and_check_spending_does_not_count() -> None:
    deps, _, cme = make()
    logged(cme, CostPurpose.LIVE, 50)
    logged(cme, CostPurpose.CHECK, 50)
    assert backfill(deps, "--end", "2018-12-31", "--max-total", "16") == 0


def test_definitions_have_no_allowance_above_the_total() -> None:
    deps, _, cme = make()
    assert backfill(deps, "--end", "2018-12-31", "--estimate") == 0
    bars_only = sum(c["estimated_usd"] for c in cme.costs)
    # The plan fits this total exactly, so the definitions push the last week over it.
    assert backfill(deps, "--end", "2018-12-31", "--max-total", str(bars_only + 1e-9)) == 3
    assert spent(cme) <= bars_only + 1e-9
    assert any(
        c["request"].schema is DatabentoSchema.DEFINITION and c["outcome"] in SPENT_OUTCOMES
        for c in cme.costs
    )


def test_the_lower_limit_wins() -> None:
    deps, client, _ = make()
    assert backfill(deps, "--end", "2018-12-31", "--max-cost", "0.01", "--max-total", "16") == 3
    assert client.fetched() == []


@pytest.mark.parametrize("value", ["nan", "inf", "-1"])
def test_a_limit_must_be_an_amount(value: str) -> None:
    deps, _, _ = make()
    for flag in ("--max-total", "--max-cost"):
        with pytest.raises(SystemExit):
            backfill(deps, flag, value)
