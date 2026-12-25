"""The same story from several sources, by shared title words. A wrong join does harm: a story is
listed at its first headline's time, so later news would sit under an earlier one. So a join is
missed rather than made wrongly: the titles need a telling word in common, and must not name
different things or opposite outcomes."""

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


def _listed(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Words of this beat that many different stories share: they cannot carry a join alone.
_BEAT = _listed("""
fed fomc federal reserve sec cftc commission agency etf etp spot fund asset management trade
trading trader exchange rate interest inflow outflow bill senate congres house law rule
regulation regulator regulatory judge court case lawsuit suit charge fraud scheme settle
settlement fine penalty exploit exploited hack hacked hacker attack attacker drain drained theft
stolen breach protocol bridge chain network token coin stablecoin wallet withdrawal deposit halt
halted pause suspend approve approved approval delay delayed reject rejected decision filing file
propose proposed proposal amendment cut hike raise raised hold steady meeting point basi record
high low rally surge fall drop jump rise gain slide plunge slip data report inflation cpi gdp
bank banking company firm group investor holding launch list listing delist plan return update
expected signal warn announce announced open close support service million billion amid red
green straight proceed dismiss let move largest giant
""")

# Names of things: two titles that both name some, and not the same ones, are about different news.
_ASSETS = {
    "bitcoin": "bitcoin", "btc": "bitcoin", "ether": "ether", "eth": "ether",
    "ethereum": "ether", "solana": "solana", "sol": "solana", "xrp": "xrp", "cardano": "cardano",
    "ada": "cardano", "dogecoin": "dogecoin", "doge": "dogecoin", "bnb": "bnb",
    "litecoin": "litecoin", "ltc": "litecoin", "avalanche": "avalanche", "avax": "avalanche",
    "polkadot": "polkadot", "tron": "tron", "chainlink": "chainlink", "sui": "sui",
    "zcash": "zcash", "usdt": "usdt", "usdc": "usdc", "gold": "gold",
}  # fmt: skip
_FIRMS = _listed("""
coinbase binance kraken okx bybit deribit bitfinex bitstamp gemini upbit bithumb robinhood
blackrock fidelity grayscale vaneck bitwise 21shares proshares franklin invesco wisdomtree
ark hashdex canary microstrategy strategy tether circle ripple metamask uniswap aave
""")
_PEOPLE_AND_PLACES = _listed("""
powell waller bowman jefferson williams goolsbee kashkari daly bostic barr miran hassett warsh
atkins gensler peirce uyeda crenshaw selig pham trump biden vance bessent lutnick saylor musk
buterin armstrong teng zhao
us china japan uk europe eu russia india korea brazil canada germany france hong singapore
texas california york florida
""")
_ADJECTIVES = {
    "american": "us", "british": "uk", "european": "eu", "russian": "russia", "chinese": "china",
    "japanese": "japan", "korean": "korea", "indian": "india", "brazilian": "brazil",
    "canadian": "canada", "german": "germany", "french": "france",
}  # fmt: skip
# Outcomes that contradict each other, row by row.
_OUTCOMES = tuple(
    tuple(re.compile(rf"\b(?:{p})\b") for p in row)
    for row in (
        (r"approv\w*", r"delay\w*|postpon\w*|defers?", r"reject\w*|den(?:y|ies|ied)"),
        (
            r"cuts?|lowers?|lowered",
            r"holds?|held|steady|unchanged|paus\w+",
            r"raises?|raised|hik\w+",
        ),
        (r"inflows?", r"outflows?"),
        (
            r"dismiss\w*|toss\w*|drops? (?:the )?(?:case|lawsuit|suit|charges)",
            r"proceed\w*|advanc\w+",
        ),
        (
            r"ris(?:e|es|ing)|rose|jump\w*|gain\w*|surg\w+|climb\w*|rall\w+",
            r"fall\w*|fell|drop(?:s|ped)?|slid\w*|slip\w*|plung\w+|tumbl\w+|sink\w*",
        ),
        (r"buys?|bought", r"sells?|sold"),
        (r"ban\w*|blocks?|blocked", r"allows?|allowed|lifts?"),
        (r"wins?|won", r"loses?|lost"),
    )
)
_NUMBER = re.compile(
    r"(\$)?(\d[\d,]*(?:\.\d+)?) ?"
    r"(%|percent\b|basis[ -]points?\b|bps\b|(?:k|m|bn|b|t|thousand|million|billion|trillion)\b)?"
)
_SCALE = {
    "k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "bn": 1e9, "b": 1e9, "billion": 1e9,
    "t": 1e12, "trillion": 1e12,
}  # fmt: skip


def _amounts(text: str) -> frozenset[tuple[str, float]]:
    """Sums, shares and rate steps; bare numbers (years, counts) are not compared."""
    found = set()
    for money, digits, unit in _NUMBER.findall(text):
        if not money and not unit:
            continue
        value = float(digits.replace(",", ""))
        if unit in _SCALE:
            found.add(("sum", value * _SCALE[unit]))
        elif unit:
            found.add(("share" if unit in ("%", "percent") else "points", value))
        else:
            found.add(("sum", value))
    return frozenset(found)


def _facts(title: str) -> list[frozenset[object]]:
    text = re.sub(r"['’]s\b", "", title.lower().replace("u.s.", "us"))
    tokens = {_ADJECTIVES.get(t, t) for t in re.findall(r"[a-z0-9]+", text)}
    return [
        frozenset(_ASSETS[t] for t in tokens & _ASSETS.keys()),
        frozenset(tokens & _FIRMS),
        frozenset(tokens & _PEOPLE_AND_PLACES),
        frozenset(_amounts(text)),
        *(frozenset(i for i, p in enumerate(row) if p.search(text)) for row in _OUTCOMES),
    ]


def conflict(first: str, second: str) -> bool:
    """Both titles name an asset, firm, person, place, amount or outcome, and not the same."""
    return any(a and b and a != b for a, b in zip(_facts(first), _facts(second), strict=True))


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
    title words with it, when that is enough and one of them is telling, within a day, not already
    told by this source, and with nothing in it that the new title contradicts."""
    mine = words(title)
    shut = {m.story_id for m in members if m.source is source or conflict(title, m.title)}
    best: tuple[float, datetime, int] | None = None  # (-overlap, story_at, story_id)
    for member in members:
        if member.story_id in shut or abs(listed_at - member.story_at) > WINDOW:
            continue
        theirs = words(member.title)
        shared = mine & theirs
        if len(shared) < MIN_SHARED or shared <= _BEAT:
            continue
        overlap = len(shared) / min(len(mine), len(theirs))
        if overlap < MIN_OVERLAP:
            continue
        found = (-overlap, member.story_at, member.story_id)
        if best is None or found < best:
            best = found
    return None if best is None else best[2]
