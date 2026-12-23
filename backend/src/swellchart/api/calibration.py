"""Calibration (spec: Users and access; Walk-forward replay): every member reads the calibration in
force; admins fit one from a backtest of their own, apply it and undo it.

The API only queues fits: the backtest service works them off. A fit belongs to the admin who asked
for it, as its run does: another admin's id answers 404 exactly as an unknown id does. What was
applied is shared, and so is its history. Analysis, not advice.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Self

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from swellchart import ENGINE_VERSION
from swellchart.api.auth import AdminDep, UserDep
from swellchart.api.backtests import AnalysisStoreDep, BacktestStoreDep
from swellchart.calibration.apply import CalibrationConflict, prepare_apply, stale_reasons
from swellchart.calibration.model import (
    CalibrationRow,
    Curve,
    Excluded,
    FitReport,
    FitRow,
    FittedOn,
)
from swellchart.calibration.store import (
    ActiveFitExists,
    CalibrationStore,
    FitNotFound,
    get_calibration_store,
)
from swellchart.domain import (
    BacktestStatus,
    CalibrationKind,
    CalibrationMethod,
    FitStatus,
    Guideline,
)
from swellchart.settings import AnalysisSettings
from swellchart.waves.step import settings_hash

router = APIRouter(tags=["calibration"])

LIST_LIMIT = 50
WAITS = "Waiting: the backtest service takes it up when the running backtest has finished."

CalibrationStoreDep = Annotated[CalibrationStore, Depends(get_calibration_store)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FitIn(_In):
    backtest_id: int = Field(ge=1)
    tune: bool = True  # also tune the guideline weights


class ApplyIn(_In):
    weights: bool  # also write the tuned guideline weights into the analysis settings
    expected_current: int | None  # the newest change you have seen (null: none yet)


class RevertIn(_In):
    expected_current: int
    before: int | None = None  # restore the state before this change (default: the newest)
    keep_weights: bool = False  # restore the curves only


class AppliedOut(BaseModel):
    """The calibration in force."""

    id: int
    curves: list[Curve]
    method: CalibrationMethod
    fitted_on: FittedOn
    weights: dict[Guideline, float]
    applied_at: datetime
    applied_by: str | None  # admins only
    valid: bool  # false: no calibrated figure is shown, for the reasons below
    stale_reasons: list[str]


class CalibrationOut(BaseModel):
    current: AppliedOut | None
    latest_change_id: int | None  # what `expected_current` takes; an undo can leave no curves


class ChangeOut(BaseModel):
    id: int
    kind: CalibrationKind
    applied_at: datetime
    applied_by: str | None
    fit_id: int | None
    undoes_id: int | None
    curves: list[Curve] | None
    method: CalibrationMethod | None
    engine_version: str | None
    fitted_on: FittedOn | None
    weights_before: dict[Guideline, float]
    weights_after: dict[Guideline, float]

    @classmethod
    def of(cls, row: CalibrationRow) -> Self:
        return cls(
            id=row.id,
            kind=row.kind,
            applied_at=row.applied_at,
            applied_by=row.applied_by_name,
            fit_id=row.fit_id,
            undoes_id=row.undoes_id,
            curves=row.curves,
            method=row.method,
            engine_version=row.engine_version,
            fitted_on=row.fitted_on,
            weights_before=row.weights_before,
            weights_after=row.weights_after,
        )


class HistoryOut(BaseModel):
    changes: list[ChangeOut]  # newest first


class FitOut(BaseModel):
    id: int
    backtest_id: int
    tune: bool
    status: FitStatus
    engine_version: str
    error: str | None
    detail: str | None  # why it is still queued
    # Counts and plans left out of the curves, by basis, timeframe and reason; null until it
    # succeeded.
    excluded: Excluded | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def fields_of(cls, fit: FitRow, busy: bool) -> dict[str, Any]:
        return {
            "id": fit.id,
            "backtest_id": fit.run_id,
            "tune": fit.tune,
            "status": fit.status,
            "engine_version": fit.engine_version,
            "error": fit.error,
            "detail": WAITS if busy and fit.status is FitStatus.QUEUED else None,
            "excluded": fit.excluded,
            "created_at": fit.created_at,
            "started_at": fit.started_at,
            "finished_at": fit.finished_at,
        }


class FitListOut(BaseModel):
    fits: list[FitOut]  # newest first


class BlockedOut(BaseModel):
    """Why the fit cannot be applied now; null: it can."""

    curves: str | None
    weights: str | None


class FitDetailOut(FitOut):
    report: FitReport | None
    blocked: BlockedOut


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail)


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")


def _applied(row: CalibrationRow, settings: AnalysisSettings, admin: bool) -> AppliedOut | None:
    if row.curves is None or row.method is None or row.fitted_on is None:
        return None
    reasons = stale_reasons(row, settings, ENGINE_VERSION)
    return AppliedOut(
        id=row.id,
        curves=row.curves,
        method=row.method,
        fitted_on=row.fitted_on,
        weights=row.weights_after,
        applied_at=row.applied_at,
        applied_by=row.applied_by_name if admin else None,
        valid=not reasons,
        stale_reasons=reasons,
    )


@router.get("/calibration")
def get_calibration(
    member: UserDep, store: CalibrationStoreDep, analysis: AnalysisStoreDep
) -> CalibrationOut:
    row = store.current()
    if row is None:
        return CalibrationOut(current=None, latest_change_id=None)
    settings = AnalysisSettings.from_overrides(analysis.load_overrides())
    return CalibrationOut(current=_applied(row, settings, member.is_admin), latest_change_id=row.id)


@router.get("/calibration/history")
def get_history(_: AdminDep, store: CalibrationStoreDep) -> HistoryOut:
    return HistoryOut(changes=[ChangeOut.of(r) for r in store.history(LIST_LIMIT)])


@router.post("/calibration/fits", status_code=status.HTTP_202_ACCEPTED)
def start_fit(
    member: AdminDep, body: FitIn, store: CalibrationStoreDep, backtests: BacktestStoreDep
) -> FitOut:
    found = backtests.get(member.user_id, body.backtest_id)
    if found is None:
        raise _not_found("Backtest")
    run, chunks = found
    if run.status is not BacktestStatus.SUCCEEDED:
        raise _conflict("Only a succeeded backtest can be fitted on.")
    if run.engine_version != ENGINE_VERSION:
        raise _conflict(
            f"The run was replayed by engine {run.engine_version}; this is {ENGINE_VERSION}. "
            "Run a new backtest."
        )
    if body.tune:
        kept = {r.year for r in backtests.feature_rows(member.user_id, run.id)}
        if missing := sorted({c.year for c in chunks} - kept):
            raise _conflict(
                "This run has no scoring data for "
                + ", ".join(str(y) for y in missing)
                + ". Run a new backtest, or fit without tuning."
            )
    settings = AnalysisSettings.from_overrides(run.analysis_settings)
    try:
        fit = store.create_fit(
            member.user_id,
            run.id,
            body.tune,
            run.engine_version,
            settings_hash(settings),
            datetime.now(UTC),
        )
    except ActiveFitExists:
        raise _conflict("You already have a fit queued or running.") from None
    return FitOut(**FitOut.fields_of(fit, backtests.busy()))


@router.get("/calibration/fits")
def list_fits(
    member: AdminDep, store: CalibrationStoreDep, backtests: BacktestStoreDep
) -> FitListOut:
    fits = store.list_fits(member.user_id, LIST_LIMIT)
    busy = backtests.busy()
    return FitListOut(fits=[FitOut(**FitOut.fields_of(f, busy)) for f in fits])


def _blocked(fit: FitRow, overrides: dict[str, Any], *, weights: bool) -> str | None:
    try:
        prepare_apply(fit, overrides, weights=weights, engine_version=ENGINE_VERSION)
    except CalibrationConflict as exc:
        return str(exc)
    return None


@router.get("/calibration/fits/{fit_id}")
def get_fit(
    member: AdminDep,
    fit_id: int,
    store: CalibrationStoreDep,
    backtests: BacktestStoreDep,
    analysis: AnalysisStoreDep,
) -> FitDetailOut:
    fit = store.get_fit(member.user_id, fit_id)
    if fit is None:
        raise _not_found("Fit")
    overrides = analysis.load_overrides()
    return FitDetailOut(
        **FitOut.fields_of(fit, backtests.busy()),
        report=None if fit.report is None else FitReport.model_validate(fit.report),
        blocked=BlockedOut(
            curves=_blocked(fit, overrides, weights=False),
            weights=_blocked(fit, overrides, weights=True),
        ),
    )


def _changed(row: CalibrationRow, analysis: AnalysisStoreDep) -> CalibrationOut:
    settings = AnalysisSettings.from_overrides(analysis.load_overrides())
    return CalibrationOut(current=_applied(row, settings, True), latest_change_id=row.id)


@router.post("/calibration/fits/{fit_id}/apply")
def apply_fit(
    member: AdminDep,
    fit_id: int,
    body: ApplyIn,
    store: CalibrationStoreDep,
    analysis: AnalysisStoreDep,
) -> CalibrationOut:
    try:
        row = store.apply(
            member,
            fit_id,
            weights=body.weights,
            expected_current=body.expected_current,
            engine_version=ENGINE_VERSION,
            now=datetime.now(UTC),
        )
    except FitNotFound:
        raise _not_found("Fit") from None
    except CalibrationConflict as exc:
        raise _conflict(str(exc)) from None
    return _changed(row, analysis)


@router.post("/calibration/revert")
def revert(
    member: AdminDep, body: RevertIn, store: CalibrationStoreDep, analysis: AnalysisStoreDep
) -> CalibrationOut:
    try:
        row = store.revert(
            member,
            before=body.before,
            expected_current=body.expected_current,
            keep_weights=body.keep_weights,
            now=datetime.now(UTC),
        )
    except CalibrationConflict as exc:
        raise _conflict(str(exc)) from None
    return _changed(row, analysis)
