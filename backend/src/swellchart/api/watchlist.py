"""Followed instruments (personal) and watched instruments (admin) (spec: Users and access)."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from swellchart.api.auth import AdminDep, UserDep
from swellchart.data.frame import Instrument
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.db import (
    AnalysisSettingsStore,
    WatchlistStore,
    get_analysis_settings_store,
    get_watchlist_store,
)
from swellchart.domain import InstrumentKind
from swellchart.settings import AnalysisSettings

router = APIRouter(tags=["instruments"])

MarketReaderDep = Annotated[MarketReader, Depends(get_market_reader)]
WatchlistStoreDep = Annotated[WatchlistStore, Depends(get_watchlist_store)]
AnalysisStoreDep = Annotated[AnalysisSettingsStore, Depends(get_analysis_settings_store)]

MAX_FOLLOWED = 200


class WatchlistIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instruments: list[Annotated[str, StringConstraints(max_length=100)]] = Field(
        max_length=MAX_FOLLOWED
    )


class WatchlistOut(BaseModel):
    instruments: list[str]  # keys of the watched instruments the user follows, in id order


class WatchedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    watched: bool


class AdminInstrumentOut(BaseModel):
    key: str
    symbol: str
    venue: str
    kind: InstrumentKind
    tick_size: float
    multiplier: float
    watched: bool
    required_by: list[str]  # analysis settings naming it, e.g. ["data.plan_instrument"]


# The analysis settings that name an instrument which must stay watched. One list serves both
# rules: such an instrument cannot be unwatched, and such a setting cannot name an unwatched one.
REQUIRED_WATCHED = {
    "data.wave_series_btc": "the BTC wave series",
    "data.plan_instrument": "the plan instrument",
}


def setting_value(settings: AnalysisSettings, path: str) -> Any:
    """The value of "section.key" in the analysis settings."""
    section, key = path.split(".")
    return getattr(getattr(settings, section), key)


def _required_by(key: str, settings: AnalysisSettings) -> list[str]:
    return [path for path in REQUIRED_WATCHED if setting_value(settings, path) == key]


def _followed_keys(user_id: UUID, reader: MarketReader, store: WatchlistStore) -> WatchlistOut:
    by_id = {i.id: i for i in reader.instruments() if i.watched}
    ids = store.followed(user_id)
    return WatchlistOut(instruments=[by_id[i].key for i in ids if i in by_id])


def _admin_out(i: Instrument, settings: AnalysisSettings) -> AdminInstrumentOut:
    return AdminInstrumentOut(
        key=i.key,
        symbol=i.symbol,
        venue=i.venue,
        kind=i.kind,
        tick_size=i.tick_size,
        multiplier=i.multiplier,
        watched=i.watched,
        required_by=_required_by(i.key, settings),
    )


@router.get("/watchlist")
def read_watchlist(
    member: UserDep, reader: MarketReaderDep, store: WatchlistStoreDep
) -> WatchlistOut:
    """The watched instruments the signed-in user follows."""
    return _followed_keys(member.user_id, reader, store)


@router.put("/watchlist")
def update_watchlist(
    member: UserDep, body: WatchlistIn, reader: MarketReaderDep, store: WatchlistStoreDep
) -> WatchlistOut:
    """Follow exactly these instruments. Only watched instruments can be followed."""
    keys = list(dict.fromkeys(body.instruments))
    watched = {i.key: i for i in reader.instruments() if i.watched}
    unknown = [k for k in keys if k not in watched]
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            {"code": "not_watched", "message": f"Not a watched instrument: {', '.join(unknown)}"},
        )
    store.set_followed(member.user_id, [watched[k].id for k in keys])
    return _followed_keys(member.user_id, reader, store)


@router.get("/admin/instruments")
def list_all_instruments(
    _: AdminDep, reader: MarketReaderDep, analysis: AnalysisStoreDep
) -> list[AdminInstrumentOut]:
    settings = AnalysisSettings.from_overrides(analysis.load_overrides())
    return [_admin_out(i, settings) for i in reader.instruments()]


@router.put("/admin/instruments/{key}")
def set_instrument_watched(
    _: AdminDep,
    key: str,
    body: WatchedIn,
    reader: MarketReaderDep,
    store: WatchlistStoreDep,
    analysis: AnalysisStoreDep,
) -> AdminInstrumentOut:
    """Watch or unwatch an instrument. One an analysis setting names cannot be unwatched."""
    found = next((i for i in reader.instruments() if i.key == key), None)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown instrument")
    settings = AnalysisSettings.from_overrides(analysis.load_overrides())
    required = _required_by(key, settings)
    if not body.watched and required:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{key} is {REQUIRED_WATCHED[required[0]]} ({required[0]}) in the analysis settings: "
            "change that first",
        )
    store.set_watched(found.id, body.watched)
    updated = next(i for i in reader.instruments() if i.id == found.id)
    return _admin_out(updated, settings)
