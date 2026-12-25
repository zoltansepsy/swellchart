"""No emitted scenario breaks a hard rule, whatever the pivots (spec: Backtesting › Tests)."""

from __future__ import annotations

from datetime import timedelta

import polars as pl
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from swellchart.domain import Direction, PivotKind, Sensitivity
from swellchart.swings.model import Pivot
from swellchart.waves.progress import reaction, wave_ended
from swellchart.waves.rules import validate
from swellchart.waves.search import (
    Candidate,
    LevelInput,
    SearchOutput,
    run_search,
    select_anchors,
)
from swellchart.waves.subwaves import SubwaveChecker
from tests.scenario_fakes import T0, level, pivots, search_input
from tests.wave_fakes import ALL_FAMILIES

S = ALL_FAMILIES
STEP = timedelta(hours=4)
COARSE, MEDIUM = Sensitivity.COARSE, Sensitivity.MEDIUM


Fractions = tuple[float, float] | None


@st.composite
def sequences(draw: st.DrawFn) -> tuple[list[float], list[Fractions], bool, float | None]:
    n = draw(st.integers(min_value=5, max_value=18))
    prices = draw(st.lists(st.floats(min_value=50, max_value=200), min_size=n, max_size=n))
    inner = draw(
        st.lists(
            st.none()
            | st.tuples(
                st.floats(min_value=0.4, max_value=0.95), st.floats(min_value=0.05, max_value=0.3)
            ),
            min_size=n - 1,
            max_size=n - 1,
        )
    )
    start_high = draw(st.booleans())
    provisional = draw(st.none() | st.floats(min_value=0.5, max_value=80))
    return prices, inner, start_high, provisional


def alternate(prices: list[float]) -> list[float]:
    """Make the prices alternate: a low is below its neighbours, a high above (what a ZigZag
    guarantees)."""
    out = list(prices)
    for i in range(1, len(out)):
        if i % 2 == 1 and out[i] <= out[i - 1]:
            out[i] = out[i - 1] + 1.0 + (i % 3)
        elif i % 2 == 0 and out[i] >= out[i - 1]:
            out[i] = out[i - 1] - 1.0 - (i % 3)
    shift = 1.0 - min(out)
    return [p + shift + 50.0 for p in out]


def _bars_through(coarse: tuple[Pivot, ...], prov: Pivot | None) -> pl.DataFrame:
    """One 4h bar per pivot (and the provisional), each holding its pivot as its extreme."""
    pts = [*coarse, *([prov] if prov is not None else [])]
    rows = []
    for p in pts:
        high = p.kind is PivotKind.HIGH
        rows.append(
            (
                p.ts,
                p.price - 0.5 if high else p.price + 0.5,
                p.price if high else p.price + 1.0,
                p.price - 1.0 if high else p.price,
                p.price - 0.5 if high else p.price + 0.5,
            )
        )
    return pl.DataFrame(
        {
            "ts_open": [r[0] for r in rows],
            "o": [r[1] for r in rows],
            "h": [r[2] for r in rows],
            "l": [r[3] for r in rows],
            "c": [r[4] for r in rows],
            "v": [1.0] * len(rows),
            "is_spike": [False] * len(rows),
        }
    ).with_columns(pl.col("ts_open").dt.cast_time_unit("us").dt.replace_time_zone("UTC"))


@pytest.mark.parametrize("share", [0.0, 0.236, 0.382])
@settings(
    max_examples=50,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(sequences())
def test_every_candidate_passes_the_rules_again(
    share: float,
    seq: tuple[list[float], list[Fractions], bool, float | None],
) -> None:
    waves = S.model_copy(update={"move_on_retrace": share})
    prices, inner, start_high, provisional = seq
    first = PivotKind.HIGH if start_high else PivotKind.LOW
    prices = alternate(prices)
    if start_high:
        top = max(prices) + min(prices)
        prices = [top - p for p in prices]
    coarse = pivots(prices, first=first, step=STEP * 3)
    # Finer pivots: the coarse ones plus, between some neighbours, two inner pivots inside their
    # range, so both levels are consistent zigzags.
    fine: list[Pivot] = []
    for i, p in enumerate(coarse):
        fine.append(p)
        pair = inner[i] if i < len(coarse) - 1 else None
        if pair is None:
            continue
        nxt = coarse[i + 1]
        span = nxt.price - p.price  # signed: up for a low -> high
        gap = (nxt.ts - p.ts) / 3
        first = PivotKind.LOW if p.kind is PivotKind.HIGH else PivotKind.HIGH
        second = PivotKind.LOW if first is PivotKind.HIGH else PivotKind.HIGH
        f_far, f_near = pair
        for j, (kind, f) in enumerate(((first, f_far), (second, f_near)), start=1):
            ts = p.ts + gap * j
            fine.append(Pivot(ts, p.price + span * f, kind, ts + STEP // 2))
    fine.sort(key=lambda x: x.ts)
    prov = None
    if provisional is not None:
        last = coarse[-1]
        kind = PivotKind.LOW if last.kind is PivotKind.HIGH else PivotKind.HIGH
        # An unconfirmed extreme lies on its side of the last pivot, like a ZigZag's.
        move = provisional if kind is PivotKind.HIGH else -min(provisional, last.price - 1.0)
        prov = Pivot(last.ts + STEP, last.price + move, kind, None)
    as_of = coarse[-1].ts + 4 * STEP
    levels = {COARSE: level(COARSE, coarse, prov), MEDIUM: level(MEDIUM, fine)}
    inp = search_input(levels, as_of, _bars_through(coarse, prov))
    anchors = select_anchors(levels, waves.max_anchors_per_timeframe)
    out = run_search(inp, waves, None, anchors, clock=lambda: 0.0, deadline=1e18)

    assert len(out.candidates) <= S.stored_per_timeframe
    assert len(out.confidences) == len(out.candidates)
    if out.candidates:
        assert abs(sum(out.confidences) - 1.0) < 1e-9
        assert all(0.0 <= c <= 1.0 for c in out.confidences)
    # Ranked by score to the hundredth: the tie-break orders counts within half a hundredth.
    assert [round(c.score, 2) for c in out.candidates] == sorted(
        (round(c.score, 2) for c in out.candidates), reverse=True
    )
    for c in out.candidates:
        checker = SubwaveChecker(
            [*levels[MEDIUM].pivots] if c.sensitivity is COARSE else [], S, as_of=as_of
        )
        assert c.evaluation.validation.accepted
        c.count.check_as_of(as_of)
        if c.sensitivity is COARSE:
            assert validate(c.count, S, checker).accepted
        if c.count.last_in_progress:
            start = c.count.points[-2]
            up = c.count.wave_direction(c.count.waves) is Direction.UP
            own = levels[c.sensitivity]
            later = [p for p in (*own.pivots, own.provisional) if p is not None and p.ts > start.ts]
            assert all((p.price >= start.price) if up else (p.price <= start.price) for p in later)
    assert as_of >= T0
    # A complete count that price has gone past is over: nothing after its end goes beyond it.
    for c in out.candidates:
        if c.count.last_in_progress:
            continue
        end = c.count.points[-1]
        end_up = c.count.wave_direction(c.count.waves) is Direction.UP
        after = [q.price for q in (*coarse, prov) if q is not None and q.ts > end.ts]
        assert all((x <= end.price) if end_up else (x >= end.price) for x in after)

    if share > 0:
        _no_ended_wave_next_to_its_finished_reading(out, levels, share)


def _no_ended_wave_next_to_its_finished_reading(
    out: SearchOutput, levels: dict[Sensitivity, LevelInput], share: float
) -> None:
    def key(c: Candidate) -> tuple[object, ...]:
        points = tuple(p.ts for p in c.count.points)
        return (c.sensitivity, c.count.pattern, c.count.direction, points)

    finished = {key(c) for c in out.candidates if not c.count.last_in_progress}
    for c in out.candidates:
        if not c.count.last_in_progress:
            continue
        own = levels[c.sensitivity]
        r = reaction(c.count.points[-1], own.pivots, own.provisional, c.count.scale)
        assert c.overrun is wave_ended(c.count, r, share)
        if c.overrun:
            assert key(c) not in finished
