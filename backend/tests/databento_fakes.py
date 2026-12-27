"""Fakes for the CME tests: DBN byte builders, a Databento client over in-memory frames, an
in-memory CME store and scenario builders. Nothing here touches the network."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import databento_dbn
import polars as pl

from swellchart.data.cme import CONTRACT_VENUE, ContractInfo, ContractRoll
from swellchart.data.cme_costs import CostGuard
from swellchart.data.cme_ingest import CmeIngest, ContractResolver
from swellchart.data.cme_store import SPENT_OUTCOMES, CostEntry, StoredContract
from swellchart.data.databento_client import (
    DEFINITION_SCHEMA,
    GLBX,
    OHLCV_SCHEMA,
    DatabentoError,
    DatabentoRequest,
    DatabentoUnavailable,
)
from swellchart.data.frame import Instrument
from swellchart.data.service import CandleService
from swellchart.domain import (
    CostOutcome,
    CostPurpose,
    DatabentoSchema,
    InstrumentKind,
)
from swellchart.settings import DataSettings
from tests.data_fakes import INSTRUMENTS, MemoryCandleStore, ins

# The stubs type the enums as plain strings, so the module is used untyped.
_dbn: Any = databento_dbn
Metadata, OHLCVMsg, InstrumentDefMsg = _dbn.Metadata, _dbn.OHLCVMsg, _dbn.InstrumentDefMsg
RType, Schema, SType = _dbn.RType, _dbn.Schema, _dbn.SType
InstrumentClass, SecurityUpdateAction = _dbn.InstrumentClass, _dbn.SecurityUpdateAction

# DBN builders ----------------------------------------------------------------------------------


def _ns(ts: datetime) -> int:
    return int(ts.timestamp()) * 1_000_000_000


def _mapping(symbol: str, target: str, first: datetime, last: datetime) -> SimpleNamespace:
    return SimpleNamespace(
        raw_symbol=symbol,
        intervals=[
            SimpleNamespace(
                start_date=first.date(), end_date=last.date() + timedelta(days=1), symbol=target
            )
        ],
    )


def dbn_ohlcv(
    symbol: str, rows: Sequence[tuple[datetime, int, float, float, float, float, int]]
) -> bytes:
    """An ohlcv-1m DBN stream; rows are (ts, instrument_id, o, h, l, c, volume)."""
    first = rows[0][0] if rows else datetime(2026, 12, 21, tzinfo=UTC)
    last = rows[-1][0] if rows else first
    iid = rows[0][1] if rows else 1
    meta = Metadata(
        dataset=GLBX,
        start=_ns(first),
        stype_in=SType.CONTINUOUS,
        stype_out=SType.INSTRUMENT_ID,
        schema=Schema.OHLCV_1M,
        symbols=[symbol],
        mappings=[_mapping(symbol, str(iid), first, last)],
        end=_ns(last) + 60_000_000_000,
    )
    body = b"".join(
        bytes(
            OHLCVMsg(
                int(RType.OHLCV_1M),
                1,
                iid_,
                _ns(ts),
                int(o * 1e9),
                int(h * 1e9),
                int(low * 1e9),
                int(c * 1e9),
                volume,
            )
        )
        for ts, iid_, o, h, low, c, volume in rows
    )
    return bytes(meta) + body


def dbn_definition(
    symbol: str,
    *,
    instrument_id: int,
    ts: datetime,
    raw_symbol: str,
    tick: float,
    multiplier: float,
    expiration: datetime,
    year: int,
    month: int,
) -> bytes:
    meta = Metadata(
        dataset=GLBX,
        start=_ns(ts),
        stype_in=SType.INSTRUMENT_ID,
        stype_out=SType.INSTRUMENT_ID,
        schema=Schema.DEFINITION,
        symbols=[symbol],
        mappings=[_mapping(symbol, symbol, ts, ts)],
        end=_ns(ts) + 60_000_000_000,
    )
    msg = InstrumentDefMsg(
        publisher_id=1,
        instrument_id=instrument_id,
        ts_event=_ns(ts),
        ts_recv=_ns(ts),
        min_price_increment=int(tick * 1e9),
        display_factor=10**9,
        raw_symbol=raw_symbol,
        asset=raw_symbol[:2],
        security_type="FUT",
        instrument_class=InstrumentClass.FUTURE,
        security_update_action=SecurityUpdateAction.ADD,
        expiration=_ns(expiration),
        unit_of_measure_qty=int(multiplier * 1e9),
        maturity_year=year,
        maturity_month=month,
    )
    return bytes(meta) + bytes(msg)


# Client fake -----------------------------------------------------------------------------------


class FakeDatabento:
    """`DatabentoClient` over in-memory frames. Estimates are the matching row count times
    `cost_per_row`, so they follow the data."""

    def __init__(
        self,
        bars: pl.DataFrame | None = None,
        definitions: pl.DataFrame | None = None,
        *,
        raw_symbols: dict[int, list[tuple[date, date, str]]] | None = None,
        available: datetime | None = None,
        cost_per_row: float = 0.001,
    ) -> None:
        self.bars = bars if bars is not None else pl.DataFrame(schema=OHLCV_SCHEMA)
        self.definitions = (
            definitions if definitions is not None else pl.DataFrame(schema=DEFINITION_SCHEMA)
        )
        self.raw_symbols = raw_symbols or {}
        self.available = available
        self.cost_per_row = cost_per_row
        # Every call, in order: "cost", "fetch", "end" or "resolve".
        self.requests: list[tuple[str, DatabentoRequest | None]] = []
        self.fail_after: int | None = None
        self.fetches = 0
        self.hidden_definitions: set[int] = set()
        self.cost_error: DatabentoError | None = None

    def kinds(self) -> list[str]:
        return [k for k, _ in self.requests]

    def fetched(self) -> list[DatabentoRequest]:
        return [r for k, r in self.requests if k == "fetch" and r is not None]

    def add_bars(self, more: pl.DataFrame) -> None:
        self.bars = pl.concat([self.bars, more.select(self.bars.columns)])

    def _matching(self, request: DatabentoRequest) -> pl.DataFrame:
        if request.schema is DatabentoSchema.OHLCV_1M:
            return self.bars.filter(
                pl.col("symbol").is_in(list(request.symbols))
                & (pl.col("ts_open") >= request.start)
                & (pl.col("ts_open") < request.end)
            ).sort("ts_open", "symbol")
        ids = [int(s) for s in request.symbols if int(s) not in self.hidden_definitions]
        out = self.definitions.filter(
            pl.col("instrument_id").is_in(ids)
            & (pl.col("ts_recv") >= request.start)
            & (pl.col("ts_recv") < request.end)
        ).sort("ts_recv")
        return out.with_columns(pl.col("instrument_id").cast(pl.String).alias("symbol"))

    def available_end(self, schema: DatabentoSchema) -> datetime:
        self.requests.append(("end", None))
        if self.available is not None:
            return self.available
        last = self.bars["ts_open"].max()
        assert isinstance(last, datetime)
        return last + timedelta(minutes=1)

    def estimate_cost(self, request: DatabentoRequest) -> float:
        self.requests.append(("cost", request))
        if self.cost_error is not None:
            raise self.cost_error
        return self._matching(request).height * self.cost_per_row

    def fetch(self, request: DatabentoRequest) -> pl.DataFrame:
        self.requests.append(("fetch", request))
        self.fetches += 1
        if self.fail_after is not None and self.fetches > self.fail_after:
            raise DatabentoUnavailable("fetch: Databento is down")
        return self._matching(request)

    def resolve_raw_symbols(
        self, instrument_ids: Sequence[int], start: date, end: date
    ) -> dict[int, list[tuple[date, date, str]]]:
        self.requests.append(("resolve", None))
        return {i: self.raw_symbols[i] for i in instrument_ids if i in self.raw_symbols}


# Frame builders --------------------------------------------------------------------------------


def cme_rows(
    symbol: str,
    start: datetime,
    n: int,
    *,
    iid: int,
    price: float = 100.0,
    step: float = 0.0,
    skip: Sequence[int] = (),
) -> pl.DataFrame:
    """One OHLCV row per minute from `start`, skipping the indexes in `skip`. Bar i opens at
    price + i * step and closes a quarter above it."""
    rows = []
    for i in range(n):
        if i in skip:
            continue
        o = price + i * step
        rows.append(
            {
                "ts_open": start + timedelta(minutes=i),
                "instrument_id": iid,
                "symbol": symbol,
                "o": o,
                "h": o + 0.5,
                "l": o - 0.25,
                "c": o + 0.25,
                "v": 10.0,
            }
        )
    return pl.DataFrame(rows, schema=OHLCV_SCHEMA)


def cme_definitions(
    rows: Sequence[tuple[int, str, str, datetime, int, int, float, float, datetime]],
) -> pl.DataFrame:
    """Rows (instrument_id, raw_symbol, class, expiration, year, month, tick, multiplier,
    ts_recv)."""
    return pl.DataFrame(
        [
            {
                "ts_recv": ts,
                "instrument_id": iid,
                "symbol": str(iid),
                "raw_symbol": raw,
                "instrument_class": cls,
                "expiration": exp,
                "maturity_year": year,
                "maturity_month": month,
                "min_price_increment": tick,
                "unit_of_measure_qty": mult,
            }
            for iid, raw, cls, exp, year, month, tick, mult, ts in rows
        ],
        schema=DEFINITION_SCHEMA,
    )


# Instruments -----------------------------------------------------------------------------------

CME_MBT = ins(
    6, "MBT@cme-continuous", InstrumentKind.CONTINUOUS, watched=False, tick=5, multiplier=0.1
)
CME_NQ = ins(7, "NQ@cme-continuous", InstrumentKind.CONTINUOUS, tick=0.25, multiplier=20)
CME_GC = ins(8, "GC@cme-continuous", InstrumentKind.CONTINUOUS, tick=0.1, multiplier=100)
CME_CL = ins(9, "CL@cme-continuous", InstrumentKind.CONTINUOUS, tick=0.01, multiplier=1000)
CME_ETH = ins(10, "ETH@cme-continuous", InstrumentKind.CONTINUOUS, tick=0.5, multiplier=50)
CME_MET = ins(
    11, "MET@cme-continuous", InstrumentKind.CONTINUOUS, watched=False, tick=0.5, multiplier=0.1
)
CME_EXTRA = [CME_MBT, CME_NQ, CME_GC, CME_CL, CME_ETH, CME_MET]


def cme_candles() -> MemoryCandleStore:
    return MemoryCandleStore([*INSTRUMENTS, *CME_EXTRA])


# The CME store ---------------------------------------------------------------------------------


class MemoryCmeStore:
    """`CmeStore` on dicts and lists, mirroring the SQL of `PostgresCmeStore`."""

    def __init__(self, candles: MemoryCandleStore) -> None:
        self._candles = candles
        self._contracts: dict[str, StoredContract] = {}
        self._parent: dict[str, int] = {}
        self._next_id = 1000
        self.roll_rows: dict[int, list[ContractRoll]] = {}
        self.fill_rows: dict[int, dict[datetime, tuple[int, str]]] = {}
        self.costs: list[dict[str, Any]] = []

    # contracts

    def contracts(self, continuous_id: int) -> list[StoredContract]:
        return [c for k, c in self._contracts.items() if self._parent[k] == continuous_id]

    def ensure_contract(self, continuous: Instrument, info: ContractInfo) -> Instrument:
        key = f"{info.contract_symbol}@{CONTRACT_VENUE}-future"
        tick = info.tick_size if info.tick_size and info.tick_size > 0 else continuous.tick_size
        mult = info.multiplier if info.multiplier and info.multiplier > 0 else continuous.multiplier
        old = self._contracts.get(key)
        if old is None:
            inst = Instrument(
                self._next_id,
                key,
                info.contract_symbol,
                CONTRACT_VENUE,
                InstrumentKind.FUTURE,
                tick,
                mult,
                None,
                False,
            )
            self._next_id += 1
            self._candles.add_instrument(inst)
        else:
            inst = Instrument(
                old.instrument.id, key, info.contract_symbol, CONTRACT_VENUE,
                InstrumentKind.FUTURE, tick, mult, None, False,
            )  # fmt: skip
            expiration = info.expiration or old.info.expiration
            info = ContractInfo(
                info.root, info.contract_symbol, info.raw_symbol, info.databento_id,
                expiration, info.tick_size, info.multiplier,
            )  # fmt: skip
        self._contracts[key] = StoredContract(inst, info)
        self._parent[key] = continuous.id
        return inst

    # rolls and fills

    def replace_rolls(
        self, continuous_id: int, first: datetime, last: datetime, rolls: Sequence[ContractRoll]
    ) -> None:
        keep = [r for r in self.roll_rows.get(continuous_id, []) if not first <= r.ts <= last]
        self.roll_rows[continuous_id] = sorted([*keep, *rolls], key=lambda r: r.ts)

    def rolls(self, continuous_id: int, start: datetime, end: datetime) -> list[ContractRoll]:
        return [r for r in self.roll_rows.get(continuous_id, []) if start <= r.ts < end]

    def add_fills(
        self, instrument_id: int, source_instrument_id: int, fills: Sequence[tuple[datetime, str]]
    ) -> int:
        rows = self.fill_rows.setdefault(instrument_id, {})
        new = 0
        for ts, contract in fills:
            if ts not in rows:
                rows[ts] = (source_instrument_id, contract)
                new += 1
        return new

    def clear_fills(self, instrument_id: int, minutes: Sequence[datetime]) -> None:
        rows = self.fill_rows.get(instrument_id, {})
        for ts in minutes:
            rows.pop(ts, None)

    def fills(self, instrument_id: int, start: datetime, end: datetime) -> list[datetime]:
        return sorted(t for t in self.fill_rows.get(instrument_id, {}) if start <= t < end)

    # costs

    def log_cost(self, entry: CostEntry) -> int:
        self.costs.append(
            {
                "id": len(self.costs) + 1,
                "purpose": entry.purpose,
                "outcome": entry.outcome,
                "request": entry.request,
                "estimated_usd": entry.estimated_usd,
                "budget_usd": entry.budget_usd,
                "at": entry.at,
                "records": None,
            }
        )
        return len(self.costs)

    def finish_cost(
        self, entry_id: int, outcome: CostOutcome, records: int | None, at: datetime
    ) -> None:
        row = self.costs[entry_id - 1]
        row["outcome"] = outcome
        row["records"] = records
        row["finished_at"] = at

    def cost_summary(self, since: datetime) -> dict[CostPurpose, float]:
        return {
            p: sum(
                c["estimated_usd"]
                for c in self.costs
                if c["purpose"] is p and c["at"] >= since and c["outcome"] in SPENT_OUTCOMES
            )
            for p in CostPurpose
        }

    def spent(self, purpose: CostPurpose, since: datetime) -> float:
        return self.cost_summary(since)[purpose]

    def outcomes(self) -> list[CostOutcome]:
        return [c["outcome"] for c in self.costs]


# Scenarios -------------------------------------------------------------------------------------

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
ES_START = datetime(2026, 12, 7, tzinfo=UTC)  # a Monday
ES_END = datetime(2026, 12, 16, tzinfo=UTC)
ESZ, ESH = 101, 102  # Databento ids of ESZ2026 and ESH2027
ES_ROLL = datetime(2026, 12, 11, tzinfo=UTC)


def es_definitions() -> pl.DataFrame:
    """Databento republishes definitions daily: one row per contract and day of the scenario."""
    z_exp = datetime(2026, 12, 18, 14, 30, tzinfo=UTC)
    h_exp = datetime(2027, 3, 19, 14, 30, tzinfo=UTC)
    days = [ES_START - timedelta(hours=2) + timedelta(days=d) for d in range(11)]
    return cme_definitions(
        [
            row
            for ts in days
            for row in (
                (ESZ, "ESZ6", "F", z_exp, 2026, 12, 0.25, 50.0, ts),
                (ESH, "ESH7", "F", h_exp, 2027, 3, 0.25, 50.0, ts),
            )
        ]
    )


def es_bars(
    start: datetime = ES_START, end: datetime = ES_END, roll_at: datetime = ES_ROLL
) -> pl.DataFrame:
    """ES.v.0 and ES.v.1 for every minute of [start, end): ESZ is v.0 before `roll_at` and v.1
    after it, ESH the other way round. ESZ trades at 6000 + i * 0.25, ESH 40 points higher."""
    n = int((end - start) / timedelta(minutes=1))
    out = []
    for contract, iid, offset in (("z", ESZ, 0.0), ("h", ESH, 40.0)):
        frame = pl.DataFrame({"i": range(n)}).with_columns(
            (pl.lit(start) + pl.duration(minutes=pl.col("i")))
            .dt.cast_time_unit("us")
            .alias("ts_open"),
            (6000.0 + pl.col("i") * 0.25 + offset).alias("o"),
        )
        front = (
            pl.col("ts_open") < pl.lit(roll_at)
            if contract == "z"
            else pl.col("ts_open") >= pl.lit(roll_at)
        )
        out.append(
            frame.with_columns(
                pl.lit(iid, dtype=pl.Int64).alias("instrument_id"),
                pl.when(front).then(pl.lit("ES.v.0")).otherwise(pl.lit("ES.v.1")).alias("symbol"),
                (pl.col("o") + 0.5).alias("h"),
                (pl.col("o") - 0.25).alias("l"),
                (pl.col("o") + 0.25).alias("c"),
                pl.lit(10.0).alias("v"),
            ).select(list(OHLCV_SCHEMA))
        )
    return pl.concat(out).cast(OHLCV_SCHEMA).sort("ts_open", "symbol")  # type: ignore[arg-type]


def es_client(**kwargs: Any) -> FakeDatabento:
    return FakeDatabento(es_bars(), es_definitions(), **kwargs)


@dataclass
class Rig:
    candles: MemoryCandleStore
    cme: MemoryCmeStore
    service: CandleService
    resolver: ContractResolver
    ingest: CmeIngest
    client: FakeDatabento

    def guard(
        self, budget: float = 1000.0, purpose: CostPurpose = CostPurpose.BACKFILL
    ) -> CostGuard:
        return CostGuard.for_run(
            self.client, self.cme, purpose=purpose, budget_usd=budget, clock=lambda: NOW
        )

    def by_key(self, key: str) -> Instrument:
        return next(i for i in self.candles.instruments() if i.key == key)


def rig(client: FakeDatabento, candles: MemoryCandleStore | None = None) -> Rig:
    candles = candles or cme_candles()
    cme = MemoryCmeStore(candles)
    service = CandleService(candles, DataSettings())
    resolver = ContractResolver(client, cme, candles)
    return Rig(candles, cme, service, resolver, CmeIngest(service, candles, cme, resolver), client)
