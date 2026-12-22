from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import timedelta

import polars as pl
import pytest

from swellchart.data.frame import conform
from swellchart.domain import Direction, Guideline, Pattern, Timeframe
from swellchart.waves.guidelines import (
    ACCEPT_BAND_SCORE,
    BarContext,
    fib_closeness,
    guideline_scores,
)
from swellchart.waves.measure import Geometry
from swellchart.waves.model import WaveCount
from swellchart.waves.subwaves import SubwaveChecker
from tests.wave_fakes import ALL_FAMILIES, DOWN, T0, UP, finer, wave_count

S = ALL_FAMILIES
IMP, ZIG, FLAT = Pattern.IMPULSE, Pattern.ZIGZAG, Pattern.FLAT
G = Guideline


def scores(
    count: WaveCount,
    bars: BarContext | None = None,
    inner: dict[int, list[float]] | None = None,
) -> dict[Guideline, float]:
    from swellchart.waves.rules import validate

    checker = SubwaveChecker(finer(count, inner), S) if inner else None
    v = validate(count, S, checker)
    return guideline_scores(count, Geometry.of(count), v, S, bars)


def imp(prices: Sequence[float], *, prog: bool = False, direction: Direction = UP) -> WaveCount:
    return wave_count(IMP, prices, direction, in_progress=prog)


# ---- fib_closeness -----------------------------------------------------------------------------


def test_fib_closeness() -> None:
    assert fib_closeness(0.618, [0.618], 0.05) == 1.0
    assert fib_closeness(0.7, [(0.6, 0.8)], 0.05) == 1.0
    assert fib_closeness(0.668, [0.618], 0.05) == pytest.approx(math.exp(-1))
    assert fib_closeness(0.85, [(0.6, 0.8)], 0.05) == pytest.approx(math.exp(-1))
    assert fib_closeness(0.55, [(0.6, 0.8)], 0.05) == pytest.approx(math.exp(-1))
    assert fib_closeness(1.0, [0.5, 1.0, 1.5], 0.05) == 1.0  # the nearest target wins
    assert fib_closeness(0.9, [0.5, 1.0], 0.05) == pytest.approx(math.exp(-4))


# ---- impulse -----------------------------------------------------------------------------------


def test_w2_w3_w4() -> None:
    assert scores(imp([100, 200, 138.2]))[G.W2_RETRACE] == pytest.approx(1.0)
    assert scores(imp([100, 200, 161.8]))[G.W2_RETRACE] == pytest.approx(
        ACCEPT_BAND_SCORE, abs=0.01
    )
    assert scores(imp([100, 200, 110]))[G.W2_RETRACE] == pytest.approx(
        0.5 * math.exp(-(((0.9 - 0.786) / 0.05) ** 2))
    )
    assert scores(imp([100, 200, 150, 311.8]))[G.W3_EXTENSION] == pytest.approx(1.0)
    assert scores(imp([100, 200, 150, 311.8, 311.8 - 0.382 * 161.8]))[
        G.W4_RETRACE
    ] == pytest.approx(1.0)


def test_w5_branches() -> None:
    # wave 3 = 1.8 x wave 1 (extended): only equal-to-wave-1 and 0.618 of waves 1-3 count
    ext = [100, 200, 150, 330, 280]
    assert scores(imp([*ext, 380]))[G.W5_LENGTH] == pytest.approx(1.0)  # L5 = L1
    assert scores(imp([*ext, 280 + 0.618 * 230]))[G.W5_LENGTH] == pytest.approx(1.0)
    only_618_of_w1 = scores(imp([*ext, 280 + 161.8]))[G.W5_LENGTH]  # 1.618 x L1: not preferred
    assert only_618_of_w1 < 0.1  # 1.618 x wave 1 is far from 1.0 and from 0.618 of waves 1-3
    # wave 3 = 1.2 x wave 1 (did not extend): 1.618 x wave 1 now counts
    plain = [100, 200, 150, 270, 230]
    assert scores(imp([*plain, 230 + 161.8]))[G.W5_LENGTH] == pytest.approx(1.0)


def test_alternation() -> None:
    day = 86400
    assert day > 0
    # deep and fast wave 2 (0.9 in 4 days), shallow and slow wave 4 (0.3 in 8 days)
    from swellchart.domain import PivotKind
    from swellchart.waves.model import Point

    def build(p: list[float], days: list[float]) -> WaveCount:
        pts: list[Point] = []
        t = 0.0
        kind = PivotKind.LOW
        for price, d in zip(p, days, strict=True):
            t += d
            ts = T0 + timedelta(days=t)
            pts.append(Point(ts, price, kind, ts + timedelta(days=1)))
            kind = PivotKind.HIGH if kind is PivotKind.LOW else PivotKind.LOW
        return WaveCount(IMP, UP, tuple(pts), "linear")

    count = build([100, 200, 110, 300, 270, 400], [0, 10, 4, 10, 8, 10])
    assert scores(count)[G.ALTERNATION] == pytest.approx(1.0)
    same = build([100, 200, 150, 300, 225, 400], [0, 10, 5, 10, 5, 10])
    assert scores(same)[G.ALTERNATION] == pytest.approx(0.0)
    # deeper wave 2 but also the slower one: the time half is 0
    slow = build([100, 200, 110, 300, 270, 400], [0, 10, 8, 10, 4, 10])
    assert scores(slow)[G.ALTERNATION] == pytest.approx(0.5 * min(1.0, (0.9 - 0.3) / 0.236))


# ---- bars --------------------------------------------------------------------------------------


def daily_ctx(
    n: int = 60,
    *,
    volume: Sequence[float] | None = None,
    rsi: Sequence[float | None] | None = None,
    hist: Sequence[float | None] | None = None,
    atr: float | None = 2.0,
) -> BarContext:
    ts = tuple(T0 + timedelta(days=i) for i in range(n))
    return BarContext(
        as_of=None,
        ts=ts,
        volume=tuple(volume) if volume is not None else (1.0,) * n,
        rsi=tuple(rsi) if rsi is not None else (None,) * n,
        macd_hist=tuple(hist) if hist is not None else (None,) * n,
        atr_linear=(atr,) * n,
        atr_log=(atr,) * n,
    )


def test_channel() -> None:
    bars = daily_ctx()
    on_line = [100, 110, 104, 125, 118, 139]  # line at P5 = y3 + y4 - y2 = 139 (equal gaps)
    assert scores(imp(on_line), bars)[G.CHANNEL] == pytest.approx(1.0)
    off = [100, 110, 104, 125, 118, 141]
    assert scores(imp(off), bars)[G.CHANNEL] == pytest.approx(math.exp(-1))
    assert G.CHANNEL not in scores(imp(on_line), daily_ctx(atr=None))
    assert G.CHANNEL not in scores(imp(on_line), daily_ctx(atr=0.0))
    assert G.CHANNEL not in scores(imp(on_line))  # no bars
    assert G.CHANNEL not in scores(imp(on_line), daily_ctx(n=40))  # P5's bar missing


def momentum_series(
    peaks: dict[int, float], at_p: dict[int, float], base: float, n: int = 60
) -> list[float]:
    """A series at `base` with the value `peaks[w]` at the middle bar of wave w and `at_p[i]` at
    the bar of point P_i (bars are 10 per wave)."""
    out = [base] * n
    for w, v in peaks.items():
        out[10 * (w - 1) + 5] = v
    for i, v in at_p.items():
        out[10 * i] = v
    return out


def test_momentum() -> None:
    prices = [100, 110, 104, 125, 118, 139]
    rsi = momentum_series({1: 60, 3: 80, 5: 70}, {3: 75, 5: 65}, 50)
    hist = momentum_series({1: 1, 3: 3, 5: 2}, {}, 0)
    assert scores(imp(prices), daily_ctx(rsi=rsi, hist=hist))[G.MOMENTUM] == pytest.approx(1.0)
    # RSI at P5 is above its P3 value: no divergence, one of four parts fails
    rsi2 = momentum_series({1: 60, 3: 80, 5: 70}, {3: 75, 5: 78}, 50)
    assert scores(imp(prices), daily_ctx(rsi=rsi2, hist=hist))[G.MOMENTUM] == pytest.approx(0.75)
    # only waves 1-3 complete: two parts
    assert scores(imp(prices[:4]), daily_ctx(rsi=rsi, hist=hist))[G.MOMENTUM] == pytest.approx(1.0)
    weak3 = momentum_series({1: 60, 3: 55}, {}, 50)
    assert scores(imp(prices[:4]), daily_ctx(rsi=weak3, hist=hist))[G.MOMENTUM] == pytest.approx(
        0.5
    )
    # a mirrored down count with mirrored series scores the same
    down = imp([300 - p for p in prices], direction=DOWN)
    mir_rsi = [100 - v for v in rsi]
    mir_hist = [-v for v in hist]
    assert scores(down, daily_ctx(rsi=mir_rsi, hist=mir_hist))[G.MOMENTUM] == pytest.approx(1.0)


def test_momentum_is_absent_without_indicator_values() -> None:
    assert G.MOMENTUM not in scores(imp([100, 110, 104, 125, 118, 139]), daily_ctx())
    assert G.MOMENTUM not in scores(imp([100, 110, 104, 125]))


def test_volume() -> None:
    vol = [1.0] * 60
    for i in range(1, 11):
        vol[i] = 10.0
    for i in range(21, 31):
        vol[i] = 15.0
    for i in range(41, 51):
        vol[i] = 10.0
    prices = [100, 110, 104, 125, 118, 139]
    assert scores(imp(prices), daily_ctx(volume=vol))[G.VOLUME] == pytest.approx(1.0)
    for i in range(21, 31):
        vol[i] = 5.0
    assert scores(imp(prices), daily_ctx(volume=vol))[G.VOLUME] == pytest.approx(0.5)
    assert G.VOLUME not in scores(imp(prices), daily_ctx(volume=[0.0] * 60))
    assert G.VOLUME not in scores(imp(prices))


def test_only_complete_waves_are_scored() -> None:
    s = scores(imp([100, 200, 150, 250], prog=True))
    assert G.W2_RETRACE in s
    assert G.W3_EXTENSION not in s


# ---- zigzag and flat --------------------------------------------------------------------------


def test_zigzag_guidelines() -> None:
    s = scores(wave_count(ZIG, [100, 200, 150, 250]))
    assert s[G.ZIGZAG_B_RETRACE] == 1.0  # 50% is in the band
    assert s[G.ZIGZAG_C_VS_A] == pytest.approx(1.0)  # C = 1.0 x A
    assert G.W2_RETRACE not in s


def test_flat_guidelines_by_variant() -> None:
    regular = scores(wave_count(FLAT, [100, 200, 105, 210]))  # B 0.95, C 1.05 of A
    assert regular[G.FLAT_B_RETRACE] == 1.0
    assert regular[G.FLAT_C_VS_A] == 1.0
    expanded = scores(wave_count(FLAT, [100, 200, 70, 231.8]))  # B 1.3, C 1.618
    assert expanded[G.FLAT_B_RETRACE] == 1.0
    assert expanded[G.FLAT_C_VS_A] == pytest.approx(1.0, abs=1e-6)
    running = scores(wave_count(FLAT, [100, 200, 80, 190]))  # B 1.2 (expanded), C 0.9: running
    assert running[G.FLAT_B_RETRACE] > 0.4
    assert running[G.FLAT_C_VS_A] == 1.0  # C is 1.1 x A in length, inside the regular band
    assert G.FLAT_B_RETRACE not in scores(wave_count(FLAT, [100, 200, 105], in_progress=True))


# ---- subdivision -------------------------------------------------------------------------------


def test_subdivision() -> None:
    prices = [100, 110, 104, 125, 118, 130]
    five = scores(imp(prices), inner={3: [110, 106, 118, 112]})
    assert five[G.SUBDIVISION] == 1.0
    nine = scores(imp(prices), inner={3: [108, 106, 111, 109, 118, 114, 120, 117]})
    assert nine[G.SUBDIVISION] == 1.0  # more legs that group into the structure still match
    three_legs = scores(imp(prices), inner={3: [110, 106]})
    assert three_legs[G.SUBDIVISION] == 0.0
    assert G.SUBDIVISION not in scores(imp(prices))


# ---- BarContext.of -----------------------------------------------------------------------------


def candles(n: int, tf_hours: int = 4) -> pl.DataFrame:
    rows = []
    for i in range(n):
        ts = T0 + timedelta(hours=tf_hours * i)
        rows.append(
            {
                "ts_open": ts,
                "o": 100.0 + i,
                "h": 102.0 + i,
                "l": 99.0 + i,
                "c": 101.0 + i,
                "v": 10.0,
            }
        )
    return conform(pl.DataFrame(rows))


def test_bar_context_drops_spikes_and_cuts_at_as_of() -> None:
    frame = candles(30).with_columns(pl.col("ts_open").alias("t")).drop("t")
    frame = frame.with_columns(
        pl.when(pl.col("ts_open") == T0 + timedelta(hours=8))
        .then(True)
        .otherwise(False)
        .alias("is_spike")
    )
    ctx = BarContext.of(frame, timeframe=Timeframe.H4)
    assert len(ctx.ts) == 29
    assert T0 + timedelta(hours=8) not in ctx.ts
    assert ctx.index(T0) == 0
    assert ctx.index(T0 + timedelta(hours=8)) is None
    assert ctx.index(T0 + timedelta(hours=12)) == 2
    assert ctx.wave_bars(T0, T0 + timedelta(hours=12)) == range(1, 3)
    assert ctx.wave_bars(T0, T0 + timedelta(hours=8)) is None
    assert ctx.rsi[0] is None
    assert ctx.atr_linear[20] is not None
    assert ctx.atr_log[20] is not None
    assert ctx.atr(20, "linear") == ctx.atr_linear[20]
    assert ctx.atr(20, "log") == ctx.atr_log[20]
    cut = BarContext.of(frame, timeframe=Timeframe.H4, as_of=T0 + timedelta(hours=4 * 10))
    assert cut.ts[-1] == T0 + timedelta(hours=4 * 9)  # the bar opening at 36h closes at 40h
    assert cut.as_of == T0 + timedelta(hours=40)
    early = BarContext.of(frame, timeframe=Timeframe.H4, as_of=T0 + timedelta(hours=40, minutes=-1))
    assert early.ts[-1] == T0 + timedelta(hours=4 * 8)


def test_scoring_a_rejected_count_with_equal_prices_does_not_divide_by_zero() -> None:
    s = scores(imp([100, 100, 100, 100, 100]))
    assert G.W2_RETRACE not in s
    assert G.ALTERNATION not in s


def test_flat_scores_are_continuous_across_the_regular_expanded_split() -> None:
    regular = wave_count(FLAT, [9000, 10000, 8950, 10100])  # B = 105.0% of A
    expanded = wave_count(FLAT, [9000, 10000, 8949, 10099])  # B = 105.1%
    assert scores(regular)[G.FLAT_B_RETRACE] == pytest.approx(1.0)
    a, b = scores(regular), scores(expanded)
    for gl in (G.FLAT_B_RETRACE, G.FLAT_C_VS_A):
        assert a[gl] == pytest.approx(b[gl], abs=0.01)


def test_an_unresolved_five_does_not_outrank_a_verified_one() -> None:
    prices = [100, 110, 104, 125, 118, 130]
    hint = scores(imp(prices), inner={5: [124, 121, 127, 123.5]})  # a possible diagonal
    assert G.SUBDIVISION not in hint
    verified = scores(imp(prices), inner={5: [122, 120, 127, 124, 126, 125]})  # 7 legs, matched
    assert verified[G.SUBDIVISION] == 1.0  # verified and matched, like the exact five
    five = scores(imp(prices), inner={5: [122, 120, 127, 124]})
    assert five[G.SUBDIVISION] == 1.0


# ---- v2 patterns (#23) -------------------------------------------------------------------------

LD, ED, TRI, CMB = (
    Pattern.LEADING_DIAGONAL,
    Pattern.ENDING_DIAGONAL,
    Pattern.CONTRACTING_TRIANGLE,
    Pattern.COMBINATION,
)


def test_diagonal_retrace_scores_waves_two_and_four_against_the_band() -> None:
    # Wave 2 retraces 0.7 of wave 1 (inside 0.66-0.81); wave 4 0.56 of wave 3 (below the band).
    count = wave_count(LD, [100, 110, 103, 111.5, 106.75, 112.5])
    sc = scores(count)
    band = [(0.66, 0.81)]
    expect = (
        fib_closeness(7 / 10, band, S.fib_sigma) + fib_closeness(4.75 / 8.5, band, S.fib_sigma)
    ) / 2
    assert sc[G.DIAGONAL_RETRACE] == pytest.approx(expect)
    assert scores(wave_count(ED, [100, 110, 103, 111.5, 106.75, 112.5]))[G.DIAGONAL_RETRACE] == (
        pytest.approx(expect)
    )


def ld_with_retraces(r2: float, r4: float) -> WaveCount:
    """A leading diagonal's first four waves with the given retracements of waves 1 and 3."""
    p2 = 110 - 10 * r2
    p3 = 111.0
    return wave_count(LD, [100, 110, p2, p3, p3 - r4 * (p3 - p2)], in_progress=False)


def test_diagonal_retrace_band_edges() -> None:
    for r, want in [(0.66, 1.0), (0.81, 1.0), (0.735, 1.0)]:
        assert scores(ld_with_retraces(r, r))[G.DIAGONAL_RETRACE] == pytest.approx(want)
    below = scores(ld_with_retraces(0.5, 0.5))[G.DIAGONAL_RETRACE]
    above = scores(ld_with_retraces(0.95, 0.95))[G.DIAGONAL_RETRACE]
    assert 0 < below < 1
    assert 0 < above < 1


def test_diagonal_retrace_is_the_mean_of_both_retracements() -> None:
    both = scores(ld_with_retraces(0.7, 0.5))[G.DIAGONAL_RETRACE]
    one = scores(ld_with_retraces(0.5, 0.5))[G.DIAGONAL_RETRACE]
    assert one < both < 1.0


def test_diagonal_retrace_is_absent_until_wave_four_is_complete() -> None:
    assert G.DIAGONAL_RETRACE not in scores(wave_count(LD, [100, 110, 103], in_progress=True))
    assert G.DIAGONAL_RETRACE not in scores(wave_count(LD, [100, 110, 103, 111], in_progress=True))
    assert G.DIAGONAL_RETRACE in scores(ld_with_retraces(0.7, 0.7))


def test_triangle_legs_scores_each_leg_against_the_previous() -> None:
    # Legs 10, 7, 5, 3.5, 2.5: ratios 0.7, 0.714, 0.7, 0.714: all inside 0.618-0.8.
    count = wave_count(TRI, [100, 110, 103, 108, 104.5, 107])
    assert scores(count)[G.TRIANGLE_LEGS] == pytest.approx(1.0)
    # A second leg of 0.4 of the first scores low; the mean covers the complete legs only.
    low = scores(wave_count(TRI, [100, 110, 106, 109]))[G.TRIANGLE_LEGS]
    band = [(0.618, 0.8)]
    first = fib_closeness(0.4, band, S.fib_sigma)
    second = fib_closeness(3 / 4, band, S.fib_sigma)  # leg C is 3 against B's 4
    assert low == pytest.approx((first + second) / 2)
    assert low < 1.0


def test_triangle_legs_are_absent_until_wave_b_is_complete() -> None:
    assert G.TRIANGLE_LEGS not in scores(wave_count(TRI, [100, 110, 103], in_progress=True))
    assert G.TRIANGLE_LEGS in scores(wave_count(TRI, [100, 110, 103, 108], in_progress=True))


def test_combination_legs_score_y_against_w_and_z_against_y() -> None:
    double = wave_count(CMB, [100, 110, 105, 115])  # Y = W: ratio 1.0
    assert scores(double)[G.COMBINATION_LEGS] == pytest.approx(1.0)
    triple = wave_count(CMB, [100, 110, 105, 115, 109, 117])  # Y = W, Z = 0.8 of Y
    z = fib_closeness(0.8, [0.618, 1.0, 1.618], S.fib_sigma)
    assert scores(triple)[G.COMBINATION_LEGS] == pytest.approx((1.0 + z) / 2)
    assert G.COMBINATION_LEGS not in scores(wave_count(CMB, [100, 110, 105], in_progress=False))


def test_the_new_guidelines_apply_their_weights() -> None:
    from swellchart.waves.scoring import evaluate

    count = wave_count(TRI, [100, 110, 103, 108])
    base = evaluate(count, S)
    weighted = evaluate(
        count, ALL_FAMILIES.model_copy(update={"guideline_weights": {G.TRIANGLE_LEGS: 0.0}})
    )
    assert base.score is not None
    assert weighted.score is not None
    assert G.TRIANGLE_LEGS in base.score.breakdown
    assert base.score.value != weighted.score.value


def test_subdivision_of_v2_matches_with_extra_legs_is_a_match() -> None:
    count = wave_count(TRI, [100, 110, 103, 109, 105, 108])
    inner: dict[int, list[float]] = {1: [104, 102], 3: [106, 104]}
    sc = scores(count, inner=inner)
    assert sc[G.SUBDIVISION] == 1.0
