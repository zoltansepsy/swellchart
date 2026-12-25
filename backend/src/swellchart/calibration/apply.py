"""When a fit may be put in force, how it is undone and when it no longer matches (spec: Users and
access: calibration is shared, admins apply it). Pure: both stores call these inside their lock,
so the rules exist once.

A calibration holds for one engine version and one set of analysis settings. Anything else hides
it, with nothing to run: changing the value back makes it valid again.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from swellchart.calibration.model import CalibrationRow, Change, FitReport, FitRow
from swellchart.calibration.tune import canonical
from swellchart.data.timeframes import ORDER
from swellchart.domain import CalibrationKind, FitStatus, Guideline, Timeframe
from swellchart.settings import AnalysisSettings
from swellchart.waves.step import settings_hash, wave_content


class CalibrationConflict(Exception):  # noqa: N818
    """The change cannot be made now: the API answers 409 with the message."""


def analysis_context(settings: AnalysisSettings) -> dict[str, Any]:
    """Everything shared that decides which counts exist and what they are scored on."""
    data = settings.model_dump(mode="json")
    gaps = data["gaps"]
    return {
        "waves": wave_content(settings.waves),
        "swings": data["swings"],
        "lookback": data["data"]["analysis_lookback_bars"],
        "timeframes": data["data"]["timeframes"],
        # The gap settings that decide which gaps a count can be confirmed by.
        "gaps": {
            name: gaps[name]
            for name in (
                "min_session_gap_pct",
                "min_maintenance_gap_pct",
                "min_fvg_atr_multiple",
                "fvg_timeframes",
                "fvg_max_age_bars",
            )
        },
    }


def _changes(name: str, fitted: object, now: object) -> list[str]:
    if isinstance(fitted, Mapping) and isinstance(now, Mapping):
        out = []
        for key in sorted({*fitted, *now}):
            out += _changes(f"{name}.{key}", fitted.get(key), now.get(key))
        return out
    return [] if fitted == now else [f"{name}: {fitted} → {now}"]


def _context_changes(fitted: Mapping[str, Any], settings: AnalysisSettings) -> list[str]:
    """What differs, the guideline weights aside (a tuned apply changes them on purpose)."""
    now = analysis_context(settings)
    out = []
    for name in ("waves", "swings", "gaps"):
        mine = {k: v for k, v in fitted[name].items() if k != "guideline_weights"}
        theirs = {k: v for k, v in now[name].items() if k != "guideline_weights"}
        out += _changes(name, mine, theirs)
    out += _changes("data.analysis_lookback_bars", fitted["lookback"], now["lookback"])
    # Counts nest under those of higher timeframes: every analysed one from the lowest replayed up
    # has to have been replayed.
    replayed = [Timeframe(t) for t in fitted["timeframes"]]
    lowest = min(ORDER.index(t) for t in replayed)
    analysed = {t for t in settings.data.timeframes if ORDER.index(t) >= lowest}
    if analysed != set(replayed):

        def names(tfs: set[Timeframe]) -> str:
            return ", ".join(t.value for t in sorted(tfs, key=ORDER.index))

        out.append(f"data.timeframes: {names(set(replayed))} → {names(analysed)}")
    return out


def stale_reasons(
    row: CalibrationRow, settings: AnalysisSettings, engine_version: str
) -> list[str]:
    """Why the calibration in force does not describe today's counts. Empty: it does (or there is
    none)."""
    if row.curves is None or row.fitted_on is None:
        return []
    out = []
    if row.engine_version != engine_version:
        out.append(f"engine version: {row.engine_version} → {engine_version}")
    out += _context_changes(row.fitted_on.context, settings)
    if not out and settings_hash(settings) != row.settings_hash:
        out.append("waves.guideline_weights differ from the ones this calibration is for")
    return out


def _with_weights(
    settings: AnalysisSettings, weights: Mapping[Guideline, float]
) -> AnalysisSettings:
    """`weights` replace the stored ones, they are not merged over them."""
    data = settings.model_dump(mode="json")
    data["waves"]["guideline_weights"] = {g.value: w for g, w in weights.items()}
    return AnalysisSettings.model_validate(data)


def _stored(settings: AnalysisSettings) -> dict[str, Any]:
    return settings.model_dump(mode="json", exclude_defaults=True)


def prepare_apply(
    fit: FitRow, overrides: dict[str, Any], *, weights: bool, engine_version: str
) -> Change:
    if fit.status is not FitStatus.SUCCEEDED or fit.report is None:
        raise CalibrationConflict("The fit has not succeeded.")
    report = FitReport.model_validate(fit.report)
    fitted = report.fitted_on
    if fitted.engine_version != engine_version:
        raise CalibrationConflict(
            f"The run was replayed by engine {fitted.engine_version}; this is {engine_version}. "
            "Run a new backtest."
        )
    current = AnalysisSettings.from_overrides(overrides)
    before = dict(current.waves.guideline_weights)
    if weights:
        tuning = report.tuning
        if tuning is None or tuning.status != "tuned" or tuning.weights_tuned is None:
            raise CalibrationConflict("This fit has no tuned weights to apply.")
        curve_set = report.rescored
        after = tuning.weights_tuned
        then = current = _with_weights(current, after)
    else:
        curve_set = report.replayed
        after = before
        then = current
    if curve_set is None or not curve_set.curves:
        raise CalibrationConflict("This fit has no curve: too little data resolved before 2025.")
    reasons = _context_changes(fitted.context, then)
    # The hash of the settings in force, against the run's with the weights being applied.
    run = AnalysisSettings.from_overrides(
        {
            "waves": fitted.context["waves"],
            "swings": fitted.context["swings"],
            "data": {"analysis_lookback_bars": fitted.context["lookback"]},
        }
    )
    expected = _with_weights(run, after) if weights else run
    if not reasons and settings_hash(current) != settings_hash(expected):
        reasons = ["waves.guideline_weights differ from the run's"]
    if reasons:
        raise CalibrationConflict("The settings have changed since the run: " + "; ".join(reasons))
    return Change(
        kind=CalibrationKind.APPLIED,
        fit_id=fit.id,
        undoes_id=None,
        curves=curve_set.curves,
        method=curve_set.method,
        engine_version=engine_version,
        settings_hash=settings_hash(current),
        fitted_on=fitted,
        weights_before=before,
        weights_after=dict(after),
        overrides=_stored(current) if weights else None,
    )


def prepare_revert(
    rows: Sequence[CalibrationRow],
    before: int | None,
    overrides: dict[str, Any],
    *,
    keep_weights: bool,
) -> Change:
    """Restores the state before the row `before` (default: the newest). `rows` oldest first."""
    if not rows:
        raise CalibrationConflict("There is nothing to undo.")
    newest = rows[-1]
    at = next((i for i, r in enumerate(rows) if r.id == (before or newest.id)), None)
    if at is None:
        raise CalibrationConflict(f"There is no change {before}.")
    target = rows[at]
    previous = rows[at - 1] if at else None
    current = AnalysisSettings.from_overrides(overrides)
    weights = dict(current.waves.guideline_weights)
    if not keep_weights and canonical(weights) != canonical(newest.weights_after):
        raise CalibrationConflict(
            "The guideline weights were edited by hand since the last change. Revert with "
            "keep_weights to restore only the curves."
        )
    restored = weights if keep_weights else dict(target.weights_before)
    changed = canonical(restored) != canonical(weights)
    return Change(
        kind=CalibrationKind.REVERTED,
        fit_id=previous.fit_id if previous else None,
        undoes_id=target.id,
        curves=previous.curves if previous else None,
        method=previous.method if previous else None,
        engine_version=previous.engine_version if previous else None,
        settings_hash=previous.settings_hash if previous else None,
        fitted_on=previous.fitted_on if previous else None,
        weights_before=weights,
        weights_after=restored,
        overrides=_stored(_with_weights(current, restored)) if changed else None,
    )
