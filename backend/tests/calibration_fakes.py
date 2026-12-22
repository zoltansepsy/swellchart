"""Fakes for the calibration tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from swellchart.calibration.model import Observation
from swellchart.domain import Timeframe


def at(year: int, month: int = 1, day: int = 1) -> datetime:
    return datetime(year, month, day, tzinfo=UTC)


def observation(
    confidence: float = 0.5,
    hit: bool = True,
    *,
    tf: Timeframe = Timeframe.H1,
    made_at: datetime | None = None,
    days: float = 1,
    key: str = "",
) -> Observation:
    made = made_at or at(2024)
    return Observation(tf, confidence, hit, made, made + timedelta(days=days), made.year, key)
