"""Storing CME windows (spec: Data layer › Sources, CME rows): one request for a time window
fills the continuous series, each contract's own series, the rolls and the MBT fill-ins.

`ContractResolver` turns Databento instrument ids into contract instruments, `CmeIngest.window`
stores one window and `CmeBackfill` walks a range week by week, resumably, on #9's progress table.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import polars as pl

from swellchart.data.backfill import ProgressStore, merged_progress, resume_point
from swellchart.data.cme import (
    MONTH_CODES,
    CmeProduct,
    ContractInfo,
    ContractRoll,
    DefinitionIssue,
    check_definition,
    contract_from_raw,
    contract_symbol,
    detect_rolls,
    mbt_fill_in,
)
from swellchart.data.cme_costs import CostGuard
from swellchart.data.cme_store import CmeStore, StoredContract
from swellchart.data.databento_client import DatabentoClient, DatabentoError, DatabentoRequest
from swellchart.data.frame import CANDLE_COLUMNS, Candle, Instrument, conform
from swellchart.data.service import CandleService, IngestResult
from swellchart.data.store import MarketReader
from swellchart.data.timeframes import bucket_start
from swellchart.domain import DatabentoSchema, DatabentoSType, Timeframe

log = logging.getLogger(__name__)

_MINUTE = timedelta(minutes=1)
_DAY = timedelta(days=1)
_BARS = ("ts_open", "o", "h", "l", "c", "v")


def _floor_day(ts: datetime) -> datetime:
    return datetime(ts.year, ts.month, ts.day, tzinfo=UTC)


class ContractResolver:
    """Databento instrument ids -> contract instruments; creates each contract once.

    Single-threaded: the worker polls every product in one job, and the CLI runs one thing at a
    time."""

    def __init__(self, client: DatabentoClient, store: CmeStore, reader: MarketReader) -> None:
        self._store = store
        self._reader = reader
        self._known: dict[str, list[StoredContract]] = {}
        self._no_definition: set[tuple[str, int]] = set()
        self._issues: dict[str, list[DefinitionIssue]] = {}
        self._client = client  # symbology is free and not logged

    def issues(self) -> list[DefinitionIssue]:
        """Every definition mismatch found so far (for `swellchart-data cme check`)."""
        return [i for issues in self._issues.values() for i in issues]

    def contracts(self, product: CmeProduct) -> list[StoredContract]:
        """The contracts of `product` known so far."""
        return list(self._load(product, self._continuous(product)))

    def _continuous(self, product: CmeProduct) -> Instrument:
        for inst in self._reader.instruments():
            if inst.key == product.key:
                return inst
        raise LookupError(f"{product.key} is not in the database: run the migrations")

    def _load(self, product: CmeProduct, continuous: Instrument) -> list[StoredContract]:
        if product.root not in self._known:
            self._known[product.root] = self._store.contracts(continuous.id)
        return self._known[product.root]

    @staticmethod
    def _match(
        known: list[StoredContract], databento_id: int, ts: datetime
    ) -> StoredContract | None:
        """A stored contract fits an id seen at `ts` only until a day after its expiration: CME may
        reuse ids. Contracts without an expiration never match."""
        fits = [
            c
            for c in known
            if c.info.databento_id == databento_id
            and c.info.expiration is not None
            and ts < c.info.expiration + _DAY
        ]
        return min(fits, key=lambda c: c.info.expiration or ts, default=None)

    def resolve(
        self, product: CmeProduct, seen: Mapping[int, datetime], end: datetime, guard: CostGuard
    ) -> dict[int, Instrument]:
        """`seen` maps Databento instrument ids to their earliest `ts_open` in the window."""
        continuous = self._continuous(product)
        known = self._load(product, continuous)
        out: dict[int, Instrument] = {}
        unknown: dict[int, datetime] = {}
        for databento_id, ts in seen.items():
            match = self._match(known, databento_id, ts)
            if match is None:
                unknown[databento_id] = ts
            else:
                out[databento_id] = match.instrument
        if not unknown:
            return out
        found = self._from_definitions(product, continuous, unknown, end, guard)
        missing = {i: ts for i, ts in unknown.items() if i not in found}
        if missing:
            found.update(self._from_symbology(product, missing))
        missing = {i: ts for i, ts in unknown.items() if i not in found}
        if missing:
            raise DatabentoError(f"{product.key}: no contract for Databento ids {sorted(missing)}")
        for databento_id, info in found.items():
            instrument = self._store.ensure_contract(continuous, info)
            known[:] = [c for c in known if c.instrument.id != instrument.id]
            known.append(StoredContract(instrument, info))
            out[databento_id] = instrument
        return out

    def _from_definitions(
        self,
        product: CmeProduct,
        continuous: Instrument,
        unknown: Mapping[int, datetime],
        end: datetime,
        guard: CostGuard,
    ) -> dict[int, ContractInfo]:
        ids = sorted(i for i in unknown if (product.root, i) not in self._no_definition)
        if not ids:
            return {}
        start = _floor_day(min(unknown[i] for i in ids)) - _DAY
        frame = guard.fetch(
            DatabentoRequest(
                DatabentoSchema.DEFINITION,
                tuple(str(i) for i in ids),
                DatabentoSType.INSTRUMENT_ID,
                start,
                max(end, start + _DAY),
            )
        )
        out: dict[int, ContractInfo] = {}
        if not frame.is_empty():
            newest = frame.sort("ts_recv").group_by("instrument_id", maintain_order=True).last()
            for row in newest.iter_rows(named=True):
                databento_id = int(row["instrument_id"])
                if databento_id not in unknown:
                    continue
                if row["instrument_class"] != "F":
                    raise DatabentoError(
                        f"{product.key}: Databento id {databento_id} is not a future "
                        f"(class {row['instrument_class']!r})"
                    )
                raw = str(row["raw_symbol"])
                year, month = row["maturity_year"], row["maturity_month"]
                if not year or not month:
                    year, month = contract_from_raw(product.root, raw, unknown[databento_id].date())
                info = ContractInfo(
                    product.root,
                    contract_symbol(product.root, int(year), int(month)),
                    raw,
                    databento_id,
                    row["expiration"],
                    row["min_price_increment"],
                    row["unit_of_measure_qty"],
                )
                self._check(continuous, info)
                out[databento_id] = info
        for i in ids:
            if i not in out:
                self._no_definition.add((product.root, i))
        return out

    def _from_symbology(
        self, product: CmeProduct, missing: Mapping[int, datetime]
    ) -> dict[int, ContractInfo]:
        resolved = self._client.resolve_raw_symbols(
            sorted(missing),
            min(missing.values()).date(),
            max(missing.values()).date() + _DAY,
        )
        out: dict[int, ContractInfo] = {}
        for databento_id, ts in missing.items():
            day: date = ts.date()
            raw = next((s for d0, d1, s in resolved.get(databento_id, []) if d0 <= day < d1), None)
            if raw is None:
                continue
            year, month = contract_from_raw(product.root, raw, day)
            log.warning(
                "%s: Databento id %d has no definition; contract %s from its symbol %s, "
                "tick size and multiplier not checked",
                product.key,
                databento_id,
                contract_symbol(product.root, year, month),
                raw,
            )
            out[databento_id] = ContractInfo(
                product.root,
                contract_symbol(product.root, year, month),
                raw,
                databento_id,
                None,
                None,
                None,
            )
        return out

    def _check(self, continuous: Instrument, info: ContractInfo) -> None:
        issues = check_definition(continuous, info)
        if not issues or info.contract_symbol in self._issues:
            return
        self._issues[info.contract_symbol] = issues
        for issue in issues:
            log.error(
                "%s: definition has %s %s, the instrument %s says %s",
                issue.contract_symbol,
                issue.field,
                issue.actual,
                continuous.key,
                issue.expected,
            )


@dataclass(frozen=True, slots=True)
class WindowResult:
    key: str
    start: datetime
    end: datetime
    continuous: IngestResult | None
    contracts: tuple[tuple[Instrument, IngestResult], ...]
    rolls: tuple[ContractRoll, ...]
    filled: tuple[datetime, ...]
    bars: int  # OHLCV rows received


def _maturity(contract: str) -> tuple[int, int]:
    """(year, month) of `BTCZ2026`."""
    return int(contract[-4:]), MONTH_CODES.index(contract[-5])


class CmeIngest:
    def __init__(
        self,
        service: CandleService,
        reader: MarketReader,
        store: CmeStore,
        resolver: ContractResolver,
        *,
        before: Callable[[Instrument, datetime], Candle | None] | None = None,
    ) -> None:
        self._service = service
        self._reader = reader
        self._store = store
        self._resolver = resolver
        # The last 1m bar before a time, from the Parquet archive: used when Postgres no longer
        # holds it (1m bars older than the retention). Never call it while a pool connection is
        # held in a transaction (a CandleSession); the step's advisory lock has its own connection.
        self._archived_before = before

    def lock_ids(self, product: CmeProduct) -> set[int]:
        """The instruments a backfill step of `product` stores and rebuilds: the continuous series
        and every stored contract of it (the 1m archive's retention delete skips them while the
        step holds their backfill locks)."""
        cont = self._instrument(product.key)
        return {cont.id} | {c.instrument.id for c in self._store.contracts(cont.id)}

    def _instrument(self, key: str) -> Instrument:
        for inst in self._reader.instruments():
            if inst.key == key:
                return inst
        raise LookupError(f"{key} is not in the database: run the migrations")

    def window(
        self,
        product: CmeProduct,
        start: datetime,
        end: datetime,
        guard: CostGuard,
        *,
        now: datetime,
        resample: bool,
        changed_only: bool = False,
    ) -> WindowResult:
        """Store [start, end). With `changed_only` (the live poll) minutes already stored with the
        same prices, volume and contract are not ingested again: re-storing an overlap minute
        would mark its closed buckets revised and run the pipeline for nothing."""
        cont = self._instrument(product.key)
        filler = (
            product.fill_from
            if product.fill_from and end > product.fill_from.history_start
            else None
        )
        mbt = self._instrument(filler.key) if filler else None
        symbols = (*product.symbols, *(filler.symbols if filler else ()))
        raw = guard.fetch(
            DatabentoRequest(
                DatabentoSchema.OHLCV_1M, symbols, DatabentoSType.CONTINUOUS, start, end
            )
        )
        if raw.is_empty():
            return WindowResult(product.key, start, end, None, (), (), (), 0)

        # Contracts -------------------------------------------------------------------------
        rows = raw.with_columns(pl.lit(None, dtype=pl.String).alias("contract_symbol"))
        parts: list[pl.DataFrame] = []
        by_id: dict[int, Instrument] = {}
        for prod in (product, *([filler] if filler else [])):
            mine = rows.filter(pl.col("symbol").str.starts_with(f"{prod.root}."))
            if mine.is_empty():
                continue
            first_seen = mine.group_by("instrument_id").agg(pl.col("ts_open").min())
            seen = {int(i): ts for i, ts in first_seen.iter_rows()}
            instruments = self._resolver.resolve(prod, seen, end, guard)
            names = {i: inst.symbol for i, inst in instruments.items()}
            parts.append(
                mine.drop("contract_symbol").with_columns(
                    pl.col("instrument_id")
                    .replace_strict(names, return_dtype=pl.String)
                    .alias("contract_symbol")
                )
            )
            if prod is product:
                by_id = instruments
        rows = pl.concat(parts)

        # The continuous series, with MBT's fill-ins -----------------------------------------
        front = rows.filter(pl.col("symbol") == product.continuous(0))
        cont_frame = conform(front.select(*_BARS, "contract_symbol"))
        before = self._before(cont, start)
        fills = pl.DataFrame()
        merged = cont_frame
        if filler is not None and mbt is not None:
            mbt_rows = rows.filter(pl.col("symbol") == filler.continuous(0))
            fills = mbt_fill_in(
                cont_frame,
                mbt_rows,
                before=before,
                btc_root=product.root,
                mbt_root=filler.root,
            )
            if not fills.is_empty():
                merged = conform(pl.concat([cont_frame, fills.select(CANDLE_COLUMNS)]))
        result: IngestResult | None = None
        rolls: list[ContractRoll] = []
        filled: list[datetime] = []
        if not merged.is_empty():
            fresh = self._changed(cont, merged) if changed_only else merged
            result = (
                self._service.ingest(cont, fresh, now=now, resample=resample)
                if not fresh.is_empty()
                else None
            )
            rejected = {r.ts_open for r in result.rejected} if result is not None else set()
            real = [ts for ts in cont_frame["ts_open"].to_list() if ts not in rejected]
            self._store.clear_fills(cont.id, real)
            if mbt is not None and not fills.is_empty():
                kept = [
                    (ts, src)
                    for ts, src in fills.select("ts_open", "source_contract").iter_rows()
                    if ts not in rejected
                ]
                self._store.add_fills(cont.id, mbt.id, kept)
                filled = [ts for ts, _ in kept]
            stored = merged.filter(~pl.col("ts_open").is_in(list(rejected)))
            if not stored.is_empty():
                rolls = detect_rolls(stored, before=before)
                stamps: list[datetime] = stored["ts_open"].to_list()
                # Without the bar before the window a roll at its first bar cannot be seen, so
                # the stored one is left alone, never deleted (it cannot be recomputed).
                first = stamps[0] if before is not None else stamps[0] + timedelta(microseconds=1)
                self._store.replace_rolls(cont.id, first, stamps[-1], rolls)
                for roll in rolls:
                    self._log_roll(product, roll)

        # Each contract's own series (ranks 0 and 1; MBT is never stored) -------------------
        own = rows.filter(pl.col("symbol").is_in(list(product.symbols)))
        contracts: list[tuple[Instrument, IngestResult]] = []
        for databento_id, group in own.group_by("instrument_id", maintain_order=True):
            inst = by_id[int(databento_id[0])]
            bars = conform(
                group.select(*_BARS).with_columns(pl.lit(inst.symbol).alias("contract_symbol"))
            )
            contracts.append((inst, self._service.ingest(inst, bars, now=now, resample=resample)))
        return WindowResult(
            product.key,
            start,
            end,
            result,
            tuple(contracts),
            tuple(rolls),
            tuple(filled),
            raw.height,
        )

    def _changed(self, inst: Instrument, bars: pl.DataFrame) -> pl.DataFrame:
        """The bars that are not already stored with the same values."""
        first, last = bars["ts_open"].min(), bars["ts_open"].max()
        if not isinstance(first, datetime) or not isinstance(last, datetime):
            return bars
        stored = self._reader.read_candles(
            inst.id, Timeframe.M1, start=first, end=last + _MINUTE, limit=bars.height + 1
        )
        if stored.is_empty():
            return bars
        same = [*_BARS, "contract_symbol"]
        return bars.join(stored.select(same), on=same, how="anti", nulls_equal=True)

    def _before(self, cont: Instrument, start: datetime) -> Candle | None:
        frame = self._reader.read_candles(cont.id, Timeframe.M1, start=None, end=start, limit=1)
        if frame.is_empty():
            # Older than the 1m retention: the bar is only in the archive.
            return None if self._archived_before is None else self._archived_before(cont, start)
        return Candle(**frame.row(0, named=True))

    @staticmethod
    def _log_roll(product: CmeProduct, roll: ContractRoll) -> None:
        log.info(
            "%s rolls %s → %s at %s (%s → %s)",
            product.key,
            roll.from_contract,
            roll.to_contract,
            roll.ts,
            roll.last_price_from,
            roll.first_price_to,
        )
        if _maturity(roll.to_contract) < _maturity(roll.from_contract):
            log.warning(
                "%s rolls back from %s to the earlier contract %s at %s",
                product.key,
                roll.from_contract,
                roll.to_contract,
                roll.ts,
            )


# Backfill --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CmeChunkReport:
    start: datetime
    end: datetime
    bars: int
    stored: int
    rejected: int
    contracts: int
    rolls: int
    filled: int
    spent_usd: float


@dataclass(frozen=True, slots=True)
class CmeBackfillReport:
    key: str
    start: datetime
    end: datetime
    resumed_at: datetime | None
    chunks: tuple[CmeChunkReport, ...]


class CmeBackfill:
    """Resumable, on #9's `backfill_progress` row of the continuous instrument (tf 1m). It is not
    `BarBackfill`: one CME request fills several instruments (continuous, contracts, fills and
    rolls)."""

    def __init__(
        self,
        ingest: CmeIngest,
        service: CandleService,
        progress: ProgressStore,
        reader: MarketReader,
        *,
        clock: Callable[[], datetime],
        hold_locks: Callable[[Collection[int]], AbstractContextManager[object]] | None = None,
    ) -> None:
        self._ingest = ingest
        self._service = service
        self._progress = progress
        self._reader = reader
        self._clock = clock
        # Held around each step: the 1m archive's retention delete skips the instruments whose
        # backfill locks are held (swellchart.data.archive_store.hold_backfill_locks).
        self._hold_locks = hold_locks or (lambda ids: nullcontext())

    def _continuous(self, product: CmeProduct) -> Instrument:
        for inst in self._reader.instruments():
            if inst.key == product.key:
                return inst
        raise LookupError(f"{product.key} is not in the database: run the migrations")

    def remaining(
        self, product: CmeProduct, *, start: datetime, end: datetime, restart: bool
    ) -> list[tuple[datetime, datetime]]:
        """The spans of [start, end) still to fetch: what progress does not cover (all of it with
        `restart`). Empty when up to date."""
        start = max(start, product.history_start)
        row = self._progress.progress(self._continuous(product).id, Timeframe.M1)
        if restart or row is None:
            return [(start, end)] if start < end else []
        spans = []
        if start < min(end, row.start_at):
            spans.append((start, min(end, row.start_at)))
        if max(start, row.done_until) < end:
            spans.append((max(start, row.done_until), end))
        return spans

    @staticmethod
    def requests_for(product: CmeProduct, lo: datetime, end: datetime) -> list[DatabentoRequest]:
        """What a run of [lo, end) asks for (the requests `plan_estimates` prices)."""
        requests = [
            DatabentoRequest(
                DatabentoSchema.OHLCV_1M, product.symbols, DatabentoSType.CONTINUOUS, lo, end
            )
        ]
        if product.fill_from is not None:
            fill_lo = max(lo, product.fill_from.history_start)
            if fill_lo < end:
                requests.append(
                    DatabentoRequest(
                        DatabentoSchema.OHLCV_1M,
                        product.fill_from.symbols,
                        DatabentoSType.CONTINUOUS,
                        fill_lo,
                        end,
                    )
                )
        return requests

    def run(
        self,
        product: CmeProduct,
        guard: CostGuard,
        *,
        start: datetime,
        end: datetime,
        restart: bool = False,
    ) -> CmeBackfillReport:
        now = self._clock()
        cont = self._continuous(product)
        start = max(start, product.history_start)
        row = self._progress.progress(cont.id, Timeframe.M1)
        lo = resume_point(row, start, restart=restart)
        first = lo
        resumed = lo if lo > start else None
        if resumed is not None:
            log.info("%s: resuming at %s", product.key, lo.isoformat())
        if lo >= end:
            log.info("%s: up to date until %s", product.key, end.isoformat())
            return CmeBackfillReport(product.key, start, end, resumed, ())
        began = now
        chunks: list[CmeChunkReport] = []
        instruments = {i.key: i for i in self._reader.instruments()}
        while lo < end:
            hi = min(bucket_start(lo, Timeframe.W1) + timedelta(days=7), end)
            spent_before = guard.spent_usd
            with self._hold_locks(self._ingest.lock_ids(product)):
                w = self._ingest.window(product, lo, hi, guard, now=now, resample=False)
                self._service.rebuild(cont, lo, hi)
                for inst, _ in w.contracts:
                    self._service.rebuild(inst, lo, hi)
                if w.continuous is not None:
                    for update in w.continuous.rechecked:
                        peer = instruments.get(update.instrument)
                        if peer is not None and update.minutes:
                            self._service.rebuild(
                                peer, min(update.minutes), max(update.minutes) + _MINUTE
                            )
                merged = merged_progress(row, start, hi)
                if merged is not None:
                    # The time of this step, not of the run's start: the archive's retention
                    # delete reads it as a sign that the backfill is still going.
                    self._progress.save_progress(
                        cont.id, Timeframe.M1, merged[0], merged[1], self._clock()
                    )
                    row = self._progress.progress(cont.id, Timeframe.M1)
            report = CmeChunkReport(
                lo,
                hi,
                w.bars,
                0 if w.continuous is None else w.continuous.stored,
                0 if w.continuous is None else len(w.continuous.rejected),
                len(w.contracts),
                len(w.rolls),
                len(w.filled),
                guard.spent_usd - spent_before,
            )
            chunks.append(report)
            lo = hi
            if not restart and row is not None and row.start_at <= hi < row.done_until:
                # A later range is already stored (and was paid for): skip to its end.
                lo = min(row.done_until, end)
            share = (lo - first) / (end - first)
            left = (self._clock() - began) * (1 / share - 1) if share > 0 else timedelta(0)
            log.info(
                "%s %s → %s: %d bars, %d stored, %d rejected, %d contracts, %d rolls, "
                "%d filled; $%.2f so far; %.1f%% done, about %s left",
                product.key,
                report.start.date(),
                report.end.date(),
                report.bars,
                report.stored,
                report.rejected,
                report.contracts,
                report.rolls,
                report.filled,
                guard.spent_usd,
                100 * share,
                timedelta(seconds=int(left.total_seconds())),
            )
        return CmeBackfillReport(product.key, start, end, resumed, tuple(chunks))
