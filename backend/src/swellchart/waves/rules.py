"""Hard rules for impulse, zigzag and flat (spec: Hard rules).

Every rule is written once, for an upward pattern, over `Geometry`'s oriented scale values y_i
(P_i) and lengths L_i. The last wave may be unfinished: a rule that needs a level the wave must
not cross fails at once (the extreme only moves further); one that needs a level it must still
reach is PENDING.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from swellchart.domain import Pattern
from swellchart.settings import WaveSettings
from swellchart.waves.measure import Geometry
from swellchart.waves.model import FlatVariant, WaveCount
from swellchart.waves.subwaves import (
    FLAT_MAX_B_RETRACEMENT,
    RULE_RTOL,
    SubwaveCheck,
    SubwaveChecker,
    SubwaveStatus,
)

# Top of the regular flat's B band: above it a flat is expanded.
FLAT_REGULAR_B_MAX = 1.05

__all__ = [
    "FLAT_MAX_B_RETRACEMENT",
    "FLAT_REGULAR_B_MAX",
    "PATTERN_RULES",
    "RULE_RTOL",
    "RuleResult",
    "RuleStatus",
    "Validation",
    "WaveRule",
    "flat_variant",
    "validate",
]


class RuleStatus(StrEnum):
    PASS = "pass"  # noqa: S105 (a rule status, not a password): holds as of now
    FAIL = "fail"  # broken; permanent (the count is rejected)
    PENDING = "pending"  # the unfinished last wave has not yet reached a level it must reach


class WaveRule(StrEnum):
    SHAPE = "shape"
    IMPULSE_W2_START = "impulse_w2_start"
    IMPULSE_W3_BEYOND_W1 = "impulse_w3_beyond_w1"
    IMPULSE_W4_OVERLAP = "impulse_w4_overlap"
    IMPULSE_W3_NOT_SHORTEST = "impulse_w3_not_shortest"
    IMPULSE_TRUNCATION = "impulse_truncation"
    ZIGZAG_B_RETRACE = "zigzag_b_retrace"
    ZIGZAG_C_BEYOND_A = "zigzag_c_beyond_a"
    FLAT_B_MIN = "flat_b_min"
    FLAT_B_MAX = "flat_b_max"
    SUBWAVES = "subwaves"


@dataclass(frozen=True, slots=True)
class RuleResult:
    rule: WaveRule
    status: RuleStatus
    detail: str  # plain words
    # Raw price: the level the last wave must not cross (a limit) or must pass (a target). For #20.
    boundary: float | None = None


@dataclass(frozen=True, slots=True)
class Validation:
    results: tuple[RuleResult, ...]
    subwaves: tuple[SubwaveCheck | None, ...]  # per wave 1..k; None for the unfinished wave
    flat_variant: FlatVariant | None
    truncated: bool  # impulse with P5 below P3 (complete wave 5)

    @property
    def accepted(self) -> bool:
        return not self.failures

    @property
    def failures(self) -> tuple[RuleResult, ...]:
        return tuple(r for r in self.results if r.status is RuleStatus.FAIL)

    @property
    def pending(self) -> tuple[RuleResult, ...]:
        return tuple(r for r in self.results if r.status is RuleStatus.PENDING)


PriceRules = Callable[[WaveCount, Geometry, WaveSettings], list[RuleResult]]


def _result(
    rule: WaveRule, status: RuleStatus, detail: str, boundary: float | None = None
) -> RuleResult:
    return RuleResult(rule, status, detail, boundary)


def _ok(passed: bool) -> RuleStatus:
    return RuleStatus.PASS if passed else RuleStatus.FAIL


def _unfinished(count: WaveCount, wave: int) -> bool:
    return count.last_in_progress and wave == count.waves


def _shape(count: WaveCount, g: Geometry) -> RuleResult:
    failed: list[str] = []
    pending: list[str] = []
    for i, label in enumerate(count.labels, start=1):
        moved = g.y[i] > g.y[i - 1] if i % 2 == 1 else g.y[i] < g.y[i - 1]
        if moved:
            continue
        (pending if _unfinished(count, i) else failed).append(f"wave {label}")
    if failed:
        return _result(
            WaveRule.SHAPE, RuleStatus.FAIL, f"{', '.join(failed)} does not move its way"
        )
    if pending:
        return _result(
            WaveRule.SHAPE,
            RuleStatus.PENDING,
            f"{', '.join(pending)} has not moved its way yet",
        )
    return _result(WaveRule.SHAPE, RuleStatus.PASS, "every wave moves its way")


def _impulse_rules(count: WaveCount, g: Geometry, settings: WaveSettings) -> list[RuleResult]:
    y, k = g.y, count.waves
    out: list[RuleResult] = []
    if k >= 2:
        out.append(
            _result(
                WaveRule.IMPULSE_W2_START,
                _ok(y[2] > y[0]),
                "wave 2 stays above the start of wave 1"
                if y[2] > y[0]
                else "wave 2 below the start of wave 1",
                count.points[0].price,
            )
        )
    if k >= 3:
        reached = y[3] > y[1]
        status = RuleStatus.PASS if reached else _fail_or_pending(count, 3)
        out.append(
            _result(
                WaveRule.IMPULSE_W3_BEYOND_W1,
                status,
                "wave 3 goes beyond the end of wave 1"
                if reached
                else "wave 3 does not go beyond the end of wave 1",
                count.points[1].price,
            )
        )
    if k >= 4:
        out.append(
            _result(
                WaveRule.IMPULSE_W4_OVERLAP,
                _ok(y[4] > y[1]),
                "wave 4 stays above the end of wave 1" if y[4] > y[1] else "wave 4 overlaps wave 1",
                count.points[1].price,
            )
        )
    if k == 5:
        l1, l3, l5 = y[1] - y[0], y[3] - y[2], y[5] - y[4]
        shortest = l3 < l1 and l3 < l5
        out.append(
            _result(
                WaveRule.IMPULSE_W3_NOT_SHORTEST,
                _ok(not shortest),
                "wave 3 is the shortest of waves 1, 3 and 5"
                if shortest
                else "wave 3 is not the shortest of waves 1, 3 and 5",
                g.price(y[4] + l3) if l3 < l1 else None,
            )
        )
    return out


def _fail_or_pending(count: WaveCount, wave: int) -> RuleStatus:
    return RuleStatus.PENDING if _unfinished(count, wave) else RuleStatus.FAIL


def _zigzag_rules(count: WaveCount, g: Geometry, settings: WaveSettings) -> list[RuleResult]:
    y, k = g.y, count.waves
    out: list[RuleResult] = []
    if k >= 2:
        out.append(
            _result(
                WaveRule.ZIGZAG_B_RETRACE,
                _ok(y[2] > y[0]),
                "wave B stays under 100% of wave A"
                if y[2] > y[0]
                else "wave B retraces all of wave A",
                count.points[0].price,
            )
        )
    if k == 3:
        reached = y[3] > y[1]
        out.append(
            _result(
                WaveRule.ZIGZAG_C_BEYOND_A,
                RuleStatus.PASS if reached else _fail_or_pending(count, 3),
                "wave C goes beyond the end of wave A"
                if reached
                else "wave C does not go beyond the end of wave A",
                count.points[1].price,
            )
        )
    return out


def _flat_rules(count: WaveCount, g: Geometry, settings: WaveSettings) -> list[RuleResult]:
    y, k = g.y, count.waves
    out: list[RuleResult] = []
    if k >= 2:
        min_b = settings.flat_min_b_retracement
        l1, l2 = y[1] - y[0], y[1] - y[2]
        enough = l2 >= min_b * l1 * (1 - RULE_RTOL)
        out.append(
            _result(
                WaveRule.FLAT_B_MIN,
                RuleStatus.PASS if enough else _fail_or_pending(count, 2),
                f"wave B retraces at least {min_b:.1%} of wave A"
                if enough
                else f"wave B retraces less than {min_b:.1%} of wave A",
                g.price(y[1] - min_b * l1),
            )
        )
        within = l2 <= FLAT_MAX_B_RETRACEMENT * l1 * (1 + RULE_RTOL)
        out.append(
            _result(
                WaveRule.FLAT_B_MAX,
                _ok(within),
                f"wave B retraces at most {FLAT_MAX_B_RETRACEMENT:.1%} of wave A"
                if within
                else f"wave B retraces more than {FLAT_MAX_B_RETRACEMENT:.1%} of wave A",
                g.price(y[1] - FLAT_MAX_B_RETRACEMENT * l1),
            )
        )
    return out


# Price rules per pattern; #23 adds entries.
PATTERN_RULES: dict[Pattern, PriceRules] = {
    Pattern.IMPULSE: _impulse_rules,
    Pattern.ZIGZAG: _zigzag_rules,
    Pattern.FLAT: _flat_rules,
}


def flat_variant(count: WaveCount, g: Geometry) -> FlatVariant | None:
    """Running: wave C ends short of A's end; expanded: B retraces over 105% of A; else regular.
    None until wave B is complete."""
    k = count.waves
    if count.pattern is not Pattern.FLAT or k < 2 or (k == 2 and count.last_in_progress):
        return None
    y = g.y
    l1, l2 = y[1] - y[0], y[1] - y[2]
    if l1 <= 0:
        return None
    if k == 3 and not count.last_in_progress and y[3] < y[1]:
        return FlatVariant.RUNNING
    if l2 / l1 > FLAT_REGULAR_B_MAX:
        return FlatVariant.EXPANDED
    return FlatVariant.REGULAR


def _truncated(count: WaveCount, g: Geometry) -> bool:
    return (
        count.pattern is Pattern.IMPULSE
        and count.waves == 5
        and not count.last_in_progress
        and g.y[5] < g.y[3]
    )


def _truncation(count: WaveCount, g: Geometry, wave5: SubwaveCheck | None) -> RuleResult:
    y = g.y
    rule = WaveRule.IMPULSE_TRUNCATION
    boundary = count.points[3].price
    if y[5] >= y[3]:
        return _result(rule, RuleStatus.PASS, "wave 5 goes beyond the end of wave 3", boundary)
    if count.last_in_progress:
        return _result(
            rule, RuleStatus.PENDING, "wave 5 has not reached the end of wave 3", boundary
        )
    if wave5 is not None and wave5.status is SubwaveStatus.MATCH:
        return _result(rule, RuleStatus.PASS, "truncated fifth with five subwaves", boundary)
    return _result(rule, RuleStatus.FAIL, "truncated fifth without five subwaves", boundary)


def validate(
    count: WaveCount,
    settings: WaveSettings,
    subwaves: SubwaveChecker | None = None,
    *,
    first_failure: bool = False,
) -> Validation:
    """Run the hard rules. With `first_failure`, stop at the first FAIL (skipping the rest,
    including subwave checks): `accepted` is the same as for the full run."""
    g = Geometry.of(count)
    k = count.waves
    variant = flat_variant(count, g)
    truncated = _truncated(count, g)
    results: list[RuleResult] = [_shape(count, g)]
    checks: list[SubwaveCheck | None] = [None] * k

    def done() -> Validation:
        return Validation(tuple(results), tuple(checks), variant, truncated)

    if first_failure and results[-1].status is RuleStatus.FAIL:
        return done()
    for r in PATTERN_RULES[count.pattern](count, g, settings):
        results.append(r)
        if first_failure and r.status is RuleStatus.FAIL:
            return done()

    checker = subwaves if subwaves is not None else SubwaveChecker.empty(settings)
    mismatched: list[str] = []
    for i in count.complete_waves():
        # Every five but an impulse's wave 3 may be a diagonal (#23's diagonal fits use the flag).
        diagonal_ok = not (count.pattern is Pattern.IMPULSE and i == 3)
        check = checker.check(
            count.points[i - 1],
            count.points[i],
            count.structure(i),
            count.scale,
            diagonal_ok=diagonal_ok,
        )
        checks[i - 1] = check
        if check.status is SubwaveStatus.MISMATCH:
            mismatched.append(f"wave {count.labels[i - 1]}")
    if mismatched:
        results.append(
            _result(
                WaveRule.SUBWAVES,
                RuleStatus.FAIL,
                f"{', '.join(mismatched)} does not subdivide into its structure",
            )
        )
        if first_failure:
            return done()
    else:
        results.append(
            _result(WaveRule.SUBWAVES, RuleStatus.PASS, "subwaves match or are unchecked")
        )

    if count.pattern is Pattern.IMPULSE and k == 5:
        results.append(_truncation(count, g, checks[4]))
    return done()
