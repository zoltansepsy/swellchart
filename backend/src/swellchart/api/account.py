"""The member's Bybit account (spec: Bybit account sync › Storage and API): PUT /account/key,
DELETE /account, GET /account, GET /positions, GET /executions.

All of it is personal: every store call passes the caller's user id. The API can seal a key and
cannot open one, and no answer holds any part of a key. It never calls Bybit.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr

from swellchart.account import checks
from swellchart.account.figures import EquityProblem
from swellchart.account.freshness import is_old, sync_is_stale
from swellchart.account.live import LiveAccount
from swellchart.account.model import (
    StoredConnection,
    StoredFill,
    StoredPosition,
)
from swellchart.account.seal import API_KEY_PATTERN, API_SECRET_PATTERN, KeySealer, SealError
from swellchart.account.store import AccountStore, get_account_store
from swellchart.api.auth import UserDep
from swellchart.api.plans import UserStoreDep, member_live
from swellchart.domain import (
    AccountReason,
    AccountStatus,
    FillKind,
    FillSide,
    MarginMode,
    Side,
)
from swellchart.env import Env, get_env

log = logging.getLogger(__name__)
router = APIRouter(tags=["account"])

LABEL_LENGTH = 60
BAD_KEY = "Paste the API key exactly as Bybit shows it. Only system-generated keys work."
NOT_SET_UP = "Bybit connection is not set up on the server yet"


def clean_key(api_key: str, api_secret: str) -> tuple[str, str] | None:
    """The key and secret without the spaces around them, or None when they are not a
    system-generated (HMAC) Bybit pair."""
    key, secret = api_key.strip(), api_secret.strip()
    if not (API_KEY_PATTERN.fullmatch(key) and API_SECRET_PATTERN.fullmatch(secret)):
        return None
    return key, secret


def label_problem(label: str | None, key: str, secret: str) -> str | None:
    """Why a label is refused. It is stored and shown in the clear, so never the key."""
    if label is None:
        return None
    if len(label) > LABEL_LENGTH or not label.isprintable():
        return f"A label is at most {LABEL_LENGTH} characters on one line"
    if key.lower() in label.lower() or secret.lower() in label.lower():
        return "The label must not hold the key"
    return None


def get_now() -> datetime:
    return datetime.now(UTC)


def get_sealer(env: Annotated[Env, Depends(get_env)]) -> KeySealer | None:
    """None when no key can be taken. A malformed value must not stop the API from starting."""
    if not env.bybit_key_seal_public_key:
        return None
    try:
        return KeySealer(env.bybit_key_seal_public_key)
    except SealError as error:
        log.error("BYBIT_KEY_SEAL_PUBLIC_KEY: %s", error)
        return None


StoreDep = Annotated[AccountStore, Depends(get_account_store)]
SealerDep = Annotated[KeySealer | None, Depends(get_sealer)]
EnvDep = Annotated[Env, Depends(get_env)]
NowDep = Annotated[datetime, Depends(get_now)]


class AccountKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    api_key: SecretStr
    api_secret: SecretStr
    label: str | None = None


class KeyChecksOut(BaseModel):
    """What the last check found; null: not checked yet."""

    read_only: bool | None
    personal_key: bool | None
    no_withdraw: bool | None
    ip_bound: bool | None
    unified: bool | None


class CoinOut(BaseModel):
    coin: str
    wallet: float | None
    equity: float | None
    usd_value: float | None
    position_im: float | None
    order_im: float | None


class EquityOut(BaseModel):
    usd: float
    read_at: AwareDatetime
    coins: list[CoinOut]


class FeesOut(BaseModel):
    maker: float
    taker: float
    read_at: AwareDatetime


class ConnectionOut(BaseModel):
    label: str | None
    status: AccountStatus
    reason: AccountReason | None
    needs_new_key: bool
    key_saved_at: AwareDatetime
    checked_at: AwareDatetime | None
    checks: KeyChecksOut
    key_expires_at: AwareDatetime | None
    margin_mode: MarginMode | None
    last_sync_at: AwareDatetime | None
    failing_since: AwareDatetime | None
    stale: bool  # not ok, or no complete read for 15 minutes
    equity: EquityOut | None
    fees: FeesOut | None


class FiguresOut(BaseModel):
    """The equity and fee that plans are sized with, and both equity figures when known."""

    equity_source: Literal["manual", "bybit"]  # the member's choice: PUT /settings
    equity_usd: float | None  # in force; null: see equity_problem
    equity_problem: EquityProblem | None
    equity_message: str | None  # the problem in words
    manual_equity_usd: float | None
    bybit_equity_usd: float | None
    bybit_equity_read_at: AwareDatetime | None
    bybit_equity_old: bool
    fee_per_side: float
    fee_source: Literal["own", "account", "default"]
    fee_read_at: AwareDatetime | None
    fee_old: bool


class AccountOut(BaseModel):
    available: bool  # the server can take a key
    worker_ips: list[str]  # bind all of them
    connection: ConnectionOut | None
    figures: FiguresOut
    as_of: AwareDatetime = Field(
        description="The server's time (UTC) when this answer was made. Measure the age of every "
        "time in it from this, not from the device's clock."
    )


class ExitOut(BaseModel):
    kind: Literal["stop", "take_profit"]
    price: float
    qty: float | None  # None: the whole position
    source: Literal["position", "order"]


class PositionOut(BaseModel):
    symbol: str
    instrument: str | None  # the instrument's key, when Swellchart has it
    position_idx: int
    side: Side
    qty: float
    entry_price: float
    mark_price: float | None
    liq_price: float | None
    leverage: float | None
    margin: float | None
    settle_coin: str
    auto_add_margin: bool
    unrealised_pnl: float | None
    stop: float | None
    stop_covers_all: bool
    take_profit: float | None
    trailing_stop: float | None
    exits: list[ExitOut]
    opened_at: AwareDatetime | None
    read_at: AwareDatetime


class PositionsOut(BaseModel):
    positions: list[PositionOut]


class ExecutionOut(BaseModel):
    exec_id: str
    order_id: str
    symbol: str
    instrument: str | None
    ts: AwareDatetime
    side: FillSide
    kind: FillKind
    qty: float
    closed_qty: float
    price: float
    fee: float
    fee_coin: str
    maker: bool
    trade_plan_id: int | None
    no_plan: bool  # said by the member to belong to none of their plans


class ExecutionsOut(BaseModel):
    executions: list[ExecutionOut]  # newest first
    next: str | None  # pass as `before` for the older ones


def _number(value: object) -> float | None:
    return None if value is None else float(str(value))


def connection_out(found: StoredConnection, now: datetime) -> ConnectionOut:
    snapshot = found.snapshot
    fees = None
    if found.maker_fee_rate is not None and found.taker_fee_rate is not None and found.fees_at:
        fees = FeesOut(
            maker=float(found.maker_fee_rate),
            taker=float(found.taker_fee_rate),
            read_at=found.fees_at,
        )
    return ConnectionOut(
        label=found.label,
        status=found.status,
        reason=found.reason,
        needs_new_key=found.status is AccountStatus.STOPPED,
        key_saved_at=found.key_saved_at,
        checked_at=found.checked_at,
        checks=KeyChecksOut(
            read_only=found.read_only,
            personal_key=found.personal_key,
            no_withdraw=None if found.can_withdraw is None else not found.can_withdraw,
            ip_bound=found.ip_bound,
            unified=None
            if found.account_type is None
            else checks.unified_status(found.account_type),
        ),
        key_expires_at=found.key_expires_at,
        margin_mode=found.margin_mode,
        last_sync_at=found.last_sync_at,
        failing_since=found.failing_since,
        stale=sync_is_stale(found.status, found.last_sync_at, now),
        equity=None
        if snapshot is None
        else EquityOut(
            usd=float(snapshot.equity_usd),
            read_at=snapshot.read_at,
            coins=[
                CoinOut(
                    coin=c.coin,
                    wallet=_number(c.wallet),
                    equity=_number(c.equity),
                    usd_value=_number(c.usd_value),
                    position_im=_number(c.position_im),
                    order_im=_number(c.order_im),
                )
                for c in snapshot.coins
            ],
        ),
        fees=fees,
    )


def figures_out(live: LiveAccount) -> FiguresOut:
    equity, fee = live.figures.equity, live.figures.fee
    snapshot = None if live.connection is None else live.connection.snapshot
    return FiguresOut(
        equity_source=equity.source,
        equity_usd=equity.usd,
        equity_problem=equity.problem,
        equity_message=equity.message,
        manual_equity_usd=live.figures.manual_usd,
        bybit_equity_usd=None if snapshot is None else float(snapshot.equity_usd),
        bybit_equity_read_at=None if snapshot is None else snapshot.read_at,
        bybit_equity_old=snapshot is not None and is_old(snapshot.read_at, live.now),
        fee_per_side=fee.per_side,
        fee_source=fee.source,
        fee_read_at=fee.read_at,
        fee_old=fee.old,
    )


def _account(
    user: UserDep,
    store: AccountStore,
    users: UserStoreDep,
    sealer: KeySealer | None,
    env: Env,
    now: datetime,
) -> AccountOut:
    live = member_live(users, store, user.user_id, now)
    found = live.connection
    return AccountOut(
        available=sealer is not None,
        worker_ips=env.worker_outbound_ips,
        connection=None if found is None else connection_out(found, now),
        figures=figures_out(live),
        as_of=now,
    )


def _position(p: StoredPosition) -> PositionOut:
    return PositionOut(
        symbol=p.symbol,
        instrument=p.instrument,
        position_idx=p.position_idx,
        side=p.side,
        qty=float(p.qty),
        entry_price=float(p.entry_price),
        mark_price=_number(p.mark_price),
        liq_price=_number(p.liq_price),
        leverage=_number(p.leverage),
        margin=_number(p.margin),
        settle_coin=p.settle_coin,
        auto_add_margin=p.auto_add_margin,
        unrealised_pnl=_number(p.unrealised_pnl),
        stop=_number(p.stop),
        stop_covers_all=p.stop_qty is not None and p.stop_qty >= p.qty,
        take_profit=_number(p.take_profit),
        trailing_stop=_number(p.trailing_stop),
        exits=[
            ExitOut(kind=e.kind, price=float(e.price), qty=_number(e.qty), source=e.source)
            for e in p.exits
        ],
        opened_at=p.opened_at,
        read_at=p.read_at,
    )


def _execution(f: StoredFill) -> ExecutionOut:
    return ExecutionOut(
        exec_id=f.exec_id,
        order_id=f.order_id,
        symbol=f.symbol,
        instrument=f.instrument,
        ts=f.ts,
        side=f.side,
        kind=f.kind,
        qty=float(f.qty),
        closed_qty=float(f.closed_qty),
        price=float(f.price),
        fee=float(f.fee),
        fee_coin=f.fee_coin,
        maker=f.maker,
        trade_plan_id=f.trade_plan_id,
        no_plan=f.no_plan,
    )


def _cursor(f: StoredFill) -> str:
    # "Z", not "+00:00": a "+" in a query string reads as a space.
    return f"{f.ts.astimezone(UTC).isoformat().replace('+00:00', 'Z')}~{f.exec_id}"


def _before(cursor: str) -> tuple[datetime, str]:
    time, separator, exec_id = cursor.partition("~")
    try:
        when = datetime.fromisoformat(time)
    except ValueError:
        when = None
    if (
        not separator
        or when is None
        or when.tzinfo is None
        or not 2000 <= when.year <= 9000
        or not exec_id.isprintable()
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Not a cursor of this list")
    return when, exec_id


@router.put("/account/key", status_code=status.HTTP_202_ACCEPTED)
def put_key(
    body: AccountKeyIn,
    user: UserDep,
    store: StoreDep,
    users: UserStoreDep,
    sealer: SealerDep,
    env: EnvDep,
    now: NowDep,
) -> AccountOut:
    """Seals and stores a key; the worker checks it within a minute."""
    if sealer is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, NOT_SET_UP)
    pair = clean_key(body.api_key.get_secret_value(), body.api_secret.get_secret_value())
    if pair is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, BAD_KEY)
    label = (body.label or "").strip() or None
    if problem := label_problem(label, *pair):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    store.save_key(user.user_id, sealer.seal(user.user_id, *pair), label, now)
    return _account(user, store, users, sealer, env, now)


@router.delete("/account", status_code=status.HTTP_204_NO_CONTENT)
def disconnect(user: UserDep, store: StoreDep, now: NowDep) -> None:
    """Deletes the key and what was synced with it. Sent alerts and the journal stay."""
    store.disconnect(user.user_id, now)


@router.get("/account")
def account(
    user: UserDep,
    store: StoreDep,
    users: UserStoreDep,
    sealer: SealerDep,
    env: EnvDep,
    now: NowDep,
) -> AccountOut:
    return _account(user, store, users, sealer, env, now)


@router.get("/positions")
def positions(user: UserDep, store: StoreDep) -> PositionsOut:
    return PositionsOut(positions=[_position(p) for p in store.positions(user.user_id)])


@router.get("/executions")
def executions(
    user: UserDep,
    store: StoreDep,
    limit: int = Query(50, ge=1, le=200),
    symbol: str | None = Query(None, max_length=60, pattern=r"^[A-Za-z0-9._-]+$"),
    before: str | None = Query(None, max_length=200),
) -> ExecutionsOut:
    found = store.executions(
        user.user_id,
        limit=limit + 1,
        symbol=symbol,
        before=None if before is None else _before(before),
    )
    shown = found[:limit]
    return ExecutionsOut(
        executions=[_execution(f) for f in shown],
        next=_cursor(shown[-1]) if len(found) > limit else None,
    )
