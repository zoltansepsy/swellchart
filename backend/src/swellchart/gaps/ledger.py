"""Pure helpers for the gap ledger: the current price and basis, the distance of a level from the
price, the spot equivalent of a CME level and the size of a gap."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import polars as pl

from swellchart.gaps.session_gaps import basis_at

_MIN = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class PriceNow:
    price: float
    at: datetime  # close time (ts_open + 1 min) of the newest non-spike 1m bar


@dataclass(frozen=True, slots=True)
class BasisNow:
    basis: float  # CME minus spot
    at: datetime  # the CME bar's close time it was measured at
    spot_instrument: str


def latest_price(newest_first: pl.DataFrame) -> PriceNow | None:
    """The close of the newest non-spike 1m bar, from bars ordered newest first."""
    real = newest_first.filter(~pl.col("is_spike"))
    if real.is_empty():
        return None
    row = real.row(0, named=True)
    return PriceNow(float(row["c"]), row["ts_open"] + _MIN)


def current_basis(cme: PriceNow, spot: pl.DataFrame, spot_key: str) -> BasisNow | None:
    """CME minus spot, by the rule of the basis at formation (#15): the spot bar opening at the CME
    bar's close time (its open), else the newest spot close in the 5 minutes before it."""
    basis = basis_at(cme.price, cme.at, spot)
    return None if basis is None else BasisNow(basis, cme.at, spot_key)


def gap_size(zone_low: float | None, zone_high: float | None, fill_target: float) -> float | None:
    """Zone height over the fill target, as a fraction; None without a zone (a seed level)."""
    if zone_low is None or zone_high is None or fill_target <= 0:
        return None
    return (zone_high - zone_low) / fill_target


def distance_pct(level: float, price: PriceNow | None) -> float | None:
    """(level - price) / price: positive when the level is above the price."""
    if price is None or price.price <= 0:
        return None
    return (level - price.price) / price.price


def spot_level(level: float | None, basis: BasisNow) -> float | None:
    return None if level is None else level - basis.basis
