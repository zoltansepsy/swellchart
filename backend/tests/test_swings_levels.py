from __future__ import annotations

import pytest
from pydantic import ValidationError

from swellchart.domain import Degree, Sensitivity, Timeframe
from swellchart.settings import AnalysisSettings
from swellchart.swings.levels import (
    Measure,
    ThresholdMode,
    degree_for,
    level_specs,
    parse_threshold,
)

D = Degree
# (threshold, degree, scale) for coarse, medium, fine.
DEFAULTS = {
    Timeframe.W1: [
        ("35%", D.CYCLE, "log"),
        ("20%", D.PRIMARY, "log"),
        ("10%", D.INTERMEDIATE, "linear"),
    ],
    Timeframe.D1: [
        ("20%", D.PRIMARY, "log"),
        ("10%", D.INTERMEDIATE, "linear"),
        ("5%", D.MINOR, "linear"),
    ],
    Timeframe.H4: [
        ("6atr", D.INTERMEDIATE, "linear"),
        ("4atr", D.MINOR, "linear"),
        ("2.5atr", D.MINUTE, "linear"),
    ],
    Timeframe.H1: [
        ("6atr", D.MINOR, "linear"),
        ("4atr", D.MINUTE, "linear"),
        ("2.5atr", D.MINUETTE, "linear"),
    ],
    Timeframe.M15: [
        ("4atr", D.MINUTE, "linear"),
        ("2.5atr", D.MINUETTE, "linear"),
        ("1.5atr", D.MINUETTE, "linear"),
    ],
}


@pytest.mark.parametrize("tf", list(DEFAULTS))
def test_the_default_table(tf: Timeframe) -> None:
    specs = level_specs(tf, AnalysisSettings())
    got = [(s.threshold.text, s.degree, s.scale) for s in specs]
    assert got == DEFAULTS[tf]
    assert [s.sensitivity for s in specs] == list(Sensitivity)


def test_one_minute_has_no_levels() -> None:
    assert level_specs(Timeframe.M1, AnalysisSettings()) == ()
    with pytest.raises(ValueError, match="15m and above"):
        degree_for(Timeframe.M1, Sensitivity.MEDIUM)


def test_a_price_scale_override_changes_the_level() -> None:
    settings = AnalysisSettings.from_overrides({"waves": {"price_scale": {"Intermediate": "log"}}})
    medium = level_specs(Timeframe.D1, settings)[1]
    assert medium.scale == "log"
    assert medium.key.scale == "log"


def test_parse_threshold() -> None:
    pct = parse_threshold("35%")
    assert (pct.mode, pct.value, pct.text) == (ThresholdMode.PERCENT, 0.35, "35%")
    k = parse_threshold("2.5atr")
    assert (k.mode, k.value) == (ThresholdMode.ATR, 2.5)


def test_percent_is_scale_independent_and_atr_follows_the_scale() -> None:
    weekly = level_specs(Timeframe.W1, AnalysisSettings())
    assert {s.measure for s in weekly} == {Measure.RATIO}
    settings = AnalysisSettings.from_overrides(
        {"swings": {"sensitivity": {"1d": ["2atr", "2atr", "2atr"]}}}
    )
    assert [s.measure for s in level_specs(Timeframe.D1, settings)] == [
        Measure.LOG,
        Measure.DIFF,
        Measure.DIFF,
    ]


@pytest.mark.parametrize("bad", ["6x", "0%", "100%", "-1atr", "atr", "6 atr", "0atr"])
def test_bad_thresholds_are_refused(bad: str) -> None:
    with pytest.raises(ValidationError):
        AnalysisSettings.from_overrides(
            {"swings": {"sensitivity": {"1h": [bad, "4atr", "2.5atr"]}}}
        )


@pytest.mark.parametrize("good", ["1.5atr", "99.5%"])
def test_good_thresholds_are_accepted(good: str) -> None:
    AnalysisSettings.from_overrides({"swings": {"sensitivity": {"1h": [good, "4atr", "2.5atr"]}}})
