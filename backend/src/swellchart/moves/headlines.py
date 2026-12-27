"""The headlines beside a move: what was published around that time. Never its cause.

That is everything the news list shows, and posts of official bodies, headline desks and
`realDonaldTrump` that were held back only because no word matched: a sudden event may move the
price without containing any of the words. One story told by several sources stands once, the
earliest telling, with the number of the others."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from swellchart.news.model import Headline
from swellchart.news.tree.accounts import ACCOUNTS, Role

LEAD = timedelta(minutes=10)  # published this long before the move began, and
AFTER = timedelta(minutes=10)  # this long after it was found
# A feed is read every few minutes: an item of those times may be stored well after them.
LOOK_FOR = timedelta(hours=1)

UNMATCHED_FROM: tuple[str, ...] = tuple(
    sorted(
        {a.handle.lower() for a in ACCOUNTS if a.role in (Role.OFFICIAL, Role.DESK)}
        | {"realdonaldtrump"}
    )
)

_WORD = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]{3,}")
_SAID_BY_ALL = frozenset(
    {"the", "and", "for", "with", "from", "that", "this", "has", "have", "after", "says", "said"}
)
ALIKE = 0.5  # the share of their words two tellings of one story have in common, at least


def window(started_at: datetime, detected_at: datetime) -> tuple[datetime, datetime]:
    """From and to, both included, by the time the news list places a headline at."""
    return started_at - LEAD, detected_at + AFTER


@dataclass(frozen=True, slots=True)
class Told:
    headline: Headline
    similar: int  # further headlines that tell the same


def _words(title: str) -> frozenset[str]:
    return frozenset(_WORD.findall(title.casefold())) - _SAID_BY_ALL or frozenset([title])


def _alike(a: frozenset[str], b: frozenset[str]) -> bool:
    x = {w for w in a if w[0].isdigit()}
    y = {w for w in b if w[0].isdigit()}
    if not (x <= y or y <= x):  # another figure is other news
        return False
    return len(a & b) >= ALIKE * len(a | b)


def distinct(headlines: Iterable[Headline]) -> list[Told]:
    """One for each story, the newest first."""
    stories: list[tuple[frozenset[str], Headline, list[Headline]]] = []
    for headline in sorted(headlines, key=lambda h: (h.first.listed_at, h.first.id)):
        words = _words(headline.latest.title)
        for of, _, more in stories:
            if _alike(of, words):
                more.append(headline)
                break
        else:
            stories.append((words, headline, []))
    return [Told(first, len(more)) for _, first, more in reversed(stories)]


def ids(headlines: Sequence[Headline]) -> list[int]:
    return [h.first.id for h in headlines]
