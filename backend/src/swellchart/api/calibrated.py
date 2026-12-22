"""The calibration the read endpoints show figures from: the one in force, while it is valid."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends
from psycopg import errors

from swellchart import ENGINE_VERSION
from swellchart.calibration.apply import stale_reasons
from swellchart.calibration.serve import NO_CALIBRATION, Calibrator
from swellchart.calibration.store import CalibrationStore, get_calibration_store
from swellchart.db import AnalysisSettingsStore, get_analysis_settings_store
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)


def get_calibrator(
    store: Annotated[CalibrationStore, Depends(get_calibration_store)],
    analysis: Annotated[AnalysisSettingsStore, Depends(get_analysis_settings_store)],
) -> Calibrator:
    try:
        row = store.current()
    except errors.UndefinedTable:
        # A merge deploys the code before the migration is pushed: the read endpoints must work.
        log.warning("the calibration tables are not there yet: no calibrated figures")
        return NO_CALIBRATION
    if row is None or row.curves is None:
        return NO_CALIBRATION
    settings = AnalysisSettings.from_overrides(analysis.load_overrides())
    if stale_reasons(row, settings, ENGINE_VERSION):
        return NO_CALIBRATION
    return Calibrator(row, settings.waves.shown_per_timeframe)


CalibratorDep = Annotated[Calibrator, Depends(get_calibrator)]
