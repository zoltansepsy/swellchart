from __future__ import annotations

import math
from collections.abc import Sequence

import pytest

from swellchart.domain import Degree, Direction, Pattern, ScenarioStatus, Timeframe
from swellchart.settings import WaveSettings
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.trees import (
    Forest,
    best_tree_through,
    build_forest,
    chains,
    children_index,
    describe,
    find_conflicts,
    next_move,
    top_trees,
    tree_score,
)
from tests.nest_fakes import snap

S = WaveSettings()
W1, D1, H4, H1 = Timeframe.W1, Timeframe.D1, Timeframe.H4, Timeframe.H1
UP_LEGS = [(0, 100), (10, 120), (20, 110), (30, 140)]  # wave 3 in progress: going up
DOWN_LEGS = [(0, 100), (10, 120), (20, 110), (30, 140), (40, 130)]  # wave 4 in progress: down
ALL = (W1, D1, H4, H1)


def node(
    sid: str,
    tf: Timeframe,
    degree: Degree,
    *,
    rank: int = 1,
    score: float = 0.7,
    parent: str | None = None,
    legs: Sequence[tuple[float, float]] = UP_LEGS,
    **kw: object,
) -> Snapshot:
    return snap(sid, tf, degree, legs, rank=rank, score=score, parent_id=parent, **kw)  # type: ignore[arg-type]


def test_orphans_make_roots_and_ended_counts_are_left_out() -> None:
    a = node("a", D1, Degree.PRIMARY)
    b = node("b", H4, Degree.INTERMEDIATE, parent="a")
    orphan = node("c", H4, Degree.INTERMEDIATE, rank=2, parent="gone")
    dead = node("d", H4, Degree.INTERMEDIATE, rank=3, parent="a", status=ScenarioStatus.INVALIDATED)
    left = node("e", H4, Degree.INTERMEDIATE, rank=4, parent="a", current=False)
    forest = build_forest([a, b, orphan, dead, left])
    assert set(forest.nodes) == {"a", "b", "c"}
    assert forest.children == {"a": ("b",)}
    assert forest.roots == ("a", "c")  # the higher timeframe first


def test_children_index_lists_every_current_child_by_timeframe_then_rank() -> None:
    a = node("a", D1, Degree.PRIMARY)
    kids = [
        node("k3", H1, Degree.MINOR, rank=1, parent="a"),
        node("k2", H4, Degree.INTERMEDIATE, rank=2, parent="a"),
        node("k1", H4, Degree.INTERMEDIATE, rank=1, parent="a"),
    ]
    assert children_index([a, *kids]) == {"a": ["k3", "k1", "k2"]}  # ORDER ascending, then rank


def test_chains_are_root_to_leaf_in_dfs_order() -> None:
    a = node("a", D1, Degree.PRIMARY)
    b1 = node("b1", H4, Degree.INTERMEDIATE, rank=1, parent="a")
    b2 = node("b2", H4, Degree.INTERMEDIATE, rank=2, parent="a")
    c = node("c", H1, Degree.MINOR, parent="b1")
    assert chains(build_forest([c, b2, a, b1])) == [("a", "b1", "c"), ("a", "b2")]


def test_the_tree_score_is_a_weighted_geometric_mean() -> None:
    a = node("a", D1, Degree.PRIMARY, score=0.8)
    b = node("b", H4, Degree.INTERMEDIATE, score=0.5, parent="a")
    c = node("c", H1, Degree.MINOR, score=0.6, parent="b")
    forest = build_forest([a, b, c])
    want = math.exp((1.8 * math.log(0.8) + 1.6 * math.log(0.5) + 1.4 * math.log(0.6)) / 4.8)
    assert tree_score(("a", "b", "c"), forest, S) == pytest.approx(want, abs=1e-6)
    assert want == pytest.approx(0.6289, abs=2e-4)


def test_scores_are_clamped_and_weights_can_be_zero() -> None:
    a = node("a", D1, Degree.PRIMARY, score=-0.3)
    b = node("b", H4, Degree.INTERMEDIATE, score=1.4, parent="a")
    forest = build_forest([a, b])
    want = math.exp((1.8 * math.log(0.01) + 1.6 * math.log(1.0)) / 3.4)
    assert tree_score(("a", "b"), forest, S) == pytest.approx(want, abs=1e-6)
    zero = WaveSettings(degree_weights={Degree.PRIMARY: 0, Degree.INTERMEDIATE: 0})
    plain = (
        node("a", D1, Degree.PRIMARY, score=0.8),
        node("b", H4, Degree.INTERMEDIATE, score=0.5, parent="a"),
    )
    assert tree_score(("a", "b"), build_forest(list(plain)), zero) == pytest.approx(
        math.sqrt(0.4), abs=1e-6
    )
    missing = WaveSettings(degree_weights={})
    assert tree_score(("a", "b"), build_forest(list(plain)), missing) == pytest.approx(
        math.sqrt(0.4), abs=1e-6
    )


def test_a_chain_that_stops_early_is_not_penalised() -> None:
    a = node("a", D1, Degree.PRIMARY, score=0.8)
    forest = build_forest([a])
    assert tree_score(("a",), forest, S) == 0.8


def test_next_move_of_in_progress_and_complete_counts() -> None:
    assert next_move(node("a", D1, Degree.PRIMARY)) is Direction.UP
    assert next_move(node("a", D1, Degree.PRIMARY, legs=DOWN_LEGS)) is Direction.DOWN
    done = snap(
        "z", D1, Degree.PRIMARY, [(0, 100), (10, 120), (20, 110), (30, 140)],
        pattern=Pattern.ZIGZAG, in_progress=False,
    )  # fmt: skip
    assert next_move(done) is Direction.DOWN
    done_down = snap(
        "z", D1, Degree.PRIMARY, [(0, 200), (10, 180), (20, 190), (30, 160)],
        pattern=Pattern.ZIGZAG, direction=Direction.DOWN, in_progress=False,
    )  # fmt: skip
    assert next_move(done_down) is Direction.UP


def test_top_trees_sort_by_score_then_length_then_rank() -> None:
    a = node("a", D1, Degree.PRIMARY, score=0.8)
    b1 = node("b1", H4, Degree.INTERMEDIATE, rank=1, score=0.8, parent="a")
    b2 = node("b2", H4, Degree.INTERMEDIATE, rank=2, score=0.4, parent="a")
    forest = build_forest([a, b1, b2])
    trees = top_trees(forest, S, 5)
    assert [t.ids for t in trees] == [("a", "b1"), ("a", "b2")]
    assert [t.ids for t in top_trees(forest, S, 1)] == [("a", "b1")]
    assert trees[0].next_move is Direction.UP


def test_the_best_tree_through_a_count() -> None:
    a = node("a", D1, Degree.PRIMARY, score=0.8)
    b1 = node("b1", H4, Degree.INTERMEDIATE, rank=1, score=0.9, parent="a")
    b2 = node("b2", H4, Degree.INTERMEDIATE, rank=2, score=0.3, parent="a")
    forest = build_forest([a, b1, b2])
    best = best_tree_through(forest, "a", S)
    assert best is not None
    assert best.ids == ("a", "b1")
    low = best_tree_through(forest, "b2", S)
    assert low is not None
    assert low.ids == ("a", "b2")
    assert best_tree_through(forest, "nope", S) is None


# Conflicts --------------------------------------------------------------------------------------


def pair(
    high_legs: Sequence[tuple[float, float]],
    low_legs: Sequence[tuple[float, float]],
    *,
    nested: bool,
) -> Forest:
    top = node("h", D1, Degree.PRIMARY, legs=high_legs)
    low = node("l", H4, Degree.INTERMEDIATE, legs=low_legs, parent="h" if nested else None)
    return build_forest([top, low])


def test_nested_counts_with_opposite_moves_are_no_conflict() -> None:
    assert find_conflicts(pair(UP_LEGS, DOWN_LEGS, nested=True), S, ALL) == []


def test_not_nested_with_opposite_moves_is_a_conflict() -> None:
    (c,) = find_conflicts(pair(UP_LEGS, DOWN_LEGS, nested=False), S, ALL)
    assert (c.higher, c.lower) == (D1, H4)
    assert (c.higher_id, c.lower_id) == ("h", "l")
    assert (c.higher_move, c.lower_move) == (Direction.UP, Direction.DOWN)
    assert c.via == "top"
    assert c.summary == (
        "1d top count (wave ③ in progress) implies up on 4h; 4h top count (wave (4) in progress) "
        "implies down and is not nested in it"
    )


def test_not_nested_with_the_same_move_is_none() -> None:
    assert find_conflicts(pair(UP_LEGS, UP_LEGS, nested=False), S, ALL) == []


def test_the_higher_trees_own_lower_count_decides_via_tree() -> None:
    top = node("h", D1, Degree.PRIMARY)  # moves up
    mine = node("m", H4, Degree.INTERMEDIATE, rank=2, parent="h", legs=DOWN_LEGS)  # moves down
    other = node("o", H4, Degree.INTERMEDIATE, rank=1, legs=UP_LEGS)  # the 4h top: moves up
    (c,) = find_conflicts(build_forest([top, mine, other]), S, ALL)
    assert c.via == "tree"
    assert (c.higher_move, c.lower_move) == (Direction.DOWN, Direction.UP)
    assert c.lower_id == "o"


def test_an_empty_timeframe_is_skipped() -> None:
    week = node("w", W1, Degree.CYCLE)
    low = node("l", H4, Degree.INTERMEDIATE, legs=DOWN_LEGS)
    (c,) = find_conflicts(build_forest([week, low]), S, ALL)  # no 1d count at all
    assert (c.higher, c.lower) == (W1, H4)


def test_timeframes_outside_the_list_are_ignored() -> None:
    assert find_conflicts(pair(UP_LEGS, DOWN_LEGS, nested=False), S, (D1,)) == []


def test_a_nested_top_outside_the_best_tree_is_no_conflict() -> None:
    top = node("h", D1, Degree.PRIMARY)  # moves up
    a = node("a", H4, Degree.INTERMEDIATE, rank=1, score=0.40, parent="h", legs=DOWN_LEGS)
    b = node("b", H4, Degree.INTERMEDIATE, rank=2, score=0.95, parent="h", legs=UP_LEGS)
    forest = build_forest([top, a, b])
    tree = best_tree_through(forest, "h", S)
    assert tree is not None
    assert tree.ids == ("h", "b")  # the best tree leaves the 4h top out, yet it is nested
    assert find_conflicts(forest, S, ALL) == []


def test_a_top_that_is_not_below_the_higher_top_is_still_a_conflict() -> None:
    top = node("h", D1, Degree.PRIMARY)
    a = node("a", H4, Degree.INTERMEDIATE, rank=1, score=0.40, legs=DOWN_LEGS)  # a root
    b = node("b", H4, Degree.INTERMEDIATE, rank=2, score=0.95, parent="h", legs=UP_LEGS)
    (c,) = find_conflicts(build_forest([top, a, b]), S, ALL)
    assert (c.lower_id, c.lower_move) == ("a", Direction.DOWN)


def test_ancestors_are_found_through_a_chain_and_a_cycle_ends_the_walk() -> None:
    from swellchart.waves.trees import _is_ancestor

    top = node("h", W1, Degree.CYCLE)
    mid = node("m", D1, Degree.PRIMARY, parent="h")
    low = node("l", H4, Degree.INTERMEDIATE, parent="m")
    forest = build_forest([top, mid, low])
    assert _is_ancestor(forest, "h", "l")
    assert not _is_ancestor(forest, "l", "h")
    assert not _is_ancestor(forest, "x", "l")
    loop_a = node("p", D1, Degree.PRIMARY, parent="q")
    loop_b = node("q", H4, Degree.INTERMEDIATE, parent="p")
    assert not _is_ancestor(build_forest([loop_a, loop_b]), "z", "q")


def test_a_complete_count_is_described_with_its_patterns_name_in_words() -> None:
    done = snap(
        "z",
        D1,
        Degree.PRIMARY,
        [(0, 100), (10, 110), (20, 103), (30, 111.5), (40, 105.5), (50, 112.5)],
        pattern=Pattern.ENDING_DIAGONAL,
        in_progress=False,
    )
    assert describe(done) == "ending diagonal complete"
