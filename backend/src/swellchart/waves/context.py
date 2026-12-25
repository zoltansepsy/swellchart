"""The nesting hook of the waves step: what the other timeframes and the open gaps say about the
candidates of one timeframe at one `as_of` (spec: Degrees and timeframes; Guideline scores: fit
with parent, gap confluence; Targets, invalidation and confluence).

`build_context` is pure over `NestInputs` (read before the step's locked session);
`NestContext.rescore` is the hook `run_search` calls on the candidate pool before merging and
ranking. Nothing here reads a clock or a database.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

import polars as pl

from swellchart.data.frame import Instrument
from swellchart.data.timeframes import DURATION, ORDER
from swellchart.domain import Guideline, ScenarioStatus, Timeframe
from swellchart.indicators import atr as atr_series
from swellchart.settings import AnalysisSettings, WaveSettings
from swellchart.waves.nest_store import NestInputs, open_at
from swellchart.waves.nesting import (
    CHILD_TIMEFRAME,
    PARENT_TIMEFRAME,
    Node,
    best_child,
    best_parent,
    in_last_wave,
)
from swellchart.waves.position import Zone, hard_level
from swellchart.waves.refs import GapLevel, RawGap
from swellchart.waves.scoring import with_extra
from swellchart.waves.search import Candidate
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.targets import (
    Item,
    Member,
    cluster_targets,
    correction_members,
    correction_zones,
    foreign_members,
    gap_name,
    gaps_beyond,
    higher_name,
    inner_members,
    own_members,
    wave_goes_up,
    within_rules,
)

_ENDED = frozenset({ScenarioStatus.INVALIDATED, ScenarioStatus.SUPERSEDED})
_CME_KINDS = frozenset({"cme_session", "maintenance"})
_GAPS = "\0gaps"  # the cache key of the gap items (no scenario id has a NUL)


@dataclass(frozen=True, slots=True)
class NestContext:
    timeframe: Timeframe
    as_of: datetime
    parents: tuple[Node, ...]  # empty: no parent context, fit_with_parent is absent
    children: tuple[Node, ...]
    higher: tuple[Node, ...]  # the rank-1, in-progress count of each higher analysed timeframe
    gaps: tuple[GapLevel, ...]  # open at as_of and eligible for this timeframe
    atr: float | None
    tick: float
    settings: WaveSettings
    fingerprint: str
    # Confluence items by the parent id left out (None: none left out). They depend only on the
    # context, so each is built once, however many candidates the pool has.
    _item_cache: dict[str | None, tuple[Item, ...]] = field(
        default_factory=dict, compare=False, repr=False
    )

    def rescore(self, cands: Sequence[Candidate]) -> list[Candidate]:
        """Every candidate, with no time limit."""
        return [self._one(c) for c in cands]

    def rescore_within(
        self, cands: Sequence[Candidate], out_of_time: Callable[[], bool]
    ) -> tuple[list[Candidate], int]:
        """The best-scoring candidates first, until `out_of_time()`; the rest keep the scores the
        search gave them. Returns the pool in its own order and how many were left as they were."""
        order = sorted(range(len(cands)), key=lambda i: -cands[i].score)
        out = list(cands)
        left = 0
        for n, i in enumerate(order):
            if out_of_time():
                left = len(order) - n
                break
            out[i] = self._one(cands[i])
        return out, left

    def _items(self, skip: str | None) -> tuple[Item, ...]:
        """Confluence candidates: eligible gaps and each higher timeframe's own projections (the
        parent's, when its members already joined the clusters, is left out)."""
        got = self._item_cache.get(skip)
        if got is None:
            gaps = self._item_cache.get(_GAPS)
            if gaps is None:
                gaps = self._item_cache[_GAPS] = self._build_gap_items()
            got = self._item_cache[skip] = (*gaps, *self._higher_items(skip))
        return got

    def _build_gap_items(self) -> tuple[Item, ...]:
        w = self.settings
        items: list[Item] = []
        for g in self.gaps:
            raw = g.gap
            ref = str(raw.gap_id)
            if raw.kind.value in _CME_KINDS:
                weight = w.confluence_weight_cme_gap
                items.append(
                    Item(
                        "cme_gap",
                        ref,
                        g.name,
                        weight,
                        g.price,
                        None,
                        None,
                        raw.fill_target,
                        None,
                        raw.kind,
                    )
                )
            else:
                weight = w.confluence_weight_fvg
                items.append(
                    Item("fvg", ref, g.name, weight, None, g.low, g.high, None, raw.tf, raw.kind)
                )
        return tuple(items)

    def _higher_items(self, skip: str | None) -> list[Item]:
        w = self.settings
        items: list[Item] = []
        for node in self.higher:
            if node.id is None or node.id == skip:
                continue
            members = (
                correction_members(node.count, node.correction)
                if node.correction is not None
                else own_members(node.count, w)
            )
            for m in members:
                name = higher_name(node.timeframe, node.degree, m.basis, node.id)
                weight = w.confluence_weight_higher_tf * m.weight
                items.append(Item("higher_tf", node.id, name, weight, m.price, None, None, None))
        return items

    def _one(self, c: Candidate) -> Candidate:
        w = self.settings
        node = Node(None, self.timeframe, c.degree, c.count, None)
        parent, fit, fit_value = best_parent(node, self.parents, self.tick, w.shown_per_timeframe)
        zones: tuple[Zone, ...] = ()
        count = c.count
        if count.last_in_progress:
            members: list[Member] = own_members(count, w, thrust=c.thrust)
            if c.inner is not None:
                members += inner_members(count, c.inner)
            used_parent: str | None = None
            if (
                parent is not None
                and fit is not None
                and in_last_wave(count)
                and fit.wave == parent.count.waves
                and parent.count.last_in_progress
            ):
                members += foreign_members(
                    parent.count,
                    parent.degree,
                    parent.timeframe,
                    "parent",
                    w.target_weight_parent,
                    w,
                )
                used_parent = parent.id
            kid = best_child(node, self.children, self.tick)
            if kid is not None:
                members += foreign_members(
                    kid.count, kid.degree, kid.timeframe, "child", w.target_weight_child, w
                )
            zones = cluster_targets(
                within_rules(count, members),
                self._items(used_parent),
                start=count.points[-2].price,
                up=wave_goes_up(count),
                atr=self.atr,
                settings=w,
            )
        elif c.correction is not None:
            zones = correction_zones(
                count, c.correction, self._items(None), atr=self.atr, settings=w
            )
        extra: dict[Guideline, float] = {}
        if fit_value is not None:
            extra[Guideline.FIT_WITH_PARENT] = fit_value
        if any(r.kind != "higher_tf" for z in zones for r in z.confluence):
            extra[Guideline.GAP_CONFLUENCE] = 1.0
        base = c.evaluation.score
        if base is None:
            raise ValueError("a candidate has a score")
        new = with_extra(base, extra, w)
        value = new.value - (w.soft_invalidation_penalty if c.penalised else 0.0)
        return replace(
            c,
            evaluation=replace(c.evaluation, score=new),
            score=value,
            parent_id=parent.id if parent is not None else None,
            targets=zones,
            gaps_beyond=gaps_beyond(hard_level(count), self.gaps, w.invalidation_gap_warning_pct),
        )


def _alive(snaps: Sequence[Snapshot]) -> list[Node]:
    return [Node.of_snapshot(s) for s in snaps if s.status not in _ENDED and s.rank is not None]


def _atr(bars: pl.DataFrame, period: int) -> float | None:
    frame = (
        bars.filter(~pl.col("is_spike").fill_null(False)) if "is_spike" in bars.columns else bars
    )
    if frame.is_empty():
        return None
    values = atr_series(frame, period).drop_nulls()
    return float(values[-1]) if len(values) else None


def _hidden(g: RawGap, as_of: datetime, settings: AnalysisSettings) -> bool:
    """An FVG older than its timeframe's age limit, as of `as_of` (a timeframe with no limit is
    never hidden)."""
    if g.tf is None:
        return False
    limit = settings.gaps.fvg_max_age_bars.get(g.tf)
    # `fvg.hide_through`: hidden once more than `limit` bars have closed after the candle.
    return limit is not None and g.formed_at <= as_of - (limit + 1) * DURATION[g.tf]


def _eligible(
    inputs: NestInputs,
    instrument: Instrument,
    tf: Timeframe,
    as_of: datetime,
    settings: AnalysisSettings,
) -> list[GapLevel]:
    """CME primary gaps (basis-adjusted) and the instrument's own FVGs on this timeframe and
    above, open and not hidden as of `as_of`."""
    fvg_tfs = settings.gaps.fvg_timeframes
    floor = (
        ORDER.index(min(tf, max(fvg_tfs, key=ORDER.index), key=ORDER.index)) if fvg_tfs else None
    )
    out: list[GapLevel] = []
    for g in sorted(inputs.gaps, key=lambda g: g.gap_id):
        if not open_at(g, as_of):
            continue
        if g.kind.value in _CME_KINDS:
            if g.instrument_id not in inputs.cme_ids or g.tier.value != "primary":
                continue
            basis = inputs.basis.get(g.instrument_id)
            shift = basis if basis is not None else 0.0
            low = g.zone_low - shift if g.zone_low is not None else None
            high = g.zone_high - shift if g.zone_high is not None else None
            out.append(
                GapLevel(g, g.fill_target - shift, low, high, basis is not None, gap_name(g))
            )
        elif g.kind.value == "fvg":
            if (
                g.instrument_id != instrument.id
                or g.tf is None
                or floor is None
                or g.tf not in fvg_tfs
                or ORDER.index(g.tf) < floor
                or _hidden(g, as_of, settings)
            ):
                continue
            out.append(GapLevel(g, g.fill_target, g.zone_low, g.zone_high, False, gap_name(g)))
    return out


def _node_key(n: Node) -> list[Any]:
    count = n.count
    complete = count.points[:-1] if count.last_in_progress else count.points
    key = [
        n.timeframe.value,
        n.id,
        n.rank,
        n.degree.value,
        count.pattern.value,
        count.direction.value,
        count.last_in_progress,
        [[p.ts.isoformat(), p.price] for p in complete],
    ]
    if n.correction is not None:
        # A and B, not the extreme: that moves every bar.
        ab = (n.correction.a, n.correction.b)
        key.append([[p.ts.isoformat(), p.price] for p in ab if p is not None])
    return key


def _gap_key(g: GapLevel) -> list[Any]:
    raw = g.gap
    tf = raw.tf.value if raw.tf is not None else None
    return [raw.gap_id, raw.kind.value, tf, raw.fill_target, raw.zone_low, raw.zone_high]


def _fingerprint(tf: Timeframe, nodes: Sequence[Node], gaps: Sequence[GapLevel]) -> str:
    """A hash of what the other timeframes and the gaps told this one, in raw prices: not ATR, the
    basis or any wave_state time, so ticks and basis drift do not force a re-run."""
    parent = PARENT_TIMEFRAME.get(tf)
    child = CHILD_TIMEFRAME.get(tf)
    content = {
        "tf": tf.value,
        "parent": parent.value if parent is not None else None,
        "child": child.value if child is not None else None,
        "nodes": sorted((_node_key(n) for n in nodes), key=json.dumps),
        "gaps": [_gap_key(g) for g in sorted(gaps, key=lambda g: g.gap.gap_id)],
    }
    text = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def build_context(
    inputs: NestInputs,
    instrument: Instrument,
    tf: Timeframe,
    as_of: datetime,
    bars: pl.DataFrame,
    settings: AnalysisSettings,
) -> NestContext:
    analysed = set(settings.data.timeframes)
    parent_tf = PARENT_TIMEFRAME.get(tf)
    child_tf = CHILD_TIMEFRAME.get(tf)
    use_parent = tf in analysed and parent_tf is not None and parent_tf in analysed
    use_child = tf in analysed and child_tf is not None and child_tf in analysed
    parents = _alive(inputs.sets.get(parent_tf, ())) if use_parent and parent_tf else []
    children = _alive(inputs.sets.get(child_tf, ())) if use_child and child_tf else []
    higher: list[Node] = []
    for t in sorted(inputs.sets, key=ORDER.index):
        if tf not in analysed or t not in analysed or ORDER.index(t) <= ORDER.index(tf):
            continue
        top = [
            n
            for n in _alive(inputs.sets[t])
            if n.rank == 1 and (n.count.last_in_progress or n.correction is not None)
        ]
        higher.extend(top[:1])
    gaps = _eligible(inputs, instrument, tf, as_of, settings)
    unique = {(n.timeframe, n.id): n for n in (*parents, *children, *higher)}
    return NestContext(
        tf,
        as_of,
        tuple(parents),
        tuple(children),
        tuple(higher),
        tuple(gaps),
        _atr(bars, settings.swings.atr_period),
        instrument.tick_size,
        settings.waves,
        _fingerprint(tf, list(unique.values()), gaps),
    )


def empty_context(
    instrument: Instrument, tf: Timeframe, as_of: datetime, settings: AnalysisSettings
) -> NestContext:
    """No other timeframe and no gaps: the hook then only clusters the count's own projections."""
    return build_context(NestInputs(), instrument, tf, as_of, pl.DataFrame(), settings)
