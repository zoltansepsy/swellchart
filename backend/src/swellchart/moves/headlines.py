"""The headlines beside a move: what was published around that time. Never its cause.

That is everything the news list shows, and posts of official bodies, headline desks and
`realDonaldTrump` that were held back only because no word matched: a sudden event may move the
price without containing any of the words. Each stands as it read when the move was found. Only
the same title told twice is joined: titles that share words may say opposite things."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from swellchart.news.model import Headline, Row
from swellchart.news.tree.accounts import ACCOUNTS, Role

LEAD = timedelta(minutes=10)  # published this long before the move began, and
AFTER = timedelta(minutes=10)  # this long after it was found
# A feed is read every few minutes: an item of those times may be stored well after them.
LOOK_FOR = timedelta(hours=1)
MOST = 30  # beside one move in an answer: more is not read

UNMATCHED_FROM: tuple[str, ...] = tuple(
    sorted(
        {a.handle.lower() for a in ACCOUNTS if a.role in (Role.OFFICIAL, Role.DESK)}
        | {"realdonaldtrump"}
    )
)

_LINK = re.compile(r"(?:https?://|www\.)\S+")
# Numbers keep their sign and decimals, and what they count: "-0.5%" is not "0.5".
_WORD = re.compile(r"(?<![\w.])[+\-\u2212]?\d+(?:[.,]\d+)*|\d+|[^\W\d_]+|[%$\u20ac\u00a3]")
_LEADS = (("breaking", "news"), ("breaking",), ("just", "in"), ("urgent",), ("alert",))


def window(started_at: datetime, detected_at: datetime) -> tuple[datetime, datetime]:
    """From and to, both included: when a headline was published, or took its place in the list."""
    return started_at - LEAD, detected_at + AFTER


def read_until(detected_at: datetime) -> datetime:
    """The latest place in the list of an item of the window whose source was read late."""
    return detected_at + LOOK_FOR


def as_of(headline: Headline, at: datetime) -> Row:
    """The version that was there at `at`; of an item that came later, its first."""
    return next((v for v in reversed(headline.versions) if v.received_at <= at), headline.first)


def published(headline: Headline) -> datetime:
    first = headline.first
    return min(first.published_at or first.listed_at, first.listed_at)


@dataclass(frozen=True, slots=True)
class Told:
    headline: Headline  # the earliest telling
    shown: Row  # its version to show
    others: tuple[Headline, ...]  # further headlines with the same title

    @property
    def ids(self) -> list[int]:
        return [h.first.id for h in (self.headline, *self.others)]


def title_words(title: str) -> tuple[str, ...]:
    """What has to be equal for two titles to be one: the words and numbers in their order,
    without case, punctuation, links and lead words."""
    words = _WORD.findall(_LINK.sub(" ", title).casefold())
    while lead := next((n for n in _LEADS if tuple(words[: len(n)]) == n), None):
        del words[: len(lead)]
    return tuple(words) or (title,)


def distinct(headlines: Iterable[Headline], detected_at: datetime) -> list[Told]:
    """One for each title, the newest first."""
    stories: dict[tuple[str, ...], list[Headline]] = {}
    for headline in sorted(headlines, key=lambda h: (h.first.listed_at, h.first.id)):
        stories.setdefault(title_words(as_of(headline, detected_at).title), []).append(headline)
    return [
        Told(first, as_of(first, detected_at), tuple(others))
        for first, *others in reversed(stories.values())
    ]


def nearest(told: Sequence[Told], started_at: datetime, limit: int = MOST) -> list[Told]:
    """At most `limit`, those published nearest to the start of the move, in the order given."""
    closest = sorted(told, key=lambda t: abs(published(t.headline) - started_at))[:limit]
    kept = {t.headline.first.id for t in closest}
    return [t for t in told if t.headline.first.id in kept]


def ids(headlines: Sequence[Headline]) -> list[int]:
    return [h.first.id for h in headlines]
