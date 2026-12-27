"""The total crypto market cap (#142): /market-cap, the same answer for every member. Samples of a
source, not traded prices, and never a signal."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from psycopg.errors import UndefinedTable
from pydantic import AwareDatetime, BaseModel

from swellchart.api.auth import UserDep
from swellchart.api.gaps import AnalysisStoreDep, NowDep
from swellchart.domain import MarketCapSource, Timeframe
from swellchart.market_cap.checks import Reason, Standing, State, standing
from swellchart.market_cap.left_out import LeftOut
from swellchart.market_cap.model import SOURCE_NAMES, Period
from swellchart.market_cap.store import MarketCapStore, get_market_cap_store
from swellchart.settings import AnalysisSettings

router = APIRouter(tags=["market cap"])

MarketCapStoreDep = Annotated[MarketCapStore, Depends(get_market_cap_store)]


def get_left_out(request: Request) -> LeftOut:
    """The app's one memory of the faulty samples (`create_app`)."""
    return request.app.state.market_cap_left_out  # type: ignore[no-any-return]


LeftOutDep = Annotated[LeftOut, Depends(get_left_out)]

DEFAULT_LIMIT = 1000
MAX_LIMIT = 5000


class PeriodOut(BaseModel):
    ts: datetime  # the period's start
    total_usd: float  # the last sample
    low_usd: float  # the lowest and highest sample: not a traded low and high
    high_usd: float
    samples: int
    btc_percent: float | None  # Bitcoin's share of the total in the last sample, 0 to 100
    eth_percent: float | None  # a share is null when the source does not know it
    last_ts: datetime  # when the last sample is from


class MarketCapOut(BaseModel):
    as_of: datetime
    tf: Timeframe
    source: str
    source_name: str  # the credit line the source asks for, with its link
    source_url: str
    state: State
    reason: Reason | None
    not_updating_since: datetime | None
    # Set when the newest stored samples are faulty and left out: the last shown one's time.
    shown_until: datetime | None
    collected_since: datetime | None  # the oldest sample of the source
    read_at: datetime | None  # the last time the source could be read
    periods: list[PeriodOut]  # oldest first; a period without a sample is left out
    has_more: bool  # older periods were left out by `limit`


@router.get("/market-cap")
def market_cap(
    _: UserDep,
    store: MarketCapStoreDep,
    settings: AnalysisStoreDep,
    now: NowDep,
    left_out: LeftOutDep,
    tf: Literal["15m", "1h", "4h", "1d", "1w"],
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    source: Literal["coinmarketcap", "coinlore"] = "coinmarketcap",
) -> MarketCapOut:
    """The latest `limit` periods with start <= their start < end of one source's series. Page back
    by passing the first one as `end`. Faulty samples of the source are left out
    (`checks.faulty`)."""
    if start is not None and end is not None and start >= end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "start must be before end")
    enabled = AnalysisSettings.from_overrides(settings.load_overrides()).context.market_cap_enabled
    series = MarketCapSource(source)
    name, url = SOURCE_NAMES[series]
    periods: list[Period] = []
    collected_since = read_at = shown_until = None
    try:
        state = store.state(series)
        last = store.last(series)
        collected_since = store.first_ts(series)
        out = left_out.times(store, series, now)
        periods = store.periods(
            series,
            Timeframe(tf),
            start=start,
            end=end,
            limit=limit + 1,
            without=out,
        )
    except UndefinedTable:  # deployed before its migration
        stands = Standing("unavailable")
    else:
        read_at = None if state is None else state.read_at
        last_ts = None if last is None else last.ts
        stands = standing(state, last_ts, now) if enabled else Standing("off", since=last_ts)
        if end is None and last_ts in out and periods:
            shown_until = periods[-1].last_ts
            if stands.state == "ok":
                stands = Standing("newest_left_out")
    return MarketCapOut(
        as_of=now,
        tf=Timeframe(tf),
        source=series.value,
        source_name=name,
        source_url=url,
        state=stands.state,
        reason=stands.reason,
        not_updating_since=stands.since,
        shown_until=shown_until,
        collected_since=collected_since,
        read_at=read_at,
        periods=[PeriodOut.model_validate(p, from_attributes=True) for p in periods[-limit:]],
        has_more=len(periods) > limit,
    )
