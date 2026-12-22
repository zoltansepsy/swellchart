"""Elliott Wave engine (spec: Elliott Wave engine; milestones M4 and M5).

Pattern grammar, hard rules, guideline scores, beam search, scenario lifecycle, multi-timeframe
nesting, plus targets, invalidation and confluence.

#19: model, hard rules, subwave check, guideline scores, score, synthetic generator: pure
functions. #20: search (`search`), invalidation and targets (`position`), snapshots, lifecycle and
the pipeline step; modules are imported where they are used, not re-exported here. #23: leading
and ending diagonals, contracting triangles and combinations (the grammar in
`model.wave_contents`, their rules, fits, guidelines, targets and `thrust`).
"""

from swellchart.waves.guidelines import BarContext, fib_closeness
from swellchart.waves.measure import Geometry, scale_for
from swellchart.waves.model import (
    ALLOWED_POSITIONS,
    COMPLETE_AT,
    PATTERN_STRUCTURE,
    PATTERN_WAVES,
    FlatVariant,
    PivotLike,
    Point,
    Structure,
    WaveCount,
    wave_contents,
)
from swellchart.waves.rules import RuleResult, RuleStatus, Validation, WaveRule, validate
from swellchart.waves.scoring import Evaluation, Penalty, Score, evaluate, score
from swellchart.waves.subwaves import SubwaveCheck, SubwaveChecker, SubwaveStatus
from swellchart.waves.synthetic import (
    CombinationShape,
    DiagonalShape,
    FlatShape,
    ImpulseShape,
    SyntheticSpec,
    TriangleShape,
    ZigzagShape,
    generate,
)
from swellchart.waves.thrust import TriangleThrust, triangle_thrust

__all__ = [
    "ALLOWED_POSITIONS",
    "COMPLETE_AT",
    "PATTERN_STRUCTURE",
    "PATTERN_WAVES",
    "BarContext",
    "CombinationShape",
    "DiagonalShape",
    "Evaluation",
    "FlatShape",
    "FlatVariant",
    "Geometry",
    "ImpulseShape",
    "Penalty",
    "PivotLike",
    "Point",
    "RuleResult",
    "RuleStatus",
    "Score",
    "Structure",
    "SubwaveCheck",
    "SubwaveChecker",
    "SubwaveStatus",
    "SyntheticSpec",
    "TriangleShape",
    "TriangleThrust",
    "Validation",
    "WaveCount",
    "WaveRule",
    "ZigzagShape",
    "evaluate",
    "fib_closeness",
    "generate",
    "scale_for",
    "score",
    "triangle_thrust",
    "validate",
    "wave_contents",
]
