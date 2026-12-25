from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

import swellchart
from swellchart.domain import (
    Direction,
    Pattern,
    ScenarioEventType,
    ScenarioStatus,
    Sensitivity,
    Timeframe,
)
from swellchart.pipeline import STEPS, BarClose, run_bar_close
from swellchart.waves.step import SearchWaves, WaveResult, settings_hash
from swellchart.waves.synthetic import ImpulseShape, SyntheticSpec, generate
from tests.scenario_fakes import (
    H1,
    INSTRUMENT,
    WaveRig,
    impulse_rows,
    wave_settings,
)
from tests.swing_fakes import close

LOOKBACK = 400
# The smaller-counts settings (#96), whatever the defaults are.
OLD: dict[str, Any] = {"recent_anchors_per_level": 0, "oversized_wave_penalty": 0.0}
SMALLER: dict[str, Any] = {"recent_anchors_per_level": 3, "oversized_wave_penalty": 0.3}


def make_rows(seed: int = 0, bars: int = 380) -> list[tuple[float, ...]]:
    sw = generate(
        SyntheticSpec(
            shape=ImpulseShape(),
            direction=Direction.UP,
            depth=3,
            bars=bars,
            timeframe=Timeframe.H1,
            ratio_noise=0.05,
            path_noise=0.1,
            seed=seed,
        )
    )
    return impulse_rows(sw)


@pytest.fixture(scope="module")
def rows() -> list[tuple[float, ...]]:
    return make_rows()


def test_the_steps_are_data_then_swings_then_waves() -> None:
    names = [s.name for s in STEPS]
    assert names.index("data") < names.index("swings") < names.index("waves")
    assert isinstance(STEPS[names.index("waves")], SearchWaves)
    assert names.index("waves") < names.index("plans")


def test_other_instruments_and_1m_are_skipped(rows: list[tuple[float, ...]]) -> None:
    rig = WaveRig(rows, config=wave_settings(instruments=["ETHUSDT@binance-spot"]))
    result = rig.run(len(rows) - 1)
    assert (result.ran, result.reason) == ("skipped", "not a wave instrument")
    assert rig.scenarios.locks == []
    rig = WaveRig(rows)
    bar = BarClose(INSTRUMENT.key, Timeframe.M1, close(len(rows) - 1), rig.config)
    skipped = run_bar_close(bar, rig.steps).results["waves"]
    assert skipped.ran == "skipped"


def test_a_cold_start_searches_and_stamps_every_snapshot(rows: list[tuple[float, ...]]) -> None:
    rig = WaveRig(rows)
    result = rig.run(len(rows) - 1)
    assert (result.ran, result.reason, result.restarted) == ("searched", "no state", True)
    assert result.scenarios
    assert [s.rank for s in result.scenarios] == list(range(1, len(result.scenarios) + 1))
    shash = settings_hash(rig.config)
    for s in rig.scenarios.snapshots.values():
        assert s.engine_version == swellchart.ENGINE_VERSION
        assert s.settings_hash == shash
        assert s.as_of == close(len(rows) - 1)
    assert rig.scenarios.locks == [(INSTRUMENT.id, H1)]
    state = rig.scenarios.states[(INSTRUMENT.id, H1)]
    assert state.restarted_on == close(len(rows) - 1).date()
    assert any(f.payload["kind"] == "update" for f in rig.scenarios.feed)


def test_a_repeated_as_of_writes_nothing(rows: list[tuple[float, ...]]) -> None:
    rig = WaveRig(rows)
    rig.run(len(rows) - 1)
    before = (
        dict(rig.scenarios.snapshots),
        list(rig.scenarios.event_rows),
        len(rig.scenarios.feed),
    )
    again = rig.run(len(rows) - 1)
    assert again.ran == "tracked"
    assert (
        dict(rig.scenarios.snapshots),
        list(rig.scenarios.event_rows),
        len(rig.scenarios.feed),
    ) == before


def test_an_older_as_of_is_skipped(rows: list[tuple[float, ...]]) -> None:
    rig = WaveRig(rows)
    rig.run(len(rows) - 1)
    before = dict(rig.scenarios.snapshots)
    older = rig.run(len(rows) - 10)
    assert (older.ran, older.reason) == ("skipped", "older as_of")
    assert rig.scenarios.snapshots == before
    assert rig.scenarios.states[(INSTRUMENT.id, H1)].as_of == close(len(rows) - 1)


def test_bars_go_by_tracked_or_extend_the_search(rows: list[tuple[float, ...]]) -> None:
    rig = WaveRig(rows)
    n = 220
    rig.run(n - 1)
    kinds: list[tuple[str, str, bool]] = []
    for i in range(n, n + 40):
        written = len(rig.scenarios.snapshots), len(rig.scenarios.event_rows)
        r = rig.run(i)
        kinds.append((r.ran, r.reason, r.restarted))
        if r.ran == "tracked":
            assert (len(rig.scenarios.snapshots), len(rig.scenarios.event_rows)) == written
    ran = {k[0] for k in kinds}
    assert "tracked" in ran
    assert any(k[0] == "searched" and k[1] == "new pivot" and not k[2] for k in kinds)


def test_a_crossing_without_a_new_pivot_searches_and_logs_the_change() -> None:
    rows = make_rows(seed=1, bars=300)
    cut = 240
    # Counts by size: with recent start points the zigzag picked below also has its complete
    # reading stored, and is completed by this bar instead of invalidated.
    rig = WaveRig(rows[:cut], config=wave_settings(**OLD))
    first = rig.run(cut - 1)
    live = [s for s in first.scenarios if s.in_progress and s.pattern is Pattern.ZIGZAG]
    assert live
    target = live[0]
    level = target.invalidation
    crash = list(rows[cut - 1])
    below = level.price - 0.01 * level.price if level.side == "below" else level.price * 1.01
    # One more bar that pierces the invalidation level at its extreme and closes there.
    extra = (crash[3], max(crash[3], below), min(crash[3], below), below)
    rig.rows.append(extra)
    rig.add(1)
    r = rig.run(cut)
    assert r.ran == "searched"
    assert not r.restarted
    assert r.reason.endswith("invalidation level crossed")
    # Price fell through the end of wave B: wave C is over, invalidated by position.
    assert r.events
    ended = [
        e for e in rig.scenarios.events(target.id, 50) if e.type is ScenarioEventType.INVALIDATED
    ]
    assert [e.payload["rule"] for e in ended] == ["wave C beyond the end of wave B"]
    final = rig.scenarios.get(target.id)
    assert final is not None
    assert final.status is ScenarioStatus.INVALIDATED


def test_restarts(rows: list[tuple[float, ...]], monkeypatch: pytest.MonkeyPatch) -> None:
    rig = WaveRig(rows)
    last = len(rows) - 1
    rig.run(last - 5)
    assert rig.run(last - 4).restarted is False
    # A changed setting restarts.
    changed = rig.run(last - 3, wave_settings(beam_width=150))
    assert (changed.restarted, changed.reason) == (True, "settings changed")
    # A new engine version restarts.
    monkeypatch.setattr(swellchart, "ENGINE_VERSION", "9.9.9")
    bumped = rig.run(last - 2, wave_settings(beam_width=150))
    assert (bumped.restarted, bumped.reason) == (True, "engine version changed")
    stamped = {
        s.engine_version for s in rig.scenarios.snapshots.values() if s.as_of == close(last - 2)
    }
    assert stamped <= {"9.9.9"}


def test_the_first_run_of_a_utc_day_restarts() -> None:
    rows = make_rows(seed=2, bars=330)
    rig = WaveRig(rows)
    # Find the first bar whose close is on another UTC day than a run one bar earlier.
    start = 200
    rig.run(start)
    result = None
    for i in range(start + 1, len(rows)):
        result = rig.run(i)
        if close(i).date() != close(start).date():
            break
    assert result is not None
    assert result.restarted
    assert result.reason == "daily restart"


BY_SIZE_SCORED: dict[str, Any] = {**SMALLER, "recent_anchors_per_level": 0}


def anchors_of(rig: WaveRig) -> dict[Sensitivity, tuple[datetime, ...]]:
    levels = rig.scenarios.states[(INSTRUMENT.id, H1)].levels
    return {sens: level.anchors for sens, level in levels.items()}


def test_a_new_medium_pivot_restarts_the_search_with_recent_anchors() -> None:
    """The pivot before the new one becomes a recent turn, so the anchors change."""
    rows = make_rows(seed=3, bars=360)
    rig = WaveRig(rows, config=wave_settings(**SMALLER))
    rig.run(299)
    seen = 0
    for i in range(300, 330):
        before = rig.scenarios.states[(INSTRUMENT.id, H1)]
        result = rig.run(i)
        after = rig.scenarios.states[(INSTRUMENT.id, H1)]
        if after.last_pivot[Sensitivity.MEDIUM] != before.last_pivot[Sensitivity.MEDIUM]:
            assert result.restarted
            assert result.reason in ("anchors changed", "daily restart")
            seen += result.reason == "anchors changed"
    assert seen


def read_counts(result: WaveResult) -> list[object]:
    return [
        (
            s.rank,
            s.pattern,
            s.direction,
            s.degree,
            [(p.ts, p.price) for p in s.points],
            s.breakdown,
            s.relative_confidence,
        )
        for s in result.scenarios
    ]


def test_extending_the_search_equals_starting_over_at_every_bar() -> None:
    rows = make_rows(seed=3, bars=360)
    config = wave_settings(**SMALLER)
    rig = WaveRig(rows, config=config)
    rig.run(299)
    extended = penalised = recent_mattered = 0
    for i in range(300, 330):
        result = rig.run(i)
        if result.ran != "searched":
            continue
        fresh = WaveRig(rows[: i + 1], config=config).run(i)
        assert read_counts(result) == read_counts(fresh), f"bar {i}: {result.reason}"
        if not result.restarted:
            extended += 1
            by_size = WaveRig(rows[: i + 1], config=wave_settings(**BY_SIZE_SCORED))
            by_size.run(i)
            recent_mattered += anchors_of(rig) != anchors_of(by_size)
        penalised += any("penalty_oversized_wave" in s.breakdown for s in result.scenarios)
    assert extended  # else nothing was compared but two fresh searches
    assert recent_mattered  # a search was extended from anchors that size alone would not give
    assert penalised


@pytest.mark.parametrize("waves", [OLD, SMALLER], ids=["by size", "smaller counts"])
def test_no_look_ahead(waves: dict[str, Any]) -> None:
    rows = make_rows(seed=3, bars=360)
    n = 330
    short = WaveRig(rows[:n], config=wave_settings(**waves))
    long = WaveRig(rows, config=wave_settings(**waves))
    for i in range(n - 25, n):
        short.run(i)
        long.run(i)
    assert short.scenarios.snapshots == long.scenarios.snapshots
    assert short.scenarios.event_rows == long.scenarios.event_rows
    assert short.scenarios.states[(INSTRUMENT.id, H1)] == long.scenarios.states[(INSTRUMENT.id, H1)]


def test_a_revision_restarts_at_the_newest_as_of_and_replaces_its_snapshots() -> None:
    rows = make_rows(seed=0, bars=360)
    rig = WaveRig(rows)
    last = len(rows) - 1
    rig.run(last - 1)
    rig.run(last)
    state = rig.scenarios.states[(INSTRUMENT.id, H1)]
    medium = state.levels[Sensitivity.MEDIUM]
    assert medium.frontier is not None
    # Revise the bar holding a stored medium pivot: the swings are rewritten.
    stored = rig.pivots.pivots[(INSTRUMENT.id, H1, Sensitivity.MEDIUM)]
    pivot = next(p for ts, p in sorted(stored.items()) if medium.anchors[0] < ts < medium.frontier)
    index = int((pivot.ts - rig.origin) / timedelta(hours=1))
    rig.revise(index, high_by=3.0)
    older = rig.run(index)
    assert older.ran == "skipped"
    snapshots_before = len(rig.scenarios.snapshots)
    again = rig.run(last)
    assert again.ran == "searched"
    assert again.restarted
    assert again.reason == "pivots revised"
    assert len(rig.scenarios.snapshots) >= snapshots_before
    # (The one-row-per-(id, as_of) rule is checked against Postgres in test_scenario_store_pg.)
