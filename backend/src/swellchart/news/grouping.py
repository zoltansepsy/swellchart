"""The same story from several sources, by shared title words. Simple on purpose: a wrong join
hides nothing, since every headline of a story can be opened."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from swellchart.domain import NewsSource

WINDOW = timedelta(hours=24)
MIN_SHARED = 3
MIN_OVERLAP = 0.4

_STOP = frozenset(  # words that say nothing about which story it is
    """the and for with from into over under about after before amid near than that this these
    those its his her their our your are was were been being has have had will would can could may
    might not but out off all any one two how why what when who now just more most less per via as
    say says said new week weeks year years month months day days today first last back still
    bitcoin btc ether ethereum eth crypto cryptocurrency cryptocurrencies market price percent
    million billion""".split()  # noqa: SIM905 - easier to read and extend as text
)
_AMOUNT = re.compile(r"\d+(?:k|m|b|bn|t|x)")


def words(title: str) -> frozenset[str]:
    text = re.sub(r"['’]s\b", "", title.lower())
    found = set()
    for word in re.findall(r"[a-z0-9]+", text):
        if len(word) < 3 or word in _STOP or word.isdigit() or _AMOUNT.fullmatch(word):
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        if word not in _STOP:
            found.add(word)
    return frozenset(found)


@dataclass(frozen=True, slots=True)
class Member:
    """A headline already in a story."""

    story_id: int
    story_at: datetime  # when the story's first headline is listed
    source: NewsSource
    title: str


def find_story(
    source: NewsSource, title: str, listed_at: datetime, members: Sequence[Member]
) -> int | None:
    """The story a new headline joins, if any: the one holding the member that shares the most
    title words with it, when that is enough, within a day, and not already told by this source."""
    mine = words(title)
    taken = {m.story_id for m in members if m.source is source}
    best: tuple[float, datetime, int] | None = None  # (-overlap, story_at, story_id)
    for member in members:
        if member.story_id in taken or abs(listed_at - member.story_at) > WINDOW:
            continue
        theirs = words(member.title)
        shared = len(mine & theirs)
        if shared < MIN_SHARED:
            continue
        overlap = shared / min(len(mine), len(theirs))
        if overlap < MIN_OVERLAP:
            continue
        found = (-overlap, member.story_at, member.story_id)
        if best is None or found < best:
            best = found
    return None if best is None else best[2]
