"""POST /sizing: deterministic size, leverage and liquidation (spec: API /sizing)."""

from __future__ import annotations

import dataclasses
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from swellchart.api.auth import UserDep
from swellchart.db import UserSettingsStore, get_user_settings_store
from swellchart.domain import Side
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP, PerpSpec
from swellchart.planner.sizing import (
    SizingError,
    SizingInputs,
    SizingLimit,
    SizingWarningCode,
    size_position,
)
from swellchart.settings import RiskSettings, UserSettings

router = APIRouter(tags=["plans"])

UserStoreDep = Annotated[UserSettingsStore, Depends(get_user_settings_store)]


def _refusal(code: str, message: str) -> HTTPException:
    """A 422 whose detail is {"code", "message"}; field validation errors stay a list."""
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT, {"code": str(code), "message": message}
    )


def get_perp_spec() -> PerpSpec:
    """The plan instrument's contract spec. #9 replaces this with live risk tiers, falling back to
    the default table."""
    return BYBIT_BTCUSDT_PERP


PerpSpecDep = Annotated[PerpSpec, Depends(get_perp_spec)]


class SizingIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    side: Side
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    # Optional overrides of the user's risk settings; names match UserSettings.risk.
    equity_usd: float | None = Field(default=None, gt=0)
    risk_per_trade: float | None = Field(default=None, gt=0)
    max_leverage: float | None = Field(default=None, ge=1, le=1000)
    fee_per_side: float | None = Field(default=None, ge=0)
    slippage: float | None = Field(default=None, ge=0)
    funding_rate: float | None = None  # per funding interval; bounded by the contract spec
    holding_hours: float | None = Field(default=None, ge=0, le=24 * 365)


class SizingWarningOut(BaseModel):
    code: SizingWarningCode
    message: str


class SizingOut(BaseModel):
    instrument: str
    side: Side
    entry: float
    stop: float
    equity_usd: float
    qty: float
    notional_usd: float
    leverage: float
    margin_usd: float
    margin_budget_usd: float
    liquidation_price: float
    maintenance_margin_rate: float
    risk_tier: int
    risk_usd: float
    risk_pct: float
    requested_risk_pct: float
    fees_usd: float
    funding_rate: float
    funding_interval_hours: float
    holding_hours: float
    funding_estimate_usd: float
    limits: list[SizingLimit]
    warnings: list[SizingWarningOut]


@router.post("/sizing")
def sizing(member: UserDep, body: SizingIn, store: UserStoreDep, spec: PerpSpecDep) -> SizingOut:
    """Deterministic size, leverage and liquidation for the given inputs. Saves nothing."""
    settings = UserSettings.from_overrides(store.load_overrides(member.user_id))
    overrides = body.model_dump(
        include={"risk_per_trade", "max_leverage", "fee_per_side", "slippage"}, exclude_none=True
    )
    try:
        risk = RiskSettings.model_validate({**settings.risk.model_dump(), **overrides})
    except ValidationError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            exc.errors(include_url=False, include_context=False, include_input=False),
        ) from exc
    if body.funding_rate is not None and abs(body.funding_rate) > spec.max_funding_rate:
        raise _refusal(
            "invalid_input",
            f"Funding rate must be within ±{spec.max_funding_rate:.3%} per interval, Bybit's limit",
        )
    equity = body.equity_usd if body.equity_usd is not None else risk.account_equity_usd
    if equity is None:
        raise _refusal("no_equity", "No account equity: set it in Settings or send equity_usd")
    inputs = SizingInputs.from_settings(
        risk,
        side=body.side,
        entry=body.entry,
        stop=body.stop,
        equity_usd=equity,
        funding_rate=body.funding_rate,
        holding_hours=body.holding_hours,
    )
    try:
        result = size_position(inputs, spec)
    except SizingError as exc:
        raise _refusal(exc.code, exc.message) from exc
    return SizingOut.model_validate(dataclasses.asdict(result))
