"""Swing levels: a threshold, a degree and a price scale per timeframe and sensitivity (spec:
Sensitivity levels per timeframe; Elliott Wave engine › Degrees and timeframes)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from swellchart.domain import Degree, Sensitivity, Timeframe
from swellchart.settings import AnalysisSettings, PriceScale, threshold_parts


class ThresholdMode(StrEnum):
    ATR = "atr"
    PERCENT = "percent"


@dataclass(frozen=True, slots=True)
class Threshold:
    mode: ThresholdMode
    value: float  # k for ATR mode; a fraction for percent mode ("35%" -> 0.35)
    text: str  # as configured: "6atr", "35%"


def parse_threshold(text: str) -> Threshold:
    value, unit = threshold_parts(text)
    if unit == "atr":
        return Threshold(ThresholdMode.ATR, value, text)
    return Threshold(ThresholdMode.PERCENT, value / 100.0, text)


class Measure(StrEnum):
    """How a reversal is measured (see zigzag.py)."""

    DIFF = "diff"  # ATR mode, linear: price difference
    LOG = "log"  # ATR mode, log: difference of ln(price)
    RATIO = "ratio"  # percent mode, either scale: difference / the extreme's price


# Spec: Elliott Wave engine › Degrees and timeframes ("Default degrees": higher, lower).
TIMEFRAME_DEGREES: dict[Timeframe, tuple[Degree, Degree]] = {
    Timeframe.W1: (Degree.CYCLE, Degree.PRIMARY),
    Timeframe.D1: (Degree.PRIMARY, Degree.INTERMEDIATE),
    Timeframe.H4: (Degree.INTERMEDIATE, Degree.MINOR),
    Timeframe.H1: (Degree.MINOR, Degree.MINUTE),
    Timeframe.M15: (Degree.MINUTE, Degree.MINUETTE),
}

_DEGREE_ORDER = tuple(Degree)  # Cycle ... Minuette


def degree_for(tf: Timeframe, sensitivity: Sensitivity) -> Degree:
    """coarse -> the timeframe's higher degree, medium -> its lower degree, fine -> one degree
    below that (the subwaves it checks), clamped at Minuette. ValueError for 1m."""
    pair = TIMEFRAME_DEGREES.get(tf)
    if pair is None:
        raise ValueError(f"Swings run on 15m and above, not {tf.value}")
    higher, lower = pair
    if sensitivity is Sensitivity.COARSE:
        return higher
    if sensitivity is Sensitivity.MEDIUM:
        return lower
    index = min(_DEGREE_ORDER.index(lower) + 1, len(_DEGREE_ORDER) - 1)
    return _DEGREE_ORDER[index]


ZIGZAG_VERSION = 1  # bump when a change can change the pivots; stored states then rebuild


@dataclass(frozen=True, slots=True)
class LevelKey:
    """What a level's pivots were computed with. A change forces a rebuild."""

    threshold: str
    scale: PriceScale
    atr_period: int
    version: int


@dataclass(frozen=True, slots=True)
class LevelSpec:
    timeframe: Timeframe
    sensitivity: Sensitivity
    threshold: Threshold
    degree: Degree
    # The degree's price scale. It decides how ATR is measured; percent thresholds are the same
    # on both scales. Lengths and ratios measured later from the pivots use it too.
    scale: PriceScale
    atr_period: int

    @property
    def measure(self) -> Measure:
        if self.threshold.mode is ThresholdMode.PERCENT:
            return Measure.RATIO
        return Measure.LOG if self.scale == "log" else Measure.DIFF

    @property
    def key(self) -> LevelKey:
        return LevelKey(self.threshold.text, self.scale, self.atr_period, ZIGZAG_VERSION)


def level_specs(tf: Timeframe, settings: AnalysisSettings) -> tuple[LevelSpec, ...]:
    """Coarse, medium, fine for tf. Thresholds come from settings.swings.sensitivity[tf], the
    scale from settings.waves.price_scale.get(degree, "linear"), and atr_period from
    settings.swings.atr_period. Returns () when tf has no entry (1m)."""
    texts = settings.swings.sensitivity.get(tf)
    if texts is None:
        return ()
    specs = []
    for sensitivity, text in zip(Sensitivity, texts, strict=True):
        degree = degree_for(tf, sensitivity)
        scale = settings.waves.price_scale.get(degree, "linear")
        specs.append(
            LevelSpec(
                tf, sensitivity, parse_threshold(text), degree, scale, settings.swings.atr_period
            )
        )
    return tuple(specs)
