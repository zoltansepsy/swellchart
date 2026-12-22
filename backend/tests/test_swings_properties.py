from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise

import polars as pl
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from swellchart.data.timeframes import DURATION
from swellchart.domain import PivotKind, Sensitivity, Timeframe
from swellchart.settings import PriceScale
from swellchart.swings.levels import LevelSpec, ThresholdMode
from swellchart.swings.model import Pivot, confirmed_by
from swellchart.swings.zigzag import ZigZag, ZigZagRun, detect_pivots
from tests.swing_fakes import (
    CountingOrder,
    FixedOrder,
    OhlcOrder,
    hl_bars,
    spec,
    walk_rows,
)
from tests.test_swings_step import Rig, cold

MONDAY = datetime(2026, 12, 21, tzinfo=UTC)  # buckets of every timeframe start here
PROPS = settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@dataclass(frozen=True)
class Case:
    bars: pl.DataFrame
    spikes: frozenset[int]
    level: LevelSpec
    tf: Timeframe
    contracts: tuple[str, ...] | None = None  # one symbol per bar: rolls where it changes


@st.composite
def cases(draw: st.DrawFn, *, min_bars: int = 1, max_bars: int = 250) -> Case:
    n = draw(st.integers(min_value=min_bars, max_value=max_bars))
    price = 1000
    rows: list[tuple[float, float, float, float]] = []
    for _ in range(n):
        o = price
        price = max(price + draw(st.integers(-20, 20)), 10)
        up, down = draw(st.integers(0, 15)), draw(st.integers(0, 15))
        rows.append((o, max(o, price) + up, max(min(o, price) - down, 1), price))
    spikes = frozenset(i for i in range(n) if draw(st.integers(0, 19)) == 0)
    threshold = draw(st.sampled_from(["10%", "3%", "2atr", "1.5atr"]))
    scale: PriceScale = draw(st.sampled_from(["linear", "log"]))
    period = draw(st.integers(2, 14))
    tf = draw(st.sampled_from([Timeframe.H1, Timeframe.H1, Timeframe.H4, Timeframe.W1]))
    level = spec(threshold, scale=scale, tf=tf, atr_period=period)
    # A third of the cases are futures with a few rolls: a bar's contract is its segment's.
    contracts: tuple[str, ...] | None = None
    if draw(st.integers(0, 2)) == 0:
        rolls = sorted(draw(st.sets(st.integers(1, max(n - 1, 1)), max_size=4)))
        contracts = tuple(f"C{sum(i >= r for r in rolls)}" for i in range(n))
    bars = hl_bars(rows, tf=tf, start=MONDAY, spikes=spikes, contract=list(contracts or ()) or None)
    return Case(bars, spikes, level, tf, contracts)


def sequence(result: ZigZagRun) -> list[Pivot]:
    return [*result.pivots, *([result.provisional] if result.provisional else [])]


@PROPS
@given(cases())
def test_strict_alternation(case: Case) -> None:
    result = detect_pivots(case.bars, case.level, OhlcOrder())
    seq = sequence(result)
    assert (result.provisional is None) == (result.pivots == ())
    for a, b in pairwise(seq):
        assert a.kind != b.kind
        assert a.ts < b.ts
    confirmed = [p.confirmed_at for p in result.pivots]
    assert all(c is not None for c in confirmed)
    assert all(a < b for a, b in pairwise(confirmed))  # type: ignore[operator]
    for p in result.pivots:
        assert p.confirmed_at is not None
        assert p.confirmed_at >= p.ts + DURATION[case.tf]


@PROPS
@given(cases())
def test_each_pivot_is_the_extreme_of_its_leg(case: Case) -> None:
    result = detect_pivots(case.bars, case.level, OhlcOrder())
    seq = sequence(result)
    if not seq:
        return
    ts = case.bars["ts_open"].to_list()
    highs, lows = case.bars["h"].to_list(), case.bars["l"].to_list()
    usable = [i for i in range(len(ts)) if i not in case.spikes]
    if case.level.threshold.mode is ThresholdMode.ATR:
        usable = usable[case.level.atr_period - 1 :]
    index = {t: i for i, t in enumerate(ts)}
    previous = None
    for pivot in seq:
        end = index[pivot.ts]
        start = usable[0] if previous is None else index[previous.ts] + 1
        leg = [i for i in usable if start <= i <= end]
        values = highs if pivot.kind is PivotKind.HIGH else lows
        best = (
            max(values[i] for i in leg)
            if pivot.kind is PivotKind.HIGH
            else min(values[i] for i in leg)
        )
        assert pivot.price == best
        first = next(i for i in leg if values[i] == best)
        assert first == end
        previous = pivot


@PROPS
@given(cases(), st.data())
def test_incremental_equals_full_recomputation(case: Case, data: st.DataObject) -> None:
    n = case.bars.height
    cuts = sorted(data.draw(st.lists(st.integers(0, n), max_size=5)))
    full = detect_pivots(case.bars, case.level, OhlcOrder())
    zz = ZigZag(case.level, OhlcOrder())
    got: list[Pivot] = []
    previous = 0
    for cut in [*cuts, n]:
        got += zz.feed(case.bars.slice(previous, cut - previous))
        previous = cut
        # Resume from the stored state, as the pipeline does.
        zz = ZigZag(case.level, OhlcOrder(), zz.state)
    assert tuple(got) == full.pivots
    assert zz.provisional == full.provisional
    assert zz.state == full.state


@PROPS
@given(cases(min_bars=2), st.data())
def test_no_look_ahead(case: Case, data: st.DataObject) -> None:
    n = data.draw(st.integers(1, case.bars.height - 1))
    t = MONDAY + n * DURATION[case.tf]  # the close of bar n - 1
    prefix = detect_pivots(case.bars.head(n), case.level, OhlcOrder())
    full = detect_pivots(case.bars, case.level, OhlcOrder())
    assert prefix.pivots == tuple(confirmed_by(full.pivots, t))
    assert all(p.confirmed_at is not None and p.confirmed_at <= t for p in prefix.pivots)


@PROPS
@given(cases())
def test_the_order_only_matters_when_it_is_asked(case: Case) -> None:
    runs = []
    asked = []
    for which in ("HL", "LH"):
        order = CountingOrder(FixedOrder(which))
        runs.append(detect_pivots(case.bars, case.level, order))
        asked.append(order.asked)
    if not asked[0] and not asked[1]:
        assert runs[0] == runs[1]


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.integers(0, 10_000), st.integers(100, 160), st.integers(5, 40))
def test_replaying_the_step_bar_by_bar_equals_a_cold_start(seed: int, n: int, step: int) -> None:
    rows = walk_rows(n, seed, step=step)
    replay = Rig(0)
    replay.rows = rows
    for i in range(n):
        replay.add(1)
        replay.run(i)
    reference = cold(rows, n, replay.config)
    for sens in Sensitivity:
        assert replay.rows_of(sens) == reference.rows_of(sens)
        assert replay.state_of(sens) == reference.state_of(sens)


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.integers(0, 10_000), st.integers(120, 400), st.integers(5, 40), st.data())
def test_resuming_from_a_checkpoint_after_a_random_revision_equals_a_full_recomputation(
    seed: int, n: int, step: int, data: st.DataObject
) -> None:
    rig = Rig(0)
    rig.rows = walk_rows(n, seed, step=step)
    rig.add(n)
    rig.run(n - 1)
    revised = sorted(
        data.draw(st.sets(st.integers(0, n - 1), min_size=1, max_size=3), label="revised bars")
    )
    for i in revised:
        rig.revise(i, high_by=data.draw(st.integers(1, 80), label="raise the high by"))
    # As the dispatcher sends them: each revised bucket as its own run, then the newest close.
    for i in revised:
        rig.run(i)
    rig.run(n - 1)
    reference = cold(rig.rows, n, rig.config)
    for sens in Sensitivity:
        assert rig.rows_of(sens) == reference.rows_of(sens)
        assert rig.state_of(sens).state == reference.state_of(sens).state
