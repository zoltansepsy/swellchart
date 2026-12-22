"""Property tests: any split of the bars gives the same fill state, equal to a per-bar reference."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.domain import Direction, GapKind, GapTier
from swellchart.gaps.fills import FillGap, FillState, MinuteArrays, advance, result_of
from tests.data_fakes import minute_bars

MIN = timedelta(minutes=1)
START = datetime(2026, 12, 14, 0, 0, tzinfo=UTC)


def reference(gap: FillGap, bars: MinuteArrays) -> FillState:
    """The rules, one bar at a time."""
    up = gap.direction is Direction.UP
    t = gap.fill_target
    c, lo, hi, deep, far = gap.contract_symbol, gap.near, gap.near, gap.near, gap.near
    for k in range(len(bars)):
        if bars.ts[k] < gap.scan_from:
            continue
        o, h, low, bc = float(bars.o[k]), float(bars.h[k]), float(bars.l[k]), bars.contract[k]
        if bc != c:
            c, lo, hi = bc, low, h
        else:
            lo, hi = min(lo, low), max(hi, h)
        if lo <= t <= hi:
            far = max(far, o) if up else min(far, o)
            return FillState(bc, lo, hi, t, far, bars.ts[k] + MIN)
        if up:
            far = max(far, h)
            if lo > t:
                deep = min(deep, lo)
        else:
            far = min(far, low)
            if hi < t:
                deep = max(deep, hi)
    return FillState(c, lo, hi, deep, far, None)


@st.composite
def scenario(draw: st.DrawFn) -> tuple[FillGap, MinuteArrays, list[int]]:
    n = draw(st.integers(1, 60))
    price = draw(st.floats(80, 120))
    rows: list[tuple[float, ...]] = []
    contracts: list[str | None] = []
    spikes: list[int] = []
    contract = draw(st.sampled_from(["Z", "F", None]))
    for i in range(n):
        o = price
        price = max(1.0, price + draw(st.floats(-4, 4)))
        h = max(o, price) + draw(st.floats(0, 3))
        low = min(o, price) - draw(st.floats(0, 3))
        rows.append((o, h, max(low, 0.5), price))
        if draw(st.integers(0, 9)) == 0:
            contract = draw(st.sampled_from(["Z", "F", None]))
        contracts.append(contract)
        if draw(st.integers(0, 14)) == 0:
            spikes.append(i)
    up = draw(st.booleans())
    zl = draw(st.floats(85, 100))
    zh = zl + draw(st.floats(0.5, 20))
    kind = draw(st.sampled_from([GapKind.CME_SESSION, GapKind.FVG]))
    gap = FillGap(
        1, kind, GapTier.PRIMARY, Direction.UP if up else Direction.DOWN, zl, zh,
        zl if up else zh, draw(st.sampled_from(["Z", "F", None])), START + 5 * MIN,
    )  # fmt: skip
    bars = MinuteArrays.of(minute_bars(START, rows, contract=contracts, spikes=spikes))
    splits = sorted(draw(st.lists(st.integers(0, n + 2), max_size=4)))
    return gap, bars, splits


@given(scenario())
@settings(max_examples=200, deadline=None)
def test_any_split_equals_one_pass_equals_the_reference(
    case: tuple[FillGap, MinuteArrays, list[int]],
) -> None:
    gap, bars, splits = case
    far_future = START + timedelta(days=1)
    whole = advance(gap, FillState.start(gap), bars, gap.scan_from, far_future)
    assert whole == reference(gap, bars)
    state = FillState.start(gap)
    cut = gap.scan_from
    for s in splits:
        nxt = START + s * MIN
        if nxt > cut:
            state = advance(gap, state, bars, cut, nxt)
            cut = nxt
    state = advance(gap, state, bars, cut, far_future)
    assert state == whole
    r = result_of(gap, state)
    assert 0.0 <= r.fill_pct <= 1.0
    assert (r.filled_at is not None) == (r.fill_pct == 1.0)
    assert r.max_excursion >= 0.0
    assert math.isfinite(state.seg_low)
    assert math.isfinite(state.seg_high)
