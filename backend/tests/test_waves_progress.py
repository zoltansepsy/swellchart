"""When a count has moved on (#104): the legs after a wave's end and what they say."""

from __future__ import annotations

import pytest

from swellchart.domain import Direction, Pattern, PivotKind
from swellchart.swings.model import Pivot
from swellchart.waves.model import WaveCount
from swellchart.waves.progress import (
    Correction,
    Reaction,
    can_end,
    find_ab,
    reaction,
    reaction_over,
    read_correction,
    read_inner,
    wave_ended,
)
from swellchart.waves.rules import Validation, validate
from swellchart.waves.subwaves import SubwaveChecker
from tests.scenario_fakes import pivots
from tests.wave_fakes import ALL_FAMILIES, DOWN, UP, finer, wave_count

IMPULSE = [100.0, 110.0, 104.0, 130.0, 120.0, 200.0]


def mirrored(prices: list[float]) -> list[float]:
    return [400 - p for p in prices]


def legs(prices: list[float], direction: Direction = UP) -> tuple[Pivot, ...]:
    """The end of an upward (or mirrored) wave at prices[0], then what followed, all confirmed."""
    first = PivotKind.HIGH if direction is UP else PivotKind.LOW
    return pivots(prices if direction is UP else mirrored(prices), first=first)


def after(prices: list[float], direction: Direction = UP, *, provisional: bool = False) -> Reaction:
    pivs = legs(prices, direction)
    prov = None
    if provisional:
        last = pivs[-1]
        pivs, prov = pivs[:-1], Pivot(last.ts, last.price, last.kind, None)
    r = reaction(pivs[0], pivs[1:], prov, "linear")
    assert r is not None
    return r


@pytest.mark.parametrize("direction", [UP, DOWN])
def test_reaction_reads_the_legs_after_the_end(direction: Direction) -> None:
    r = after([200, 160, 190, 170], direction)
    assert [p.price for p in r.legs] == [p.price for p in legs([200, 160, 190, 170], direction)[1:]]
    assert r.extreme == r.legs[0]
    assert r.after == 2
    assert r.returned == pytest.approx(10 / 40)  # where the latest leg ends, not the best bounce


def test_reaction_takes_the_earliest_extreme_and_reads_the_provisional() -> None:
    r = after([200, 160, 180, 160, 170], provisional=True)
    assert r.extreme == r.legs[0]
    assert (r.after, len(r.legs)) == (3, 4)
    assert r.legs[-1].confirmed_at is None
    assert r.returned == pytest.approx(0.25)


def test_reaction_is_none_with_nothing_against_the_wave() -> None:
    end = legs([200])[0]
    assert reaction(end, (), None, "linear") is None
    beyond = legs([200, 210])[1:]  # the pivot after the end lies past it
    assert reaction(end, beyond, None, "linear") is None


def wave_five(direction: Direction = UP) -> WaveCount:
    prices = IMPULSE if direction is UP else mirrored(IMPULSE)
    return wave_count(Pattern.IMPULSE, prices, direction, in_progress=True)


@pytest.mark.parametrize("direction", [UP, DOWN])
@pytest.mark.parametrize(
    ("back", "at_382", "at_236"),
    [
        ([200, 160], True, True),  # half of wave 5
        ([200, 180], False, True),  # a quarter
        ([200, 180, 192, 178], True, True),  # three legs without a new extreme
        ([200, 160, 195], False, False),  # recovered
    ],
)
def test_wave_ended(direction: Direction, back: list[float], at_382: bool, at_236: bool) -> None:
    count, r = wave_five(direction), after(back, direction)
    assert wave_ended(count, r, 0.382) is at_382
    assert wave_ended(count, r, 0.236) is at_236


def test_a_wave_that_has_not_passed_the_one_before_never_ends() -> None:
    young = wave_count(Pattern.IMPULSE, [100, 110, 104, 108], in_progress=True)
    assert not can_end(young)
    assert not wave_ended(young, after([108, 105, 107, 104.5]), 0.236)
    zigzag = wave_count(Pattern.ZIGZAG, [100, 110, 104, 109], in_progress=True)
    assert not can_end(zigzag)
    for pattern, prices in [
        (Pattern.FLAT, [100, 110, 100, 104]),
        (Pattern.LEADING_DIAGONAL, [100, 110, 104, 108]),
        (Pattern.LEADING_DIAGONAL, [100, 120, 108, 128, 115, 124]),
        (Pattern.ENDING_DIAGONAL, [100, 120, 108, 116]),
        (Pattern.ENDING_DIAGONAL, [100, 120, 108, 128, 115, 124]),
    ]:
        young = wave_count(pattern, prices, in_progress=True)
        assert not can_end(young)
        assert not wave_ended(young, after([prices[-1], prices[-2]]), 0.236)
    passed = wave_count(Pattern.FLAT, [100, 110, 100, 111], in_progress=True)
    assert can_end(passed)


def test_a_corrective_wave_needs_786_percent_back() -> None:
    count = wave_count(Pattern.IMPULSE, [100, 150, 110], in_progress=True)  # wave 2 down to 110
    for price, ended in ((130.0, False), (141.0, False), (141.5, True)):
        back = pivots([110, price], first=PivotKind.LOW)
        r = reaction(back[0], back[1:], None, "linear")
        assert wave_ended(count, r, 0.236) is ended


def test_log_and_linear_measure_differently() -> None:
    prices = [100.0, 200.0, 150.0, 800.0, 600.0, 3200.0]
    back = legs([3200, 1600])
    linear = wave_count(Pattern.IMPULSE, prices, in_progress=True)
    logged = wave_count(Pattern.IMPULSE, prices, scale="log", in_progress=True)
    # Half the price is 62% of the wave on a linear scale and 41% on a log one.
    assert wave_ended(linear, reaction(back[0], back[1:], None, "linear"), 0.5)
    assert not wave_ended(logged, reaction(back[0], back[1:], None, "log"), 0.5)


def test_reaction_over() -> None:
    assert not reaction_over(after([200, 160, 180]))
    assert reaction_over(after([200, 160, 192]))  # 80% back
    assert not reaction_over(after([200, 160, 180, 170]))
    assert reaction_over(after([200, 160, 180, 170, 185]))  # three legs


def test_find_ab_takes_a_confirmed_bounce() -> None:
    pivs = pivots([126_200, 57_800, 87_400], first=PivotKind.HIGH)
    assert find_ab(pivs[0], pivs[1:], "log") == (pivs[1], pivs[2])
    unconfirmed = Pivot(pivs[2].ts, pivs[2].price, pivs[2].kind, None)
    assert find_ab(pivs[0], (pivs[1], unconfirmed), "log") is None


def test_find_ab_takes_the_later_bounce_only_when_it_fits() -> None:
    fits = pivots([200, 100, 150, 90, 145], first=PivotKind.HIGH)
    assert find_ab(fits[0], fits[1:], "linear") == (fits[3], fits[4])
    small = pivots([200, 100, 150, 90, 105], first=PivotKind.HIGH)
    assert find_ab(small[0], small[1:], "linear") == (small[1], small[2])


def checked(count: WaveCount, inner: dict[int, list[float]]) -> Validation:
    checker = SubwaveChecker(finer(count, inner), ALL_FAMILIES)
    return validate(count, ALL_FAMILIES, checker)


def test_read_correction_only_for_a_finished_motive_pattern() -> None:
    r = after([200, 140, 170])
    done = wave_count(Pattern.IMPULSE, IMPULSE)
    assert read_correction(done, r) == Correction(r.extreme, r.legs[0], r.legs[1])
    bare = after([200, 140])
    assert read_correction(done, bare) == Correction(bare.extreme)
    assert read_correction(done, None) is None
    assert read_correction(wave_five(), r) is None
    assert read_correction(wave_count(Pattern.ZIGZAG, [100, 150, 130, 200]), r) is None


def test_read_inner_of_a_wave_four() -> None:
    count = wave_count(Pattern.IMPULSE, [100, 150, 125, 225, 180], in_progress=True)
    validation = checked(count, {3: [145, 135, 190, 170]})
    back = pivots([225, 180, 205], first=PivotKind.HIGH)
    r = reaction(back[0], back[1:], None, "linear")
    inner = read_inner(count, validation, r)
    assert inner is not None
    assert inner.fourth is not None
    assert [p.price for p in inner.fourth] == [190, 170]
    assert (inner.a, inner.b) == (back[1], back[2])
    assert read_inner(wave_five(), validation, r) is None
