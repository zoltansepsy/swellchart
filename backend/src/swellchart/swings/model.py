"""The swing pivot (spec: Swing detection)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from swellchart.domain import PivotKind


@dataclass(frozen=True, slots=True)
class Pivot:
    ts: datetime  # ts_open (UTC) of the bar that holds the extreme
    price: float  # that bar's high (H) or low (L); raw price on every scale
    kind: PivotKind
    confirmed_at: datetime | None  # close time of the confirming bar; None = provisional

    @property
    def provisional(self) -> bool:
        return self.confirmed_at is None


def confirmed_by(pivots: Iterable[Pivot], t: datetime) -> list[Pivot]:
    """Pivots confirmed at or before t, in input order: what an analysis as of t may use."""
    return [p for p in pivots if p.confirmed_at is not None and p.confirmed_at <= t]
