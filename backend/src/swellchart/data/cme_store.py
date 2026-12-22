"""The CME tables (futures_contract, contract_roll, candle_fill, databento_cost) on Postgres.

Candles go through `CandleService` and the candle store; this store holds what surrounds them.
It never imports `databento`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from psycopg_pool import ConnectionPool

from swellchart.data.cme import CONTRACT_VENUE, ContractInfo, ContractRoll
from swellchart.data.databento_client import DatabentoRequest
from swellchart.data.frame import Instrument
from swellchart.db import exact_connection, get_pool
from swellchart.domain import CostOutcome, CostPurpose, InstrumentKind

SPENT_OUTCOMES = (CostOutcome.PENDING, CostOutcome.FETCHED, CostOutcome.FAILED)


@dataclass(frozen=True, slots=True)
class CostEntry:
    purpose: CostPurpose
    outcome: CostOutcome
    request: DatabentoRequest
    estimated_usd: float
    budget_usd: float | None
    at: datetime


class CostLog(Protocol):
    def log_cost(self, entry: CostEntry) -> int:
        """Returns the row's id."""
        ...

    def finish_cost(
        self, entry_id: int, outcome: CostOutcome, records: int | None, at: datetime
    ) -> None: ...

    def spent(self, purpose: CostPurpose, since: datetime) -> float:
        """The estimates of the pending, fetched and failed requests of `purpose` since `since`."""
        ...

    def cost_summary(self, since: datetime) -> dict[CostPurpose, float]:
        """`spent` for every purpose."""
        ...


@dataclass(frozen=True, slots=True)
class StoredContract:
    instrument: Instrument
    info: ContractInfo


class CmeStore(CostLog, Protocol):
    def contracts(self, continuous_id: int) -> list[StoredContract]: ...

    def ensure_contract(self, continuous: Instrument, info: ContractInfo) -> Instrument:
        """The contract's instrument (kind future, not watched) and its futures_contract row."""
        ...

    def replace_rolls(
        self, continuous_id: int, first: datetime, last: datetime, rolls: Sequence[ContractRoll]
    ) -> None:
        """Replace the rows with first <= ts <= last, in one transaction."""
        ...

    def rolls(self, continuous_id: int, start: datetime, end: datetime) -> list[ContractRoll]:
        """start <= ts < end, oldest first."""
        ...

    def add_fills(
        self, instrument_id: int, source_instrument_id: int, fills: Sequence[tuple[datetime, str]]
    ) -> int:
        """(ts_open, source_contract) rows; existing ones stay. Returns how many are new."""
        ...

    def clear_fills(self, instrument_id: int, minutes: Sequence[datetime]) -> None: ...

    def fills(self, instrument_id: int, start: datetime, end: datetime) -> list[datetime]:
        """start <= ts_open < end, oldest first."""
        ...


def _instrument(row: Sequence[Any]) -> Instrument:
    return Instrument(
        row[0], row[1], row[2], row[3], InstrumentKind(row[4]), row[5], row[6], row[7], row[8]
    )


class PostgresCmeStore:
    """`CmeStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    # Contracts -----------------------------------------------------------------------------

    def contracts(self, continuous_id: int) -> list[StoredContract]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select i.id, i.key, i.symbol, i.venue, i.kind, i.tick_size, i.multiplier, "
                "i.session_profile_id, i.watched, c.symbol, f.contract_symbol, f.raw_symbol, "
                "f.databento_id, f.expiration "
                "from futures_contract f join instrument i on i.id = f.instrument_id "
                "join instrument c on c.id = f.continuous_id "
                "where f.continuous_id = %s order by f.contract_symbol",
                [continuous_id],
            ).fetchall()
        return [
            StoredContract(
                _instrument(r[:9]),
                ContractInfo(r[9], r[10], r[11], r[12], r[13], r[5], r[6]),
            )
            for r in rows
        ]

    def ensure_contract(self, continuous: Instrument, info: ContractInfo) -> Instrument:
        tick = info.tick_size if info.tick_size and info.tick_size > 0 else continuous.tick_size
        multiplier = (
            info.multiplier if info.multiplier and info.multiplier > 0 else continuous.multiplier
        )
        with exact_connection(self._pool()) as conn, conn.transaction():
            row = conn.execute(
                "insert into instrument (symbol, venue, kind, tick_size, multiplier, watched) "
                "values (%s, %s, 'future', %s, %s, false) "
                "on conflict (symbol, venue, kind) do update "
                "set tick_size = excluded.tick_size, multiplier = excluded.multiplier "
                "returning id, key, symbol, venue, kind, tick_size, multiplier, "
                "session_profile_id, watched",
                [info.contract_symbol, CONTRACT_VENUE, tick, multiplier],
            ).fetchone()
            if row is None:
                raise RuntimeError("instrument upsert returned no row")
            instrument = _instrument(row)
            conn.execute(
                "insert into futures_contract (instrument_id, continuous_id, contract_symbol, "
                "raw_symbol, databento_id, expiration) values (%s, %s, %s, %s, %s, %s) "
                "on conflict (instrument_id) do update set raw_symbol = excluded.raw_symbol, "
                "databento_id = excluded.databento_id, "
                "expiration = coalesce(excluded.expiration, futures_contract.expiration)",
                [
                    instrument.id,
                    continuous.id,
                    info.contract_symbol,
                    info.raw_symbol,
                    info.databento_id,
                    info.expiration,
                ],
            )
        return instrument

    # Rolls and fills -----------------------------------------------------------------------

    def replace_rolls(
        self, continuous_id: int, first: datetime, last: datetime, rolls: Sequence[ContractRoll]
    ) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute(
                "delete from contract_roll where continuous_id = %s and ts >= %s and ts <= %s",
                [continuous_id, first, last],
            )
            with conn.cursor() as cur:
                cur.executemany(
                    "insert into contract_roll (continuous_id, ts, from_contract, to_contract, "
                    "last_price_from, first_price_to) values (%s, %s, %s, %s, %s, %s)",
                    [
                        (
                            continuous_id,
                            r.ts,
                            r.from_contract,
                            r.to_contract,
                            r.last_price_from,
                            r.first_price_to,
                        )
                        for r in rolls
                    ],
                )

    def rolls(self, continuous_id: int, start: datetime, end: datetime) -> list[ContractRoll]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select ts, from_contract, to_contract, last_price_from, first_price_to "
                "from contract_roll where continuous_id = %s and ts >= %s and ts < %s order by ts",
                [continuous_id, start, end],
            ).fetchall()
        return [ContractRoll(*r) for r in rows]

    def add_fills(
        self, instrument_id: int, source_instrument_id: int, fills: Sequence[tuple[datetime, str]]
    ) -> int:
        if not fills:
            return 0
        with exact_connection(self._pool()) as conn, conn.transaction():
            rows = conn.execute(
                "insert into candle_fill (instrument_id, ts_open, source_instrument_id, "
                "source_contract) select %s, t.ts, %s, t.c "
                "from unnest(%s::timestamptz[], %s::text[]) as t(ts, c) "
                "on conflict do nothing returning 1",
                [
                    instrument_id,
                    source_instrument_id,
                    [ts for ts, _ in fills],
                    [c for _, c in fills],
                ],
            ).fetchall()
        return len(rows)

    def clear_fills(self, instrument_id: int, minutes: Sequence[datetime]) -> None:
        if minutes:
            with exact_connection(self._pool()) as conn:
                conn.execute(
                    "delete from candle_fill where instrument_id = %s and ts_open = any(%s)",
                    [instrument_id, list(minutes)],
                )

    def fills(self, instrument_id: int, start: datetime, end: datetime) -> list[datetime]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select ts_open from candle_fill where instrument_id = %s "
                "and ts_open >= %s and ts_open < %s order by ts_open",
                [instrument_id, start, end],
            ).fetchall()
        return [r[0] for r in rows]

    # Costs ---------------------------------------------------------------------------------

    def log_cost(self, entry: CostEntry) -> int:
        r = entry.request
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "insert into databento_cost (requested_at, purpose, outcome, dataset, "
                "data_schema, stype_in, symbols, start_at, end_at, estimated_usd, budget_usd) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
                [
                    entry.at,
                    entry.purpose.value,
                    entry.outcome.value,
                    r.dataset,
                    r.schema.value,
                    r.stype_in.value,
                    list(r.symbols),
                    r.start,
                    r.end,
                    entry.estimated_usd,
                    entry.budget_usd,
                ],
            ).fetchone()
        if row is None:
            raise RuntimeError("databento_cost insert returned no row")
        return int(row[0])

    def finish_cost(
        self, entry_id: int, outcome: CostOutcome, records: int | None, at: datetime
    ) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "update databento_cost set outcome = %s, records = %s, finished_at = %s "
                "where id = %s",
                [outcome.value, records, at, entry_id],
            )

    def cost_summary(self, since: datetime) -> dict[CostPurpose, float]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select purpose, coalesce(sum(estimated_usd), 0) from databento_cost "
                "where requested_at >= %s and outcome = any(%s) group by purpose",
                [since, [o.value for o in SPENT_OUTCOMES]],
            ).fetchall()
        found = {CostPurpose(r[0]): float(r[1]) for r in rows}
        return {p: found.get(p, 0.0) for p in CostPurpose}

    def spent(self, purpose: CostPurpose, since: datetime) -> float:
        return self.cost_summary(since)[purpose]
