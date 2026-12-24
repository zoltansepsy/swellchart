"""POST /sizing: deterministic size, leverage and liquidation (spec: API /sizing)."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from swellchart.account.figures import figures
from swellchart.account.store import AccountReader, get_account_store
from swellchart.api.auth import UserDep
from swellchart.api.gaps import NowDep
from swellchart.data.perps import (
    PerpFacts,
    PerpReader,
    get_perp_reader,
    live_funding_rate,
    live_perp_spec,
)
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
AccountReaderDep = Annotated[AccountReader, Depends(get_account_store)]


def _refusal(code: str, message: str) -> HTTPException:
    """A 422 whose detail is {"code", "message"}; field validation errors stay a list."""
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_CONTENT, {"code": str(code), "message": message}
    )


PerpReaderDep = Annotated[PerpReader, Depends(get_perp_reader)]


def get_perp_facts(reader: PerpReaderDep) -> PerpFacts:
    """What the worker stored for the plan instrument: Bybit risk tiers and funding (#9)."""
    return reader.perp_facts(BYBIT_BTCUSDT_PERP.key)


PerpFactsDep = Annotated[PerpFacts, Depends(get_perp_facts)]


def get_perp_spec(facts: PerpFactsDep) -> PerpSpec:
    """The plan instrument's contract spec: Bybit's live risk tiers and funding interval when the
    worker has stored them, else the default table."""
    return live_perp_spec(BYBIT_BTCUSDT_PERP, facts)


PerpSpecDep = Annotated[PerpSpec, Depends(get_perp_spec)]


def get_funding_rate(facts: PerpFactsDep) -> float | None:
    """The current funding rate when the worker stored it in the last 15 minutes."""
    return live_funding_rate(facts, now=datetime.now(UTC))


FundingRateDep = Annotated[float | None, Depends(get_funding_rate)]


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
    equity_source: Literal["manual", "bybit", "request"]
    equity_read_at: AwareDatetime | None  # of a Bybit figure
    fee_per_side: float
    fee_source: Literal["own", "account", "default", "request"]


@router.post("/sizing")
def sizing(
    member: UserDep,
    body: SizingIn,
    store: UserStoreDep,
    accounts: AccountReaderDep,
    spec: PerpSpecDep,
    live_funding: FundingRateDep,
    now: NowDep,
) -> SizingOut:
    """Deterministic size, leverage and liquidation for the given inputs. Saves nothing. Equity
    and fee are those in force for the member unless the body gives them."""
    stored = store.load_overrides(member.user_id)
    settings = UserSettings.from_overrides(stored)
    used = figures(settings.risk, stored, accounts.connection(member.user_id), now)
    overrides = body.model_dump(
        include={"risk_per_trade", "max_leverage", "fee_per_side", "slippage"}, exclude_none=True
    )
    try:
        risk = RiskSettings.model_validate({**used.risk.model_dump(), **overrides})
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
    equity = body.equity_usd if body.equity_usd is not None else used.equity.usd
    if equity is None:
        message = used.equity.message or "No account equity"
        if used.equity.problem == "no_manual_figure":
            message = f"{message} or send equity_usd"
        raise _refusal("no_equity", message)
    inputs = SizingInputs.from_settings(
        risk,
        side=body.side,
        entry=body.entry,
        stop=body.stop,
        equity_usd=equity,
        funding_rate=body.funding_rate if body.funding_rate is not None else live_funding,
        holding_hours=body.holding_hours,
    )
    try:
        result = size_position(inputs, spec)
    except SizingError as exc:
        raise _refusal(exc.code, exc.message) from exc
    # A figure the body gives is not the account's: nothing to say about the account's age.
    given = set()
    if body.equity_usd is not None:
        given.add(SizingWarningCode.ACCOUNT_EQUITY_OLD)
    if body.fee_per_side is not None:
        given.add(SizingWarningCode.ACCOUNT_FEE_OLD)
    warnings = (*result.warnings, *(w for w in used.warnings if w.code not in given))
    from_request = body.equity_usd is not None
    return SizingOut.model_validate(
        {
            **dataclasses.asdict(result),
            "warnings": [dataclasses.asdict(w) for w in warnings],
            "equity_source": "request" if from_request else used.equity.source,
            "equity_read_at": None if from_request else used.equity.read_at,
            "fee_per_side": risk.fee_per_side,
            "fee_source": "request" if body.fee_per_side is not None else used.fee.source,
        }
    )
