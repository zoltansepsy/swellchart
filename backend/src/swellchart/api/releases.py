"""The US release calendar (#113): /releases, the same answer for every member. Context beside the
analysis, never a signal."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from swellchart.api.auth import UserDep
from swellchart.api.gaps import AnalysisStoreDep, NowDep
from swellchart.domain import ReleaseEvent
from swellchart.releases.rules import OutOfDate, out_of_date
from swellchart.releases.store import ReleaseStore, get_release_store
from swellchart.settings import AnalysisSettings

router = APIRouter(tags=["releases"])

ReleaseStoreDep = Annotated[ReleaseStore, Depends(get_release_store)]

# Past releases shown on the chart reach this far back.
HISTORY = timedelta(days=400)


class ReleaseOut(BaseModel):
    event: ReleaseEvent
    ts: datetime


class ReleaseSourceOut(BaseModel):
    event: ReleaseEvent
    read_at: datetime | None
    out_of_date: OutOfDate | None


class ReleasesOut(BaseModel):
    as_of: datetime  # the server's time: the app counts from it
    releases: list[ReleaseOut]  # oldest first: the last 400 days and everything ahead
    warn_before_minutes: int
    warn_after_minutes: int
    sources: list[ReleaseSourceOut]  # always all three events


@router.get("/releases")
def list_releases(
    _: UserDep, store: ReleaseStoreDep, settings: AnalysisStoreDep, now: NowDep
) -> ReleasesOut:
    context = AnalysisSettings.from_overrides(settings.load_overrides()).context
    releases = store.releases(now - HISTORY)
    states = store.sources()
    max_age = timedelta(days=context.calendar_max_age_days)
    sources = []
    for event in ReleaseEvent:
        state = states.get(event)
        sources.append(
            ReleaseSourceOut(
                event=event,
                read_at=None if state is None else state.read_at,
                out_of_date=out_of_date(event, releases, state, now, max_age),
            )
        )
    return ReleasesOut(
        as_of=now,
        releases=[ReleaseOut(event=r.event, ts=r.ts) for r in releases],
        warn_before_minutes=context.warn_before_minutes,
        warn_after_minutes=context.warn_after_minutes,
        sources=sources,
    )
