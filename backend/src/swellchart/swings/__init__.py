"""Swing detection (spec: Swing detection; milestone M3).

Multi-sensitivity ZigZag per instrument and timeframe. Every pivot carries `confirmed_at`, and an
analysis as of time T only uses pivots confirmed by T.

This package root re-exports the pure API only. `swings.store` and `swings.step` import the
database layer, so import them directly.
"""

from swellchart.swings.levels import TIMEFRAME_DEGREES, LevelSpec, degree_for, level_specs
from swellchart.swings.model import Pivot, confirmed_by
from swellchart.swings.zigzag import (
    BarOrder,
    OrderSource,
    ZigZag,
    ZigZagState,
    detect_pivots,
)

__all__ = [
    "TIMEFRAME_DEGREES",
    "BarOrder",
    "LevelSpec",
    "OrderSource",
    "Pivot",
    "ZigZag",
    "ZigZagState",
    "confirmed_by",
    "degree_for",
    "detect_pivots",
    "level_specs",
]
