"""What an open position can lose (M9·2, #36). Pure.

Stops count for what they close. What they leave open can be lost up to the liquidation price, else
the margin, and has no limit when the exchange may add to the margin or the whole account stands
behind the position. USDT and USDC count as USD.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from swellchart.account.live import LiveAccount
from swellchart.account.model import StoredPosition
from swellchart.domain import MarginMode, Side
from swellchart.planner.sizing import per_unit_cost
from swellchart.settings import RiskSettings

_WHOLE_ACCOUNT = frozenset({MarginMode.CROSS, MarginMode.PORTFOLIO})


class RiskBasis(StrEnum):
    STOP = "stop"
    LIQUIDATION = "liquidation"
    MARGIN = "margin"
    UNLIMITED = "unlimited"
    UNKNOWN = "unknown"  # nothing says how far it can go: as unlimited


@dataclass(frozen=True, slots=True)
class PositionRisk:
    usd: float | None  # None: no fixed limit
    basis: RiskBasis  # of the part its stops do not close, else STOP


def loss(side: Side, qty: float, entry: float, exit_: float, risk: RiskSettings) -> float:
    """What closing `qty` at `exit_` loses, with fees and slippage: the formula of a plan's risk.
    Never below 0: a stop in profit risks nothing."""
    against = entry - exit_ if side is Side.LONG else exit_ - entry
    cost = per_unit_cost(entry, exit_, risk.fee_per_side, risk.slippage)
    return max(0.0, qty * (against + cost))


def _stopped(p: StoredPosition, risk: RiskSettings) -> tuple[float, Decimal]:
    """What the stops lose, each for what it closes, and the quantity they leave open."""
    rest, usd = p.qty, 0.0
    for stop in (e for e in p.exits if e.kind == "stop"):
        covered = rest if stop.qty is None else min(stop.qty, rest)
        usd += loss(p.side, float(covered), float(p.entry_price), float(stop.price), risk)
        rest -= covered
    return usd, rest


def loss_at_stops(p: StoredPosition, planned_stop: float, risk: RiskSettings) -> float:
    """What a position loses to its stops. What they leave open is counted at the last of them, or
    at the plan's stop when there is none. Equal to `position_risk` when they close all of it."""
    usd, rest = _stopped(p, risk)
    if rest > 0:
        last = next((float(e.price) for e in reversed(p.exits) if e.kind == "stop"), planned_stop)
        usd += loss(p.side, float(rest), float(p.entry_price), last, risk)
    return usd


def position_risk(p: StoredPosition, mode: MarginMode | None, risk: RiskSettings) -> PositionRisk:
    """`mode` None (a key not checked yet) counts as isolated."""
    qty, entry = float(p.qty), float(p.entry_price)
    usd, rest = _stopped(p, risk)
    if rest <= 0:
        return PositionRisk(usd, RiskBasis.STOP)
    if p.auto_add_margin or mode in _WHOLE_ACCOUNT:
        return PositionRisk(None, RiskBasis.UNLIMITED)
    liq = p.liq_price
    if liq is not None and (liq < p.entry_price if p.side is Side.LONG else liq > p.entry_price):
        return PositionRisk(
            usd + loss(p.side, float(rest), entry, float(liq), risk), RiskBasis.LIQUIDATION
        )
    if p.margin is not None:
        # A lower bound: margin added by hand may be missing from it.
        return PositionRisk(usd + float(p.margin) * float(rest) / qty, RiskBasis.MARGIN)
    return PositionRisk(None, RiskBasis.UNKNOWN)


def risk_of(p: StoredPosition, live: LiveAccount) -> PositionRisk:
    mode = None if live.connection is None else live.connection.margin_mode
    return position_risk(p, mode, live.figures.risk)


def positions_usd(live: LiveAccount) -> float | None:
    """What the open positions can lose together: None when one has no limit."""
    total = 0.0
    for p in live.positions:
        usd = risk_of(p, live).usd
        if usd is None:
            return None
        total += usd
    return total
