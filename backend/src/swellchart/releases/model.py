"""The US release calendar (#113): what a release is and how a schedule page can fail. Context
beside the analysis, never a signal."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from swellchart.domain import ContextSourceError, ReleaseEvent

NAMES: dict[ReleaseEvent, str] = {
    ReleaseEvent.FOMC_STATEMENT: "Fed statement",
    ReleaseEvent.CPI: "CPI",
    ReleaseEvent.JOBS_REPORT: "US jobs report",
}


@dataclass(frozen=True, slots=True, order=True)
class Release:
    ts: datetime  # UTC
    event: ReleaseEvent


@dataclass(frozen=True, slots=True)
class SourceState:
    """What happened when a schedule page was last asked for."""

    event: ReleaseEvent
    tried_at: datetime
    read_at: datetime | None
    error: ContextSourceError | None
    by_hand: bool = False  # the dates were last read from a saved page


@dataclass(frozen=True, slots=True)
class BriefReleases:
    """What the daily brief says about releases."""

    coming: tuple[Release, ...] = ()
    missing: tuple[ReleaseEvent, ...] = ()  # no future release is stored


class CalendarError(Exception):
    def __init__(self, kind: ContextSourceError, detail: str) -> None:
        super().__init__(f"{kind.value}: {detail}")
        self.kind = kind
        self.detail = detail


class RemovalsRefusedError(CalendarError):
    """A read that would remove, in total or in any one year, at least two more future dates than
    it adds: more likely a changed or cut page than that many cancelled releases. Nothing of it was
    stored."""

    def __init__(self, added: tuple[Release, ...], removed: tuple[Release, ...]) -> None:
        dates = ", ".join(r.ts.isoformat() for r in removed)
        super().__init__(
            ContextSourceError.CHANGED,
            f"it would remove {len(removed)} dates and add {len(added)}: {dates}",
        )
        self.added = added
        self.removed = removed
