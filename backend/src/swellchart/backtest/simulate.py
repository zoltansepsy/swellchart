"""Every recorded plan on later 1m bars of the plan instrument (spec: Walk-forward replay; Trade
planner › cost model and statuses). Pure: the caller supplies the months of 1m bars.

- Entry: fills at the entry price when a bar touches it, while the order is valid. A stop entry
  that a bar opens beyond fills at that open (the same rule as a gapped stop exit), and is missed
  when the open is already at or beyond the target.
- A triangle thrust's entry and target move with the B-D line: each 1m bar is read against the
  levels of the plan's bar it falls in, and the target freezes where the order filled. R stays
  measured in the risk the size was made for (the first level), so a later fill closer to the stop
  loses less than 1 R.
- The first target trading before the entry: the plan is missed.
- In the trade: the stop or the first target; both in one bar, the stop came first. In the fill bar
  only the stop counts. A bar that opens beyond the stop exits at its open.
- Spike-flagged bars neither fill nor exit. Liquidation is not simulated: sizing keeps it beyond
  the stop.
- A plan still waiting when the data ends, or without a single 1m bar while it was valid, is
  unknown: the data does not say whether it would have filled.
- A long hole (`coverage.LONG_HOLE`) in the plan instrument's bars before the plan's result is
  known makes it unknown, and so does one in the analysed series' bars while the order waits (its
  cancellation is decided on that series).
- Funding settlements the history doesn't have are charged at the baseline rate.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
import numpy.typing as npt
import polars as pl

from swellchart.backtest.coverage import HOLE_MARGIN, Hole, HoleFinder, opens_of
from swellchart.backtest.model import PlannedTrade, TradeResult
from swellchart.data.exchanges import FundingRate
from swellchart.data.hours import ALWAYS_OPEN, TradingHours
from swellchart.data.timeframes import DURATION
from swellchart.domain import EntryKind, PlanStatus, Side, TradeOutcome
from swellchart.planner.lifecycle import StoredPlan
from swellchart.planner.plans import PlanDraft, draft_at, order_end
from swellchart.planner.sizing import per_unit_cost
from swellchart.settings import RiskSettings

_MINUTE = timedelta(minutes=1)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class Costs:
    fee_per_side: float
    slippage: float

    @classmethod
    def of(cls, risk: RiskSettings) -> Costs:
        return cls(risk.fee_per_side, risk.slippage)


@dataclass(frozen=True, slots=True)
class FundingModel:
    rates: tuple[FundingRate, ...]  # stored settlements, ts ascending
    baseline_rate: float  # per interval, for a settlement the history doesn't have
    interval_hours: float


def _steps(d: PlanDraft) -> tuple[tuple[float, float], ...] | None:
    """The (entry, near target edge) of each bar a moving plan's order can wait in."""
    if d.entry.moving is None:
        return None
    out = []
    bar = d.as_of
    while bar < order_end(d):
        m = draft_at(d, bar)
        first = m.targets[0]
        out.append((m.entry.price.perp, first.low.perp if d.side is Side.LONG else first.high.perp))
        bar += DURATION[d.timeframe]
    return tuple(out)


def planned_trades(plans: Sequence[StoredPlan], proxy_until: datetime | None) -> list[PlannedTrade]:
    """What the simulation needs of each plan, in perpetual prices. `proxy_until` is the
    perpetual's first 1m bar (None: it has none, so every plan is a proxy)."""
    out = []
    for p in plans:
        d = p.draft
        long = d.side is Side.LONG
        first = d.targets[0]
        expired = p.status is PlanStatus.EXPIRED and p.status_changed_at is not None
        window_end = p.status_changed_at if expired and p.status_changed_at else d.expires_at
        out.append(
            PlannedTrade(
                plan_id=p.id,
                scenario_id=d.scenario.id,
                timeframe=d.timeframe,
                setup_type=d.setup_type,
                side=d.side,
                entry_kind=d.entry.kind,
                counter_trend=d.counter_trend,
                confidence=d.scenario.relative_confidence,
                scenario_rank=d.scenario.rank,
                made_at=d.as_of,
                # A moving entry's order also ends with its line, armed or not.
                window_end=min(window_end, order_end(d)),
                entry=d.entry.price.perp,
                stop=d.stop.perp,
                target=first.low.perp if long else first.high.perp,
                rr_planned=d.rr_tp1,
                qty=d.sizing.qty,
                risk_usd=d.sizing.risk_usd,
                proxy=proxy_until is None or d.as_of < proxy_until,
                steps=_steps(d),
            )
        )
    return out


def risk_per_unit(entry: float, stop: float, c: Costs) -> float:
    return abs(entry - stop) + per_unit_cost(entry, stop, c.fee_per_side, c.slippage)


def pnl_per_unit(side: Side, entry: float, exit_price: float, c: Costs) -> float:
    gross = exit_price - entry if side is Side.LONG else entry - exit_price
    return gross - c.fee_per_side * entry - (c.fee_per_side + c.slippage) * exit_price


def _funding(start: datetime, end: datetime, m: FundingModel) -> tuple[float, int]:
    """The rate summed over the settlements in (start, end]: the stored ones, and the baseline for
    each interval without one. With it, how many of those came after the history began."""

    def at(r: FundingRate) -> datetime:
        return r.ts

    i, j = bisect_right(m.rates, start, key=at), bisect_right(m.rates, end, key=at)
    total = sum(r.rate for r in m.rates[i:j])
    step = timedelta(hours=m.interval_hours)
    t = _EPOCH + (math.floor((start - _EPOCH) / step) + 1) * step
    filled = 0
    while t <= end:
        # A stored settlement stands for the interval it is nearest to (stamps are not exact).
        near = bisect_right(m.rates, t - step / 2, key=at)
        if near >= len(m.rates) or m.rates[near].ts > t + step / 2:
            total += m.baseline_rate
            filled += bool(m.rates) and t > m.rates[0].ts
        t += step
    return total, filled


def funding_per_unit(
    side: Side, entry: float, start: datetime, end: datetime, m: FundingModel
) -> float:
    """Funding paid per unit over (start, end], on the entry notional."""
    sign = 1.0 if side is Side.LONG else -1.0
    return sign * entry * _funding(start, end, m)[0]


@dataclass(slots=True)
class _Running:
    trade: PlannedTrade
    filled_at: datetime | None = None
    price: float = 0.0  # what it filled at
    target: float = 0.0  # the target of the bar that filled it
    seen: bool = False  # a 1m bar fell inside the order's window
    mark: float = 0.0  # the last close seen in the trade
    last: datetime | None = None  # its bar's ts_open
    result: TradeResult | None = None
    known_at: datetime | None = None  # what the result depends on ends here


@dataclass(frozen=True, slots=True)
class _Month:
    """One month of 1m bars without the spike bars, as numpy arrays."""

    ts: npt.NDArray[np.datetime64]
    o: npt.NDArray[np.float64]
    h: npt.NDArray[np.float64]
    l: npt.NDArray[np.float64]  # noqa: E741
    c: npt.NDArray[np.float64]
    end: datetime  # the close of the month's last bar, spikes included

    @classmethod
    def of(cls, frame: pl.DataFrame) -> _Month:
        end: datetime = frame["ts_open"][-1] + _MINUTE
        clean = frame.filter(~pl.col("is_spike").fill_null(False))
        return cls(
            clean["ts_open"].dt.replace_time_zone(None).to_numpy(),
            clean["o"].to_numpy(),
            clean["h"].to_numpy(),
            clean["l"].to_numpy(),
            clean["c"].to_numpy(),
            end,
        )

    def index(self, at: datetime, *, after: bool = False) -> int:
        value = np.datetime64(at.astimezone(UTC).replace(tzinfo=None), "us")
        return int(np.searchsorted(self.ts, value, side="right" if after else "left"))

    def time(self, i: int) -> datetime:
        value: datetime = self.ts[i].astype("datetime64[us]").item()
        return value.replace(tzinfo=UTC)


def _first(mask: npt.NDArray[np.bool_]) -> int | None:
    return int(np.argmax(mask)) if mask.any() else None


def _closed(
    r: _Running, outcome: TradeOutcome, at: datetime, price: float, costs: Costs, m: FundingModel
) -> TradeResult:
    t = r.trade
    assert r.filled_at is not None  # noqa: S101
    funding = funding_per_unit(t.side, r.price, r.filled_at, at, m)
    net = pnl_per_unit(t.side, r.price, price, costs) - funding
    return TradeResult(
        t,
        outcome,
        r.filled_at,
        at,
        price,
        net / risk_per_unit(t.entry, t.stop, costs),
        t.qty * funding,
        t.qty * net,
        None,
        r.price,
        _funding(r.filled_at, at, m)[1],
    )


def _unfilled(t: PlannedTrade, outcome: TradeOutcome) -> TradeResult:
    return TradeResult(t, outcome, None, None, None, None, None, None, None)


def _open(r: _Running, costs: Costs, m: FundingModel) -> TradeResult:
    t = r.trade
    assert r.filled_at is not None  # noqa: S101
    funding = funding_per_unit(t.side, r.price, r.filled_at, r.last or r.filled_at, m)
    net = pnl_per_unit(t.side, r.price, r.mark, costs) - funding
    return TradeResult(
        t,
        TradeOutcome.OPEN,
        r.filled_at,
        None,
        None,
        None,
        t.qty * funding,
        None,
        net / risk_per_unit(t.entry, t.stop, costs),
        r.price,
        _funding(r.filled_at, r.last or r.filled_at, m)[1],
    )


def _levels(
    t: PlannedTrade, ts: npt.NDArray[np.datetime64]
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    """The order's entry and target at each of the 1m bars `ts` (none before `made_at`)."""
    if t.steps is None:
        return np.full(len(ts), t.entry), np.full(len(ts), t.target)
    made = np.datetime64(t.made_at.astimezone(UTC).replace(tzinfo=None), "us")
    bar = (ts - made) // np.timedelta64(DURATION[t.timeframe])
    levels = np.array(t.steps)[np.minimum(bar.astype(np.int64), len(t.steps) - 1)]
    return levels[:, 0], levels[:, 1]


def _wait(r: _Running, month: _Month, costs: Costs, m: FundingModel) -> int | None:
    """Look for the entry; the index to go on from in the trade, or None when not filled here."""
    t = r.trade
    long = t.side is Side.LONG
    start, stop = month.index(t.made_at), month.index(t.window_end)
    if start < stop:
        r.seen = True
        h, low = month.h[start:stop], month.l[start:stop]
        entry, target = _levels(t, month.ts[start:stop])
        if t.entry_kind is EntryKind.LIMIT:
            touch = low <= entry if long else h >= entry
        else:
            touch = h >= entry if long else low <= entry
        reached = h >= target if long else low <= target
        i_e, i_t = _first(touch), _first(reached)
        if i_t is not None and (i_e is None or i_t < i_e):
            r.result, r.known_at = _unfilled(t, TradeOutcome.MISSED), month.time(start + i_t)
            return None
        if i_e is not None:
            i = start + i_e
            level, r.target = float(entry[i_e]), float(target[i_e])
            r.price = level
            if t.entry_kind is EntryKind.STOP:
                opened = float(month.o[i])
                if opened >= r.target if long else opened <= r.target:
                    r.result = _unfilled(t, TradeOutcome.MISSED)
                    r.known_at = month.time(i)
                    return None
                r.price = max(level, opened) if long else min(level, opened)
            r.filled_at = r.last = month.time(i)
            r.mark = float(month.c[i])
            # In the fill bar only the stop counts (stop first).
            if month.l[i] <= t.stop if long else month.h[i] >= t.stop:
                r.result = _closed(r, TradeOutcome.STOP, r.filled_at, t.stop, costs, m)
                r.known_at = r.filled_at
            return i + 1
    if month.end >= t.window_end:
        r.result = _unfilled(t, TradeOutcome.EXPIRED if r.seen else TradeOutcome.UNKNOWN)
        r.known_at = t.window_end
    return None


def _hold(
    r: _Running, month: _Month, start: int, max_holding: timedelta, costs: Costs, m: FundingModel
) -> None:
    t = r.trade
    long = t.side is Side.LONG
    assert r.filled_at is not None  # noqa: S101
    cap = r.filled_at + max_holding
    stop = month.index(cap)
    if start < stop:
        o, h, low = month.o[start:stop], month.h[start:stop], month.l[start:stop]
        stopped = low <= t.stop if long else h >= t.stop
        reached = h >= r.target if long else low <= r.target
        i_s, i_t = _first(stopped), _first(reached)
        if i_s is not None and (i_t is None or i_s <= i_t):
            # A bar that opens beyond the stop exits at its open.
            price = min(t.stop, float(o[i_s])) if long else max(t.stop, float(o[i_s]))
            at = month.time(start + i_s)
            r.result, r.known_at = _closed(r, TradeOutcome.STOP, at, price, costs, m), at
            return
        if i_t is not None:
            at = month.time(start + i_t)
            r.result, r.known_at = _closed(r, TradeOutcome.TARGET, at, r.target, costs, m), at
            return
        r.mark = float(month.c[stop - 1])
        r.last = month.time(stop - 1)
    if month.end >= cap:
        r.result, r.known_at = _open(r, costs, m), cap


def _unseen(r: _Running, holes: Sequence[Hole], blind: Sequence[Hole]) -> bool:
    """Whether a long hole lies between the plan and what its result depends on."""
    made, known = r.trade.made_at, r.known_at
    assert known is not None  # noqa: S101
    waited = r.filled_at or known
    return any(a < known and b > made for a, b in holes) or any(
        a < waited and b > made for a, b in blind
    )


def simulate(
    trades: Sequence[PlannedTrade],
    months: Callable[[datetime, datetime], Iterator[pl.DataFrame]],
    costs: Costs,
    funding: FundingModel,
    *,
    max_holding: timedelta,
    data_end: datetime,
    hours: TradingHours | None = ALWAYS_OPEN,
    blind: Sequence[Hole] = (),
) -> list[TradeResult]:
    """One result per trade, in input order. `months(start, end)` yields the plan instrument's 1m
    bars of [start, end) a month at a time, oldest first; a month is read only while a trade needs
    it. `data_end` is the close of the newest 1m bar. `hours` are the instrument's trading hours
    (None: unknown, so no holes are looked for) and `blind` the analysed series' long holes."""
    if not trades:
        return []
    running = [_Running(t) for t in trades]
    pending = sorted(running, key=lambda r: (r.trade.made_at, r.trade.plan_id))
    first = pending[0].trade.made_at
    # Holes are looked for from before the first plan to past the last one could still matter.
    start = first - HOLE_MARGIN
    end = min(data_end, max(t.window_end for t in trades) + max_holding + HOLE_MARGIN)
    finder = HoleFinder(start, hours)
    if first < end:
        for frame in months(start, end):
            if frame.is_empty():
                continue
            month = _Month.of(frame)
            finder.add(opens_of(frame))
            for r in pending:
                if r.result is not None or r.trade.made_at >= month.end:
                    continue
                if r.filled_at is None:
                    at = _wait(r, month, costs, funding)
                else:
                    at = month.index(r.filled_at, after=True)
                if at is not None and r.result is None:
                    _hold(r, month, at, max_holding, costs, funding)
            pending = [r for r in pending if r.result is None]
            if not pending:
                break
        else:
            finder.close(end)
    for r in pending:
        r.result = (
            _unfilled(
                r.trade,
                TradeOutcome.EXPIRED
                if r.seen and r.trade.window_end <= data_end
                else TradeOutcome.UNKNOWN,
            )
            if r.filled_at is None
            else _open(r, costs, funding)
        )
        r.known_at = (
            r.trade.window_end if r.filled_at is None else min(r.filled_at + max_holding, data_end)
        )
    for r in running:
        if _unseen(r, finder.holes, blind):
            r.result = _unfilled(r.trade, TradeOutcome.UNKNOWN)
    return [r.result for r in running if r.result is not None]
