"""Works off the queue of fits, in the backtest service (spec: Deployment).

A fit that loses the database or the storage goes back to the queue for the next cron tick; after
the third attempt it fails with the error. Any other failure fails that fit alone. Nothing here
creates or queues a backtest.
"""

from __future__ import annotations

import logging
import multiprocessing
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime

from swellchart.backtest.service import child_init, feature_files, is_infrastructure
from swellchart.backtest.store import BacktestStore, PostgresBacktestStore
from swellchart.calibration.features import FeatureFiles
from swellchart.calibration.model import FitRow
from swellchart.calibration.report import build_fit_report
from swellchart.calibration.store import (
    MAX_ATTEMPTS,
    CalibrationStore,
    PostgresCalibrationStore,
)

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


class CalibrationService:
    def __init__(
        self,
        store: CalibrationStore,
        backtests: BacktestStore,
        files: Callable[[], FeatureFiles],  # only a fit that tunes needs the storage
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._store = store
        self._backtests = backtests
        self._files = files
        self._clock = clock

    def drain(self) -> int:
        """Works off queued fits until none is left, or the machinery fails. Returns how many it
        finished, well or badly."""
        done = 0
        while (fit := self._store.claim_fit(self._clock())) is not None:
            try:
                self._store.finish_fit(fit, self._report(fit), self._clock())
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
                if is_infrastructure(exc) and fit.attempts < MAX_ATTEMPTS:
                    log.error("fit %d requeued", fit.id, exc_info=True)
                    self._store.requeue_fit(fit, error, self._clock())
                    break
                log.error("fit %d failed", fit.id, exc_info=True)
                self._store.fail_fit(fit, error, self._clock())
            done += 1
        return done

    def _report(self, fit: FitRow) -> dict[str, object]:
        inputs = self._backtests.results(fit.user_id, fit.run_id)
        if inputs is None:
            raise LookupError("the run is not there, or has not succeeded")
        features = None
        if fit.tune:
            years = [c.year for c in inputs.chunks]
            features = self._files().load(fit.user_id, fit.run_id, years)
        report = build_fit_report(
            inputs,
            features,
            tune_weights=fit.tune,
            earlier_fits=self._store.succeeded_before(fit.id),
        )
        return report.model_dump(mode="json")


def drain_fits() -> int:
    backtests = PostgresBacktestStore()
    return CalibrationService(
        PostgresCalibrationStore(), backtests, lambda: feature_files(backtests)
    ).drain()


def fits_in_child() -> None:
    """The drain in one fresh process, so a fit's memory goes back before the replay's workers
    start. No process when nothing waits."""
    if not PostgresCalibrationStore().waiting(_now()):
        return
    with ProcessPoolExecutor(
        max_workers=1,
        mp_context=multiprocessing.get_context("spawn"),
        initializer=child_init,
    ) as pool:
        log.info("worked off %d calibration fit(s)", pool.submit(drain_fits).result())
