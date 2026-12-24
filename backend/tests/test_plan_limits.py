"""The default plan limits can be met on the engine's own likelihood scale (#93)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from swellchart.backtest.replay import replay_chunk
from swellchart.domain import Direction, Pattern, Timeframe
from swellchart.planner.plans import PlanDraft, Skip, make_plan
from swellchart.settings import RiskSettings, WaveSettings
from swellchart.waves.search import softmax
from tests.backtest_fakes import job, sources
from tests.plan_fakes import context, long_setup, plan, risk, snapshot
from tests.test_backtest_replay import END, START, synthetic_store

LEADER_AND_19 = [0.8, *([0.7] * 19)]
FOUR_STEPS = [*[0.80] * 3, *[0.775] * 4, *[0.75] * 6, *[0.70] * 7]


def test_the_default_minimum_is_at_most_an_average_counts_share() -> None:
    assert RiskSettings().min_relative_confidence <= 1 / WaveSettings().stored_per_timeframe + 1e-9


@pytest.mark.parametrize(
    "scores",
    [[0.75] * 20, LEADER_AND_19, FOUR_STEPS, [0.6]],
    ids=["equal", "one-leader", "four-steps", "single"],
)
def test_the_best_count_always_passes_the_default_minimum(scores: list[float]) -> None:
    best = max(softmax(scores, WaveSettings().confidence_temperature))
    made = make_plan(
        long_setup(confidence=best), risk(account_equity_usd=10_000), 10_000, context()
    )
    assert isinstance(made, PlanDraft), made


@pytest.mark.parametrize(("against", "opposed"), [(11, True), (10, False)])
def test_a_majority_of_the_parent_timeframe_opposes_by_default(against: int, opposed: bool) -> None:
    # An up impulse in wave 2 moves down next, against a long.
    parent = tuple(
        snapshot(
            Pattern.IMPULSE,
            Direction.UP if i < against else Direction.DOWN,
            [100, 130, 110] if i < against else [130, 100, 120],
            tf=Timeframe.H4,
            confidence=0.05,
            rank=i + 1,
            scenario_id=f"p{i}",
        )
        for i in range(20)
    )
    result = plan(parent=parent)
    if opposed:
        assert isinstance(result, Skip)
        assert result.reason == "opposing"
    else:
        assert isinstance(result, PlanDraft)


def test_the_default_limits_make_plans_on_a_synthetic_market() -> None:
    # The `pipeline_job` market of the replay tests, with the member's risk settings untouched.
    def replayed(**overrides: Any) -> int:
        chunk = job(
            record_start=START + timedelta(days=1),
            record_end=END,
            warmup_days=2,
            runout_days=2,
            analysis={"data": {"analysis_lookback_bars": 500}, "waves": {"beam_width": 20}},
            **overrides,
        )
        return len(replay_chunk(chunk, sources(synthetic_store())).plans)

    assert replayed() > 0
    assert replayed(min_relative_confidence=0.35) == 0  # what #93 was
