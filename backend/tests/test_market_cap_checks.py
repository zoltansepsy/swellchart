"""The checks on a market cap reading (#142)."""

from __future__ import annotations

import math
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

import pytest

from swellchart.domain import MarketCapError
from swellchart.market_cap.checks import (
    Standing,
    absurd,
    judge,
    judge_run,
    standing,
    without_spikes,
)
from swellchart.market_cap.model import Memory, Sample, SourceState

T0 = datetime(2027, 1, 13, 12, 0, tzinfo=UTC)
FIVE = timedelta(minutes=5)


def sample(minutes: int, total: float, btc: float = 55.6, eth: float = 10.9) -> Sample:
    return Sample(T0 + timedelta(minutes=minutes), total * 1e12, btc, eth)


def run(readings: Iterable[Sample]) -> tuple[list[float], Memory]:
    """The totals stored, in trillions, and the memory after."""
    stored: list[Sample] = []
    memory = Memory()
    for reading in readings:
        verdict = judge(stored[-1] if stored else None, memory, reading)
        stored += verdict.store
        memory = verdict.memory
    return [round(s.total_usd / 1e12, 3) for s in stored], memory


@pytest.mark.parametrize(
    "reading",
    [
        sample(0, 0.019),
        sample(0, 50.1),
        sample(0, 0),
        sample(0, -1.8),
        sample(0, math.nan),
        sample(0, math.inf),
        sample(0, 1.8, btc=101),
        sample(0, 1.8, btc=-1),
        sample(0, 1.8, btc=0),
        sample(0, 1.8, eth=0),
        sample(0, 1.8, eth=math.nan),
        sample(0, 1.8, btc=70, eth=40),
    ],
)
def test_absurd_values(reading: Sample) -> None:
    assert absurd(reading) is not None


def test_usual_and_edge_values_are_not_absurd() -> None:
    for reading in (
        sample(0, 1.8),
        sample(0, 0.02),
        sample(0, 0.1),
        sample(0, 50),
        sample(0, 1, 60, 40),
    ):
        assert absurd(reading) is None


def test_a_move_up_to_ten_percent_is_stored_at_once() -> None:
    stored, memory = run([sample(0, 1.0), sample(5, 1.1), sample(10, 0.99)])
    assert stored == [1.0, 1.1, 0.99]
    assert memory.held == ()


def test_a_jump_is_stored_with_the_held_readings_once_two_more_agree() -> None:
    readings = [sample(0, 1.8), sample(5, 2.2), sample(10, 2.21)]
    stored, memory = run(readings)
    assert stored == [1.8]
    assert [s.total_usd for s in memory.held] == [2.2e12, 2.21e12]
    stored, memory = run([*readings, sample(15, 2.19)])
    assert stored == [1.8, 2.2, 2.21, 2.19]
    assert memory.held == ()


def test_a_jump_that_is_not_confirmed_is_dropped() -> None:
    stored, memory = run([sample(0, 1.8), sample(5, 2.2), sample(10, 1.81), sample(15, 1.82)])
    assert stored == [1.8, 1.81, 1.82]
    assert memory.held == ()


def test_readings_that_disagree_start_the_count_again() -> None:
    stored, memory = run([sample(0, 1.8), sample(5, 2.2), sample(10, 3.0), sample(15, 3.01)])
    assert stored == [1.8]
    assert [s.total_usd for s in memory.held] == [3.0e12, 3.01e12]


def test_the_same_number_read_again_confirms_nothing() -> None:
    again = [sample(5 * n, 2.2) for n in range(1, 8)]
    stored, memory = run([sample(0, 1.8), *again])
    assert stored == [1.8]
    assert len(memory.held) <= 1


def test_after_a_long_pause_a_real_move_is_kept_ten_minutes_late() -> None:
    later = [sample(600, 2.2), sample(605, 2.21), sample(610, 2.22)]
    stored, _ = run([sample(0, 1.8), *later])
    assert stored == [1.8, 2.2, 2.21, 2.22]
    # And a wrong number right after a pause is not stored.
    stored, _ = run([sample(0, 1.8), sample(600, 2.6), sample(605, 1.79)])
    assert stored == [1.8, 1.79]


def test_a_held_reading_is_forgotten_after_half_an_hour() -> None:
    stored, memory = run([sample(0, 1.8), sample(5, 2.2), sample(10, 2.21), sample(45, 2.22)])
    assert stored == [1.8]
    assert [s.total_usd for s in memory.held] == [2.22e12]


def test_an_unchanged_total_is_stored_for_an_hour_and_no_longer() -> None:
    readings = [sample(5 * n, 1.8) for n in range(20)]
    stored, memory = run(readings)
    assert len(stored) == 13  # 0 to 60 minutes
    assert memory.changed_at == T0
    stored, memory = run([*readings, sample(100, 1.801)])
    assert len(stored) == 14
    assert memory.changed_at == T0 + timedelta(minutes=100)


def state(
    tried: datetime, *, error: MarketCapError | None = None, memory: Memory | None = None
) -> SourceState:
    return SourceState(tried, tried, error, memory or Memory(changed_at=tried))


def test_how_the_line_stands() -> None:
    now = T0 + timedelta(hours=3)
    recent, old = now - FIVE, now - timedelta(minutes=25)
    assert standing(None, None, now) == Standing("waiting")
    assert standing(state(now), recent, now) == Standing("ok")
    # One failed try is not yet a source that stopped.
    failing = state(now, error=MarketCapError.UNREACHABLE)
    assert standing(failing, recent, now) == Standing("ok")
    assert standing(failing, old, now) == Standing("not_updating", "unreachable", old)
    assert standing(failing, None, now) == Standing("not_updating", "unreachable")
    assert standing(state(old), old, now) == Standing("not_updating", "silent", old)
    stuck = state(now, memory=Memory(changed_at=T0))
    assert standing(stuck, recent, now) == Standing("not_updating", "unchanged", T0)
    held = state(now, memory=Memory(held=(sample(0, 2.2),), changed_at=now))
    assert standing(held, old, now) == Standing("not_updating", "held", old)
    assert standing(state(now), old, now) == Standing("not_updating", "behind", old)


def totals(samples: Iterable[Sample]) -> list[float]:
    return [round(s.total_usd / 1e12, 3) for s in samples]


def test_history_leaves_out_a_single_spike_and_keeps_a_real_crash() -> None:
    spike = [sample(0, 1.8), sample(5, 2.5), sample(10, 1.81)]
    assert totals(without_spikes(spike)) == [1.8, 1.81]
    crash = [sample(0, 1.8), sample(5, 1.4), sample(10, 1.39), sample(15, 1.38)]
    assert without_spikes(crash) == crash
    # Neighbours that disagree leave the middle one: nothing says which is wrong.
    steps = [sample(0, 1.8), sample(5, 2.2), sample(10, 2.8)]
    assert without_spikes(steps) == steps
    assert without_spikes([]) == []
    assert without_spikes(spike[:2]) == spike[:2]


def test_one_answer_with_many_samples() -> None:
    readings = [sample(5, 1.81), sample(10, 2.5), sample(15, 1.82), sample(20, 2.2)]
    before = sample(0, 1.8)
    verdict = judge_run(before, Memory(), readings, {})
    assert totals(verdict.store) == [1.81, 1.82]
    assert totals(verdict.memory.held) == [2.2]
    # The next answer holds the held one again, with those that agree.
    stored = {s.ts: s for s in verdict.store}
    longer = [*readings, sample(25, 2.21), sample(30, 2.22)]
    verdict = judge_run(before, verdict.memory, longer, stored)
    assert totals(verdict.store) == [2.2, 2.21, 2.22]


def test_a_frozen_source_is_not_stored_after_an_hour_across_answers() -> None:
    frozen = [sample(5 * n, 1.8) for n in range(30)]
    first = judge_run(None, Memory(), frozen[:13], {})
    assert len(first.store) == 13
    stored = {s.ts: s for s in first.store}
    later = judge_run(frozen[4], first.memory, frozen[5:], stored)
    assert later.store == ()
    assert later.memory.changed_at == T0
