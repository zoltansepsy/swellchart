"""Which equity and fee are in force for a member (M9·2, #36). Pure: no I/O, no clock.

The equity comes from the source the member chose and never from the other one: a Bybit figure that
cannot be used is no figure. An old one is still used, and named, never silently.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from swellchart.account.freshness import FEES_OLD_AFTER, is_old
from swellchart.account.model import StoredConnection
from swellchart.planner.sizing import SizingWarning, SizingWarningCode
from swellchart.settings import RiskSettings

EquityProblem = Literal["no_manual_figure", "not_connected", "not_read", "not_positive"]

_MESSAGES: dict[EquityProblem, str] = {
    "no_manual_figure": "No account equity: set it in Settings",
    "not_connected": "Equity comes from your Bybit account, and none is connected. Connect it or "
    "switch to your own figure in Settings.",
    "not_read": "Equity comes from your Bybit account, which has not been read yet. Wait for the "
    "sync or switch to your own figure in Settings.",
    "not_positive": "Equity comes from your Bybit account, which holds nothing to size on. Switch "
    "to your own figure in Settings to size on that.",
}


@dataclass(frozen=True, slots=True)
class EquityUse:
    source: Literal["manual", "bybit"]
    usd: float | None  # what plans are sized on; None: nothing, see `problem`
    problem: EquityProblem | None
    message: str | None  # the problem in words
    read_at: datetime | None  # of a Bybit figure
    old: bool


@dataclass(frozen=True, slots=True)
class FeeUse:
    source: Literal["own", "account", "default"]
    per_side: float
    read_at: datetime | None  # of the account's tier
    old: bool


@dataclass(frozen=True, slots=True)
class Figures:
    risk: RiskSettings  # the member's, with the equity and the fee in force
    equity: EquityUse
    fee: FeeUse
    warnings: tuple[SizingWarning, ...]
    manual_usd: float | None  # the member's own figure, whichever is in use


def stamp(at: datetime) -> str:
    """A time as it reads in a warning about an old figure."""
    return f"{at.astimezone(UTC):%Y-%m-%d %H:%M} UTC"


def _equity(
    source: Literal["manual", "bybit"],
    typed: float | None,
    connection: StoredConnection | None,
    now: datetime,
) -> EquityUse:
    def none(problem: EquityProblem, read_at: datetime | None = None) -> EquityUse:
        old = read_at is not None and is_old(read_at, now)
        return EquityUse(source, None, problem, _MESSAGES[problem], read_at, old)

    if source == "manual":
        if typed is None:
            return none("no_manual_figure")
        return EquityUse(source, typed, None, None, None, False)
    if connection is None:
        return none("not_connected")
    snapshot = connection.snapshot
    if snapshot is None:
        return none("not_read")
    if snapshot.equity_usd <= 0:
        return none("not_positive", snapshot.read_at)
    old = is_old(snapshot.read_at, now)
    return EquityUse(source, float(snapshot.equity_usd), None, None, snapshot.read_at, old)


def _fee(
    risk: RiskSettings,
    overrides: Mapping[str, Any],
    connection: StoredConnection | None,
    now: datetime,
) -> FeeUse:
    """The member's own fee, else the taker rate of their tier on both sides (a stop always pays
    taker), else the default. A setting equal to the default is not stored, so the tier wins."""
    if "fee_per_side" in (overrides.get("risk") or {}):
        return FeeUse("own", risk.fee_per_side, None, False)
    if connection is None or connection.taker_fee_rate is None or connection.fees_at is None:
        return FeeUse("default", risk.fee_per_side, None, False)
    old = is_old(connection.fees_at, now, FEES_OLD_AFTER)
    return FeeUse("account", max(0.0, float(connection.taker_fee_rate)), connection.fees_at, old)


def figures(
    risk: RiskSettings,
    overrides: Mapping[str, Any],
    connection: StoredConnection | None,
    now: datetime,
) -> Figures:
    """`risk` are the member's settings and `overrides` what is stored of them."""
    equity = _equity(risk.equity_source, risk.account_equity_usd, connection, now)
    fee = _fee(risk, overrides, connection, now)
    warnings: list[SizingWarning] = []
    if equity.old and equity.usd is not None and equity.read_at is not None:
        warnings.append(
            SizingWarning(
                SizingWarningCode.ACCOUNT_EQUITY_OLD,
                f"Sized on your Bybit equity as read on {stamp(equity.read_at)}: the sync was not "
                "working when this was sized.",
            )
        )
    if fee.old and fee.read_at is not None:
        warnings.append(
            SizingWarning(
                SizingWarningCode.ACCOUNT_FEE_OLD,
                f"The fee was your Bybit tier as read on {stamp(fee.read_at)}, more than a day old "
                "when this was sized.",
            )
        )
    used = risk.model_copy(update={"account_equity_usd": equity.usd, "fee_per_side": fee.per_side})
    return Figures(used, equity, fee, tuple(warnings), risk.account_equity_usd)
