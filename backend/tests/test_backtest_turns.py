"""The measuring script of #104: what it may read, what a replay writes, and how the report and
its decision rule read it."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from swellchart import ENGINE_VERSION
from swellchart.backtest.sources import ReplaySources
from swellchart.backtest.turns import (
    CALL_WINDOW,
    LATER_WEEKS,
    TurnsDeps,
    _count,
    _Observe,
    _Timed,
    build_report,
    calls_of,
    cells_of,
    check_range,
    choose,
    judge,
    main,
    report_text,
    turns_of,
)
from swellchart.data.step import BarData
from swellchart.domain import (
    Degree,
    Direction,
    InvalidationTrigger,
    Pattern,
    PivotKind,
    ScenarioStatus,
    Sensitivity,
    Timeframe,
)
from swellchart.pipeline import BarClose
from swellchart.settings import AnalysisSettings
from swellchart.swings.model import Pivot
from swellchart.waves.position import Level, Zone
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.step import WaveResult
from swellchart.waves.synthetic import ImpulseShape, SyntheticSpec, generate
from tests.backtest_fakes import sources
from tests.data_fakes import BINANCE, MemoryCandleStore, minute_bars

H4 = Timeframe.H4
BARS_FROM = datetime(2018, 1, 28, tzinfo=UTC)


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (date(2017, 12, 31), date(2018, 2, 1)),
        (date(2024, 11, 1), date(2024, 12, 2)),
        (date(2025, 1, 1), date(2025, 6, 1)),
        (date(2019, 5, 1), date(2019, 5, 1)),
        (date(2019, 12, 1), date(2020, 1, 2)),
        (date(2019, 1, 1), date(2021, 1, 1)),
    ],
)
def test_ranges_outside_2018_to_2024_or_across_a_year_are_refused(start: date, end: date) -> None:
    with pytest.raises(ValueError, match="--start and --end"):
        check_range(start, end)


def test_a_whole_year_is_accepted() -> None:
    check_range(date(2019, 1, 1), date(2020, 1, 1))
    check_range(date(2024, 1, 1), date(2024, 12, 1))


def rows() -> list[tuple[float, ...]]:
    sw = generate(
        SyntheticSpec(shape=ImpulseShape(), depth=3, bars=300, timeframe=H4, path_noise=0.1, seed=1)
    )
    return [tuple(r) for r in sw.bars.select("o", "h", "l", "c").rows()]


def deps(bars: int, bars_from: datetime = BARS_FROM) -> TurnsDeps:
    def made() -> ReplaySources:
        candles = MemoryCandleStore()
        with candles.session() as s:
            s.upsert(BINANCE.id, H4, minute_bars(bars_from, rows()[:bars], tf=H4))
        return sources(candles)

    return TurnsDeps(
        sources=made,
        overrides=lambda: {"swings": {"sensitivity": {"4h": ["2%", "0.8%", "0.25%"]}}},
        max_rss_mb=lambda: 4096,
    )


def replayed(out: Path, bars: int, *extra: str) -> dict[str, Any]:
    argv = ["replay", "--start", "2018-02-06", "--end", "2018-02-08", "--variant", "B"]
    argv += ["--timeframes", "4h", "--out", str(out), *extra]
    assert main(argv, deps(bars)) == 0
    data: dict[str, Any] = json.loads((out / "2018-02-06_2018-02-08.json").read_text())
    return data


def test_a_replay_writes_what_each_close_showed_and_reads_nothing_after_the_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PGOPTIONS", "")
    setting = ("--set", "waves.move_on_retrace=0.382")
    got = replayed(tmp_path / "a", 100, *setting)
    assert os.environ["PGOPTIONS"] == "-c default_transaction_read_only=on"
    assert (got["variant"], got["engine_version"]) == ("B", ENGINE_VERSION)
    settings = got["settings"]
    assert settings["waves"]["move_on_retrace"] == 0.382
    assert (settings["backtest"]["warmup_days"], settings["backtest"]["runout_days"]) == (30, 0)
    closes = got["closes"]
    assert closes[0]["as_of"] == "2018-02-06T04:00:00+00:00"
    assert closes[-1]["as_of"] == "2018-02-08T00:00:00+00:00"
    assert len(closes) == 12
    first = closes[0]
    assert set(first) == {"tf", "as_of", "bar", "ran", "seconds", "events", "counts"}
    assert first["tf"] == "4h"
    counts = [c for close in closes for c in close["counts"]]
    assert counts
    assert all(c["rank"] <= 5 for c in counts)
    assert set(counts[0]) == {
        "id",
        "rank",
        "pattern",
        "direction",
        "in_progress",
        "position",
        "points",
        "score",
        "targets",
        "targets_hit",
        "invalidation",
        "correction",
    }
    assert any(c["ran"] == "searched" for c in closes)

    # The same, with no bar stored past the end.
    end_bars = int((datetime(2018, 2, 8, tzinfo=UTC) - BARS_FROM) / timedelta(hours=4))
    short = replayed(tmp_path / "b", end_bars, *setting)

    def timeless(data: dict[str, Any]) -> list[dict[str, Any]]:
        return [{**c, "seconds": 0} for c in data["closes"]]

    assert timeless(short) == timeless(got)


def test_the_first_year_records_its_warm_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PGOPTIONS", "")
    argv = ["replay", "--start", "2018-01-01", "--end", "2018-01-03", "--variant", "A"]
    argv += ["--timeframes", "4h", "--out", str(tmp_path)]
    assert main(argv, deps(36, datetime(2017, 12, 28, tzinfo=UTC))) == 0
    closes = json.loads((tmp_path / "2018-01-01_2018-01-03.json").read_text())["closes"]
    # The closes before the range are recorded too, so December 2017 is covered.
    assert closes[0]["as_of"] == "2017-12-28T04:00:00+00:00"


def test_a_refused_range_exits_with_an_error(tmp_path: Path) -> None:
    argv = ["replay", "--start", "2025-01-01", "--end", "2025-02-01", "--variant", "A"]
    assert main([*argv, "--out", str(tmp_path)], deps(10)) == 2
    assert not list(tmp_path.iterdir())


# Report -----------------------------------------------------------------------------------------


def day(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def snapshot(
    points: Sequence[tuple[str, float, PivotKind]],
    *,
    in_progress: bool,
    targets: Sequence[tuple[float, float]] = (),
    targets_hit: int = 0,
    rank: int = 1,
) -> Snapshot:
    pivots = tuple(Pivot(day(ts), price, kind, day(ts)) for ts, price, kind in points)
    return Snapshot(
        id="s1",
        as_of=day(points[-1][0]),
        instrument_id=BINANCE.id,
        instrument=BINANCE.key,
        timeframe=Timeframe.D1,
        sensitivity=Sensitivity.MEDIUM,
        degree=Degree.PRIMARY,
        scale="log",
        pattern=Pattern.IMPULSE,
        direction=Direction.UP,
        points=pivots,
        in_progress=in_progress,
        subwave=None,
        position="wave 3",
        status=ScenarioStatus.CANDIDATE,
        rank=rank,
        score=0.5,
        relative_confidence=0.5,
        breakdown={},
        pending=(),
        invalidation=Level(1.0, "below", True, "rule", "invalidated", day(points[0][0])),
        trigger=InvalidationTrigger.TRADE_THROUGH,
        soft=None,
        soft_crossed=False,
        targets=tuple(Zone(lo, hi, ("basis",)) for lo, hi in targets),
        targets_hit=targets_hit,
        engine_version=ENGINE_VERSION,
        settings_hash="h",
    )


def count(
    points: Sequence[tuple[str, float, PivotKind]],
    *,
    in_progress: bool,
    targets: Sequence[tuple[float, float]] = (),
    targets_hit: int = 0,
    rank: int = 1,
) -> dict[str, Any]:
    """A count as the replay writes it."""
    made = snapshot(
        points, in_progress=in_progress, targets=targets, targets_hit=targets_hit, rank=rank
    )
    return _count(made)


def close(
    tf: Timeframe,
    opened: datetime,
    high: float,
    low: float,
    counts: Sequence[dict[str, Any]] = (),
) -> dict[str, Any]:
    duration = timedelta(days=1 if tf is Timeframe.D1 else 7)
    return {
        "tf": tf.value,
        "as_of": (opened + duration).isoformat(),
        "bar": [opened.isoformat(), low, high, low, low],
        "ran": "searched",
        "seconds": 1.0,
        "counts": list(counts),
    }


def daily(
    first: str,
    last: str,
    leader: dict[str, dict[str, Any]],
    extremes: dict[str, tuple[float, float]] | None = None,
) -> list[dict[str, Any]]:
    """Daily closes from `first` to `last`; `leader`: by the day from which it leads."""
    out, at, current = [], day(first), None
    while at <= day(last):
        current = leader.get(at.date().isoformat(), current)
        high, low = (extremes or {}).get(at.date().isoformat(), (110.0, 90.0))
        out.append(close(Timeframe.D1, at, high, low, [current] if current else []))
        at += timedelta(days=1)
    return out


PEAK = {"2017-12-17": (200.0, 150.0), "2018-12-15": (80.0, 40.0)}


def test_turns_are_the_extreme_bar_of_their_month() -> None:
    records = daily("2017-12-01", "2018-12-31", {}, PEAK)
    records += [close(Timeframe.W1, day("2017-12-11"), 200, 90)]
    records += [close(Timeframe.W1, day("2018-12-10"), 90, 40)]
    first, second = turns_of(records, Timeframe.D1)
    assert (first.name, first.ts, first.price) == ("2017-12 high", day("2017-12-17"), 200)
    assert (first.ends, second.kind, second.price) == (day("2018-12-15"), PivotKind.LOW, 40)
    weekly = turns_of(records, Timeframe.W1)
    assert [t.ts for t in weekly] == [day("2017-12-11"), day("2018-12-10")]


H, L = PivotKind.HIGH, PivotKind.LOW
HIGH = ("2017-12-17", 200.0, H)
LOW = ("2017-09-01", 100.0, L)


@pytest.mark.parametrize(
    ("leader", "named"),
    [
        # The turn as the start (P0), as an inner point and as the last closed point.
        (count([HIGH, ("2018-02-01", 90, L)], in_progress=False), True),
        (count([LOW, HIGH, ("2018-02-01", 90, L)], in_progress=False), True),
        (count([LOW, HIGH], in_progress=False), True),
        # The end of a wave in progress is not named yet.
        (count([LOW, HIGH], in_progress=True), False),
        # One bar off still names it; the wrong kind does not.
        (count([LOW, ("2017-12-18", 199, H)], in_progress=False), True),
        (count([HIGH, ("2018-02-01", 90, L)][1:], in_progress=False), False),
    ],
)
def test_a_turn_is_named_by_a_closed_point_of_the_leader(
    leader: dict[str, Any], named: bool
) -> None:
    records = daily("2017-12-01", "2018-03-01", {"2017-12-31": leader}, PEAK)
    (cell,) = cells_of(records)
    assert cell.named is named
    if named:
        # The first close after the turn that names it: that of 31 December.
        assert cell.weeks == pytest.approx(15 / 7)
        assert cell.kept == 1.0
    else:
        horizon = day("2024-12-01") - day("2017-12-17")
        assert cell.weeks == pytest.approx(horizon / timedelta(weeks=1))


def test_the_zone_miss_is_measured_from_the_next_turn() -> None:
    leader = count([LOW, HIGH], in_progress=False, targets=[(50, 60), (100, 110)])
    records = daily("2017-12-01", "2018-12-31", {"2017-12-31": leader}, PEAK)
    cell = cells_of(records)[0]
    assert cell.zone_miss_pct == pytest.approx(100 * 10 / 40)


def test_a_call_is_false_when_price_passes_its_pivot_within_13_weeks() -> None:
    at_high = count([LOW, HIGH], in_progress=False, targets=[(80, 85)])
    low = count([LOW, HIGH, ("2018-03-01", 70, L)], in_progress=False)
    records = daily(
        "2017-12-01",
        "2018-08-01",
        {"2017-12-31": at_high, "2018-04-01": low},
        {**PEAK, "2018-02-01": (120.0, 84.0), "2018-04-10": (100.0, 60.0)},
    )
    first, second = calls_of(records)
    assert (first.pivot, first.false, first.open_target, first.reached) == (
        day("2017-12-17"),
        False,
        True,
        True,
    )
    # The second low was broken nine days after the call, and had no target.
    assert (second.false, second.open_target) == (True, False)


def test_a_target_after_the_pivot_broke_does_not_count_and_late_calls_are_left_out() -> None:
    at_high = count([LOW, HIGH], in_progress=False, targets=[(80, 85)])
    records = daily(
        "2017-12-01",
        "2018-08-01",
        {"2017-12-31": at_high},
        {**PEAK, "2018-01-10": (201.0, 150.0), "2018-02-01": (120.0, 84.0)},
    )
    (call,) = calls_of(records)
    assert (call.false, call.reached) == (True, False)
    late = daily("2017-12-01", "2018-01-01", {"2017-12-31": at_high}, PEAK)
    assert day("2017-12-31") + CALL_WINDOW > day("2018-01-02")
    assert calls_of(late) == []


class _NoSearch:
    name = "waves"

    def __call__(self, bar: BarClose) -> None:
        return None


def recorded(bars: Sequence[tuple[str, float, float]], leader: Snapshot) -> list[dict[str, Any]]:
    """Daily closes written by the replay's own last step, from its bars and its snapshot."""
    observe = _Observe(_Timed(_NoSearch()), day("2017-01-01"), day("2020-01-01"))
    for opened, high, low in bars:
        ts, as_of = day(opened), day(opened) + timedelta(days=1)
        frame = pl.DataFrame({"ts_open": [ts], "o": [low], "h": [high], "l": [low], "c": [low]})
        observe(
            BarClose(
                BINANCE.key,
                Timeframe.D1,
                as_of,
                AnalysisSettings(),
                {
                    "data": BarData(BINANCE, Timeframe.D1, frame),
                    "waves": WaveResult(
                        BINANCE.key,
                        Timeframe.D1,
                        as_of,
                        "searched",
                        "new pivot",
                        False,
                        False,
                        (leader,),
                        (),
                    ),
                },
            )
        )
    # Through JSON, as the report reads them.
    out: list[dict[str, Any]] = json.loads(json.dumps(observe.closes))
    return out


def test_the_report_reads_what_the_replay_writes() -> None:
    at_high = snapshot([LOW, HIGH], in_progress=False, targets=[(80, 85)])
    bars = [("2017-12-17", 200.0, 150.0), ("2017-12-18", 180.0, 140.0)]
    days = [day("2017-12-19") + timedelta(days=i) for i in range(120)]
    quiet = [(d.date().isoformat(), 110.0, 90.0) for d in days]

    def judged(later: dict[str, tuple[float, float]]) -> tuple[Any, ...]:
        rows = [(d, *later.get(d, (h, lo))) for d, h, lo in quiet]
        records = recorded([*bars, *rows], at_high)
        (cell,) = cells_of(records)
        (call,) = calls_of(records)
        return cell.named, cell.weeks, call.false, call.open_target, call.reached

    one_day = 1 / 7
    # The turn is named at once; the call at the high holds and its zone is reached.
    assert judged({"2018-01-10": (100.0, 84.0)}) == (True, one_day, False, True, True)
    # Price passes the high: the call is false. The zone is never reached.
    assert judged({"2018-01-10": (201.0, 90.0)}) == (True, one_day, True, True, False)


def test_a_kind_that_is_neither_h_nor_l_is_an_error(tmp_path: Path) -> None:
    bad = count([LOW, HIGH], in_progress=False)
    bad["points"][1][2] = "high"
    records = daily("2017-12-01", "2018-03-01", {"2017-12-31": bad}, PEAK)
    with pytest.raises(ValueError, match="PivotKind"):
        cells_of(records)
    with pytest.raises(ValueError, match="PivotKind"):
        calls_of(records)


def summary(
    weeks: Sequence[float], false: float | None = 0.2, reached: float | None = 0.5
) -> dict[str, Any]:
    cells = [{"turn": str(i), "tf": "1d", "weeks": w} for i, w in enumerate(weeks)]
    return {
        "cells": cells,
        "median_weeks": sorted(weeks)[len(weeks) // 2],
        "false_calls": false,
        "targets_reached": reached,
    }


BASE = summary([20, 20, 20])


@pytest.mark.parametrize(
    ("variant", "failed"),
    [
        (summary([10, 10, 24]), []),
        (summary([11, 11, 11]), ["median_weeks_halved"]),
        (summary([1, 1, 25]), ["no_cell_much_later"]),
        (summary([1, 1, 1], false=0.31), ["false_calls_close"]),
        (summary([1, 1, 1], reached=0.39), ["targets_reached_close"]),
        (summary([1, 1, 1], reached=None), ["targets_reached_close"]),
    ],
)
def test_the_decision_rule(variant: dict[str, Any], failed: list[str]) -> None:
    assert [k for k, ok in judge(BASE, variant).items() if not ok] == failed


def test_the_decision_rule_holds_at_its_limits() -> None:
    base = summary([20.0, 20.0, 20.0], false=0.3, reached=0.4)
    # 0.4 - 0.3 and 0.4 - 0.3 again are both a hair above a tenth in floating point.
    at = summary([10.0, 10.0, 20.0 + LATER_WEEKS], false=0.4, reached=0.3)
    assert all(judge(base, at).values())
    assert choose([("B", 0.32), ("C", 0.30)]) == "B"


def test_the_chosen_variant_has_the_fewest_false_calls_or_is_the_first_within_two_points() -> None:
    assert choose([]) is None
    assert choose([("B", 0.30), ("C", 0.20)]) == "C"
    assert choose([("B", 0.21), ("C", 0.20)]) == "B"
    assert choose([("C", 0.2)]) == "C"


def test_the_report_compares_folders_over_the_same_ranges(tmp_path: Path) -> None:
    leader = count([LOW, HIGH], in_progress=False, targets=[(80, 85)])
    # One turn: the data ends before December 2018.
    slow = daily("2017-12-01", "2018-11-30", {"2018-06-01": leader}, PEAK)
    fast = daily("2017-12-01", "2018-11-30", {"2017-12-20": leader}, PEAK)

    def write(name: str, closes: list[dict[str, Any]], end: str = "2019-01-01") -> Path:
        folder = tmp_path / name
        folder.mkdir()
        raw = {"start": "2018-01-01", "end": end, "closes": closes}
        (folder / "2018-01-01_x.json").write_text(json.dumps(raw))
        return folder

    a, b = write("A", slow), write("B", fast)
    report = build_report([a, b])
    assert all(report["verdicts"]["B"].values())
    assert report["chosen"] == "B"
    assert report["variants"]["A"]["search_seconds"]["1d"]["p95"] == 1.0
    text = report_text(report)
    assert "Twelve cells are few" in text
    assert "2017-12 high 1d" in text
    assert "Chosen: B" in text
    assert main(["report", str(a), str(b), "--json", str(tmp_path / "r.json")]) == 0
    assert json.loads((tmp_path / "r.json").read_text())["chosen"] == "B"

    other = write("C", fast, end="2018-06-01")
    assert main(["report", str(a), str(other)]) == 2
    assert main(["report", str(tmp_path / "none")]) == 2
