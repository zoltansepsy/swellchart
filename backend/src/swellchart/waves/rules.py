"""Hard rules for the seven patterns (spec: Hard rules).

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
from swellchart.waves.model import (
    FlatVariant,
    Structure,
    WaveCount,
    wave_contents,
)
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
    DIAGONAL_W2_START = "diagonal_w2_start"
    DIAGONAL_W3_BEYOND_W1 = "diagonal_w3_beyond_w1"
    DIAGONAL_W3_SHORTER = "diagonal_w3_shorter"
    DIAGONAL_W4_OVERLAP = "diagonal_w4_overlap"
    DIAGONAL_W4_SHORTER = "diagonal_w4_shorter"
    DIAGONAL_CONVERGE = "diagonal_converge"
    DIAGONAL_W5_BEYOND_W3 = "diagonal_w5_beyond_w3"
    DIAGONAL_W5_SHORTER = "diagonal_w5_shorter"
    TRIANGLE_B_MAX = "triangle_b_max"
    TRIANGLE_C_WITHIN_A = "triangle_c_within_a"
    TRIANGLE_D_WITHIN_B = "triangle_d_within_b"
    TRIANGLE_E_WITHIN_C = "triangle_e_within_c"
    TRIANGLE_CONVERGE = "triangle_converge"
    COMBINATION_X_RETRACE = "combination_x_retrace"
    COMBINATION_X2_ABOVE_X = "combination_x2_above_x"
    COMBINATION_OVERLAP = "combination_overlap"
    COMBINATION_NOT_TRIANGLE = "combination_not_triangle"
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
    # A leading diagonal's waves 1, 3 and 5: the variant read (FIVE: 5-3-5-3-5, THREE: 3-3-3-3-3);
    # None for other patterns and while no odd wave is complete.
    diagonal_subwaves: Structure | None = None
    # Finer legs inside the wave in progress; None without one, or while size is not scored.
    open_legs: int | None = None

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


def _diagonal_rules(count: WaveCount, g: Geometry, settings: WaveSettings) -> list[RuleResult]:
    """Contracting diagonal (spec: Hard rules): wave 3 shorter than wave 1, wave 5 shorter than
    wave 3, wave 4 shorter than wave 2, the 1-3 and 2-4 lines converge. Engine choices: wave 4
    overlaps wave 1 (keeps diagonals and impulses disjoint) and wave 5 goes beyond wave 3 (no
    truncated diagonal)."""
    y, t, k = g.y, g.t, count.waves
    pts = count.points
    out: list[RuleResult] = []
    if k >= 2:
        ok = y[2] > y[0]
        out.append(
            _result(
                WaveRule.DIAGONAL_W2_START,
                _ok(ok),
                "wave 2 stays above the start of wave 1"
                if ok
                else "wave 2 below the start of wave 1",
                pts[0].price,
            )
        )
    if k >= 3:
        l1, l3 = y[1] - y[0], y[3] - y[2]
        reached = y[3] > y[1]
        out.append(
            _result(
                WaveRule.DIAGONAL_W3_BEYOND_W1,
                RuleStatus.PASS if reached else _fail_or_pending(count, 3),
                "wave 3 goes beyond the end of wave 1"
                if reached
                else "wave 3 does not go beyond the end of wave 1",
                pts[1].price,
            )
        )
        shorter = l3 < l1
        out.append(
            _result(
                WaveRule.DIAGONAL_W3_SHORTER,
                _ok(shorter),
                "wave 3 is shorter than wave 1" if shorter else "wave 3 is not shorter than wave 1",
                g.price(y[2] + l1),
            )
        )
    if k >= 4:
        l2, l4 = y[1] - y[2], y[3] - y[4]
        overlaps = y[4] <= y[1]
        out.append(
            _result(
                WaveRule.DIAGONAL_W4_OVERLAP,
                RuleStatus.PASS if overlaps else _fail_or_pending(count, 4),
                "wave 4 overlaps wave 1" if overlaps else "wave 4 stays above the end of wave 1",
                pts[1].price,
            )
        )
        shorter = l4 < l2
        out.append(
            _result(
                WaveRule.DIAGONAL_W4_SHORTER,
                _ok(shorter),
                "wave 4 is shorter than wave 2" if shorter else "wave 4 is not shorter than wave 2",
                g.price(y[3] - l2),
            )
        )
        # The upper line (ends of waves 1 and 3) must rise slower than the lower one (waves 2
        # and 4). A growing wave 4 only lowers its slope, so a failure never revives.
        converge = (y[3] - y[1]) / (t[3] - t[1]) < (y[4] - y[2]) / (t[4] - t[2])
        out.append(
            _result(
                WaveRule.DIAGONAL_CONVERGE,
                _ok(converge),
                "the 1-3 and 2-4 lines converge"
                if converge
                else "the 1-3 and 2-4 lines do not converge",
            )
        )
    if k == 5:
        l3, l5 = y[3] - y[2], y[5] - y[4]
        beyond = y[5] > y[3]
        out.append(
            _result(
                WaveRule.DIAGONAL_W5_BEYOND_W3,
                RuleStatus.PASS if beyond else _fail_or_pending(count, 5),
                "wave 5 goes beyond the end of wave 3"
                if beyond
                else "wave 5 does not go beyond the end of wave 3",
                pts[3].price,
            )
        )
        shorter = l5 < l3
        out.append(
            _result(
                WaveRule.DIAGONAL_W5_SHORTER,
                _ok(shorter),
                "wave 5 is shorter than wave 3" if shorter else "wave 5 is not shorter than wave 3",
                g.price(y[4] + l3),
            )
        )
    return out


def _triangle_rules(count: WaveCount, g: Geometry, settings: WaveSettings) -> list[RuleResult]:
    """Contracting triangle (spec: Hard rules): C does not pass A's end, D does not pass B's end,
    E does not pass C's end (ties allowed), and the lines converge. B is held to the flat's
    138.2% (an engine choice: running triangles are allowed)."""
    y, k = g.y, count.waves
    pts = count.points
    out: list[RuleResult] = []
    if k >= 2:
        l1, l2 = y[1] - y[0], y[1] - y[2]
        within = l2 <= FLAT_MAX_B_RETRACEMENT * l1 * (1 + RULE_RTOL)
        out.append(
            _result(
                WaveRule.TRIANGLE_B_MAX,
                _ok(within),
                f"wave B retraces at most {FLAT_MAX_B_RETRACEMENT:.1%} of wave A"
                if within
                else f"wave B retraces more than {FLAT_MAX_B_RETRACEMENT:.1%} of wave A",
                g.price(y[1] - FLAT_MAX_B_RETRACEMENT * l1),
            )
        )
    if k >= 3:
        ok = y[3] <= y[1]
        out.append(
            _result(
                WaveRule.TRIANGLE_C_WITHIN_A,
                _ok(ok),
                "wave C stays within the end of wave A"
                if ok
                else "wave C passes the end of wave A",
                pts[1].price,
            )
        )
    if k >= 4:
        ok = y[4] >= y[2]
        out.append(
            _result(
                WaveRule.TRIANGLE_D_WITHIN_B,
                _ok(ok),
                "wave D stays within the end of wave B"
                if ok
                else "wave D passes the end of wave B",
                pts[2].price,
            )
        )
        # With C and D inside A and B the lines only fail to converge when both are flat; written
        # monotone, so a growing unfinished extreme never revives a failure.
        converge = not (y[3] >= y[1] and y[4] <= y[2])
        out.append(
            _result(
                WaveRule.TRIANGLE_CONVERGE,
                _ok(converge),
                "the A-C and B-D lines converge" if converge else "the A-C and B-D lines are flat",
            )
        )
    if k == 5:
        ok = y[5] <= y[3]
        out.append(
            _result(
                WaveRule.TRIANGLE_E_WITHIN_C,
                _ok(ok),
                "wave E stays within the end of wave C"
                if ok
                else "wave E passes the end of wave C",
                pts[3].price,
            )
        )
    return out


def _combination_rules(count: WaveCount, g: Geometry, settings: WaveSettings) -> list[RuleResult]:
    """Combination (W-X-Y(-X-Z)). The spec gives no hard rule: engine choices. X does not retrace
    all of W; the second X stays above the first; a triple three overlaps (sideways, disjoint from
    impulses) and is not a contracting triangle (disjoint from triangles)."""
    y, k = g.y, count.waves
    pts = count.points
    out: list[RuleResult] = []
    if k >= 2:
        ok = y[2] > y[0]
        out.append(
            _result(
                WaveRule.COMBINATION_X_RETRACE,
                _ok(ok),
                "wave X stays above the start of wave W" if ok else "wave X retraces all of wave W",
                pts[0].price,
            )
        )
    if k >= 4:
        ok = y[4] > y[2]
        out.append(
            _result(
                WaveRule.COMBINATION_X2_ABOVE_X,
                _ok(ok),
                "the second X stays above the first X"
                if ok
                else "the second X goes below the first X",
                pts[2].price,
            )
        )
        overlaps = y[4] <= y[1]
        out.append(
            _result(
                WaveRule.COMBINATION_OVERLAP,
                RuleStatus.PASS if overlaps else _fail_or_pending(count, 4),
                "the second X overlaps wave W" if overlaps else "the second X stays above wave W",
                pts[1].price,
            )
        )
    if k == 5:
        beyond = y[3] > y[1] or y[5] > y[3]
        out.append(
            _result(
                WaveRule.COMBINATION_NOT_TRIANGLE,
                RuleStatus.PASS if beyond else _fail_or_pending(count, 5),
                "Y goes beyond W or Z beyond Y"
                if beyond
                else "five legs inside each other read as a triangle",
                pts[3].price,
            )
        )
    return out


# Price rules per pattern.
PATTERN_RULES: dict[Pattern, PriceRules] = {
    Pattern.IMPULSE: _impulse_rules,
    Pattern.ZIGZAG: _zigzag_rules,
    Pattern.FLAT: _flat_rules,
    Pattern.LEADING_DIAGONAL: _diagonal_rules,
    Pattern.ENDING_DIAGONAL: _diagonal_rules,
    Pattern.CONTRACTING_TRIANGLE: _triangle_rules,
    Pattern.COMBINATION: _combination_rules,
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


_DIAGONALS = frozenset({Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL})


def _diagonal_variant(
    count: WaveCount, checker: SubwaveChecker
) -> tuple[dict[Structure, dict[int, SubwaveCheck]], Structure | None]:
    """A leading diagonal's waves 1, 3 and 5 are all fives (5-3-5-3-5) or all threes (3-3-3-3-3):
    check the complete odd waves both ways and keep the feasible variant (no mismatch) with the
    most matches, ties to the fives. With neither feasible the fives stand, so the mismatch
    fails the count."""
    odd = [i for i in count.complete_waves() if i % 2 == 1]
    if not odd:
        return {}, None
    by_variant: dict[Structure, dict[int, SubwaveCheck]] = {}
    for structure in (Structure.FIVE, Structure.THREE):
        by_variant[structure] = {
            i: checker.check(count.points[i - 1], count.points[i], structure, count.scale)
            for i in odd
        }

    def feasible(checks: dict[int, SubwaveCheck]) -> bool:
        return all(c.status is not SubwaveStatus.MISMATCH for c in checks.values())

    def matches(checks: dict[int, SubwaveCheck]) -> int:
        return sum(c.status is SubwaveStatus.MATCH for c in checks.values())

    five, three = by_variant[Structure.FIVE], by_variant[Structure.THREE]
    chosen = Structure.FIVE
    if feasible(three) and (not feasible(five) or matches(three) > matches(five)):
        chosen = Structure.THREE
    return by_variant, chosen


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
    diagonal_subwaves: Structure | None = None
    open_legs: int | None = None

    def done() -> Validation:
        return Validation(
            tuple(results), tuple(checks), variant, truncated, diagonal_subwaves, open_legs
        )

    if first_failure and results[-1].status is RuleStatus.FAIL:
        return done()
    for r in PATTERN_RULES[count.pattern](count, g, settings):
        results.append(r)
        if first_failure and r.status is RuleStatus.FAIL:
            return done()

    checker = subwaves if subwaves is not None else SubwaveChecker.empty(settings)
    mismatched: list[str] = []
    variant_checks: dict[Structure, dict[int, SubwaveCheck]] = {}
    if count.pattern is Pattern.LEADING_DIAGONAL:
        variant_checks, diagonal_subwaves = _diagonal_variant(count, checker)
    for i in count.complete_waves():
        if i in variant_checks.get(diagonal_subwaves or Structure.FIVE, {}):
            check = variant_checks[diagonal_subwaves or Structure.FIVE][i]
        else:
            # What this wave may hold decides which fits the checker may use; the settings only
            # switch the fits on or off inside it.
            contents = wave_contents(count.pattern, i, last=(i == count.waves))
            check = checker.check(
                count.points[i - 1],
                count.points[i],
                count.structure(i),
                count.scale,
                diagonal_ok=bool(contents & _DIAGONALS),
                triangle_ok=Pattern.CONTRACTING_TRIANGLE in contents,
                combination_ok=Pattern.COMBINATION in contents,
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
    if count.last_in_progress and settings.oversized_wave_penalty > 0:
        open_legs = checker.legs(count.points[-2], count.points[-1])
    return done()
