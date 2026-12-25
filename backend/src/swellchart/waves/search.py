"""The wave search: anchors, a time-ordered beam walk over the swing pivots, finalization at
`as_of`, duplicate merging, ranking and relative confidence (spec: Elliott Wave engine › Search).

Pure functions over pivots and bars. Two proposal levels per timeframe: the coarse pivots propose
counts at the timeframe's higher degree (subwaves checked on the medium pivots), the medium pivots
at its lower degree (subwaves on the fine pivots). Nothing here reads a clock but the injected one.
"""

from __future__ import annotations

import hashlib
import logging
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import cast

import polars as pl

from swellchart.data.frame import Instrument
from swellchart.data.step import BarData
from swellchart.data.timeframes import DURATION
from swellchart.domain import Degree, Direction, Pattern, PivotKind, Sensitivity, Timeframe
from swellchart.settings import PriceScale, WaveSettings
from swellchart.swings.model import Pivot
from swellchart.swings.step import SwingResult
from swellchart.waves.guidelines import BarContext
from swellchart.waves.model import (
    COMPLETE_AT,
    PATTERN_STRUCTURE,
    PATTERN_WAVES,
    PivotLike,
    Structure,
    WaveCount,
    wave_contents,
)
from swellchart.waves.position import (
    Level,
    Zone,
    crossed,
    hard_level,
    soft_crossed,
    soft_level,
    subwave_position,
)
from swellchart.waves.progress import (
    Correction,
    Inner,
    Reaction,
    reaction,
    reaction_over,
    read_correction,
    read_inner,
    wave_ended,
)
from swellchart.waves.refs import GapRef
from swellchart.waves.rules import validate
from swellchart.waves.scoring import Evaluation, Score, evaluate, score
from swellchart.waves.subwaves import SubwaveChecker
from swellchart.waves.thrust import TriangleThrust, thrust_of, triangle_thrust

log = logging.getLogger(__name__)

# The levels that propose counts, and the finer level that checks each one's subwaves.
PROPOSERS: tuple[tuple[Sensitivity, Sensitivity], ...] = (
    (Sensitivity.COARSE, Sensitivity.MEDIUM),
    (Sensitivity.MEDIUM, Sensitivity.FINE),
)
PATTERN_ORDER: dict[Pattern, int] = {
    Pattern.IMPULSE: 0,
    Pattern.ZIGZAG: 1,
    Pattern.FLAT: 2,
    Pattern.LEADING_DIAGONAL: 3,
    Pattern.ENDING_DIAGONAL: 4,
    Pattern.CONTRACTING_TRIANGLE: 5,
    Pattern.COMBINATION: 6,
}
# Scores closer than this are equal (float noise, not a difference in the count).
SCORE_DIGITS = 9
# Past the budget's soft point each new family keeps this share (1/n) of the narrowed beam.
RESERVED_SHARE = 10
# Beam families (#23): each keeps its own best partial counts until the budget's soft point, so a
# crowd of impulses, zigzags and flats cannot push out the rarer patterns.
FAMILY: dict[Pattern, int] = {
    Pattern.IMPULSE: 0,
    Pattern.ZIGZAG: 0,
    Pattern.FLAT: 0,
    Pattern.LEADING_DIAGONAL: 1,
    Pattern.ENDING_DIAGONAL: 1,
    Pattern.CONTRACTING_TRIANGLE: 2,
    Pattern.COMBINATION: 3,
}
# Finished counts, while they are kept until their correction is over (#104): motive and
# corrective ones each have their own places, so neither crowds the other out.
COMPLETE_MOTIVE = -1
COMPLETE_CORRECTIVE = -2
SENSITIVITY_ORDER: dict[Sensitivity, int] = {s: i for i, s in enumerate(Sensitivity)}


@dataclass(frozen=True, slots=True)
class LevelInput:
    sensitivity: Sensitivity
    degree: Degree
    scale: PriceScale
    pivots: tuple[Pivot, ...]  # confirmed by as_of, oldest first
    provisional: Pivot | None


@dataclass(frozen=True, slots=True)
class SearchInput:
    instrument: Instrument
    timeframe: Timeframe
    as_of: datetime
    levels: dict[Sensitivity, LevelInput]
    bars: pl.DataFrame  # closed by as_of

    @classmethod
    def of(cls, swings: SwingResult, data: BarData, as_of: datetime) -> SearchInput:
        levels = {
            s: LevelInput(s, lv.spec.degree, lv.spec.scale, lv.pivots, lv.provisional)
            for s, lv in swings.levels.items()
        }
        return cls(swings.instrument, swings.timeframe, as_of, levels, data.bars)


@dataclass(frozen=True, slots=True)
class Partial:
    """A beam entry: a pattern started at an anchor, walked to the last pivot fed."""

    pattern: Pattern
    direction: Direction
    points: tuple[Pivot, ...]  # P0 (the anchor) .. Pj: the ends of the closed waves
    extreme: Pivot | None  # the in-progress wave's extreme so far; None after seeding / complete
    complete: bool  # every wave closed: points has waves+1 entries
    closed_by: Pivot | None  # the against pivot that closed the last wave of a complete entry
    score: float  # partial score (no bars), for ranking the beam

    def count_points(self) -> tuple[Pivot, ...]:
        return self.points if self.extreme is None else (*self.points, self.extreme)


@dataclass(frozen=True, slots=True)
class LevelState:
    sensitivity: Sensitivity
    anchors: tuple[datetime, ...]  # ts of the anchor pivots seeded at this level
    frontier: datetime | None  # ts of the last confirmed pivot fed
    history_hash: str
    beam: tuple[Partial, ...]


@dataclass(frozen=True, slots=True)
class Candidate:
    sensitivity: Sensitivity
    degree: Degree
    count: WaveCount
    evaluation: Evaluation
    score: float  # evaluation.score.value minus the soft penalty when crossed
    soft: Level | None
    soft_crossed: bool
    subwave: tuple[int, int] | None
    # Set by the nesting hook (#22): the parent's id, the clustered target zones (None: the
    # single-timeframe zones of `position.target_zones`) and the open gaps beyond the invalidation.
    parent_id: str | None = None
    targets: tuple[Zone, ...] | None = None
    gaps_beyond: tuple[GapRef, ...] = ()
    # The triangle thrust data (#23): of a complete or running triangle, or of the triangle the
    # wave in progress follows. Not stored; #25 builds the setup on it.
    thrust: TriangleThrust | None = None
    # Set with `move_on_retrace` on (#104): what follows a finished motive pattern, what an
    # impulse's wave 2 or 4 in progress holds, and a wave taken back too far that no finished
    # reading replaces.
    correction: Correction | None = None
    inner: Inner | None = None
    overrun: bool = False

    @property
    def penalised(self) -> bool:
        """The soft invalidation penalty applies (once, whatever the reason)."""
        return self.soft_crossed or self.overrun


@dataclass(frozen=True, slots=True)
class SearchOutput:
    candidates: tuple[Candidate, ...]  # merged, ranked, at most stored_per_timeframe
    confidences: tuple[float, ...]  # softmax, same order
    levels: dict[Sensitivity, LevelState]
    timed_out: bool


# Anchors --------------------------------------------------------------------------------------


def _suffix_extremes(pivots: Sequence[Pivot]) -> list[tuple[float, Pivot]]:
    """(significance, pivot) of the pivots no later pivot goes beyond: a low with nothing lower
    after it, a high with nothing higher. Significance is the log ratio to the farthest later
    price (0 for the last pivot)."""
    out: list[tuple[float, Pivot]] = []
    later_min = math.inf
    later_max = -math.inf
    for p in reversed(pivots):
        if p.kind is PivotKind.LOW:
            if p.price <= later_min:
                sig = math.log(later_max / p.price) if later_max > 0 else 0.0
                out.append((sig, p))
        elif p.price >= later_max:
            sig = math.log(p.price / later_min) if later_min < math.inf else 0.0
            out.append((sig, p))
        later_min = min(later_min, p.price)
        later_max = max(later_max, p.price)
    return out


def select_anchors(
    levels: Mapping[Sensitivity, LevelInput], max_anchors: int
) -> dict[Sensitivity, tuple[Pivot, ...]]:
    """At most `max_anchors` start pivots across both proposal levels: suffix extremes ranked by
    significance (spec: Search step 1). Each level gets those that are among its own pivots."""
    pool: dict[tuple[datetime, PivotKind], tuple[float, Pivot]] = {}
    for sens, _ in PROPOSERS:
        level = levels.get(sens)
        if level is None:
            continue
        for sig, p in _suffix_extremes(level.pivots):
            key = (p.ts, p.kind)
            if key not in pool or pool[key][0] < sig:
                pool[key] = (sig, p)
    ranked = sorted(pool.items(), key=lambda kv: (-kv[1][0], kv[0][0], kv[0][1].value))
    chosen = {key for key, _ in ranked[:max_anchors]}
    out: dict[Sensitivity, tuple[Pivot, ...]] = {}
    for sens, _ in PROPOSERS:
        level = levels.get(sens)
        if level is None:
            continue
        out[sens] = tuple(p for p in level.pivots if (p.ts, p.kind) in chosen)
    return out


def history_hash(
    level: LevelInput,
    checker: LevelInput | None,
    start: datetime | None,
    end: datetime | None,
) -> str:
    """Hash of the confirmed pivots (of the proposing and the checking level) with start <= ts <=
    end: a revision or rebuild of the swings changes it."""
    h = hashlib.sha256()
    for lv in (level, checker):
        if lv is None:
            continue
        for p in lv.pivots:
            if (start is not None and p.ts < start) or (end is not None and p.ts > end):
                continue
            conf = p.confirmed_at.isoformat() if p.confirmed_at is not None else ""
            h.update(
                f"{lv.sensitivity.value}|{p.ts.isoformat()}|{p.price!r}|{p.kind.value}|{conf}\n".encode()
            )
    return h.hexdigest()[:32]


# The walk -------------------------------------------------------------------------------------


def _beyond(a: Pivot, b: Pivot, direction: Direction) -> bool:
    return a.price > b.price if direction is Direction.UP else a.price < b.price


def _make_count(
    pattern: Pattern,
    direction: Direction,
    points: Sequence[Pivot],
    scale: PriceScale,
    in_progress: bool,
) -> WaveCount | None:
    try:
        return WaveCount(pattern, direction, tuple(points), scale, in_progress)
    except ValueError:
        return None


@dataclass(slots=True)
class _Walk:
    """What one level's walk needs: rules, scale and the subwave checker."""

    settings: WaveSettings
    scale: PriceScale
    checker: SubwaveChecker

    def partial(
        self,
        pattern: Pattern,
        direction: Direction,
        points: tuple[Pivot, ...],
        extreme: Pivot | None,
        complete: bool,
        closed_by: Pivot | None,
    ) -> Partial | None:
        """The entry if its count passes the hard rules (checked after every label)."""
        pts = points if extreme is None else (*points, extreme)
        count = _make_count(pattern, direction, pts, self.scale, not complete)
        if count is None:
            return None
        verdict = validate(count, self.settings, self.checker, first_failure=True)
        if not verdict.accepted:
            return None
        value = score(count, verdict, self.settings).value
        return Partial(pattern, direction, points, extreme, complete, closed_by, value)

    def _close(
        self,
        e: Partial,
        end: Pivot,
        p: Pivot,
        k: int,
        out: list[Partial],
        *,
        complete_ok: bool = True,
        continue_ok: bool = True,
    ) -> bool:
        """Close wave k of `e` at `end` (`p` is the against pivot): the complete count when k is
        a count the pattern may end at (closed_by p), the next wave (extreme p) when the pattern
        has one. A combination closing Y emits both. True if anything valid was emitted."""
        closed = (*e.points, end)
        emitted = False
        if complete_ok and k in COMPLETE_AT[e.pattern]:
            done = self.partial(e.pattern, e.direction, closed, None, True, p)
            if done is not None:
                out.append(done)
                emitted = True
        if continue_ok and k < len(PATTERN_WAVES[e.pattern]):
            nxt = self.partial(e.pattern, e.direction, closed, p, False, None)
            if nxt is not None:
                out.append(nxt)
                emitted = True
        return emitted

    def _close_corrective(self, e: Partial, p: Pivot, k: int, out: list[Partial]) -> None:
        """A wave that ends at a triangle's or combination's end: those ends are not the wave's
        extreme (a triangle's E, a sideways Y), so also close it at the checking-level pivots
        after the extreme whose legs fit one. Only when the close at the extreme is valid, so the
        rules still see the wave's real extreme (a triangle's A must not overlap wave 1)."""
        if e.extreme is None:
            return
        contents = wave_contents(e.pattern, k)
        triangle = Pattern.CONTRACTING_TRIANGLE in contents and self.settings.triangles
        combination = Pattern.COMBINATION in contents and self.settings.combinations
        if not (triangle or combination):
            return
        ends = self.checker.corrective_ends(
            e.points[-1],
            e.extreme,
            p.ts,
            self.scale,
            triangle_ok=triangle,
            combination_ok=combination,
        )
        for q, fit in ends:
            if not isinstance(q, Pivot):
                continue
            self._close(
                e,
                q,
                p,
                k,
                out,
                complete_ok=fit in wave_contents(e.pattern, k, last=True),
                continue_ok=fit in wave_contents(e.pattern, k, last=False),
            )

    def step(self, entries: Iterable[Partial], p: Pivot) -> list[Partial]:
        out: list[Partial] = []
        keep_finished = self.settings.move_on_retrace > 0
        for e in entries:
            if e.complete:
                # A complete count lives until the next pivot after the one that closed it; with
                # counts moving on, while price stays between its start and its end.
                if (
                    keep_finished
                    and not _beyond(p, e.points[-1], e.direction)
                    and not _beyond(p, e.points[0], _flip(e.direction))
                ):
                    out.append(e)
                continue
            k = len(e.points)
            count_dir = e.direction if k % 2 == 1 else _flip(e.direction)
            in_direction = (p.kind is PivotKind.HIGH) == (count_dir is Direction.UP)
            if in_direction:
                if e.extreme is None or _beyond(p, e.extreme, count_dir):
                    grown = self.partial(e.pattern, e.direction, e.points, p, False, None)
                    if grown is not None:
                        out.append(grown)
                else:
                    out.append(e)  # an inner pivot of the wave
                continue
            if e.extreme is None:
                continue
            start = e.points[-1]
            # An inner retrace of the wave, while it stays on its side of the wave's start.
            if not _beyond(start, p, count_dir):  # p has not gone past the start against the wave
                out.append(e)
            if self._close(e, e.extreme, p, k, out):
                self._close_corrective(e, p, k, out)
        return out


def _flip(d: Direction) -> Direction:
    return Direction.DOWN if d is Direction.UP else Direction.UP


def _beam_key(e: Partial) -> tuple[object, ...]:
    return (
        -e.score,
        -len(e.points),
        e.points[0].ts,
        PATTERN_ORDER[e.pattern],
        e.direction.value,
        tuple(pt.ts for pt in e.points),
        e.extreme.ts if e.extreme is not None else datetime.min.replace(tzinfo=UTC),
    )


def _family(e: Partial, settings: WaveSettings) -> int:
    if e.complete and settings.move_on_retrace > 0:
        motive = PATTERN_STRUCTURE[e.pattern] is Structure.FIVE
        return COMPLETE_MOTIVE if motive else COMPLETE_CORRECTIVE
    return FAMILY[e.pattern]


def _trim(entries: list[Partial], budget: _Budget, settings: WaveSettings) -> list[Partial]:
    """The beam after a step. Until the budget's soft point every family keeps its own best
    (`beam_width` for impulses, zigzags and flats, `pattern_beam_width` for each other family,
    and, when counts move on, the complete motive and the complete corrective ones).
    Past it they share the one narrowed beam, in which each new family keeps a tenth of the
    places (two of 20; none of the 5 at the hard limit) and impulses, zigzags and flats the
    rest, so the new patterns do not vanish from an overloaded search."""
    by_family: dict[int, list[Partial]] = {}
    for e in entries:
        by_family.setdefault(_family(e, settings), []).append(e)
    if budget.timed_out:
        reserve = budget.width // RESERVED_SHARE
        kept: list[Partial] = []
        for family, group in by_family.items():
            if family != 0:
                kept.extend(_dedupe_sort_trim(group, min(reserve, budget.width - len(kept))))
        kept.extend(_dedupe_sort_trim(by_family.get(0, []), budget.width - len(kept)))
        # Places the first group left free go to the best of the rest.
        spare = [e for family, group in by_family.items() if family != 0 for e in group]
        taken = {id(e) for e in kept}
        kept.extend(
            _dedupe_sort_trim([e for e in spare if id(e) not in taken], budget.width - len(kept))
        )
        return sorted(_dedupe_sort_trim(kept, budget.width), key=_beam_key)
    kept = []
    for family, group in by_family.items():
        width = settings.beam_width if family == 0 else settings.pattern_beam_width
        kept.extend(_dedupe_sort_trim(group, width))
    kept.sort(key=_beam_key)
    return kept


def _dedupe_sort_trim(entries: list[Partial], width: int) -> list[Partial]:
    seen: set[tuple[object, ...]] = set()
    unique: list[Partial] = []
    for e in entries:
        key = (
            e.pattern,
            e.direction,
            tuple(pt.ts for pt in e.points),
            e.extreme.ts if e.extreme is not None else None,
            e.complete,
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(e)
    unique.sort(key=_beam_key)
    return unique[:width]


def _seeds(anchor: Pivot, settings: WaveSettings) -> list[Partial]:
    direction = Direction.UP if anchor.kind is PivotKind.LOW else Direction.DOWN
    patterns = [Pattern.IMPULSE, Pattern.ZIGZAG, Pattern.FLAT]
    if settings.diagonals:
        patterns += [Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL]
    if settings.triangles:
        patterns.append(Pattern.CONTRACTING_TRIANGLE)
    if settings.combinations:
        patterns.append(Pattern.COMBINATION)
    return [Partial(pattern, direction, (anchor,), None, False, None, 0.5) for pattern in patterns]


# The search -----------------------------------------------------------------------------------


# The nesting hook: the pool and a time check in; the pool back and how many candidates were left
# as they were.
Rescore = Callable[[Sequence[Candidate], Callable[[], bool]], tuple[list[Candidate], int]]


def run_search(
    inp: SearchInput,
    settings: WaveSettings,
    previous: Mapping[Sensitivity, LevelState] | None,
    anchors: Mapping[Sensitivity, tuple[Pivot, ...]],
    *,
    clock: Callable[[], float],
    deadline: float,
    rescore: Rescore | None = None,
) -> SearchOutput:
    """Walk both proposal levels (from scratch when `previous` is None, else extending the stored
    beams with the pivots after their frontiers), finalize at as_of, merge, rank, score confidence.

    Once the clock passes `deadline` the beam narrows to `stored_per_timeframe` for the rest of the
    walk, so the result still reaches as_of (the best found with the time given)."""
    state = _Budget.start(settings, clock, deadline)
    bars = BarContext.of(inp.bars, timeframe=inp.timeframe, as_of=inp.as_of)
    levels: dict[Sensitivity, LevelState] = {}
    pool: list[Candidate] = []
    for sens, check_sens in PROPOSERS:
        level = inp.levels.get(sens)
        if level is None:
            continue
        checker_level = inp.levels.get(check_sens)
        checker = SubwaveChecker(
            checker_level.pivots if checker_level is not None else (), settings, as_of=inp.as_of
        )
        walk = _Walk(settings, level.scale, checker)
        mine = anchors.get(sens, ())
        before = previous.get(sens) if previous is not None else None
        label = f"{inp.instrument.key} {inp.timeframe.value} {sens.value}"
        beam, frontier = _walk_level(walk, level, mine, before, state, label)
        end = frontier if frontier is not None else None
        start = mine[0].ts if mine else None
        levels[sens] = LevelState(
            sens,
            tuple(p.ts for p in mine),
            frontier,
            history_hash(level, checker_level, start, end),
            tuple(beam),
        )
        pool.extend(_finalize(inp, settings, level, checker_level, checker, beam, bars, state))
    left = 0
    if rescore is not None:
        # Nesting and confluence (#22), before duplicates are merged; best candidates first,
        # and past the deadline the rest keep the scores they have.
        pool, left = rescore(pool, lambda: clock() > deadline)
    ranked = _rank(
        merge_duplicates(pool, DURATION[inp.timeframe], inp.instrument.tick_size),
        settings.stored_per_timeframe,
        settings.shown_per_timeframe,
    )
    conf = softmax([c.score for c in ranked], settings.confidence_temperature)
    over = clock() - deadline
    if over > 0 or left:
        log.warning(
            "wave search overran its %.1f s budget by %.2f s: %s %s "
            "(%d candidates kept their scores for want of time to rescore them)",
            settings.search_budget_seconds,
            max(over, 0.0),
            inp.instrument.key,
            inp.timeframe.value,
            left,
        )
    return SearchOutput(tuple(ranked), conf, levels, state.timed_out)


@dataclass(slots=True)
class _Budget:
    """The search's time. Past the soft point (half the budget) the beam narrows to
    `stored_per_timeframe`; past the budget it narrows to `shown_per_timeframe` and finalization
    stops after the entries it has (best first), so the whole search ends close to the budget."""

    settings: WaveSettings
    clock: Callable[[], float]
    soft: float
    deadline: float
    timed_out: bool = False
    hard: bool = False

    @classmethod
    def start(cls, settings: WaveSettings, clock: Callable[[], float], deadline: float) -> _Budget:
        now = clock()
        return cls(settings, clock, now + 0.5 * max(deadline - now, 0.0), deadline)

    @property
    def width(self) -> int:
        if self.hard:
            return max(
                1, min(self.settings.shown_per_timeframe, self.settings.stored_per_timeframe)
            )
        return self.settings.stored_per_timeframe if self.timed_out else self.settings.beam_width

    def expired(self) -> bool:
        if not self.hard and self.clock() > self.deadline:
            self.hard = self.timed_out = True
        return self.hard

    def check(self, label: str, done: int, total: int) -> None:
        now = self.clock()
        if not self.timed_out and now > self.soft:
            self.timed_out = True
            log.warning(
                "wave search over budget: %s after %d of %d pivots; beam narrowed to %d",
                label,
                done,
                total,
                self.settings.stored_per_timeframe,
            )
        if not self.hard and now > self.deadline:
            self.hard = True
            log.warning(
                "wave search at its hard limit: %s after %d of %d pivots; beam narrowed to %d",
                label,
                done,
                total,
                self.width,
            )


def _walk_level(
    walk: _Walk,
    level: LevelInput,
    anchors: tuple[Pivot, ...],
    previous: LevelState | None,
    budget: _Budget,
    label: str,
) -> tuple[list[Partial], datetime | None]:
    if not anchors:
        return [], None
    anchor_keys = {(a.ts, a.kind) for a in anchors}
    if previous is None:
        beam: list[Partial] = []
        frontier: datetime | None = None
        feed = [p for p in level.pivots if p.ts >= anchors[0].ts]
    else:
        beam = list(previous.beam)
        frontier = previous.frontier
        feed = [p for p in level.pivots if frontier is None or p.ts > frontier]
    for i, p in enumerate(feed, start=1):
        grown = walk.step(beam, p)
        if previous is None and (p.ts, p.kind) in anchor_keys:
            grown.extend(_seeds(p, walk.settings))
        beam = _trim(grown, budget, walk.settings)
        frontier = p.ts
        budget.check(label, i, len(feed))
    return beam, frontier


def _finalize(
    inp: SearchInput,
    settings: WaveSettings,
    level: LevelInput,
    checker_level: LevelInput | None,
    checker: SubwaveChecker,
    beam: Sequence[Partial],
    bars: BarContext,
    budget: _Budget,
) -> list[Candidate]:
    """The beam read at as_of: the provisional extreme is applied once more (never saved)."""
    walk = _Walk(settings, level.scale, checker)
    moving = settings.move_on_retrace > 0
    entries: list[Partial] = list(beam)
    if level.provisional is not None and beam:
        stepped = walk.step(beam, level.provisional)
        # A complete count describes "now" during the first leg after it: keep it, then read the
        # provisional as one more pivot. With counts moving on, the step itself keeps it.
        entries = stepped if moving else [e for e in beam if e.complete] + stepped
    entries.sort(key=_beam_key)  # best first, so an early stop keeps the best
    out: list[Candidate] = []
    # Many counts share a soft level: look at the bars once per level.
    crossed_cache: dict[tuple[float, str, datetime, float | None], bool] = {}
    level_crossed: dict[tuple[float, str, datetime, float | None], bool] = {}
    trigger = settings.invalidation_trigger
    # Many counts share an end too.
    reactions: dict[tuple[datetime, float], Reaction | None] = {}

    def followed(end: PivotLike) -> Reaction | None:
        key = (end.ts, end.price)
        if key not in reactions:
            reactions[key] = reaction(end, level.pivots, level.provisional, level.scale)
        return reactions[key]

    def read(count: WaveCount) -> Candidate | None:
        """The candidate of one count, or None when the rules or price rule it out."""
        try:
            ev = evaluate(count, settings, subwaves=checker, bars=bars, as_of=inp.as_of)
        except ValueError:
            return None
        if not ev.validation.accepted or ev.score is None:
            return None
        # Also for a wave in progress: one that starts at a triangle's or combination's end is
        # crossed by a fall too small to make a pivot, so the walk alone does not see it.
        hard = hard_level(count)
        level_key = (hard.price, hard.side, hard.since, hard.after_exceeding)
        if level_key not in level_crossed:
            level_crossed[level_key] = crossed(hard, inp.bars, trigger) is not None
        if level_crossed[level_key]:
            return None  # price has gone past the count's hard level: it is over
        soft = soft_level(count, settings)
        hit = False
        if soft is not None:
            key = (soft.price, soft.side, soft.since, soft.after_exceeding)
            if key not in crossed_cache:
                crossed_cache[key] = soft_crossed(soft, inp.bars)
            hit = crossed_cache[key]
        value = ev.score.value - (settings.soft_invalidation_penalty if hit else 0.0)
        sub = None
        if count.last_in_progress and checker_level is not None:
            sub = subwave_position(count, checker_level.pivots, checker_level.provisional)
        candidate = Candidate(
            level.sensitivity,
            level.degree,
            count,
            ev,
            value,
            soft,
            hit,
            sub,
            thrust=count_thrust(count, settings, checker),
        )
        if not moving:
            return candidate
        inner = None
        if count.pattern is Pattern.IMPULSE and count.last_in_progress and count.waves in (2, 4):
            inner = read_inner(count, ev.validation, followed(count.points[-2]))
        correction = read_correction(count, followed(count.points[-1]))
        return replace(candidate, correction=correction, inner=inner)

    for n, e in enumerate(entries):
        # Out of time: the entries are best first, so the first few (a shown set) are the best
        # found and are always read; the rest only while there is time.
        if n >= settings.shown_per_timeframe and budget.expired():
            break
        if not e.complete and len(e.points) < 2:
            continue  # wave 1 / A in progress from an anchor carries no evidence
        count = _make_count(e.pattern, e.direction, e.count_points(), level.scale, not e.complete)
        if count is None:
            continue
        candidate = read(count)
        if candidate is not None:
            out.append(candidate)
    return _move_on(out, settings, followed, read) if moving else out


def _closed(count: WaveCount) -> tuple[PivotLike, ...]:
    return count.points[:-1] if count.last_in_progress else count.points


def _move_on(
    found: Sequence[Candidate],
    settings: WaveSettings,
    followed: Callable[[PivotLike], Reaction | None],
    read: Callable[[WaveCount], Candidate | None],
) -> list[Candidate]:
    """The candidates of one level with counts moved on (#104). `followed`: what price did after
    a point; `read`: the candidate of a count, None when it is not valid.

    A complete count goes once what ran against it is over. A count whose wave in progress has
    ended gives way to its finished reading, which keeps its own score; without a valid one it
    stays, with the soft invalidation penalty. A valid finished reading the beam had cut is put
    back."""
    # Every run of points some reading takes as closed waves, the ones just dropped included: a
    # stale reading does not come back when the correction is over.
    finished = {
        (c.count.pattern, c.count.direction, tuple(p.ts for p in _closed(c.count)[:n]))
        for c in found
        for n in range(3, len(_closed(c.count)) + 1)
    }
    out: list[Candidate] = []
    queue = list(found)  # grows by the finished readings put back
    for c in queue:
        count = c.count
        r = followed(count.points[-1])
        if not count.last_in_progress:
            if r is None or not reaction_over(r):
                out.append(c)
            continue
        if r is None or not wave_ended(count, r, settings.move_on_retrace):
            out.append(c)
            continue
        key = (count.pattern, count.direction, tuple(p.ts for p in count.points))
        if key in finished:
            continue
        readings = [x for n in _finished_counts(count, r) if (x := read(n)) is not None]
        if readings:
            finished.add(key)
            queue.extend(readings)
        else:
            penalty = 0.0 if c.soft_crossed else settings.soft_invalidation_penalty
            out.append(replace(c, score=c.score - penalty, overrun=True))
    return out


def _finished_counts(count: WaveCount, r: Reaction) -> list[WaveCount]:
    """The readings that take a count's wave in progress as ended at its extreme: the complete
    pattern, or the next wave in progress."""
    points = cast(tuple[Pivot, ...], count.points)
    k = count.waves
    made = []
    if k in COMPLETE_AT[count.pattern]:
        made.append(_make_count(count.pattern, count.direction, points, count.scale, False))
    if k < len(PATTERN_WAVES[count.pattern]):
        longer = (*points, r.extreme)
        made.append(_make_count(count.pattern, count.direction, longer, count.scale, True))
    return [c for c in made if c is not None]


def count_thrust(
    count: WaveCount, settings: WaveSettings, checker: SubwaveChecker
) -> TriangleThrust | None:
    """The triangle thrust data of a count: its own when it is a (complete or running) triangle,
    else of the triangle its last complete wave is made of (wave 5 after a triangle wave 4, C
    after a triangle B)."""
    if count.pattern is Pattern.CONTRACTING_TRIANGLE:
        return triangle_thrust(count)
    k = count.waves
    if not (count.last_in_progress and k >= 2 and settings.triangles):
        return None
    if Pattern.CONTRACTING_TRIANGLE not in wave_contents(count.pattern, k - 1, last=False):
        return None
    pts = count.points
    found = checker.corrective(
        pts[k - 2], pts[k - 1], count.scale, triangle_ok=True, combination_ok=False
    )
    if found is None or found.fit is not Pattern.CONTRACTING_TRIANGLE or found.points is None:
        return None
    return thrust_of(found.points, count.scale)


# Merging, ranking, confidence --------------------------------------------------------------------


def _same(a: WaveCount, b: WaveCount, bar: timedelta, tick: float) -> bool:
    return all(
        abs(p.ts - q.ts) <= bar and abs(p.price - q.price) <= tick
        for p, q in zip(a.points, b.points, strict=True)
    )


def _order(c: Candidate) -> tuple[object, ...]:
    """Best first, for merging and for ranking. The score (rounded only to hide float noise);
    at an equal one the complete reading before one with a wave still in progress, then the one
    that explains more pivots, then the coarser level and the pattern order."""
    return (
        -round(c.score, SCORE_DIGITS),
        c.count.last_in_progress,
        -len(c.count.points),
        SENSITIVITY_ORDER[c.sensitivity],
        PATTERN_ORDER[c.count.pattern],
        c.count.direction.value != "up",
        tuple(p.ts for p in c.count.points),
    )


def merge_duplicates(cands: Sequence[Candidate], bar: timedelta, tick: float) -> list[Candidate]:
    """One place per set of points. Counts with the same direction and number of points whose
    points all lie within one bar and one tick are duplicates when they are of the same pattern,
    or when one of the two is a diagonal, triangle or combination (#23: those read the same
    pivots as each other and as impulses, zigzags and flats). The best by `_order` stays.

    A contracting triangle with wave E in progress gives way to the complete triangle of the
    same points whatever the two score (`_finish_triangles`): the thrust entry needs the trigger
    "wave E completed", and a weak E would otherwise hide it or push it out of the stored set.

    A leading and an ending diagonal are the exception: the pivots cannot tell them apart and
    they say opposite things (more to come, or exhaustion), so both stay for the parent count to
    decide (#22 rescores before this).

    A count kept although its wave has ended (`overrun`, #104) gives way to a finished reading of
    the same points found at any level."""
    cands = _drop_overrun(cands, bar, tick)
    kept: dict[tuple[Direction, int], list[Candidate]] = {}
    for c in sorted(_finish_triangles(cands, bar, tick), key=_order):
        group = kept.setdefault((c.count.direction, len(c.count.points)), [])
        if not any(
            (c.count.pattern is k.count.pattern or _new(c) or _new(k))
            and {c.count.pattern, k.count.pattern} != _DIAGONAL_PAIR
            and _same(c.count, k.count, bar, tick)
            for k in group
        ):
            group.append(c)
    return [c for group in kept.values() for c in group]


def _drop_overrun(cands: Sequence[Candidate], bar: timedelta, tick: float) -> list[Candidate]:
    """The candidates without every `overrun` one whose points another reading of its pattern and
    direction takes as closed waves (within a bar and a tick)."""

    def finishes(c: Candidate, u: WaveCount) -> bool:
        x, closed = c.count, _closed(c.count)
        return (
            not c.overrun
            and x.pattern is u.pattern
            and x.direction is u.direction
            and len(closed) >= len(u.points)
            and all(
                abs(p.ts - q.ts) <= bar and abs(p.price - q.price) <= tick
                for p, q in zip(closed, u.points, strict=False)
            )
        )

    return [c for c in cands if not (c.overrun and any(finishes(d, c.count) for d in cands))]


def _finish_triangles(cands: Sequence[Candidate], bar: timedelta, tick: float) -> list[Candidate]:
    """The candidates with every triangle in progress whose complete reading is among them taken
    out, and that complete reading in its place. Where the unfinished one scores higher (a wave
    E that fits badly is not scored while it is in progress), the complete one takes that score
    together with its breakdown and penalties, so a score is always explained by its breakdown.
    Everything else stays the complete count's own, its soft penalty included."""

    def triangle(c: Candidate) -> bool:
        return c.count.pattern is Pattern.CONTRACTING_TRIANGLE

    def twins(a: Candidate, b: Candidate) -> bool:
        x, y = a.count, b.count
        return (
            x.direction is y.direction and len(x.points) == len(y.points) and _same(x, y, bar, tick)
        )

    complete = [c for c in cands if triangle(c) and not c.count.last_in_progress]
    gone: set[int] = set()
    best: dict[int, Score] = {}
    for u in cands:
        if not (triangle(u) and u.count.last_in_progress):
            continue
        for c in complete:
            if not twins(c, u):
                continue
            gone.add(id(u))
            mine, theirs = best.get(id(c), c.evaluation.score), u.evaluation.score
            if mine is not None and theirs is not None and theirs.value > mine.value:
                best[id(c)] = theirs
    return [_scored(c, best.get(id(c))) for c in cands if id(c) not in gone]


def _scored(c: Candidate, score: Score | None) -> Candidate:
    """`c` with another evaluation score, its own soft penalty (if any) still taken off."""
    own = c.evaluation.score
    if score is None or own is None:
        return c
    return replace(
        c,
        evaluation=replace(c.evaluation, score=score),
        score=score.value - (own.value - c.score),
    )


_DIAGONAL_PAIR = {Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL}


def _new(c: Candidate) -> bool:
    return FAMILY[c.count.pattern] != 0


def _weak(c: Candidate) -> bool:
    """A diagonal, triangle or combination with a wave still in progress."""
    return _new(c) and c.count.last_in_progress


def _rank(cands: Sequence[Candidate], limit: int, shown: int) -> list[Candidate]:
    """The stored set, best first. The shown places go by score alone. Below them a diagonal,
    triangle or combination still in progress goes after every other count: many of those are
    weak readings of a few pivots, and filling the set with them dropped true impulses, zigzags
    and flats that were stored before #23."""
    ordered = sorted(cands, key=_order)
    below = sorted(ordered[shown:], key=_weak)  # stable: best first within each of the two
    return sorted((ordered[:shown] + below)[:limit], key=_order)


def softmax(scores: Sequence[float], temperature: float) -> tuple[float, ...]:
    if not scores:
        return ()
    top = max(scores)
    weights = [math.exp((s - top) / temperature) for s in scores]
    total = sum(weights)
    return tuple(w / total for w in weights)


__all__ = [
    "Candidate",
    "LevelInput",
    "LevelState",
    "Partial",
    "SearchInput",
    "SearchOutput",
    "count_thrust",
    "history_hash",
    "merge_duplicates",
    "run_search",
    "select_anchors",
    "softmax",
]
