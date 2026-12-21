"""REST endpoints (spec: UI, alerts and API).

Every endpoint the spec lists is declared here so the API surface is visible from day one.
Endpoints whose module is not built yet answer 501 and name the milestone that delivers them.
"""

from __future__ import annotations

from typing import Annotated, Any, NoReturn

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import ValidationError

from swellchart.api.auth import OwnerDep
from swellchart.db import SettingsStore, get_settings_store
from swellchart.settings import AppSettings, merge_overrides

router = APIRouter()

StoreDep = Annotated[SettingsStore, Depends(get_settings_store)]


def _not_built(milestone: str) -> NoReturn:
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, f"Not built yet: arrives in {milestone}")


@router.get("/settings", tags=["settings"])
def read_settings(_: OwnerDep, store: StoreDep) -> AppSettings:
    return AppSettings.from_overrides(store.load_overrides())


@router.put("/settings", tags=["settings"])
def update_settings(
    _: OwnerDep, store: StoreDep, changes: Annotated[dict[str, Any], Body()]
) -> AppSettings:
    """Apply a partial change, for example {"risk": {"max_leverage": 5}}.

    Only values that differ from the defaults are stored, so a default the owner never changed
    follows the code when it is retuned.
    """
    try:
        settings = AppSettings.from_overrides(merge_overrides(store.load_overrides(), changes))
    except ValidationError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            exc.errors(include_url=False, include_context=False),
        ) from exc
    store.save_overrides(settings.model_dump(mode="json", exclude_defaults=True))
    return settings


@router.get("/instruments", tags=["data"])
def list_instruments(_: OwnerDep) -> None:
    _not_built("M1 Data")


@router.get("/candles", tags=["data"])
def list_candles(_: OwnerDep) -> None:
    _not_built("M1 Data")


@router.get("/gaps", tags=["gaps"])
def list_gaps(_: OwnerDep) -> None:
    _not_built("M2 Gaps")


@router.get("/gaps/stats", tags=["gaps"])
def gap_stats(_: OwnerDep) -> None:
    _not_built("M2 Gaps")


@router.get("/gaps/reconciliation", tags=["gaps"])
def gap_reconciliation(_: OwnerDep) -> None:
    _not_built("M2 Gaps")


@router.get("/scenarios", tags=["scenarios"])
def list_scenarios(_: OwnerDep) -> None:
    _not_built("M4 Wave engine v1")


@router.get("/scenarios/{scenario_id}", tags=["scenarios"])
def get_scenario(_: OwnerDep, scenario_id: str) -> None:
    _not_built("M4 Wave engine v1")


@router.get("/analysis/summary", tags=["scenarios"])
def analysis_summary(_: OwnerDep) -> None:
    _not_built("M5 Wave engine v2")


@router.get("/plans", tags=["plans"])
def list_plans(_: OwnerDep) -> None:
    _not_built("M6 Plans and alerts")


@router.post("/plans/{plan_id}/dismiss", tags=["plans"])
def dismiss_plan(_: OwnerDep, plan_id: str) -> None:
    _not_built("M6 Plans and alerts")


@router.post("/plans/{plan_id}/journal", tags=["plans"])
def journal_plan(_: OwnerDep, plan_id: str) -> None:
    _not_built("M6 Plans and alerts")


@router.post("/sizing", tags=["plans"])
def sizing(_: OwnerDep) -> None:
    _not_built("M6 Plans and alerts")


@router.post("/copilot/chat", tags=["copilot"])
def copilot_chat(_: OwnerDep) -> None:
    _not_built("M8 Copilot")


@router.post("/backtests", tags=["backtests"])
def start_backtest(_: OwnerDep) -> None:
    _not_built("M7 Backtester")


@router.get("/backtests/{backtest_id}", tags=["backtests"])
def get_backtest(_: OwnerDep, backtest_id: str) -> None:
    _not_built("M7 Backtester")
