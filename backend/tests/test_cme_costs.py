from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from swellchart.data.cme_costs import (
    BudgetExceeded,
    CostGuard,
    TotalExceeded,
    plan_estimates,
)
from swellchart.data.databento_client import (
    DatabentoError,
    DatabentoRequest,
    DatabentoUnavailable,
    RetryingDatabento,
)
from swellchart.domain import CostOutcome, CostPurpose, DatabentoSchema, DatabentoSType
from swellchart.settings import AnalysisSettings
from tests.databento_fakes import FakeDatabento, MemoryCmeStore, cme_candles, cme_rows

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
T = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)


def request(minutes: int = 60, symbols: tuple[str, ...] = ("ES.v.0",)) -> DatabentoRequest:
    return DatabentoRequest(
        DatabentoSchema.OHLCV_1M,
        symbols,
        DatabentoSType.CONTINUOUS,
        T,
        T + timedelta(minutes=minutes),
    )


def setup(cost_per_row: float = 0.01) -> tuple[FakeDatabento, MemoryCmeStore]:
    bars = cme_rows("ES.v.0", T, 120, iid=1)
    return FakeDatabento(bars, cost_per_row=cost_per_row), MemoryCmeStore(cme_candles())


def run_guard(client: FakeDatabento, store: MemoryCmeStore, budget: float = 100) -> CostGuard:
    return CostGuard.for_run(
        client, store, purpose=CostPurpose.BACKFILL, budget_usd=budget, clock=lambda: NOW
    )


def test_an_estimate_precedes_every_fetch_and_is_logged() -> None:
    client, store = setup()
    guard = run_guard(client, store)
    assert guard.fetch(request()).height == 60
    assert guard.fetch(request(30)).height == 30
    assert client.kinds() == ["cost", "fetch", "cost", "fetch"]
    assert [c["outcome"] for c in store.costs] == [CostOutcome.FETCHED] * 2
    first = store.costs[0]
    assert first["estimated_usd"] == pytest.approx(0.6)
    assert first["budget_usd"] == 100
    assert first["records"] == 60
    assert guard.spent_usd == pytest.approx(0.9)


def test_over_budget_is_refused_without_a_fetch() -> None:
    client, store = setup()
    guard = run_guard(client, store, budget=1.0)
    guard.fetch(request(60))  # 0.60
    with pytest.raises(BudgetExceeded) as info:
        guard.fetch(request(60))  # 0.60 more
    assert client.kinds() == ["cost", "fetch", "cost"]
    assert store.costs[-1]["outcome"] is CostOutcome.REFUSED
    message = str(info.value)
    assert "$0.60" in message
    assert "budget of $1.00" in message
    assert guard.spent_usd == pytest.approx(0.6)


def test_a_failed_fetch_is_logged_and_still_counts() -> None:
    client, store = setup()
    client.fail_after = 0
    guard = run_guard(client, store)
    with pytest.raises(DatabentoError):
        guard.fetch(request())
    assert store.costs[0]["outcome"] is CostOutcome.FAILED
    assert guard.spent_usd == pytest.approx(0.6)


def test_no_estimate_no_fetch() -> None:
    client, store = setup()
    client.cost_error = DatabentoError("get_cost: down")
    with pytest.raises(DatabentoError):
        run_guard(client, store).fetch(request())
    assert client.kinds() == ["cost"]
    assert store.costs == []


def monthly(client: FakeDatabento, store: MemoryCmeStore, now: datetime) -> CostGuard:
    return CostGuard.monthly(
        client, store, purpose=CostPurpose.LIVE, budget_usd=10, clock=lambda: now
    )


def spend(store: MemoryCmeStore, at: datetime, usd: float, outcome: CostOutcome) -> None:
    from swellchart.data.cme_store import CostEntry

    store.log_cost(CostEntry(CostPurpose.LIVE, outcome, request(), usd, 10, at))


def test_the_monthly_guard_resets_with_the_month() -> None:
    client, store = setup(cost_per_row=0.01)  # a 60-minute request costs 0.60
    spend(store, datetime(2026, 12, 3, tzinfo=UTC), 9.5, CostOutcome.FETCHED)
    spend(store, datetime(2026, 11, 30, 23, tzinfo=UTC), 50, CostOutcome.FETCHED)
    spend(store, datetime(2026, 12, 4, tzinfo=UTC), 40, CostOutcome.REFUSED)
    spend(store, datetime(2026, 12, 4, tzinfo=UTC), 40, CostOutcome.ESTIMATED)
    with pytest.raises(BudgetExceeded):
        monthly(client, store, NOW).fetch(request())
    assert client.fetches == 0
    january = datetime(2027, 1, 1, 0, 5, tzinfo=UTC)
    assert monthly(client, store, january).fetch(request()).height == 60


def test_plan_estimates() -> None:
    client, store = setup()
    ranges = [("A", request(60)), ("B", request(60))]  # 0.6 each
    planned, fits = plan_estimates(
        client, store, ranges, budget_usd=5, purpose=CostPurpose.BACKFILL, now=NOW
    )
    assert fits
    assert [p.estimated_usd for p in planned] == pytest.approx([0.6, 0.6])
    assert store.outcomes() == [CostOutcome.ESTIMATED] * 2
    planned, fits = plan_estimates(
        client, store, ranges, budget_usd=1, purpose=CostPurpose.BACKFILL, now=NOW
    )
    assert not fits
    assert store.outcomes()[2:] == [CostOutcome.REFUSED] * 2
    assert client.fetches == 0
    # Estimates are not spending.
    assert store.spent(CostPurpose.BACKFILL, NOW - timedelta(days=1)) == 0


def test_settings_defaults() -> None:
    data = AnalysisSettings().data
    assert data.cme_backfill_budget_usd == 25.0
    assert data.cme_live_monthly_budget_usd == 10.0
    assert data.cme_poll_overlap_minutes == 15
    for key in ("cme_backfill_budget_usd", "cme_live_monthly_budget_usd"):
        with pytest.raises(ValueError, match="greater than or equal"):
            AnalysisSettings.from_overrides({"data": {key: -1}})


def test_frames_are_polars() -> None:
    client, _ = setup()
    assert isinstance(client.bars, pl.DataFrame)


class Flaky(FakeDatabento):
    """Drops the first `drops` downloads."""

    drops = 2

    def fetch(self, request: DatabentoRequest) -> pl.DataFrame:
        frame = super().fetch(request)
        if self.fetches <= self.drops:
            raise DatabentoUnavailable("fetch: the stream dropped")
        return frame


def flaky() -> tuple[Flaky, MemoryCmeStore]:
    return Flaky(cme_rows("ES.v.0", T, 120, iid=1), cost_per_row=0.01), MemoryCmeStore(
        cme_candles()
    )


@pytest.mark.parametrize("monthly", [False, True])
def test_every_download_attempt_is_logged_and_counted(monthly: bool) -> None:
    client, store = flaky()
    make = CostGuard.monthly if monthly else CostGuard.for_run
    retrying = RetryingDatabento(client, sleep=lambda s: None)
    guard = make(retrying, store, purpose=CostPurpose.LIVE, budget_usd=100, clock=lambda: NOW)
    assert guard.fetch(request()).height == 60
    assert [c["outcome"] for c in store.costs] == [
        CostOutcome.FAILED,
        CostOutcome.FAILED,
        CostOutcome.FETCHED,
    ]
    assert guard.spent_usd == pytest.approx(1.8)
    assert store.spent(CostPurpose.LIVE, T) == pytest.approx(1.8)


def test_a_retry_cannot_pass_the_total() -> None:
    client, store = flaky()
    guard = CostGuard.for_run(
        RetryingDatabento(client, sleep=lambda s: None),
        store,
        purpose=CostPurpose.BACKFILL,
        budget_usd=100,
        clock=lambda: NOW,
        total_usd=1.0,
    )
    with pytest.raises(TotalExceeded, match="would pass the total of"):
        guard.fetch(request())  # 0.60; a second attempt would make 1.20
    assert client.fetches == 1
    assert [c["outcome"] for c in store.costs] == [CostOutcome.FAILED, CostOutcome.REFUSED]
