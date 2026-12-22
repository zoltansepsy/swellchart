"""Session breaks found in 1m data (spec: Gap module, steps 2, 5 and 6). Pure.

A scheduled closure is a break once the market traded after it: the last real bar before and the
first real bar after give the two prices. Nothing is inferred from missing bars, and a break is
never recorded before its first trade after exists (no look-ahead).
"""

from __future__ import annotations

import logging
from bisect import bisect_left
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import polars as pl

from swellchart.data.sessions import ClosedInterval
from swellchart.domain import BreakKind

log = logging.getLogger(__name__)

UNSCHEDULED_AFTER = timedelta(minutes=15)  # spec: Gap module step 6
_MIN = timedelta(minutes=1)
_FAR = datetime.max.replace(tzinfo=UTC)
UNKNOWN_CONTRACT = "unknown"

ContractBars = Callable[[str, datetime, datetime], pl.DataFrame | None]
# one contract's own 1m series in [start, end), oldest first; None if the contract is unknown


@dataclass(frozen=True, slots=True)
class FoundBreak:
    kind: BreakKind
    ts_close: datetime  # the scheduled close; for UNSCHEDULED the start of the empty stretch
    ts_reopen: datetime  # the scheduled reopen; for UNSCHEDULED the end of the stretch
    contract_symbol: str
    last_price_before: float | None
    first_price_after: float | None
    last_bar_at: datetime | None  # ts_open of the bar last_price_before came from
    first_bar_at: datetime | None
    notes: str | None = None
    roll_from: str | None = None  # reporting only, not stored (the notes say it)

    def stored(self) -> tuple[object, ...]:
        """The fields session_break stores, for comparisons (all but roll_from)."""
        return (
            self.kind,
            self.ts_close,
            self.ts_reopen,
            self.contract_symbol,
            self.last_price_before,
            self.first_price_after,
            self.last_bar_at,
            self.first_bar_at,
            self.notes,
        )


@dataclass(frozen=True, slots=True)
class Anomaly:
    closure: ClosedInterval
    bars: int  # continuous bars with ts_open inside the closure
    first_ts: datetime


@dataclass(frozen=True, slots=True)
class BreakScan:
    breaks: tuple[FoundBreak, ...]  # scheduled, ts_close in [scope_start, settled_until)
    unscheduled: tuple[FoundBreak, ...]  # ts_close in [scope_start, settled_until)
    pending: tuple[ClosedInterval, ...]  # no trade after yet: not recorded
    anomalies: tuple[Anomaly, ...]
    roll_skips: tuple[FoundBreak, ...]  # also in `breaks`, with last_price_before None
    settled_until: datetime  # rows with ts_close >= this were not judged: leave them alone


@dataclass(frozen=True, slots=True)
class _Bar:
    ts: datetime
    o: float
    c: float
    contract: str


def find_breaks(
    bars: pl.DataFrame,
    fills: Collection[datetime],
    closures: Sequence[ClosedInterval],
    *,
    scope_start: datetime,
    scope_end: datetime,
    data_end: datetime,
    contract_bars: ContractBars,
) -> BreakScan:
    """The breaks of a continuous 1m series.

    `bars`: CANDLE_SCHEMA, oldest first, fill-ins included. `fills`: ts_open of candle_fill
    minutes (MBT), never a price source. `closures`: merged, oldest first, covering the read
    range. `data_end`: the 1m data is complete before this instant.
    """
    if bars.is_empty():
        return BreakScan((), (), (), (), (), scope_start)
    fill_set = set(fills)
    rows = bars.select("ts_open", "o", "c", "contract_symbol", "is_spike").rows()
    all_ts = [r[0] for r in rows]
    real: list[_Bar] = []
    for ts, o, c, contract, spike in rows:
        if spike or ts in fill_set:
            continue
        if contract is None:
            log.warning("Continuous bar at %s has no contract_symbol", ts)
            contract = UNKNOWN_CONTRACT
        real.append(_Bar(ts, o, c, contract))
    real_ts = [b.ts for b in real]
    last_ts = all_ts[-1]

    breaks: list[FoundBreak] = []
    anomalies: list[Anomaly] = []
    roll_skips: list[FoundBreak] = []
    pending: list[ClosedInterval] = []

    for i, closure in enumerate(closures):
        c, r = closure.start, closure.end
        if not (scope_start <= c < scope_end):
            continue
        prev_end = closures[i - 1].end if i > 0 else all_ts[0]
        next_start = closures[i + 1].start if i + 1 < len(closures) else _FAR
        lo, hi = bisect_left(all_ts, c), bisect_left(all_ts, r)
        if hi > lo:
            anomalies.append(Anomaly(closure, hi - lo, all_ts[lo]))
            continue
        k = bisect_left(real_ts, c) - 1
        before = real[k] if k >= 0 and real[k].ts >= prev_end else None
        j = bisect_left(real_ts, r)
        after = real[j] if j < len(real) and real[j].ts < next_start else None
        if after is None:
            if data_end < next_start:
                pending.append(closure)
                continue
            if before is None:
                continue
            breaks.append(
                FoundBreak(
                    closure.kind,
                    c,
                    r,
                    before.contract,
                    before.c,
                    None,
                    before.ts,
                    None,
                    "no trade in the session after",
                )
            )
            continue
        if before is None:
            breaks.append(
                FoundBreak(
                    closure.kind,
                    c,
                    r,
                    after.contract,
                    None,
                    after.o,
                    None,
                    after.ts,
                    "no trade in the session before",
                )
            )
            continue
        if before.contract == after.contract:
            breaks.append(
                FoundBreak(
                    closure.kind, c, r, after.contract, before.c, after.o, before.ts, after.ts
                )
            )
            continue
        found = _roll_break(closure, before, after, prev_end, contract_bars)
        breaks.append(found)
        if found.last_price_before is None:
            roll_skips.append(found)

    settled_until = min(scope_end, last_ts + _MIN, *(p.start for p in pending[:1]))
    unscheduled = _unscheduled(bars, closures, scope_start, settled_until)
    return BreakScan(
        tuple(b for b in breaks if b.ts_close < settled_until),
        tuple(unscheduled),
        tuple(pending),
        tuple(anomalies),
        tuple(b for b in roll_skips if b.ts_close < settled_until),
        settled_until,
    )


def _roll_break(
    closure: ClosedInterval,
    before: _Bar,
    after: _Bar,
    prev_end: datetime,
    contract_bars: ContractBars,
) -> FoundBreak:
    """The contract changed across the break: measure the prior price on the new contract."""
    x, y = before.contract, after.contract
    own = contract_bars(y, prev_end, closure.start)
    last = None
    if own is not None and not own.is_empty():
        real_own = own.filter(~pl.col("is_spike"))
        if not real_own.is_empty():
            last = real_own.row(real_own.height - 1, named=True)
    if last is not None:
        return FoundBreak(
            closure.kind,
            closure.start,
            closure.end,
            y,
            last["c"],
            after.o,
            last["ts_open"],
            after.ts,
            f"roll from {x} to {y}: measured on {y}",
            roll_from=x,
        )
    found = FoundBreak(
        closure.kind,
        closure.start,
        closure.end,
        y,
        None,
        after.o,
        None,
        after.ts,
        f"roll from {x} to {y}: {y} did not trade before the break, skipped",
        roll_from=x,
    )
    log.warning("Session break at %s: %s", closure.start, found.notes)
    return found


def _unscheduled(
    bars: pl.DataFrame,
    closures: Sequence[ClosedInterval],
    scope_start: datetime,
    settled_until: datetime,
) -> list[FoundBreak]:
    """Empty stretches of 15 minutes or more between two bars, minus the scheduled closures."""
    gaps = (
        bars.select(
            pl.col("ts_open").shift(1).alias("a_ts"),
            pl.col("ts_open").alias("b_ts"),
            pl.col("c").shift(1).alias("a_c"),
            pl.col("o").alias("b_o"),
            pl.col("contract_symbol").alias("b_contract"),
        )
        .filter((pl.col("b_ts") - pl.col("a_ts")) >= UNSCHEDULED_AFTER + _MIN)
        .rows()
    )
    found: list[FoundBreak] = []
    for a_ts, b_ts, a_c, b_o, b_contract in gaps:
        for seg_start, seg_end in _subtract(a_ts + _MIN, b_ts, closures):
            if seg_end - seg_start < UNSCHEDULED_AFTER:
                continue
            if not (scope_start <= seg_start < settled_until):
                continue
            found.append(
                FoundBreak(
                    BreakKind.UNSCHEDULED,
                    seg_start,
                    seg_end,
                    b_contract or UNKNOWN_CONTRACT,
                    a_c,
                    b_o,
                    a_ts,
                    b_ts,
                )
            )
    return found


def _subtract(
    start: datetime, end: datetime, closures: Sequence[ClosedInterval]
) -> list[tuple[datetime, datetime]]:
    segments = [(start, end)]
    for c in closures:
        if c.end <= start or c.start >= end:
            continue
        nxt: list[tuple[datetime, datetime]] = []
        for s, e in segments:
            if c.end <= s or c.start >= e:
                nxt.append((s, e))
                continue
            if c.start > s:
                nxt.append((s, c.start))
            if c.end < e:
                nxt.append((c.end, e))
        segments = nxt
    return segments
