"""The Databento budget guard (spec: Data layer › Sources; docs/decisions.md, CME futures).

Every data request goes through `CostGuard.fetch`: estimate (free), log, check the budget, fetch.
Each download attempt gets its own row, so a retried download is counted every time.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import polars as pl

from swellchart.data.cme_store import CostEntry, CostLog
from swellchart.data.databento_client import (
    DatabentoClient,
    DatabentoRequest,
    RetryingDatabento,
)
from swellchart.domain import CostOutcome, CostPurpose

log = logging.getLogger(__name__)

# `CostLog.spent` since then is the spend over all time (the log is far younger).
ALL_TIME = datetime(2000, 1, 1, tzinfo=UTC)


class BudgetExceeded(Exception):  # noqa: N818
    def __init__(self, what: str, estimate: float, spent: float, budget: float) -> None:
        super().__init__(
            f"{what}: estimated ${estimate:.2f} on top of ${spent:.2f} "
            f"exceeds the budget of ${budget:.2f}"
        )
        self.what = what
        self.estimate = estimate
        self.spent = spent
        self.budget = budget


class TotalExceeded(BudgetExceeded):
    """The spend over all time (`--max-total`) would pass its limit."""

    def __init__(self, what: str, estimate: float, spent: float, total: float) -> None:
        Exception.__init__(
            self,
            f"{what}: estimated ${estimate:.2f} on top of ${spent:.2f} spent so far "
            f"would pass the total of ${total:.2f} (--max-total)",
        )
        self.what = what
        self.estimate = estimate
        self.spent = spent
        self.budget = total


def describe(request: DatabentoRequest) -> str:
    return (
        f"{request.schema.value} {','.join(request.symbols[:4])}"
        f"{'…' if len(request.symbols) > 4 else ''} "
        f"{request.start:%Y-%m-%d %H:%M} → {request.end:%Y-%m-%d %H:%M}"
    )


class CostGuard:
    """Every Databento data request goes through here: estimate, log, check, then fetch."""

    def __init__(
        self,
        client: DatabentoClient,
        log_: CostLog,
        *,
        purpose: CostPurpose,
        budget_usd: float,
        clock: Callable[[], datetime],
        monthly: bool,
        total_usd: float | None = None,
    ) -> None:
        self._client = client
        self._log = log_
        self._purpose = purpose
        self._budget = budget_usd
        self._clock = clock
        self._monthly = monthly
        self._total = total_usd
        self._own = 0.0
        self._lock = threading.Lock()

    @classmethod
    def for_run(
        cls,
        client: DatabentoClient,
        log_: CostLog,
        *,
        purpose: CostPurpose,
        budget_usd: float,
        clock: Callable[[], datetime],
        total_usd: float | None = None,
    ) -> CostGuard:
        """Counts only its own requests: one backfill or check run. With `total_usd`, also never
        takes the log's spend of `purpose` over all time above it."""
        return cls(
            client,
            log_,
            purpose=purpose,
            budget_usd=budget_usd,
            clock=clock,
            monthly=False,
            total_usd=total_usd,
        )

    @classmethod
    def monthly(
        cls,
        client: DatabentoClient,
        log_: CostLog,
        *,
        purpose: CostPurpose,
        budget_usd: float,
        clock: Callable[[], datetime],
    ) -> CostGuard:
        """Counts what the log holds for `purpose` since the first of the UTC month (live polls)."""
        return cls(client, log_, purpose=purpose, budget_usd=budget_usd, clock=clock, monthly=True)

    @property
    def spent_usd(self) -> float:
        """This guard's own approved estimates."""
        return self._own

    @property
    def budget_usd(self) -> float:
        return self._budget

    def _spent(self, now: datetime) -> float:
        if not self._monthly:
            return self._own
        first = datetime(now.year, now.month, 1, tzinfo=UTC)
        return self._log.spent(self._purpose, first)

    def fetch(self, request: DatabentoRequest) -> pl.DataFrame:
        with self._lock:
            estimate = self._client.estimate_cost(request)
            client = self._client
            if isinstance(client, RetryingDatabento):
                # Retry around the accounting, not inside it: every attempt is checked and logged.
                return client.retry("fetch", lambda: self._attempt(client.inner, request, estimate))
            return self._attempt(client, request, estimate)

    def _refuse(self, request: DatabentoRequest, estimate: float, limit: float) -> None:
        self._log.log_cost(
            CostEntry(
                self._purpose, CostOutcome.REFUSED, request, estimate, max(limit, 0), self._clock()
            )
        )

    def _attempt(
        self, client: DatabentoClient, request: DatabentoRequest, estimate: float
    ) -> pl.DataFrame:
        now = self._clock()
        exceeded: BudgetExceeded | None = None
        spent = self._spent(now)
        if spent + estimate > self._budget:
            self._refuse(request, estimate, self._budget)
            exceeded = BudgetExceeded(describe(request), estimate, spent, self._budget)
        if self._total is not None:
            ever = self._log.spent(self._purpose, ALL_TIME)
            if ever + estimate > self._total:
                if exceeded is None:
                    self._refuse(request, estimate, self._total)
                exceeded = TotalExceeded(describe(request), estimate, ever, self._total)
        if exceeded is not None:
            log.error("%s", exceeded)
            raise exceeded
        entry = self._log.log_cost(
            CostEntry(self._purpose, CostOutcome.PENDING, request, estimate, self._budget, now)
        )
        self._own += estimate
        log.debug("Databento %s: estimated $%.4f", describe(request), estimate)
        try:
            frame = client.fetch(request)
        except BaseException:
            self._log.finish_cost(entry, CostOutcome.FAILED, None, self._clock())
            raise
        self._log.finish_cost(entry, CostOutcome.FETCHED, frame.height, self._clock())
        return frame


@dataclass(frozen=True, slots=True)
class PlannedRange:
    key: str
    request: DatabentoRequest
    estimated_usd: float


def plan_estimates(
    client: DatabentoClient,
    log_: CostLog,
    ranges: Sequence[tuple[str, DatabentoRequest]],
    *,
    budget_usd: float,
    purpose: CostPurpose,
    now: datetime,
    estimate_only: bool = False,
) -> tuple[list[PlannedRange], bool]:
    """The free pre-run check of a backfill: estimate each request, log it as `estimated` (or
    `refused` when the total exceeds the budget) and report whether the total fits. Definition
    requests are made on demand and are not in the plan; the per-request guard counts them. With
    `estimate_only` (a user asking for the cost, not to run) nothing is logged as refused."""
    planned = [PlannedRange(key, r, client.estimate_cost(r)) for key, r in ranges]
    total = sum(p.estimated_usd for p in planned)
    fits = total <= budget_usd
    outcome = CostOutcome.ESTIMATED if fits or estimate_only else CostOutcome.REFUSED
    for p in planned:
        log_.log_cost(CostEntry(purpose, outcome, p.request, p.estimated_usd, budget_usd, now))
    return planned, fits
