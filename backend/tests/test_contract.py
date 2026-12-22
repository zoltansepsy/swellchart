from __future__ import annotations

import pytest
from pydantic import ValidationError

from swellchart.contract import ScenarioOut
from swellchart.gaps.seed import SEED_GAPS

EXAMPLE = {
    "scenario_id": "btc-spot-1d-000123",
    "instrument": "BTCUSDT@binance-spot",
    "timeframe": "1d",
    "degree": "Intermediate",
    "pattern": "impulse",
    "direction": "up",
    "position": "wave (3) in progress",
    "waves": [
        {
            "label": "(1)",
            "start": {"ts": "2026-01-01T00:00:00Z", "price": 1},
            "end": {"ts": "2026-02-01T00:00:00Z", "price": 2},
            "confirmed": True,
        },
        {"label": "(2)", "start": {}, "end": {}, "confirmed": True},
        {"label": "(3)", "start": {}, "end": {"provisional": True}},
    ],
    "invalidation": {
        "price": 0,
        "rule": "wave (2) below wave (1) start",
        "trigger": "trade_through",
    },
    "targets": [
        {
            "zone": [0, 0],
            "basis": ["(3) = 1.618 x (1)", "(3) = 2.618 x (1)"],
            "strength": 0.0,
            "confluence": ["CME gap fill target, 2025-10-13"],
        }
    ],
    "score": 0.0,
    "relative_confidence": 0.0,
    "score_breakdown": {"w2_retrace": 0.0, "w3_extension": 0.0, "momentum": 0.0},
    "parent_id": "btc-spot-1w-000045",
    "children": ["btc-spot-4h-000981"],
    "as_of": "2026-12-21T00:00:00Z",
}


def test_spec_example_matches_the_contract() -> None:
    scenario = ScenarioOut.model_validate(EXAMPLE)
    assert scenario.waves[2].end.provisional


def test_seed_list_matches_the_spec() -> None:
    assert len(SEED_GAPS) == 14
    assert sum(g.marked_invalid for g in SEED_GAPS) == 2
    assert all(g.reopen_date.weekday() == 0 for g in SEED_GAPS)


def test_scenarios_never_run_on_1m() -> None:
    with pytest.raises(ValidationError):
        ScenarioOut.model_validate({**EXAMPLE, "timeframe": "1m"})


def test_a_scenario_carries_its_status_and_rank() -> None:
    scenario = ScenarioOut.model_validate({**EXAMPLE, "status": "active", "rank": 1})
    assert scenario.status is not None
    assert scenario.status.value == "active"
    assert scenario.rank == 1
    assert ScenarioOut.model_validate({**EXAMPLE, "rank": None}).rank is None


def test_a_rank_starts_at_one() -> None:
    with pytest.raises(ValidationError):
        ScenarioOut.model_validate({**EXAMPLE, "rank": 0})
