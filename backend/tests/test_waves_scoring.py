from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

import polars as pl
import pytest

from swellchart.data.frame import conform
from swellchart.domain import Guideline, Pattern, Timeframe
from swellchart.settings import WaveSettings
from swellchart.waves.guidelines import BarContext
from swellchart.waves.model import Structure
from swellchart.waves.rules import validate
from swellchart.waves.scoring import (
    Penalty,
    Score,
    combine,
    evaluate,
    oversized,
    score,
    with_extra,
)
from swellchart.waves.subwaves import SubwaveCheck, SubwaveChecker, SubwaveStatus
from tests.wave_fakes import T0, finer, wave_count

G = Guideline
ZIG, FLAT, IMP = Pattern.ZIGZAG, Pattern.FLAT, Pattern.IMPULSE
ZZ = [100, 200, 150, 300]  # B 50% (score 1), C 150% of A (score exp(-5.57...))
NOPRIOR = WaveSettings(score_prior_weight=0)
C_SCORE = math.exp(-(((1.5 - 1.618) / 0.05) ** 2))


def test_weighted_mean() -> None:
    s = score_of(ZZ, NOPRIOR)
    assert s.mean == pytest.approx((1 + C_SCORE) / 2)
    assert list(s.breakdown) == [G.ZIGZAG_B_RETRACE, G.ZIGZAG_C_VS_A]
    heavy = score_of(ZZ, WaveSettings(score_prior_weight=0, guideline_weights={G.ZIGZAG_C_VS_A: 3}))
    assert heavy.mean == pytest.approx((1 + 3 * C_SCORE) / 4)
    off = score_of(ZZ, WaveSettings(score_prior_weight=0, guideline_weights={G.ZIGZAG_C_VS_A: 0}))
    assert off.mean == pytest.approx(1.0)
    none = score_of(
        ZZ,
        WaveSettings(
            score_prior_weight=0, guideline_weights={G.ZIGZAG_C_VS_A: 0, G.ZIGZAG_B_RETRACE: 0}
        ),
    )
    assert none.mean == 0.5  # no evidence at all: the neutral score
    triple = score_of(
        ZZ,
        WaveSettings(
            score_prior_weight=0, guideline_weights={G.ZIGZAG_C_VS_A: 3, G.ZIGZAG_B_RETRACE: 3}
        ),
    )
    assert triple.mean == pytest.approx(score_of(ZZ, NOPRIOR).mean)


def score_of(prices: Sequence[float], settings: WaveSettings, pattern: Pattern = ZIG) -> Score:
    count = wave_count(pattern, prices)
    return score(count, validate(count, settings), settings)


def test_unresolved_penalty_scales_with_the_share_of_unchecked_waves() -> None:
    s = WaveSettings()
    full = score_of(ZZ, s)
    assert full.penalties == {
        Penalty.UNRESOLVED_SUBWAVES: pytest.approx(s.unresolved_subwave_penalty)
    }
    assert full.value == pytest.approx(full.mean - 0.10)
    # Four complete waves, two of them (1 and 3) shown as a five: half unresolved.
    count = wave_count(IMP, [100, 110, 104, 125, 118])
    checker = SubwaveChecker(finer(count, {1: [103, 101, 108, 106], 3: [110, 106, 118, 112]}), s)
    v = validate(count, s, checker)
    assert score(count, v, s).penalties == {Penalty.UNRESOLVED_SUBWAVES: pytest.approx(0.05)}


def test_running_flat_penalty() -> None:
    s = WaveSettings()
    result = score_of([100, 200, 80, 190], s, FLAT)
    assert result.penalties[Penalty.RUNNING_FLAT] == 0.25
    assert result.value == pytest.approx(result.mean - 0.25 - 0.10)
    regular = score_of([100, 200, 105, 210], s, FLAT)
    assert Penalty.RUNNING_FLAT not in regular.penalties


def test_zero_penalties_are_not_listed_and_value_may_be_negative() -> None:
    none = score_of(ZZ, WaveSettings(unresolved_subwave_penalty=0, running_flat_penalty=0))
    assert none.penalties == {}
    assert none.value == none.mean
    heavy = WaveSettings(unresolved_subwave_penalty=1, running_flat_penalty=1)
    assert score_of([100, 200, 80, 190], heavy, FLAT).value < 0


def test_extra_guidelines() -> None:
    s = NOPRIOR
    count = wave_count(ZIG, ZZ)
    v = validate(count, s)
    base = score(count, v, s)
    with_extra = score(count, v, s, extra={G.W2_RETRACE: 0.5})
    assert with_extra.breakdown[G.W2_RETRACE] == 0.5
    assert next(iter(with_extra.breakdown)) is G.W2_RETRACE  # enum order
    assert with_extra.mean == pytest.approx((base.mean * 2 + 0.5) / 3)
    for bad in (-0.01, 1.01):
        with pytest.raises(ValueError, match="between 0 and 1"):
            score(count, v, s, extra={G.W2_RETRACE: bad})


def test_with_extra_is_the_same_as_scoring_with_extra() -> None:
    s = WaveSettings()
    count = wave_count(ZIG, ZZ)
    v = validate(count, s)
    extra = {G.FIT_WITH_PARENT: 0.25, G.GAP_CONFLUENCE: 1.0}
    assert with_extra(score(count, v, s), extra, s) == score(count, v, s, extra=extra)
    base = score(count, v, s)
    assert with_extra(base, {}, s) == base
    with pytest.raises(ValueError, match="between 0 and 1"):
        with_extra(base, {G.FIT_WITH_PARENT: 1.5}, s)


def test_combine_numbers_with_the_prior() -> None:
    s = WaveSettings(score_prior_weight=2)
    assert combine({G.W2_RETRACE: 0.8}, {}, s).value == pytest.approx(0.6)
    assert combine({G.W2_RETRACE: 0.8, G.FIT_WITH_PARENT: 1.0}, {}, s).value == pytest.approx(0.7)
    assert combine({G.W2_RETRACE: 0.8, G.FIT_WITH_PARENT: 0.0}, {}, s).value == pytest.approx(0.45)
    penalised = combine({G.W2_RETRACE: 0.8}, {Penalty.RUNNING_FLAT: 0.25}, s)
    assert penalised.value == pytest.approx(0.35)
    assert penalised.mean == pytest.approx(0.6)


def test_evaluate_rejected_and_accepted() -> None:
    s = WaveSettings()
    assert evaluate(wave_count(ZIG, [100, 110, 100, 116]), s).score is None
    ev = evaluate(wave_count(ZIG, ZZ), s)
    assert ev.validation.accepted
    assert ev.score is not None


def bars_ctx(as_of: object) -> BarContext:
    rows = [
        {"ts_open": T0 + timedelta(hours=4 * i), "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5, "v": 1.0}
        for i in range(30)
    ]
    return BarContext.of(conform(pl.DataFrame(rows)), timeframe=Timeframe.H4, as_of=as_of)  # type: ignore[arg-type]


def test_evaluate_as_of_checks_the_inputs() -> None:
    s = WaveSettings()
    count = wave_count(ZIG, ZZ)
    last = count.points[-1].confirmed_at
    assert last is not None
    evaluate(count, s, as_of=last)
    with pytest.raises(ValueError, match="confirmed after"):
        evaluate(count, s, as_of=last - timedelta(microseconds=1))
    checker = SubwaveChecker(finer(count, {}), s, as_of=last)
    evaluate(count, s, subwaves=checker, as_of=last)
    with pytest.raises(ValueError, match="subwave checker"):
        evaluate(count, s, subwaves=SubwaveChecker.empty(s), as_of=last)
    with pytest.raises(ValueError, match="bars"):
        evaluate(count, s, bars=bars_ctx(None), as_of=last)
    evaluate(count, s, bars=bars_ctx(last), as_of=last)


def test_the_mean_is_shrunk_toward_a_neutral_prior() -> None:
    s = WaveSettings()
    result = score_of(ZZ, s)
    assert result.mean == pytest.approx((1 + C_SCORE + 2 * 0.5) / 4)  # w0 = 2
    heavy = score_of(ZZ, WaveSettings(score_prior_weight=3))
    assert heavy.mean == pytest.approx((1 + C_SCORE + 1.5) / 5)
    # no evidence at all scores the prior, not 0
    count = wave_count(IMP, [100, 110], in_progress=True)
    assert score(count, validate(count, s), s).mean == 0.5


def test_a_count_with_one_complete_wave_is_not_at_the_extremes() -> None:
    from swellchart.waves import SyntheticSpec, generate

    s = WaveSettings()
    sw = generate(SyntheticSpec())
    early = sw.count(2, in_progress=True)  # only wave 1 complete
    with_finer = score(early, validate(early, s, SubwaveChecker(sw.finer(1), s)), s)
    assert 0.5 < with_finer.value < 1.0  # was 1.000 with the subdivision guideline alone
    bare = score(early, validate(early, s), s)
    assert bare.value > 0  # was -0.10: an empty breakdown scored 0
    assert bare.value == pytest.approx(0.5 - s.unresolved_subwave_penalty)


@pytest.mark.parametrize(
    ("legs", "excess"), [(25, 0.0), (37, math.log(37 / 25) / math.log(55 / 25)), (55, 1), (101, 1)]
)
def test_a_wave_too_large_for_its_degree_costs_on_a_log_ramp(legs: int, excess: float) -> None:
    s = WaveSettings(oversized_wave_penalty=0.3)
    count = wave_count(ZIG, ZZ)
    big = SubwaveCheck(Structure.FIVE, legs, SubwaveStatus.UNRESOLVED, None)
    validation = validate(count, s)
    validation = replace(validation, subwaves=(big, *validation.subwaves[1:]))
    assert oversized(validation) == pytest.approx(excess)
    penalty = score(count, validation, s).penalties.get(Penalty.OVERSIZED_WAVE, 0.0)
    assert penalty == pytest.approx(0.3 * excess)


def wave_of(legs: int) -> SubwaveCheck:
    return SubwaveCheck(Structure.FIVE, legs, SubwaveStatus.UNRESOLVED, None)


def test_the_largest_wave_decides_the_one_in_progress_included() -> None:
    s = WaveSettings(oversized_wave_penalty=0.3)
    v = validate(wave_count(ZIG, ZZ), s)
    assert oversized(replace(v, subwaves=(wave_of(1), wave_of(55), wave_of(1)))) == 1
    assert oversized(replace(v, open_legs=55)) == 1
    assert oversized(replace(v, subwaves=(None, None, None), open_legs=None)) == 0


def test_no_size_penalty_is_listed_at_weight_zero_or_without_finer_pivots() -> None:
    count = wave_count(ZIG, ZZ, in_progress=True)
    on = WaveSettings(oversized_wave_penalty=0.3)
    bare = validate(count, on)
    assert bare.open_legs == 1
    assert Penalty.OVERSIZED_WAVE not in score(count, bare, on).penalties
    off = WaveSettings(oversized_wave_penalty=0)
    big = replace(validate(count, off), open_legs=101)
    assert Penalty.OVERSIZED_WAVE not in score(count, big, off).penalties


def test_size_costs_the_same_count_exactly_its_penalty_and_extras_keep_it() -> None:
    s = WaveSettings(oversized_wave_penalty=0.3)
    count = wave_count(ZIG, ZZ)
    small = validate(count, s)
    big = replace(small, subwaves=(wave_of(55), *small.subwaves[1:]))
    before, after = score(count, small, s), score(count, big, s)
    assert after.breakdown == before.breakdown
    assert after.value == pytest.approx(before.value - 0.3)
    more = with_extra(after, {G.GAP_CONFLUENCE: 1.0}, s)
    assert more.penalties == after.penalties
