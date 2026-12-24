"""The score of a count: weighted mean of the guideline scores minus penalties (spec: Hard rules
and Guideline scores)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from swellchart.domain import Guideline
from swellchart.settings import WaveSettings
from swellchart.waves.guidelines import BarContext, guideline_scores
from swellchart.waves.measure import Geometry
from swellchart.waves.model import FlatVariant, WaveCount
from swellchart.waves.rules import Validation, validate
from swellchart.waves.subwaves import SubwaveChecker, SubwaveStatus

# The score of no evidence: the prior the weighted mean is shrunk toward.
NEUTRAL_SCORE = 0.5
# Finer legs in a count's largest wave: a correct count's waves hold up to about 23 (measured on the
# acceptance rigs); from 55 on the count is at least one degree too large for its timeframe.
OVERSIZED_FROM = 25
OVERSIZED_FULL = 55


class Penalty(StrEnum):
    RUNNING_FLAT = "running_flat"
    UNRESOLVED_SUBWAVES = "unresolved_subwaves"
    OVERSIZED_WAVE = "oversized_wave"


@dataclass(frozen=True, slots=True)
class Score:
    value: float  # mean - sum(penalties); may be negative, not clamped
    mean: float  # weighted mean of the guidelines and the neutral prior
    breakdown: dict[Guideline, float]  # available guidelines, each in [0, 1], in enum order
    penalties: dict[Penalty, float]  # applied penalties, each > 0


_GUIDELINES = tuple(Guideline)  # iterating the enum itself is slow, and this is per count


@dataclass(frozen=True, slots=True)
class Evaluation:
    count: WaveCount
    validation: Validation
    score: Score | None  # None when rejected


def oversized(validation: Validation) -> float:
    """0..1: how far the largest wave, the one in progress included, is too big for its degree."""
    legs = [c.legs for c in validation.subwaves if c is not None]
    if validation.open_legs is not None:
        legs.append(validation.open_legs)
    most = max(legs, default=1)
    if most <= OVERSIZED_FROM:
        return 0.0
    return min(1.0, math.log(most / OVERSIZED_FROM) / math.log(OVERSIZED_FULL / OVERSIZED_FROM))


def score(
    count: WaveCount,
    validation: Validation,
    settings: WaveSettings,
    bars: BarContext | None = None,
    *,
    extra: Mapping[Guideline, float] | None = None,
) -> Score:
    """`extra` adds guidelines computed elsewhere (#22's parent fit and gap confluence)."""
    breakdown = guideline_scores(count, Geometry.of(count), validation, settings, bars)
    for key, value in (extra or {}).items():
        _check_unit(key, value)
        breakdown[key] = value
    penalties: dict[Penalty, float] = {}
    if validation.flat_variant is FlatVariant.RUNNING and settings.running_flat_penalty > 0:
        penalties[Penalty.RUNNING_FLAT] = settings.running_flat_penalty
    complete = list(count.complete_waves())
    if complete and settings.unresolved_subwave_penalty > 0:
        unresolved = sum(
            1
            for w in complete
            if (c := validation.subwaves[w - 1]) is not None
            and c.status is SubwaveStatus.UNRESOLVED
        )
        if unresolved:
            penalties[Penalty.UNRESOLVED_SUBWAVES] = (
                settings.unresolved_subwave_penalty * unresolved / len(complete)
            )
    if settings.oversized_wave_penalty > 0 and (excess := oversized(validation)) > 0:
        penalties[Penalty.OVERSIZED_WAVE] = settings.oversized_wave_penalty * excess
    return combine(breakdown, penalties, settings)


def _check_unit(key: Guideline, value: float) -> None:
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"guideline {key.value} must score between 0 and 1, got {value}")


def combine(
    breakdown: Mapping[Guideline, float],
    penalties: Mapping[Penalty, float],
    settings: WaveSettings,
) -> Score:
    """The weighted mean of the guideline scores (enum order), shrunk toward the neutral prior,
    minus the penalties."""
    ordered = {gl: breakdown[gl] for gl in _GUIDELINES if gl in breakdown}
    total = weighted = 0.0
    for gl, s in ordered.items():
        w = settings.guideline_weights.get(gl, 1.0)
        total += w
        weighted += w * s
    # Shrink toward a neutral 0.5: few complete waves means little evidence either way.
    w0 = settings.score_prior_weight
    mean = (weighted + w0 * NEUTRAL_SCORE) / (total + w0) if total + w0 > 0 else NEUTRAL_SCORE
    kept = dict(penalties)
    return Score(mean - sum(kept.values()), mean, ordered, kept)


def with_extra(base: Score, extra: Mapping[Guideline, float], settings: WaveSettings) -> Score:
    """`base` with more guidelines (#22's parent fit and gap confluence) scored in."""
    for key, value in extra.items():
        _check_unit(key, value)
    return combine({**base.breakdown, **extra}, base.penalties, settings)


def evaluate(
    count: WaveCount,
    settings: WaveSettings,
    *,
    subwaves: SubwaveChecker | None = None,
    bars: BarContext | None = None,
    as_of: datetime | None = None,
) -> Evaluation:
    """Validate a count and score it when accepted. With `as_of`, the count's points, the finer
    pivots and the bars must all be known at that time (no look-ahead)."""
    if as_of is not None:
        count.check_as_of(as_of)
        if subwaves is not None and subwaves.as_of != as_of:
            raise ValueError("the subwave checker was built for a different as_of")
        if bars is not None and bars.as_of != as_of:
            raise ValueError("the bars were cut at a different as_of")
    validation = validate(count, settings, subwaves)
    result = score(count, validation, settings, bars) if validation.accepted else None
    return Evaluation(count, validation, result)
