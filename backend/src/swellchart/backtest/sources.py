"""The stored history a replay reads: bars, 1m months, the gap ledger, funding and risk tiers.

Every call takes its own pooled connection and finishes before the next one. The 1m history reader
(#11) is used only here, never inside a transaction.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

import polars as pl
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from swellchart.data.archive_store import ArchiveStore, PostgresArchiveStore
from swellchart.data.exchanges import FundingRate
from swellchart.data.frame import Instrument
from swellchart.data.history import OneMinuteHistory
from swellchart.data.hours import TradingHours, trading_hours_for
from swellchart.data.perps import PerpStore, PostgresPerpStore
from swellchart.data.session_store import load_session_calendar
from swellchart.data.storage import supabase_storage_from_env
from swellchart.data.store import MarketReader, PostgresCandleStore
from swellchart.db import exact_connection, get_pool
from swellchart.domain import GapKind, GapTier, Timeframe
from swellchart.env import get_env
from swellchart.planner.exchange import RiskTier
from swellchart.waves.refs import RawGap

_ALL_BARS = 2**31 - 1


class GapSource(Protocol):
    def raw_gaps(
        self,
        wave_id: int,
        cme_ids: Sequence[int],
        fvg_tfs: Sequence[Timeframe],
        start: datetime,
        end: datetime,
    ) -> list[RawGap]:
        """Every gap the live nest reader could return for an as_of in [start, end)."""
        ...


class PostgresGapSource:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def raw_gaps(
        self,
        wave_id: int,
        cme_ids: Sequence[int],
        fvg_tfs: Sequence[Timeframe],
        start: datetime,
        end: datetime,
    ) -> list[RawGap]:
        # The live nest reader's predicate (waves.nest_store), widened from one as_of to a range.
        params = {
            "start": start,
            "end": end,
            "cme": list(cme_ids),
            "wave": wave_id,
            "fvg_tfs": [t.value for t in fvg_tfs],
        }
        with (
            exact_connection(self._given or get_pool()) as conn,
            conn.cursor(row_factory=dict_row) as cur,
        ):
            cur.execute(
                "select id, instrument_id, kind, tier, tf, formed_at, filled_at, fill_target, "
                "zone_low, zone_high from gap "
                "where source = 'computed' and formed_at < %(end)s "
                "and ((filled_at is not null and filled_at > %(start)s) "
                "     or (filled_at is null and status <> 'filled')) "
                "and ((instrument_id = any(%(cme)s) and kind in ('cme_session', 'maintenance') "
                "      and tier = 'primary') "
                "     or (instrument_id = %(wave)s and kind = 'fvg' and tf = any(%(fvg_tfs)s))) "
                "order by id",
                params,
            )
            rows = cur.fetchall()
        return [
            RawGap(
                r["id"],
                r["instrument_id"],
                GapKind(r["kind"]),
                GapTier(r["tier"]),
                Timeframe(r["tf"]) if r["tf"] is not None else None,
                r["formed_at"],
                r["filled_at"],
                r["fill_target"],
                r["zone_low"],
                r["zone_high"],
            )
            for r in rows
        ]


def _calendar_hours(instrument: Instrument) -> TradingHours | None:
    if instrument.session_profile_id is None:
        return trading_hours_for(instrument)
    return load_session_calendar().hours_for(instrument)


@dataclass
class ReplaySources:
    market: MarketReader  # instruments; bars of 15m and above
    archive: ArchiveStore  # first 1m minute per instrument
    history: OneMinuteHistory  # 1m bars from Postgres and the Parquet archive (#11)
    gaps: GapSource
    perps: PerpStore  # funding history, risk tiers
    hours: Callable[[Instrument], TradingHours | None] = trading_hours_for

    @classmethod
    def from_env(cls) -> ReplaySources:
        archive = PostgresArchiveStore()
        return cls(
            PostgresCandleStore(),
            archive,
            # A one-month cache: the replay keeps its own few months.
            OneMinuteHistory(archive, supabase_storage_from_env(get_env()), cached_months=1),
            PostgresGapSource(),
            PostgresPerpStore(),
            _calendar_hours,
        )

    def instruments(self) -> list[Instrument]:
        return self.market.instruments()

    def bars(self, instrument: Instrument, tf: Timeframe, end: datetime) -> pl.DataFrame:
        """Every stored bar with ts_open < end, oldest first."""
        return self.market.read_candles(
            instrument.id, tf, start=None, end=end, limit=_ALL_BARS
        ).reverse()

    def minute_months(
        self, instrument: Instrument, start: datetime, end: datetime
    ) -> Iterator[pl.DataFrame]:
        return self.history.iter_months(instrument, start, end)

    def first_minute(self, instrument: Instrument) -> datetime | None:
        """The oldest 1m bar anywhere, archive or Postgres; None when there is none."""
        archived = self.archive.archived(instrument.id)
        found = [t for t in (self.archive.first_minute(instrument.id),) if t is not None]
        if archived:
            found.append(min(m.first_ts for m in archived))
        return min(found) if found else None

    def last_minute(self, instrument: Instrument) -> datetime | None:
        """The close of the newest 1m bar anywhere; None when there is none."""
        latest = self.market.latest_bar(instrument.id, Timeframe.M1)
        found = [latest.ts_open] if latest is not None else []
        found += [m.last_ts for m in self.archive.archived(instrument.id)]
        return max(found) + timedelta(minutes=1) if found else None

    def funding(self, perp: Instrument, start: datetime, end: datetime) -> list[FundingRate]:
        return self.perps.funding_history(perp.id, start, end)

    def risk_tiers(self, perp: Instrument) -> tuple[RiskTier, ...]:
        return self.perps.risk_tiers(perp.id)
