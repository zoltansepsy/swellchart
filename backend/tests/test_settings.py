from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from swellchart.data.cme import CME_PRODUCTS
from swellchart.domain import Degree, Guideline, InvalidationTrigger, Timeframe
from swellchart.settings import (
    AnalysisSettings,
    CmeRoot,
    DataSettings,
    SeenKey,
    UserSettings,
    WaveSettings,
)


def test_personal_defaults_match_the_spec() -> None:
    s = UserSettings()
    assert s.risk.equity_source == "manual"
    assert s.risk.risk_per_trade == 0.01
    assert s.risk.risk_per_trade_cap == 0.02
    assert s.risk.max_leverage == 10
    assert s.risk.liquidation_safety_multiple == 2.0
    assert s.risk.margin_budget_per_trade == 0.20
    assert s.risk.min_reward_to_risk == 2.0
    assert s.risk.min_relative_confidence == 0.05
    assert (s.risk.fee_per_side, s.risk.slippage) == (0.0005, 0.0002)
    assert s.risk.plan_expiry_bars == 20
    assert s.risk.propose_counter_trend is False
    assert s.alerts.dedupe_window_minutes == 30
    assert s.alerts.minor_gaps is False
    assert (s.alerts.account_sync_failing, s.alerts.account_margin_mode) == (True, True)
    assert (s.alerts.position_no_stop, s.alerts.position_no_stop_other_symbols) == (True, False)
    assert s.alerts.position_near_liquidation is True
    assert s.alerts.trend_filter is True
    assert s.display.show_minor_gaps is False


def test_shared_analysis_defaults_match_the_spec() -> None:
    s = AnalysisSettings()
    assert s.swings.atr_multiples == [1.5, 2.5, 4.0, 6.0]
    assert s.swings.percent_levels == [0.05, 0.10, 0.20, 0.35]
    assert (s.waves.beam_width, s.waves.stored_per_timeframe, s.waves.shown_per_timeframe) == (
        200,
        20,
        5,
    )
    assert s.waves.fib_sigma == 0.05
    assert s.waves.confidence_temperature == 0.1
    assert s.waves.flat_min_b_retracement == 0.90
    assert s.waves.invalidation_trigger is InvalidationTrigger.TRADE_THROUGH
    assert s.waves.price_scale[Degree.PRIMARY] == "log"
    assert s.waves.price_scale[Degree.INTERMEDIATE] == "linear"
    assert s.gaps.min_session_gap_pct == 0.002
    assert s.gaps.min_maintenance_gap_pct == 0.0015
    assert s.gaps.markets == ["BTC", "ES", "NQ", "GC", "CL", "ETH"]
    assert s.data.timeframes == [
        Timeframe.W1,
        Timeframe.D1,
        Timeframe.H4,
        Timeframe.H1,
        Timeframe.M15,
    ]
    assert s.data.one_minute_days_in_postgres == 90
    assert s.copilot.max_messages_per_user_per_day == 100
    t = s.trend_filter
    assert (t.base_lookback_days, t.volatility_days) == (20, 30)
    assert (t.target_volatility, t.change_band) == (0.30, 0.05)


@pytest.mark.parametrize(
    "change",
    [
        {"base_lookback_days": 0},
        {"base_lookback_days": 201},
        {"volatility_days": 1},
        {"volatility_days": 366},
        {"target_volatility": 0},
        {"target_volatility": 5.1},
        {"change_band": -0.01},
        {"change_band": 1},
    ],
)
def test_trend_filter_bounds(change: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        AnalysisSettings.from_overrides({"trend_filter": change})


def test_personal_and_shared_settings_do_not_overlap() -> None:
    assert set(UserSettings.model_fields).isdisjoint(AnalysisSettings.model_fields)


def test_overrides_merge_over_defaults_per_section() -> None:
    s = UserSettings.from_overrides({"risk": {"max_leverage": 3}})
    assert s.risk.max_leverage == 3
    assert s.risk.risk_per_trade == 0.01
    assert s.alerts.dedupe_window_minutes == 30


def test_equity_comes_from_the_members_figure_unless_they_choose_bybit() -> None:
    assert UserSettings().risk.equity_source == "manual"
    chosen = UserSettings.from_overrides({"risk": {"equity_source": "bybit"}})
    assert chosen.risk.equity_source == "bybit"
    with pytest.raises(ValidationError):
        UserSettings.from_overrides({"risk": {"equity_source": "binance"}})


def test_unknown_setting_is_rejected() -> None:
    with pytest.raises(ValidationError):
        UserSettings.from_overrides({"risk": {"leverage": 3}})


@given(st.floats(min_value=0.0001, max_value=0.5))
def test_risk_never_exceeds_the_hard_cap(risk: float) -> None:
    try:
        s = UserSettings.from_overrides({"risk": {"risk_per_trade": risk}})
    except ValidationError:
        assert risk > 0.02
    else:
        assert s.risk.risk_per_trade <= 0.02


@pytest.mark.parametrize(
    "alerts",
    [
        {"timezone": "Mars/Olympus_Mons"},
        {"timezone": "../../etc/passwd"},
        {"timezone": "Europe"},
        {"timezone": "x" * 300},
        {"quiet_hours": ["23:00", "7am"]},
        {"daily_brief_time": "24:00"},
    ],
)
def test_alert_times_and_time_zone_are_checked(alerts: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        UserSettings.from_overrides({"alerts": alerts})


def test_valid_alert_times_and_time_zone_are_accepted() -> None:
    s = UserSettings.from_overrides(
        {
            "alerts": {
                "timezone": "Europe/Budapest",
                "quiet_hours": ["23:00", "07:00"],
                "daily_brief_time": "06:30",
            }
        }
    )
    assert s.alerts.quiet_hours == ("23:00", "07:00")


def test_partial_change_to_a_dict_setting_keeps_its_other_keys() -> None:
    s = AnalysisSettings.from_overrides({"swings": {"sensitivity": {"1d": ("25%", "12%", "6%")}}})
    assert s.swings.sensitivity[Timeframe.D1] == ("25%", "12%", "6%")
    assert s.swings.sensitivity[Timeframe.W1] == ("35%", "20%", "10%")
    assert len(s.swings.sensitivity) == 5


def test_the_web_app_has_every_setting_and_its_default() -> None:
    path = Path(__file__).resolve().parents[2] / "web/src/test/settings-defaults.json"
    expected = {
        "user": UserSettings().model_dump(mode="json"),
        "analysis": AnalysisSettings().model_dump(mode="json"),
    }
    assert json.loads(path.read_text()) == expected, (
        "web/src/test/settings-defaults.json is out of date: regenerate it (see the command in "
        "docs/decisions.md, Settings screen) and add a field for every new setting in "
        "web/src/features/settings/personalFields.ts or analysisFields.ts"
    )


def test_the_web_app_knows_every_seen_key() -> None:
    path = Path(__file__).resolve().parents[2] / "web/src/lib/settings.ts"
    listed = re.search(r"SEEN_KEYS = \[(.*?)\] as const", path.read_text(), re.DOTALL)
    assert listed is not None
    assert re.findall(r"'([^']+)'", listed[1]) == list(get_args(SeenKey))


def test_guideline_weights_are_checked_against_the_guideline_names() -> None:
    with pytest.raises(ValidationError):
        AnalysisSettings.from_overrides({"waves": {"guideline_weights": {"w9_magic": 1.0}}})


@pytest.mark.parametrize("weight", [-0.1, float("inf"), float("nan")])
def test_guideline_weights_must_be_finite_and_not_negative(weight: float) -> None:
    with pytest.raises(ValidationError):
        WaveSettings(guideline_weights={Guideline.W2_RETRACE: weight})


def test_valid_guideline_weights_round_trip_through_overrides() -> None:
    s = AnalysisSettings.from_overrides(
        {"waves": {"guideline_weights": {"w2_retrace": 2.0, "volume": 0}}}
    )
    assert s.waves.guideline_weights == {Guideline.W2_RETRACE: 2.0, Guideline.VOLUME: 0.0}
    again = AnalysisSettings.model_validate(s.model_dump(mode="json"))
    assert again.waves.guideline_weights == s.waves.guideline_weights


def test_wave_penalty_defaults_and_bounds() -> None:
    w = WaveSettings()
    assert (w.running_flat_penalty, w.unresolved_subwave_penalty) == (0.25, 0.10)
    for field in ("running_flat_penalty", "unresolved_subwave_penalty"):
        for bad in (-0.01, 1.01):
            with pytest.raises(ValidationError):
                WaveSettings(**{field: bad})


def test_score_prior_weight_default_and_bounds() -> None:
    assert WaveSettings().score_prior_weight == 2.0
    for bad in (-0.1, float("inf")):
        with pytest.raises(ValidationError):
            WaveSettings(score_prior_weight=bad)


def test_nesting_and_confluence_defaults_and_bounds() -> None:
    w = WaveSettings()
    assert w.degree_weights == {
        Degree.CYCLE: 2.0,
        Degree.PRIMARY: 1.8,
        Degree.INTERMEDIATE: 1.6,
        Degree.MINOR: 1.4,
        Degree.MINUTE: 1.2,
        Degree.MINUETTE: 1.0,
    }
    assert (w.target_weight_parent, w.target_weight_child) == (1.0, 0.5)
    assert (w.confluence_weight_cme_gap, w.confluence_weight_fvg) == (1.0, 0.5)
    assert w.confluence_weight_higher_tf == 0.5
    assert w.invalidation_gap_warning_pct == 0.01
    for field in (
        "target_weight_parent",
        "target_weight_child",
        "confluence_weight_cme_gap",
        "confluence_weight_fvg",
        "confluence_weight_higher_tf",
        "invalidation_gap_warning_pct",
    ):
        for bad in (-0.1, float("inf"), float("nan")):
            with pytest.raises(ValidationError):
                WaveSettings(**{field: bad})
    with pytest.raises(ValidationError):
        WaveSettings(degree_weights={Degree.CYCLE: -1.0})


def test_size_bucket_defaults() -> None:
    assert AnalysisSettings().gaps.size_buckets_pct == [0.001, 0.0025, 0.005, 0.01, 0.02, 0.05]


@pytest.mark.parametrize(
    "bounds",
    [[], [0.01, 0.005], [0.01, 0.01], [0, 0.01], [0.01, 1], [-0.01, 0.01], [0.01, float("nan")]],
)
def test_size_buckets_must_be_ascending_fractions(bounds: list[float]) -> None:
    with pytest.raises(ValidationError):
        AnalysisSettings.from_overrides({"gaps": {"size_buckets_pct": bounds}})


def test_size_buckets_can_be_changed() -> None:
    s = AnalysisSettings.from_overrides({"gaps": {"size_buckets_pct": [0.01, 0.03]}})
    assert s.gaps.size_buckets_pct == [0.01, 0.03]


def test_backtest_defaults() -> None:
    b = AnalysisSettings().backtest
    assert (b.warmup_days, b.runout_days, b.max_holding_days) == (365, 30, 365)
    assert b.confidence_buckets == [0.05, 0.06, 0.07, 0.08, 0.1, 0.15]


@pytest.mark.parametrize(
    "bounds", [[], [0.5, 0.2], [0.2, 0.2], [0, 0.5], [0.5, 1], [0.5, float("nan")]]
)
def test_backtest_confidence_buckets_must_be_ascending_shares(bounds: list[float]) -> None:
    with pytest.raises(ValidationError):
        AnalysisSettings.from_overrides({"backtest": {"confidence_buckets": bounds}})


def test_cme_products_and_delay() -> None:
    data = AnalysisSettings().data
    assert data.cme_products == ["BTC"]
    assert data.cme_max_delay_hours == 8.0
    assert get_args(CmeRoot) == tuple(p.root for p in CME_PRODUCTS)
    with pytest.raises(ValidationError):
        DataSettings.model_validate({"cme_products": ["MBT"]})
    for hours in (-1, 49):
        with pytest.raises(ValidationError):
            DataSettings(cme_max_delay_hours=hours)


def test_a_stored_minimum_likelihood_survives_the_new_default() -> None:
    stored = UserSettings.from_overrides({"risk": {"min_relative_confidence": 0.35}})
    assert stored.risk.min_relative_confidence == 0.35


def test_move_on_retrace_is_off_by_default() -> None:
    assert WaveSettings().move_on_retrace == 0.0
    assert WaveSettings(move_on_retrace=0.9).move_on_retrace == 0.9
    for bad in (-0.01, 0.91):
        with pytest.raises(ValidationError):
            WaveSettings(move_on_retrace=bad)


@pytest.mark.parametrize(
    "stored",
    [
        {"risk": {"max_leverage": 0}},
        {"risk": {"leverage": 5}},
        {"display": {"theme": "dark"}},
        {"display": {"seen": "tour"}},
        {"display": {"seen": ["tour", "tour"]}},
    ],
)
def test_anything_else_stored_wrong_is_still_an_error(stored: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        UserSettings.from_overrides(stored)
