"""Trading hours: the interface session profiles plug into (spec: Data layer › Data quality).

Crypto trades 24/7. CME hours come from the session calendar (`data.sessions`, #15); an instrument
with unknown hours gets no stale-feed check and no hole check.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Protocol

from swellchart.data.frame import Instrument
from swellchart.domain import InstrumentKind


class TradingHours(Protocol):
    def is_open(self, ts: datetime) -> bool: ...

    def trading_time_between(self, start: datetime, end: datetime) -> timedelta:
        """Time the market is open in [start, end); never negative."""
        ...


class AlwaysOpen:
    """Crypto, 24/7."""

    def is_open(self, ts: datetime) -> bool:
        return True

    def trading_time_between(self, start: datetime, end: datetime) -> timedelta:
        return max(end - start, timedelta(0))


ALWAYS_OPEN = AlwaysOpen()


def trading_hours_for(instrument: Instrument) -> TradingHours | None:
    """None means the hours are unknown: no stale check and no hole check.

    A profiled instrument's hours come from `SessionCalendar.hours_for`; None here keeps callers
    that have no calendar (FeedHealth's default, `repair_holes`) on the "unknown hours" path.
    """
    if instrument.session_profile_id is not None:
        return None
    if instrument.kind in (InstrumentKind.SPOT, InstrumentKind.PERP):
        return ALWAYS_OPEN
    return None
