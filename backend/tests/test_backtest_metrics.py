"""The report's numbers on hand-built trades and counts."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from swellchart.backtest.coverage import MonthSpan, SeriesCoverage
from swellchart.backtest.metrics import (
    bucket_label,
    build_report,
    max_drawdown_r,
    plan_stats,
    scenario_stats,
)
from swellchart.backtest.model import ChunkRow, RunRow, ScenarioOutcome, TradeResult
from swellchart.domain import (
    BacktestStatus,
    ChunkStatus,
    Degree,
    Direction,
    Pattern,
    ScenarioEnd,
    SetupType,
    Timeframe,
    TradeOutcome,
)
from swellchart.settings import AnalysisSettings, UserSettings
from tests.backtest_fakes import ALICE, month_spans
from tests.test_backtest_simulate import trade

T0 = datetime(2024, 1, 1, tzinfo=UTC)
H = timedelta(hours=1)
BOUNDS = [0.2, 0.35, 0.5]


def result(
    outcome: TradeOutcome, r: float | None = None, *, hours: int = 2, at: int = 0, **kw: object
) -> TradeResult:
    closed = r is not None
    filled = T0 + at * H if outcome in ("target", "stop", "open") else None
    return TradeResult(
        trade(**kw),
        outcome,
        filled,
        filled + hours * H if closed and filled else None,
        100.0 if closed else None,
        r,
        None,
        r * 10 if r is not None else None,
        0.5 if outcome is TradeOutcome.OPEN else None,
    )


def test_bucket_labels_at_the_bounds() -> None:
    assert bucket_label(0.19, BOUNDS) == "<0.2"
    assert bucket_label(0.2, BOUNDS) == "0.2-0.35"
    assert bucket_label(0.2 - 1e-12, BOUNDS) == "0.2-0.35"
    assert bucket_label(0.35, BOUNDS) == "0.35-0.5"
    assert bucket_label(0.5, BOUNDS) == ">=0.5"
    assert bucket_label(1.0, BOUNDS) == ">=0.5"


def test_maximum_drawdown() -> None:
    assert max_drawdown_r([2, -1, -1, 3, -2]) == 2
    assert max_drawdown_r([1, 1, 1]) == 0
    assert max_drawdown_r([-1, -1]) == 2
    assert max_drawdown_r([]) == 0


def test_plan_stats() -> None:
    rows = [
        result(TradeOutcome.STOP, -1, at=10, hours=1),
        result(TradeOutcome.TARGET, 2.32, at=0, hours=3),
        result(TradeOutcome.STOP, -1, at=20, hours=8),
        result(TradeOutcome.EXPIRED),
        result(TradeOutcome.MISSED),
    ]
    s = plan_stats(rows, 2)
    assert (s.plans, s.plans_per_month, s.filled, s.closed) == (5, 2.5, 3, 3)
    assert (s.wins, s.losses, s.expired, s.missed, s.open) == (1, 2, 1, 1, 0)
    assert s.win_rate == pytest.approx(1 / 3)
    assert s.avg_r == pytest.approx(0.32 / 3)
    assert s.expectancy_r == pytest.approx(0.32 / 5)
    assert s.max_drawdown_r == pytest.approx(2)  # by exit order: +2.32, -1, -1
    assert s.avg_hours_in_trade == 4
    assert s.median_hours_in_trade == 3
    assert s.pnl_usd == pytest.approx(3.2)
    with_open = plan_stats([*rows, result(TradeOutcome.OPEN)], 2)
    assert (with_open.closed, with_open.open) == (3, 1)
    assert with_open.expectancy_r == pytest.approx(0.32 / 5)
    empty = plan_stats([], 1)
    assert (empty.win_rate, empty.avg_r, empty.expectancy_r) == (None, None, None)


def outcome(
    *,
    target: int | None = None,
    invalid: int | None = None,
    open: bool = False,
    confidence: float = 0.4,
    tf: Timeframe = Timeframe.H1,
) -> ScenarioOutcome:
    return ScenarioOutcome(
        "s",
        tf,
        Degree.MINOR,
        Pattern.IMPULSE,
        Direction.UP,
        T0,
        T0,
        confidence,
        1,
        None if target is None else T0 + target * H,
        None if invalid is None else T0 + invalid * H,
        None,
        None,
        None,
        open,
    )


def test_scenario_stats() -> None:
    s = scenario_stats(
        [
            outcome(target=1, invalid=5),  # target first
            outcome(target=5, invalid=1),  # invalidated first
            outcome(target=3, invalid=3),  # a tie counts as invalidated
            outcome(open=True),  # unresolved
            outcome(),  # dropped: resolved, neither
        ]
    )
    assert (s.scenarios, s.resolved, s.unresolved) == (5, 4, 1)
    assert (s.invalidated, s.target_first) == (3, 1)
    assert s.share_invalidated == 0.75
    assert s.share_target_first == 0.25


def series(
    wave: list[MonthSpan], perp: list[MonthSpan] | None = None
) -> tuple[SeriesCoverage, SeriesCoverage]:
    """The perpetual has the analysed series' data unless given."""
    return (
        SeriesCoverage("BTCUSDT@binance-spot", wave),
        SeriesCoverage("BTCUSDT@bybit-perp", wave if perp is None else perp),
    )


def run_row() -> RunRow:
    analysis = AnalysisSettings.from_overrides({"backtest": {"confidence_buckets": BOUNDS}})
    return RunRow(
        1,
        ALICE,
        BacktestStatus.RUNNING,
        "BTCUSDT@binance-spot",
        "BTCUSDT@bybit-perp",
        date(2024, 1, 1),
        date(2024, 3, 1),
        10_000,
        analysis.model_dump(mode="json"),
        UserSettings().model_dump(mode="json"),
        "test",
        1,
        1,
        1,
        None,
        None,
        T0,
        T0,
        T0,
        None,
    )


# What a finished year's summary says of its 1m data.
COUNTED: dict[str, object] = {"covered_days": 0.0, "missing_minutes": {}}


def test_the_report_groups_in_enum_order_and_leaves_empty_groups_out() -> None:
    run = run_row()
    trades = [
        result(TradeOutcome.STOP, -1, setup_type=SetupType.WAVE_C, confidence=0.6),
        result(TradeOutcome.TARGET, 2, setup_type=SetupType.WAVE_3, confidence=0.3, proxy=True),
        result(TradeOutcome.EXPIRED, setup_type=SetupType.WAVE_3, confidence=0.4),
    ]
    chunk = ChunkRow(
        2024,
        T0,
        T0 + H,
        ChunkStatus.SUCCEEDED,
        1,
        {**COUNTED, "perp_first_minute": None},
        None,
        T0,
        T0,
    )
    report = build_report(
        run=run,
        trades=trades,
        scenarios=[outcome(tf=Timeframe.H4), outcome(tf=Timeframe.H1)],
        chunks=[
            chunk,
            replace(chunk, year=2025, summary={**COUNTED, "perp_first_minute": "2024-01-05"}),
        ],
        settings=AnalysisSettings.from_overrides(run.analysis_settings),
        series=series([]),
    )
    assert report["version"] == 3
    assert report["proxy_until"] == "2024-01-05"
    plans = report["plans"]
    assert list(plans["by_setup"]) == ["wave_3", "wave_c"]
    assert list(plans["by_setup_and_confidence"]["wave_3"]) == ["0.2-0.35", "0.35-0.5"]
    assert plans["proxy"]["plans"] == 1
    assert plans["all"]["plans"] == 3
    assert list(report["scenarios"]["by_timeframe"]) == ["1h", "4h"]
    assert report["scenarios"]["by_confidence"]["0.35-0.5"]["scenarios"] == 2
    assert [c["year"] for c in report["chunks"]] == [2024, 2025]


def test_the_default_buckets_split_likelihoods_the_engine_gives() -> None:
    bounds = AnalysisSettings().backtest.confidence_buckets
    assert bucket_label(0.055, bounds) == "0.05-0.06"
    assert bucket_label(0.12, bounds) == "0.1-0.15"


def test_the_setups_are_added_up_over_the_years() -> None:
    def report(*summaries: dict[str, object]) -> Any:
        chunks = [
            ChunkRow(2024 + i, T0, T0 + H, ChunkStatus.SUCCEEDED, 1, s, None, T0, T0)
            for i, s in enumerate(summaries)
        ]
        return build_report(
            run=run_row(),
            trades=[],
            scenarios=[],
            chunks=chunks,
            settings=AnalysisSettings(),
            series=series([]),
        )["setups"]

    first = {**COUNTED, "setups": {"planned": 2, "reward_to_risk": 5}}
    second = {**COUNTED, "setups": {"confidence": 1, "reward_to_risk": 2}}
    assert report(first, second) == {"confidence": 1, "planned": 2, "reward_to_risk": 7}
    assert report(first, COUNTED) is None


def test_per_month_figures_use_the_covered_time_only_and_the_holes_are_reported() -> None:
    year = datetime(2024, 1, 1, tzinfo=UTC)
    run = replace(run_row(), start=date(2024, 1, 1), end=date(2025, 1, 1),
                  request={"requested_start": "2018-01-01", "trim_reason": "Trimmed."})  # fmt: skip
    chunk = ChunkRow(
        2024,
        year,
        datetime(2025, 1, 1, tzinfo=UTC),
        ChunkStatus.SUCCEEDED,
        1,
        {
            "closes_recorded": 100,
            "closes_without_basis": 40,
            "covered_days": 62.0,
            "missing_minutes": {s.key: 29 * 1440 for s in series([])},
        },
        None,
        year,
        year,
        "test",
    )
    # January and March only.
    spans = [
        *month_spans(year, datetime(2024, 2, 1, tzinfo=UTC)),
        *month_spans(datetime(2024, 3, 1, tzinfo=UTC), datetime(2024, 4, 1, tzinfo=UTC)),
    ]
    trades = [result(TradeOutcome.STOP, -1), result(TradeOutcome.UNKNOWN)]
    report = build_report(
        run=run,
        trades=trades,
        scenarios=[],
        chunks=[chunk],
        settings=AnalysisSettings(),
        series=series(spans),
    )
    everything = report["plans"]["all"]
    assert report["range"]["covered_days"] == 62
    assert everything["plans_per_month"] == pytest.approx(2 / (62 / 30.436875))
    # The unknown plan is counted and left out of expectancy.
    assert (everything["plans"], everything["unknown"], everything["expectancy_r"]) == (2, 1, -1)
    assert report["plans"]["by_confidence"][">=0.15"]["plans"] == 2
    (only,) = report["coverage"]
    assert (only["months_in_range"], only["months_with_data"]) == (12, 2)
    assert only["missing_months"][:2] == ["2024-02", "2024-04"]
    assert (only["closes"], only["closes_without_basis"]) == (100, 40)
    assert report["requested"] == {"start": "2018-01-01", "end": "2025-01-01"}
    trimmed, holes, wave_gap, perp_gap, basis = report["warnings"]
    assert trimmed == "Trimmed."
    assert "2024-02" in holes
    # February is missing from the middle of what both series have.
    assert only["missing_minutes"] == {s.key: 29 * 1440 for s in series([])}
    assert "a hole of more than 60 minutes" in wave_gap
    assert wave_gap.startswith("2024: 41760 minutes (29.0 days)")
    assert "bybit-perp" in perp_gap
    assert basis.startswith("40 of 100 bar closes")


def test_superseded_dropped_and_neither_are_counted() -> None:
    def ended(how: ScenarioEnd, at: datetime | None = None) -> ScenarioOutcome:
        return replace(
            outcome(), ended=how, ended_at=T0, open=False, target_hit_at=None, invalidated_at=at
        )

    stats = scenario_stats(
        [
            ended(ScenarioEnd.SUPERSEDED),
            ended(ScenarioEnd.DROPPED),
            ended(ScenarioEnd.INVALIDATED, T0),
        ]
    )
    assert (stats.resolved, stats.superseded, stats.dropped, stats.neither) == (3, 1, 1, 2)
    assert stats.share_invalidated == pytest.approx(1 / 3)


def test_funding_filled_after_the_history_began_is_reported() -> None:
    run = run_row()
    trades = [replace(result(TradeOutcome.TARGET, 2), funding_filled=3)]
    report = build_report(
        run=run,
        trades=trades,
        scenarios=[],
        chunks=[],
        settings=AnalysisSettings(),
        series=series([]),
    )
    assert report["warnings"] == [
        "1 trades crossed funding settlements the stored history does not have: they were charged "
        "the baseline rate."
    ]
