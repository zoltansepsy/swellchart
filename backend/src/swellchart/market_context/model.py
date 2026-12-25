"""The market readings (#113): crowd positioning and implied volatility, hourly. Context beside the
analysis, never a signal."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from swellchart.domain import ContextMetric, ContextSource, ContextSourceError


@dataclass(frozen=True, slots=True, order=True)
class Point:
    ts: datetime  # UTC, the moment the value describes
    value: float


@dataclass(frozen=True, slots=True)
class SeriesKey:
    """One series. The source is part of its identity: two exchanges are never one series."""

    metric: ContextMetric
    source: ContextSource


VOLATILITY = SeriesKey(ContextMetric.IMPLIED_VOLATILITY, ContextSource.DERIBIT)


def ratio_series(source: str) -> SeriesKey:
    return SeriesKey(ContextMetric.LONG_SHORT, ContextSource(source))


@dataclass(frozen=True, slots=True)
class SeriesState:
    """What happened when a series was last asked for."""

    tried_at: datetime
    read_at: datetime | None
    error: ContextSourceError | None


class SourceError(Exception):
    def __init__(self, kind: ContextSourceError, detail: str) -> None:
        super().__init__(f"{kind.value}: {detail}")
        self.kind = kind
        self.detail = detail
