"""Trees, tree scores and conflicts, computed at read time from the current sets (spec: Elliott
Wave engine › Degrees and timeframes). A tree is a chain of current counts linked by `parent_id`,
from the highest timeframe down. Pure functions over snapshots."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

from swellchart.data.timeframes import ORDER
from swellchart.domain import Direction, ScenarioStatus, Timeframe
from swellchart.settings import WaveSettings
from swellchart.waves import notation
from swellchart.waves.snapshot import Snapshot

_ENDED = frozenset({ScenarioStatus.INVALIDATED, ScenarioStatus.SUPERSEDED})
_SCORE_FLOOR = 0.01  # #19's score may be zero or negative; a geometric mean needs it positive


@dataclass(frozen=True, slots=True)
class Forest:
    nodes: dict[str, Snapshot]  # current, not invalidated or superseded, ranked
    children: dict[str, tuple[str, ...]]  # parent -> its children in the forest (ORDER, rank)
    roots: tuple[str, ...]  # nodes whose parent is not a node (orphans included)


@dataclass(frozen=True, slots=True)
class Tree:
    ids: tuple[str, ...]  # root first (highest timeframe first)
    score: float
    next_move: Direction  # of its lowest node


@dataclass(frozen=True, slots=True)
class Conflict:
    higher: Timeframe
    lower: Timeframe
    higher_id: str
    lower_id: str
    higher_move: Direction
    lower_move: Direction
    via: Literal["tree", "top"]
    summary: str


def _order(s: Snapshot) -> tuple[int, int, str]:
    return (ORDER.index(s.timeframe), s.rank if s.rank is not None else 1 << 30, s.id)


def children_index(current: Sequence[Snapshot]) -> dict[str, list[str]]:
    """Every current snapshot under the id it names as parent (timeframe, then rank)."""
    out: dict[str, list[str]] = {}
    for s in sorted(current, key=_order):
        if s.parent_id is not None:
            out.setdefault(s.parent_id, []).append(s.id)
    return out


def build_forest(current: Sequence[Snapshot]) -> Forest:
    live = sorted(
        (s for s in current if s.current and s.status not in _ENDED and s.rank is not None),
        key=_order,
    )
    nodes = {s.id: s for s in live}
    kids: dict[str, list[str]] = {}
    roots: list[str] = []
    for s in live:
        if s.parent_id is not None and s.parent_id in nodes:
            kids.setdefault(s.parent_id, []).append(s.id)
        else:
            roots.append(s.id)
    roots.sort(key=lambda i: (-ORDER.index(nodes[i].timeframe), nodes[i].rank or 0, i))
    return Forest(nodes, {k: tuple(v) for k, v in kids.items()}, tuple(roots))


def next_move(s: Snapshot) -> Direction:
    """The direction of the wave in progress; after a complete count, the opposite of its
    direction."""
    count = s.count()
    if s.in_progress:
        return count.wave_direction(count.waves)
    return Direction.DOWN if count.direction is Direction.UP else Direction.UP


def degree_weight(s: Snapshot, settings: WaveSettings) -> float:
    return settings.degree_weights.get(s.degree, 1.0)


def tree_score(ids: Sequence[str], forest: Forest, settings: WaveSettings) -> float:
    """The weighted geometric mean of the counts' scores, weighted by degree. A ranking, not a
    probability. A chain that stops early is not penalised."""
    nodes = [forest.nodes[i] for i in ids]
    weights = [degree_weight(s, settings) for s in nodes]
    total = sum(weights)
    if not nodes:
        return 0.0
    if total <= 0:
        weights, total = [1.0] * len(nodes), float(len(nodes))
    logs = sum(
        w * math.log(min(max(s.score, _SCORE_FLOOR), 1.0))
        for w, s in zip(weights, nodes, strict=True)
    )
    return round(math.exp(logs / total), 6)


def chains(forest: Forest) -> list[tuple[str, ...]]:
    """Every root-to-leaf path, roots highest timeframe first, children by rank."""
    out: list[tuple[str, ...]] = []

    def walk(path: tuple[str, ...]) -> None:
        kids = forest.children.get(path[-1], ())
        if not kids:
            out.append(path)
            return
        for k in kids:
            walk((*path, k))

    for r in forest.roots:
        walk((r,))
    return out


def _tree(ids: tuple[str, ...], forest: Forest, settings: WaveSettings) -> Tree:
    return Tree(ids, tree_score(ids, forest, settings), next_move(forest.nodes[ids[-1]]))


def _key(t: Tree, forest: Forest) -> tuple[float, int, int, tuple[str, ...]]:
    root = forest.nodes[t.ids[0]]
    return (-t.score, -len(t.ids), root.rank or 0, t.ids)


def top_trees(forest: Forest, settings: WaveSettings, limit: int) -> list[Tree]:
    trees = [_tree(c, forest, settings) for c in chains(forest)]
    trees.sort(key=lambda t: _key(t, forest))
    return trees[:limit]


def best_tree_through(forest: Forest, scenario_id: str, settings: WaveSettings) -> Tree | None:
    trees = [_tree(c, forest, settings) for c in chains(forest) if scenario_id in c]
    if not trees:
        return None
    return min(trees, key=lambda t: _key(t, forest))


def describe(s: Snapshot) -> str:
    """A count in a few words, in its degree's notation, without prices."""
    if s.in_progress:
        label = notation.label(s.count().labels[-1], s.degree)
        return f"wave {label} in progress"
    text = f"{s.pattern.value.replace('_', ' ')} complete"
    return f"{text}, correction in progress" if s.correction is not None else text


def find_conflicts(
    forest: Forest, settings: WaveSettings, timeframes: Sequence[Timeframe]
) -> list[Conflict]:
    """Adjacent timeframes (empty ones skipped) whose top counts are not one tree and imply
    opposite next moves (spec: Degrees and timeframes)."""
    tops: list[Snapshot] = []
    for tf in sorted(timeframes, key=ORDER.index, reverse=True):
        found = [s for s in forest.nodes.values() if s.timeframe is tf and s.rank == 1]
        if found:
            tops.append(found[0])
    out: list[Conflict] = []
    for high, low in pairwise(tops):
        tree = best_tree_through(forest, high.id, settings)
        if (tree is not None and low.id in tree.ids) or _is_ancestor(forest, high.id, low.id):
            continue  # one tree: an opposite move inside it is a lower-degree correction
        h, lo = high.timeframe.value, low.timeframe.value
        move_high = next_move(high)
        via: Literal["tree", "top"] = "top"
        text = f"{h} top count ({describe(high)}) implies {move_high.value} on {lo}"
        own = _on_timeframe(forest, tree, low.timeframe)
        if own is not None:
            via = "tree"
            move_high = next_move(own)
            text = (
                f"{h} top count ({describe(high)}) has a {lo} count in its tree "
                f"implying {move_high.value}"
            )
        move_low = next_move(low)
        if move_high is move_low:
            continue
        summary = (
            f"{text}; {lo} top count ({describe(low)}) implies {move_low.value} "
            "and is not nested in it"
        )
        out.append(
            Conflict(
                high.timeframe, low.timeframe, high.id, low.id, move_high, move_low, via, summary
            )
        )
    return out


def _is_ancestor(forest: Forest, ancestor: str, scenario_id: str) -> bool:
    """Whether `ancestor` is on the `parent_id` chain above `scenario_id` (cycles and missing
    nodes end the walk)."""
    seen: set[str] = set()
    current = forest.nodes.get(scenario_id)
    while current is not None and current.parent_id is not None and current.parent_id not in seen:
        if current.parent_id == ancestor:
            return True
        seen.add(current.parent_id)
        current = forest.nodes.get(current.parent_id)
    return False


def _on_timeframe(forest: Forest, tree: Tree | None, tf: Timeframe) -> Snapshot | None:
    if tree is None:
        return None
    return next((forest.nodes[i] for i in tree.ids if forest.nodes[i].timeframe is tf), None)
