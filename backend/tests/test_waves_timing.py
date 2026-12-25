"""Time windows for a count's targets (#104): the ratios, the related wave of every pattern, and
what a run stores with the setting off and on."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from swellchart.domain import Pattern, ScenarioStatus
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.timing import RATIOS, TimeWindow, window_of
from tests.test_waves_lifecycle import PEAK, Harness

T0 = datetime(2020, 1, 1, tzinfo=UTC)
DAY = timedelta(days=1)
# Waves of 10, 20, 40, 80 and 160 days.
TIMES = [T0 + n * DAY for n in (0, 10, 30, 70, 150, 310)]


def window(start: int, days: int, basis: str) -> TimeWindow:
    near, likely, far = (T0 + start * DAY + timedelta(days=r * days) for r in RATIOS)
    return TimeWindow(near, likely, far, basis)


@pytest.mark.parametrize(
    ("pattern", "related"),
    [
        (Pattern.IMPULSE, {2: "1", 3: "1", 4: "2", 5: "1"}),
        (Pattern.LEADING_DIAGONAL, {2: "1", 3: "1", 4: "2", 5: "3"}),
        (Pattern.ENDING_DIAGONAL, {2: "1", 3: "1", 4: "2", 5: "3"}),
        (Pattern.ZIGZAG, {2: "A", 3: "A"}),
        (Pattern.FLAT, {2: "A", 3: "A"}),
        (Pattern.CONTRACTING_TRIANGLE, {2: "A", 3: "A", 4: "B", 5: "C"}),
        (Pattern.COMBINATION, {2: "W", 3: "W", 4: "X", 5: "Y"}),
    ],
)
def test_each_wave_in_progress_is_measured_by_its_related_wave(
    pattern: Pattern, related: dict[int, str]
) -> None:
    took = {1: 10, 2: 20, 3: 40, 4: 80}
    number = {"1": 1, "2": 2, "3": 3, "4": 4, "A": 1, "B": 2, "C": 3, "W": 1, "X": 2, "Y": 3}
    starts = {2: 10, 3: 30, 4: 70, 5: 150}
    for wave, basis in related.items():
        found = window_of(pattern, TIMES[: wave + 1], in_progress=True, correcting=False)
        assert found == window(starts[wave], took[number[basis]], basis)


def test_the_first_wave_has_nothing_to_compare_with() -> None:
    assert window_of(Pattern.IMPULSE, TIMES[:2], in_progress=True, correcting=False) is None


def test_a_correction_is_measured_by_the_longer_of_waves_2_and_4_until_a_and_b() -> None:
    early = window_of(Pattern.IMPULSE, TIMES, in_progress=False, correcting=True)
    assert early == window(310, 80, "4")
    swapped = [T0 + n * DAY for n in (0, 10, 100, 140, 160, 200)]  # wave 2 took 90 days
    assert window_of(Pattern.IMPULSE, swapped, in_progress=False, correcting=True) == window(
        200, 90, "2"
    )
    # Wave C against A (30 days), from the end of B.
    ab = (T0 + 340 * DAY, T0 + 365 * DAY)
    read = window_of(Pattern.IMPULSE, TIMES, in_progress=False, correcting=True, ab=ab)
    assert read == window(365, 30, "A")


def test_other_finished_counts_have_no_window() -> None:
    assert window_of(Pattern.IMPULSE, TIMES, in_progress=False, correcting=False) is None
    assert window_of(Pattern.ZIGZAG, TIMES[:4], in_progress=False, correcting=True) is None


def _peak(time_windows: bool, move: float, provisional: float) -> Snapshot:
    h = Harness(move_on_retrace=move, time_windows=time_windows)
    h.run(PEAK, provisional=provisional)
    found = h.find(PEAK)
    assert found is not None
    return found


def test_off_leaves_the_stored_row_and_fingerprint_as_they_were() -> None:
    off = _peak(False, 0.382, 180)
    assert "window" not in off.to_row()["labels"]
    assert off.window is None
    out = off.to_contract()
    assert not out.time_windows
    assert all(t.window is None for t in out.targets)
    on = _peak(True, 0.382, 180)
    assert on.window is not None
    assert on.fingerprint() != off.fingerprint()
    assert replace(on, timed=False, window=None).fingerprint() == off.fingerprint()


def test_every_target_carries_the_count_s_window_and_it_survives_the_row() -> None:
    on = _peak(True, 0.382, 180)  # wave 5 in progress
    assert on.in_progress
    assert on.window is not None
    assert on.window.basis == "1"
    out = on.to_contract()
    assert out.time_windows
    assert out.targets
    assert {t.window.end for t in out.targets if t.window} == {on.window.end}
    assert all(t.window is not None for t in out.targets)
    assert Snapshot.from_row({**on.to_row(), "head_current": True}, on.instrument) == on


def test_a_correction_has_a_window_only_while_counts_move_on() -> None:
    done = _peak(True, 0.382, 150)
    assert done.status is ScenarioStatus.COMPLETED
    assert done.correction is not None
    assert done.window is not None
    assert done.window.basis in ("2", "4")
    assert done.window.start > done.points[-1].ts
    # Without moving on there is no correction in progress: a finished count has no window.
    h = Harness(time_windows=True)
    h.run(PEAK, provisional=150)
    assert h.current()
    assert all(s.window is None for s in h.current() if not s.in_progress)


def test_on_without_a_window_is_stored_as_such() -> None:
    bare = replace(_peak(True, 0.382, 180), window=None)
    assert bare.to_row()["labels"]["window"] is None
    back = Snapshot.from_row({**bare.to_row(), "head_current": True}, bare.instrument)
    assert back.timed
    assert back.window is None
