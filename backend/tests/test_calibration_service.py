"""The queue of fits against the in-memory stores."""

from __future__ import annotations

import multiprocessing
import os
import signal
import time
from concurrent.futures.process import BrokenProcessPool
from datetime import timedelta
from functools import partial
from typing import Any

import pytest

from swellchart import ENGINE_VERSION
from swellchart.backtest.__main__ import BacktestCliDeps, main
from swellchart.calibration.features import FeatureFiles
from swellchart.calibration.model import FitRow
from swellchart.calibration.service import (
    FIT_TIME_LIMIT,
    PROCESS_DIED,
    STOPPED,
    TOO_SLOW,
    CalibrationService,
    in_child,
)
from swellchart.calibration.store import MAX_ATTEMPTS, STALE_AFTER
from swellchart.data.storage import StorageError
from swellchart.domain import FitStatus
from tests.archive_fakes import MemoryStorage
from tests.backtest_fakes import ALICE, MemoryBacktestStore, MemoryCoverageReader
from tests.calibration_fakes import (
    MemoryCalibrationStore,
    at,
    stored_run,
    synthetic_run,
)
from tests.conftest import MemoryAnalysisSettingsStore
from tests.data_fakes import BINANCE, BYBIT
from tests.test_backtest_service import BOB, Rig

NOW = at(2026, 12, 22)


class Fits:
    def __init__(self) -> None:
        self.backtests = MemoryBacktestStore()
        self.storage = MemoryStorage()
        self.files = FeatureFiles(self.storage, self.backtests)
        self.store = MemoryCalibrationStore(MemoryAnalysisSettingsStore())
        self.run_id = self.seed(ALICE)
        self.service = CalibrationService(
            self.store, self.backtests, lambda: self.files, lambda: NOW
        )

    def seed(self, user: Any) -> int:
        return stored_run(self.backtests, self.files, synthetic_run(), user, BINANCE.id, BYBIT.id)

    def queue(self, run_id: int | None = None, user: Any = ALICE, *, tune: bool = True) -> int:
        run_id = self.run_id if run_id is None else run_id
        return self.store.create_fit(user, run_id, tune, ENGINE_VERSION, "h", NOW).id

    def status(self, fit_id: int) -> FitStatus:
        return self.store.fits[fit_id].status


def test_fits_are_worked_off_in_order() -> None:
    fits = Fits()
    other = fits.seed(BOB)
    first = fits.queue()
    second = fits.queue(other, BOB, tune=False)
    assert fits.service.drain() == 2
    assert [fits.status(i) for i in (first, second)] == [FitStatus.SUCCEEDED] * 2
    reports = [fits.store.fits[i].report for i in (first, second)]
    assert [r is not None and r["tuning"] is not None for r in reports] == [True, False]
    assert [r["earlier_fits"] for r in reports if r] == [0, 1]
    # A fit never creates a run.
    assert len(fits.backtests.runs) == 2
    assert fits.service.drain() == 0


def test_a_storage_failure_requeues_and_the_third_fails() -> None:
    fits = Fits()
    fit = fits.queue()

    def lost(path: str) -> bytes:
        raise StorageError("storage unreachable")

    fits.storage.get = lost  # type: ignore[method-assign]
    for attempt in range(1, MAX_ATTEMPTS):
        assert fits.service.drain() == 0
        assert (fits.status(fit), fits.store.fits[fit].attempts) == (FitStatus.QUEUED, attempt)
    assert fits.service.drain() == 1
    assert fits.status(fit) is FitStatus.FAILED
    assert "unreachable" in (fits.store.fits[fit].error or "")


def test_one_bad_fit_does_not_stop_the_next() -> None:
    fits = Fits()
    bad = fits.queue(99)
    good = fits.queue(fits.seed(BOB), BOB)
    assert fits.service.drain() == 2
    assert fits.status(bad) is FitStatus.FAILED
    assert fits.status(good) is FitStatus.SUCCEEDED


def test_missing_scoring_data_leaves_only_the_tuning_out() -> None:
    fits = Fits()
    fits.backtests.features.clear()
    fit = fits.queue()
    fits.service.drain()
    assert fits.status(fit) is FitStatus.SUCCEEDED
    report = fits.store.fits[fit].report
    assert report is not None
    assert report["tuning"]["status"] == "unavailable"
    assert "no scoring data for 2018" in report["tuning"]["detail"]


def test_a_child_that_dies_fails_the_fit_and_the_next_one_runs() -> None:
    fits = Fits()
    dead = fits.queue()
    next_one = fits.queue(fits.seed(BOB), BOB)
    calls: list[int] = []
    compute = fits.service._compute

    def dies_first(fit: FitRow, earlier: int) -> dict[str, Any]:
        calls.append(fit.id)
        if len(calls) == 1:
            raise BrokenProcessPool("killed")
        return compute(fit, earlier)

    fits.service._compute = dies_first
    assert fits.service.drain() == 2
    assert (fits.status(dead), fits.status(next_one)) == (FitStatus.FAILED, FitStatus.SUCCEEDED)
    assert fits.store.fits[dead].error == PROCESS_DIED


def die(fit: FitRow, earlier_fits: int) -> dict[str, Any]:
    os._exit(9)


def hang(fit: FitRow, earlier_fits: int) -> dict[str, Any]:
    time.sleep(600)
    return {}


def test_a_child_that_hangs_is_stopped_and_the_next_fit_runs() -> None:
    fits = Fits()
    hung = fits.queue()
    next_one = fits.queue(fits.seed(BOB), BOB)
    compute = fits.service._compute
    children: list[int] = []

    def hangs_first(fit: FitRow, earlier: int) -> dict[str, Any]:
        if fit.id == hung:
            try:
                return in_child(hang, fit, earlier, timedelta(seconds=5))
            finally:
                children.extend(c.pid or 0 for c in multiprocessing.active_children())
        return compute(fit, earlier)

    fits.service._compute = hangs_first
    started = time.monotonic()
    assert fits.service.drain() == 2
    assert time.monotonic() - started < 60
    assert not children
    assert (fits.status(hung), fits.status(next_one)) == (FitStatus.FAILED, FitStatus.SUCCEEDED)
    assert fits.store.fits[hung].error == TOO_SLOW
    assert FIT_TIME_LIMIT < STALE_AFTER


def stop_the_parent(fit: FitRow, earlier_fits: int) -> dict[str, Any]:
    os.kill(os.getppid(), signal.SIGTERM)
    time.sleep(60)
    return {}


def test_a_real_child_that_dies_breaks_the_pool() -> None:
    fits = Fits()
    fit = fits.queue()
    fits.service._compute = partial(in_child, die)
    assert fits.service.drain() == 1
    assert fits.store.fits[fit].error == PROCESS_DIED


def test_sigterm_marks_the_fit_failed_and_still_stops_the_process() -> None:
    fits = Fits()
    fit = fits.queue()
    seen: list[int] = []
    before = signal.signal(signal.SIGTERM, lambda signum, frame: seen.append(signum))
    fits.service._compute = partial(in_child, stop_the_parent)
    started = time.monotonic()
    try:
        with pytest.raises(BaseException) as stopped:  # noqa: PT011 (not an Exception)
            fits.service.drain()
    finally:
        signal.signal(signal.SIGTERM, before)
    assert not isinstance(stopped.value, Exception)
    assert fits.status(fit) is FitStatus.FAILED
    assert fits.store.fits[fit].error == STOPPED
    assert seen == [signal.SIGTERM]  # delivered again to the handler that was there
    assert time.monotonic() - started < 30  # the child was not waited for


def test_the_backtest_service_works_off_fits_before_it_claims() -> None:
    rig = Rig()
    seen: list[int] = []

    def fits() -> None:
        seen.append(len(rig.jobs))
        raise StorageError("gone")  # costs nothing

    service = rig.service()
    service._fits = fits
    assert service.drain() == 0
    assert seen == [0]


@pytest.mark.parametrize("command", [["fits"], ["drain"]])
def test_the_command_line(command: list[str]) -> None:
    calls: list[str] = []

    def all_fits() -> int:
        calls.append("here")
        return 2

    store = MemoryBacktestStore()
    deps = BacktestCliDeps(
        store=lambda: store,
        sources=lambda: None,  # type: ignore[arg-type, return-value]
        coverage=lambda: MemoryCoverageReader(spans={}),
        overrides=dict,
        fits=all_fits,
        fits_in_child=lambda: calls.append("child"),
    )
    assert main(command, deps=lambda: deps) == 0
    assert calls == (["here"] if command == ["fits"] else ["child"])
    assert store.runs == {}
