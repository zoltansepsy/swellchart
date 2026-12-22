"""How two timeframes that disagree are worded, for the message and for the model: no line may
state a direction for a top count other than its own."""

from __future__ import annotations

import random
import re
from zoneinfo import ZoneInfo

from swellchart.copilot.brief.facts import Section, facts_text
from swellchart.copilot.brief.text import BriefView, render_brief
from swellchart.domain import Degree, Direction, Pattern
from swellchart.settings import AnalysisSettings
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.trees import next_move
from tests.brief_fakes import BAR, D1, DAY, DOWN, H1, H4, UP, brief_world
from tests.data_fakes import BINANCE
from tests.nest_fakes import snap

# "4h implies up" and "4h top count implies up" claim the timeframe's top count; "a 4h count in
# its tree implying down" does not.
_CLAIM = re.compile(r"\b(1w|1d|4h|1h|15m) (?:top count )?impl(?:ies|ying) (up|down)\b")


def section(counts: list[Snapshot]) -> Section:
    w = brief_world()
    w.reader.sets = {BAR: counts, BAR - DAY: list(counts)}
    return w.builder().counts(BINANCE, BAR, AnalysisSettings(), BAR)


def both_texts(s: Section) -> tuple[str, str]:
    view = BriefView(BAR, BAR, ZoneInfo("UTC"), (s,), (), (), ())
    return render_brief(view).body, facts_text(s.facts)


def test_a_count_inside_the_higher_tree_is_named_as_such() -> None:
    day = snap("btc-1d-000001", D1, Degree.PRIMARY, UP)
    inside = snap(  # a complete zigzag up: the next move is down
        "btc-4h-000002",
        H4,
        Degree.INTERMEDIATE,
        UP,
        pattern=Pattern.ZIGZAG,
        in_progress=False,
        rank=2,
        parent_id=day.id,
    )
    top = snap("btc-4h-000001", H4, Degree.INTERMEDIATE, UP)
    s = section([day, top, inside])
    assert (next_move(day), next_move(top), next_move(inside)) == (
        Direction.UP,
        Direction.UP,
        Direction.DOWN,
    )
    [conflict] = s.facts.conflicts
    assert conflict.via == "tree"
    message, prompt = both_texts(s)
    words = (
        "1d top count has a 4h count in its tree implying down; "
        "the 4h top count implies up and is not nested in it"
    )
    assert f"The {words}." in message
    assert f"- the {words}" in prompt
    assert "1d implies down" not in message + prompt


def test_two_top_counts_that_disagree() -> None:
    day = snap("btc-1d-000001", D1, Degree.PRIMARY, UP)
    four = snap(
        "btc-4h-000001",
        H4,
        Degree.INTERMEDIATE,
        DOWN,
        pattern=Pattern.ZIGZAG,
        direction=Direction.DOWN,
    )
    s = section([day, four])
    [conflict] = s.facts.conflicts
    assert conflict.via == "top"
    message, prompt = both_texts(s)
    assert "1d implies up, 4h implies down." in message
    assert "- 1d implies up, 4h implies down" in prompt


def _count(rng: random.Random, sid: str, tf: object, degree: Degree, rank: int,
           parents: list[str]) -> Snapshot:  # fmt: skip
    up = rng.random() < 0.5
    complete = rng.random() < 0.4
    return snap(
        sid,
        tf,  # type: ignore[arg-type]
        degree,
        UP if up else DOWN,
        pattern=Pattern.ZIGZAG,
        direction=Direction.UP if up else Direction.DOWN,
        in_progress=not complete,
        rank=rank,
        score=rng.uniform(0.2, 0.9),
        parent_id=rng.choice(parents) if parents and rng.random() < 0.7 else None,
    )


def test_no_line_contradicts_a_top_counts_next_move() -> None:
    rng = random.Random(33)  # noqa: S311 - a fixed world
    seen: set[str] = set()
    levels = ((D1, Degree.PRIMARY), (H4, Degree.INTERMEDIATE), (H1, Degree.MINOR))
    for _ in range(400):
        counts: list[Snapshot] = []
        parents: list[str] = []
        for tf, degree in levels:
            here = [
                _count(rng, f"btc-{tf.value}-00000{rank}", tf, degree, rank, parents)
                for rank in (1, 2, 3)[: rng.randint(1, 3)]
            ]
            counts += here
            parents = [s.id for s in here]
        s = section(counts)
        stated = {c.timeframe.value: c.next_move.value for c in s.facts.counts}
        seen |= {c.via for c in s.facts.conflicts}
        for text in both_texts(s):
            for tf_name, move in _CLAIM.findall(text):
                assert stated[tf_name] == move, text
    assert seen == {"tree", "top"}
