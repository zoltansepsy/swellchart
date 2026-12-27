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
    clean,
    faulty,
    follow,
    judge,
    standing,
)
from swellchart.market_cap.model import Memory, Sample, SourceState

T0 = datetime(2027, 1, 13, 12, 0, tzinfo=UTC)
FIVE = timedelta(minutes=5)


def sample(minutes: int, total: float, btc: float = 55.6, eth: float = 10.9) -> Sample:
    return Sample(T0 + timedelta(minutes=minutes), total * 1e12, btc, eth)


def run(readings: Iterable[Sample]) -> tuple[list[float], Memory]:
    """The spare source: the totals stored, in trillions, and the memory after. Something of 1.8
    is stored before."""
    stored: list[Sample] = [sample(-5, 1.8)]
    memory = Memory()
    for reading in readings:
        verdict = judge(stored[-1], memory, reading)
        stored += verdict.store
        memory = verdict.memory
    return totals(stored[1:]), memory


def totals(samples: Iterable[Sample]) -> list[float]:
    return [round(s.total_usd / 1e12, 3) for s in samples]


def readings(*values: float) -> list[Sample]:
    return [sample(5 * n, v) for n, v in enumerate(values)]


def kept(*values: float, before: float | None = 1.8) -> list[float]:
    """The main source: what `clean` keeps of one answer."""
    return totals(clean(readings(*values), None if before is None else sample(-5, before)).kept)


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


def test_an_unknown_share_is_not_absurd() -> None:
    assert absurd(Sample(T0, 1.8e12, None, None)) is None
    assert absurd(Sample(T0, 1.8e12, None, 101)) is not None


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
    stored, memory = run(readings(1.9, 2.0, 1.85))
    assert stored == [1.9, 2.0, 1.85]
    assert memory.held == ()


def test_a_jump_is_stored_with_the_held_readings_once_two_more_agree() -> None:
    stored, memory = run(readings(2.2, 2.21))
    assert stored == []
    assert totals(memory.held) == [2.2, 2.21]
    stored, memory = run(readings(2.2, 2.21, 2.19))
    assert stored == [2.2, 2.21, 2.19]
    assert memory.held == ()


def test_a_fall_that_goes_on_is_kept_from_its_start() -> None:
    stored, _ = run(readings(1.55, 1.48, 1.38, 1.30, 1.28))
    assert stored == [1.55, 1.48, 1.38, 1.30, 1.28]
    assert kept(1.55, 1.48, 1.38, 1.30, 1.28) == [1.55, 1.48, 1.38, 1.30, 1.28]


def test_a_jump_that_is_not_confirmed_is_dropped() -> None:
    stored, memory = run(readings(2.2, 1.81, 1.82))
    assert stored == [1.81, 1.82]
    assert memory.held == ()


def test_readings_that_disagree_start_the_count_again() -> None:
    stored, memory = run(readings(2.2, 3.0, 3.01))
    assert stored == []
    assert totals(memory.held) == [3.0, 3.01]


def test_the_same_number_read_again_confirms_nothing() -> None:
    stored, memory = run(readings(*[2.2] * 7))
    assert stored == []
    assert len(memory.held) <= 1


def test_the_first_reading_of_the_spare_source_waits_for_two_that_agree() -> None:
    stored: list[Sample] = []
    memory = Memory()
    for reading in readings(2.6, 1.8, 1.81, 1.82):
        verdict = judge(stored[-1] if stored else None, memory, reading)
        stored += verdict.store
        memory = verdict.memory
    assert totals(stored) == [1.8, 1.81, 1.82]


def test_after_a_long_pause_a_real_move_is_kept_ten_minutes_late() -> None:
    later = [sample(600, 2.2), sample(605, 2.21), sample(610, 2.22)]
    stored, _ = run(later)
    assert stored == [2.2, 2.21, 2.22]
    stored, _ = run([sample(600, 2.6), sample(605, 1.79)])
    assert stored == [1.79]


def test_a_held_reading_is_forgotten_after_half_an_hour() -> None:
    stored, memory = run([sample(0, 2.2), sample(5, 2.21), sample(45, 2.22)])
    assert stored == []
    assert totals(memory.held) == [2.22]


def test_a_single_spike_is_left_out_and_a_move_that_stays_is_kept() -> None:
    assert kept(1.8, 2.5, 1.81, 1.82) == [1.8, 1.81, 1.82]
    assert kept(1.8, 1.4, 1.39, 1.38) == [1.8, 1.4, 1.39, 1.38]
    # Neighbours that disagree leave the middle one: nothing says which is wrong.
    assert kept(1.8, 2.2, 2.8, 2.8) == [1.8, 2.2, 2.8, 2.8]


def test_alternating_spikes_leave_the_good_samples() -> None:
    assert kept(1.8, 2.5, 1.81, 2.5, 1.82, 2.5, 1.83) == [1.8, 1.81, 1.82, 1.83]


def test_a_short_run_of_wild_values_is_left_out() -> None:
    assert kept(1.8, 33, 33, 1.81, 1.82) == [1.8, 1.81, 1.82]
    assert kept(1.8, *[33] * 6, 1.81, 1.82) == [1.8, 1.81, 1.82]
    assert kept(1.8, 0.03, 0.03, 0.03, 1.81) == [1.8, 1.81]
    # Longer than the rule covers: it stays, and the loader says so.
    assert len(kept(1.8, *[33] * 7, *[1.81] * 7)) == 15


def test_a_real_crash_that_is_back_in_ten_minutes_is_kept() -> None:
    assert kept(1.8, 1.53, 1.53, 1.8, 1.8) == [1.8, 1.53, 1.53, 1.8, 1.8]


def test_the_newest_samples_wait_while_they_could_be_a_spike() -> None:
    before = sample(-5, 1.8)
    for values, waiting in (
        ((1.8, 2.5), [2.5]),
        ((1.8, 33, 33), [33, 33]),
        ((1.8, 1.5), [1.5]),
        ((1.8, 1.5, 1.48), []),
        ((1.8, 1.81), []),
    ):
        assert totals(clean(readings(*values), before).waiting) == waiting, values


def test_with_nothing_before_samples_count_once_the_next_two_agree() -> None:
    assert kept(1.8, 1.81, before=None) == []
    assert kept(2.6, 1.8, 1.81, 1.82, before=None) == [1.8, 1.81, 1.82]
    assert kept(1.8, 1.81, 1.82, before=None) == [1.8, 1.81, 1.82]
    assert clean([], None).kept == []


def test_since_when_the_main_source_says_the_same() -> None:
    frozen = [sample(5 * n, 1.8) for n in range(20)]
    seen, since = follow(frozen[:13], Memory())
    assert (seen, since) == (1.8e12, T0)
    # A later answer no longer holds the first ones.
    assert follow(frozen[8:], Memory(seen_total=seen, changed_at=since)) == (1.8e12, T0)
    new = sample(100, 1.9)
    assert follow([*frozen, new], Memory()) == (1.9e12, new.ts)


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
    assert standing(held, None, now) == Standing("waiting")
    # Nothing new for hours is behind, not unchanged: the samples' own times say since when.
    quiet = state(now, memory=Memory(changed_at=old - FIVE))
    assert standing(quiet, old, now) == Standing("not_updating", "behind", old)


def day(changed: dict[int, tuple[float, float, float]]) -> list[Sample]:
    """288 invented samples five minutes apart. A sample is Bitcoin's, ether's and the other
    coins' parts in trillions; `changed` gives them by number."""
    parts = [changed.get(n, (1.1, 0.2, 0.7)) for n in range(288)]
    return [
        sample(5 * n, sum(p), btc=100 * p[0] / sum(p), eth=100 * p[1] / sum(p))
        for n, p in enumerate(parts)
    ]


def hour(btc: float, eth: float, others: float) -> list[Sample]:
    """An hour of the day with each part changed by that much."""
    moved = (1.1 * (1 + btc), 0.2 * (1 + eth), 0.7 * (1 + others))
    return day({n: moved for n in range(100, 112)})


def test_a_fault_of_the_source_is_left_out_when_read() -> None:
    # The total falls while both large coins stand still.
    samples = hour(0, 0, -0.4)
    assert faulty(samples) == [samples[n].ts for n in range(100, 112)]


@pytest.mark.parametrize(
    ("btc", "eth", "others"),
    [(-0.15, -0.25, -0.4), (-0.08, -0.12, -0.2), (0, -0.12, -0.12), (-0.2, -0.2, -0.2)],
)
def test_a_crash_stays_however_unequal(btc: float, eth: float, others: float) -> None:
    assert faulty(hour(btc, eth, others)) == []


def test_without_ethers_share_nothing_is_left_out() -> None:
    samples = [Sample(s.ts, s.total_usd, s.btc_percent, None) for s in hour(0, 0, -0.4)]
    assert faulty(samples) == []
