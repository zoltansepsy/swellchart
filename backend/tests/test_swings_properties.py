from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise

import polars as pl
from hypothesis import HealthCheck, assume, example, given, settings
from hypothesis import strategies as st

from swellchart.data.timeframes import DURATION, bucket_end, bucket_start
from swellchart.domain import PivotKind, Sensitivity, Timeframe
from swellchart.settings import PriceScale
from swellchart.swings.levels import LevelSpec, ThresholdMode
from swellchart.swings.model import Pivot, confirmed_by
from swellchart.swings.zigzag import ZigZag, ZigZagRun, detect_pivots
from tests.data_fakes import BINANCE, minute_bars
from tests.swing_fakes import (
    CountingOrder,
    FixedOrder,
    OhlcOrder,
    at,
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
    contracts: tuple[str | None, ...] | None = None  # one symbol per bar: rolls where it changes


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
    threshold = draw(st.sampled_from(["10%", "3%", "2atr", "1.5atr"]))
    scale: PriceScale = draw(st.sampled_from(["linear", "log"]))
    period = draw(st.integers(2, 14))
    tf = draw(st.sampled_from([Timeframe.H1, Timeframe.H1, Timeframe.H4, Timeframe.W1]))
    level = spec(threshold, scale=scale, tf=tf, atr_period=period)
    # A third of the cases are futures: the contract changes at a few buckets, and in a few
    # buckets (a roll week) it changes inside the bucket, which then holds two bars.
    futures = draw(st.integers(0, 2)) == 0
    rolls = draw(st.sets(st.integers(1, max(n - 1, 1)), max_size=4)) if futures else set()
    inside = draw(st.sets(st.integers(0, n - 1), max_size=3)) if futures else set()
    rows_out: list[tuple[float, float, float, float]] = []
    offsets: list[timedelta] = []
    contracts: list[str | None] = []
    contract = 0
    for i, row in enumerate(rows):
        contract += i in rolls
        rows_out.append(row)
        offsets.append(i * DURATION[tf])
        contracts.append(f"C{contract}")
        if i in inside:
            contract += 1
            c = row[3]
            rows_out.append((c, c + 5, max(c - 5, 1), c))
            offsets.append(i * DURATION[tf] + DURATION[tf] / 3)
            contracts.append(f"C{contract}")
    spikes = frozenset(i for i in range(len(rows_out)) if draw(st.integers(0, 19)) == 0)
    bars = hl_bars(
        rows_out, tf=tf, start=MONDAY, spikes=spikes, contract=contracts if futures else None
    )
    stamps = [MONDAY + o for o in offsets]
    bars = bars.with_columns(pl.Series("ts_open", stamps, dtype=bars.schema["ts_open"]))
    return Case(bars, spikes, level, tf, tuple(contracts) if futures else None)


def sequence(result: ZigZagRun) -> list[Pivot]:
    return [*result.pivots, *([result.provisional] if result.provisional else [])]


def roll_week_case() -> Case:
    """A bucket that holds two bars (a futures roll week: two contract segments). The second
    segment confirms the high of the first, and the first confirms the low before it, so two
    pivots are confirmed in the same bucket: both have `confirmed_at` 04:00."""
    rows = [(100, 100), (110, 109), (100, 100), (104, 104), (104, 100)]
    hours = [0.0, 1.0, 2.0, 3.0, 3 + 1 / 3]
    bars = hl_bars(rows, tf=Timeframe.H1, start=MONDAY, contract=["C0", "C0", "C0", "C0", "C1"])
    stamps = [MONDAY + timedelta(hours=h) for h in hours]
    bars = bars.with_columns(pl.Series("ts_open", stamps, dtype=bars.schema["ts_open"]))
    return Case(bars, frozenset(), spec("3%"), Timeframe.H1, ("C0", "C0", "C0", "C0", "C1"))


@PROPS
@example(roll_week_case())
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
    # Not strictly: in a bucket with two bars (a roll week) two pivots can be confirmed by the two
    # bars, and a confirmation is stamped with its bucket's end.
    assert all(a <= b for a, b in pairwise(confirmed))  # type: ignore[operator]
    # A tie needs two confirming bars in one bucket: with one bar per bucket it is strict.
    starts = [bucket_start(ts, case.tf) for ts in case.bars["ts_open"]]
    if len(set(starts)) == len(starts):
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
    stamps = case.bars["ts_open"]
    # The prefix ends at a bucket boundary (a roll week has two bars in one bucket), and t is the
    # close of its last bucket.
    assume(bucket_start(stamps[n], case.tf) > bucket_start(stamps[n - 1], case.tf))
    t = bucket_end(stamps[n - 1], case.tf)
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


def minutes_for(rows: list[tuple[float, ...]], picks: dict[int, tuple[int, int]]) -> pl.DataFrame:
    """1m bars for the chosen hours: flat at the close, the low at one minute and the high at
    another."""
    parts = []
    for i, (low_at, high_at) in sorted(picks.items()):
        _, h, low, c = rows[i]
        minutes = [(c, c, c, c)] * 60
        minutes[low_at] = (c, c, low, c)
        minutes[high_at] = (c, h, c, c) if high_at != low_at else (c, h, low, c)
        parts.append(minute_bars(at(i), minutes))
    return pl.concat(parts)


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.integers(0, 10_000), st.integers(120, 800), st.integers(5, 40), st.data())
def test_resuming_from_a_checkpoint_after_a_random_revision_equals_a_full_recomputation(
    seed: int, n: int, step: int, data: st.DataObject
) -> None:
    """Over series up to 33 days (so the 30-day checkpoint pruning runs), with bars added between
    the revisions, and in a third of the cases with 1m bars deciding the ambiguous bars."""
    real = data.draw(st.integers(0, 2), label="1m bars") == 0
    rig = Rig(0, real_order=real)
    rig.rows = walk_rows(n + 60, seed, step=step)
    rig.add(n)
    stored = n
    if real:
        picks = {
            i: (data.draw(st.integers(0, 59)), data.draw(st.integers(0, 59)))
            for i in data.draw(st.sets(st.integers(max(n - 100, 0), n - 1), max_size=20))
        }
        if picks:
            with rig.candles.session() as s:
                s.upsert(BINANCE.id, Timeframe.M1, minutes_for(rig.rows, picks))
    rig.run(n - 1)
    for _ in range(data.draw(st.integers(1, 3), label="rounds")):
        revised = sorted(
            data.draw(
                st.sets(st.integers(0, stored - 1), min_size=1, max_size=3), label="revised bars"
            )
        )
        for i in revised:
            rig.revise(i, high_by=data.draw(st.integers(1, 80), label="raise the high by"))
        grown = data.draw(st.integers(0, 6), label="bars added")
        if grown:
            rig.add(grown)
            stored += grown
        # As the dispatcher sends them: each revised bucket as its own run, then the newest close.
        for i in revised:
            rig.run(i)
        rig.run(stored - 1)
    reference = Rig(0, real_order=real)
    reference.rows = rig.rows
    reference.add(stored)
    if real and Timeframe.M1 in {tf for _, tf in rig.candles.bars}:
        reference.candles.bars[(BINANCE.id, Timeframe.M1)] = rig.candles.bars[
            (BINANCE.id, Timeframe.M1)
        ]
    reference.run(stored - 1)
    for sens in Sensitivity:
        assert rig.rows_of(sens) == reference.rows_of(sens)
        assert rig.state_of(sens).state == reference.state_of(sens).state


def test_two_pivots_confirmed_in_one_bucket_are_known_together_and_not_before() -> None:
    case = roll_week_case()
    result = detect_pivots(case.bars, case.level, OhlcOrder())
    tied = [p for p in result.pivots if p.confirmed_at == MONDAY + timedelta(hours=4)]
    assert [p.kind for p in tied] == [PivotKind.LOW, PivotKind.HIGH]
    # As of the close of the bucket both are known (no look-ahead, no half a bucket); an hour
    # before neither is.
    assert confirmed_by(result.pivots, MONDAY + timedelta(hours=4))[-2:] == tied
    assert not set(tied) & set(confirmed_by(result.pivots, MONDAY + timedelta(hours=3)))
    # And a run that stops after the first segment of the bucket still gives the same results as
    # the one-shot run once the bucket closes: the step feeds whole buckets.
    zz = ZigZag(case.level, OhlcOrder())
    got = zz.feed(case.bars.slice(0, 4)) + zz.feed(case.bars.slice(4, 1))
    assert tuple(got) == result.pivots
