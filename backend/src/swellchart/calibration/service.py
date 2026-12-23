"""Works off the queue of fits, in the backtest service (spec: Deployment).

A fit that loses the database or the storage goes back to the queue for the next cron tick; after
the third attempt it fails with the error. Any other failure fails that fit alone, as does the death
of its process or a stop of the service: the admin is told and can queue it again. Only the death
of the whole service leaves a fit `running`, until another drain takes it over (`STALE_AFTER`).
Nothing here creates or queues a backtest.

The service's process does every write of the queue; a fit is computed in a child, which only
reads.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import signal
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import BrokenExecutor, ProcessPoolExecutor, wait
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from swellchart.backtest.service import child_init, feature_files, is_infrastructure
from swellchart.backtest.store import BacktestStore, PostgresBacktestStore
from swellchart.calibration.features import FeatureError, FeatureFiles
from swellchart.calibration.model import FitRow
from swellchart.calibration.report import build_fit_report
from swellchart.calibration.store import (
    MAX_ATTEMPTS,
    CalibrationStore,
    PostgresCalibrationStore,
)
from swellchart.data.storage import ObjectNotFound

log = logging.getLogger(__name__)

PROCESS_DIED = (
    "The fit's process died, most likely out of memory. Nothing was fitted: queue it again."
)
STOPPED = "The backtest service was stopped while the fit ran. Queue it again."
# A fit takes seconds to minutes. Below the store's STALE_AFTER, so that the service that runs a
# fit ends it before another takes it over.
FIT_TIME_LIMIT = timedelta(minutes=8)
TOO_SLOW = "The fit did not finish within its time limit and was stopped. Queue it again."


class FitError(RuntimeError):
    """A fit failed. The message is what its row keeps; `infrastructure`: worth another try."""

    def __init__(self, message: str, infrastructure: bool = False) -> None:
        super().__init__(message, infrastructure)  # both, so that it crosses processes
        self.message = message
        self.infrastructure = infrastructure

    def __str__(self) -> str:
        return self.message


class FitTimeoutError(RuntimeError):
    """The child was stopped at `FIT_TIME_LIMIT`."""


class _Stopped(BaseException):
    """SIGTERM. Not an Exception: nothing on the way may treat it as a fit that failed."""


def _now() -> datetime:
    return datetime.now(UTC)


def fit_report(
    backtests: BacktestStore,
    files: Callable[[], FeatureFiles],  # only a fit that tunes needs the storage
    fit: FitRow,
    earlier_fits: int,
) -> dict[str, Any]:
    """Raises FitError."""
    try:
        inputs = backtests.results(fit.user_id, fit.run_id)
        if inputs is None:
            raise LookupError("the run is not there, or has not succeeded")
        features = unusable = None
        if fit.tune:
            try:
                years = [c.year for c in inputs.chunks]
                features = files().load(fit.user_id, fit.run_id, years)
            except (FeatureError, ObjectNotFound) as exc:  # trying again would not help
                unusable = str(exc)
        report = build_fit_report(
            inputs,
            features,
            tune_weights=fit.tune,
            earlier_fits=earlier_fits,
            unusable=unusable,
        )
        return report.model_dump(mode="json")
    except Exception as exc:
        log.error("fit %d", fit.id, exc_info=True)
        # The message only: the original may not survive the way back from the child.
        raise FitError(f"{type(exc).__name__}: {exc}", is_infrastructure(exc)) from None


@contextmanager
def _sigterm_raises() -> Iterator[None]:
    """While fits are worked off, SIGTERM unwinds to the drain so it can say what became of the
    fit; the handler that was there (which ends the process) then gets the signal."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop(signum: int, frame: object) -> None:
        raise _Stopped

    before = signal.signal(signal.SIGTERM, stop)
    try:
        yield
    except _Stopped:
        signal.signal(signal.SIGTERM, before)
        os.kill(os.getpid(), signal.SIGTERM)
        raise
    finally:
        signal.signal(signal.SIGTERM, before)


class CalibrationService:
    def __init__(
        self,
        store: CalibrationStore,
        backtests: BacktestStore,
        files: Callable[[], FeatureFiles],
        clock: Callable[[], datetime] = _now,
        compute: Callable[[FitRow, int], dict[str, Any]] | None = None,  # default: here
    ) -> None:
        self._store = store
        self._clock = clock
        self._compute = compute or (lambda fit, earlier: fit_report(backtests, files, fit, earlier))

    def drain(self) -> int:
        """Works off queued fits until none is left, or the machinery fails. Returns how many it
        finished, well or badly."""
        done = 0
        with _sigterm_raises():
            while (fit := self._store.claim_fit(self._clock())) is not None:
                try:
                    report = self._compute(fit, self._store.succeeded_before(fit.id))
                    self._store.finish_fit(fit, report, self._clock())
                except _Stopped:
                    self._store.fail_fit(fit, STOPPED, self._clock())
                    raise
                except FitTimeoutError:
                    log.error("fit %d: stopped at its time limit", fit.id)
                    self._store.fail_fit(fit, TOO_SLOW, self._clock())
                except BrokenExecutor:
                    log.error("fit %d: its process died", fit.id)
                    self._store.fail_fit(fit, PROCESS_DIED, self._clock())
                except Exception as exc:
                    again = isinstance(exc, FitError) and exc.infrastructure
                    if not isinstance(exc, FitError):
                        log.error("fit %d", fit.id, exc_info=True)
                        again = is_infrastructure(exc)
                        exc = FitError(f"{type(exc).__name__}: {exc}")
                    if again and fit.attempts < MAX_ATTEMPTS:
                        self._store.requeue_fit(fit, str(exc), self._clock())
                        break
                    self._store.fail_fit(fit, str(exc), self._clock())
                done += 1
        return done


def _report_in_child(fit: FitRow, earlier_fits: int) -> dict[str, Any]:
    backtests = PostgresBacktestStore()
    return fit_report(backtests, lambda: feature_files(backtests), fit, earlier_fits)


def in_child(
    work: Callable[[FitRow, int], dict[str, Any]],
    fit: FitRow,
    earlier_fits: int,
    limit: timedelta = FIT_TIME_LIMIT,
) -> dict[str, Any]:
    """`work` in one fresh process, so a fit's memory goes back before the replay's workers
    start. BrokenExecutor when the process dies, FitTimeoutError after `limit`."""
    pool = ProcessPoolExecutor(
        max_workers=1,
        mp_context=multiprocessing.get_context("spawn"),
        initializer=child_init,
    )
    try:
        future = pool.submit(work, fit, earlier_fits)
        if not wait([future], limit.total_seconds()).done:
            raise FitTimeoutError
        return future.result()
    except (_Stopped, FitTimeoutError):
        for child in multiprocessing.active_children():
            child.kill()  # or leaving the pool would wait for the fit
        raise
    finally:
        pool.shutdown(cancel_futures=True)


def drain_fits() -> int:
    backtests = PostgresBacktestStore()
    return CalibrationService(
        PostgresCalibrationStore(),
        backtests,
        lambda: feature_files(backtests),
        compute=lambda fit, earlier: in_child(_report_in_child, fit, earlier),
    ).drain()


def fits_in_child() -> None:
    """The drain's look before each run. No process when nothing waits."""
    if PostgresCalibrationStore().waiting(_now()):
        log.info("worked off %d calibration fit(s)", drain_fits())
