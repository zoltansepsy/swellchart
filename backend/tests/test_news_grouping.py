"""The same story from several sources."""

from __future__ import annotations

from datetime import timedelta

import pytest

from swellchart.domain import NewsSource
from swellchart.news.grouping import Member, conflict, find_story, words
from tests.news_fakes import NOW

CD, DF = NewsSource.COINDESK, NewsSource.DEFIANT
FIRST = "Sanctioned Norvik banking giant Alphabank rolls out bitcoin trading to all clients"
SECOND = "Norvik's largest bank Alphabank rolls out crypto trading"


def member(title: str = FIRST, story: int = 1, source: NewsSource = CD, hours: int = 0) -> Member:
    return Member(story, NOW + timedelta(hours=hours), source, title)


def test_words() -> None:
    assert words("Bitcoin's Prices: the 2 big ETFs rose $50k this week") == {"big", "etf", "rose"}


def test_two_tellings_join() -> None:
    assert find_story(DF, SECOND, NOW, [member()]) == 1


def test_different_news_stays_apart() -> None:
    sec = (
        "SEC Proposes Amendments to Broker-Dealer Financial Responsibility Requirements for "
        "Crypto Assets"
    )
    cftc = (
        "CFTC Staff Issues Advisory Concerning the Use of Crypto Assets to Satisfy Financial "
        "Resources Requirements"
    )
    assert find_story(NewsSource.CFTC, cftc, NOW, [member(sec, source=NewsSource.SEC)]) is None
    assert find_story(DF, "Bitcoin price: market says new week", NOW, [member()]) is None


def test_a_source_tells_a_story_once() -> None:
    assert find_story(CD, SECOND, NOW, [member()]) is None
    told = [member(), member(SECOND, source=DF)]
    assert find_story(DF, FIRST, NOW, told) is None


def test_within_a_day() -> None:
    assert find_story(DF, SECOND, NOW, [member(hours=-24)]) == 1
    assert find_story(DF, SECOND, NOW, [member(hours=-25)]) is None


def test_the_better_of_two() -> None:
    weak = member("Alphabank rolls trading desks into a clearing venture", story=1)
    strong = member(SECOND, story=2)
    assert find_story(DF, SECOND, NOW, [weak, strong]) == 2
    twins = [member(SECOND, story=3), member(SECOND, story=2, hours=-1)]
    assert find_story(DF, SECOND, NOW, twins) == 2  # the older story


# Different news in like words: none may join.
APART = {
    "hold against cut": (
        "Fed expected to hold interest rates steady at today's meeting",
        "Fed cuts interest rates by 25 basis points at today's meeting",
    ),
    "one asset's flows against another's": (
        "Spot Bitcoin ETFs see $210M in outflows",
        "Spot Ether ETFs see $90M in inflows after three red days",
    ),
    "approval of one, delay of another": (
        "SEC approves spot Solana ETF from Example Asset Management",
        "SEC delays decision on spot XRP ETF from Example Asset Management",
    ),
    "one exchange's lawsuit and another's": (
        "Judge dismisses lawsuit against Coinbase",
        "Judge lets lawsuit against Binance proceed",
    ),
    "inflows against outflows": (
        "Norvik fund records heavy weekly inflows from pension clients",
        "Norvik fund records heavy weekly outflows from pension clients",
    ),
    "approve against reject": (
        "Norvik regulator approves Alphabank custody application",
        "Norvik regulator rejects Alphabank custody application",
    ),
    "raise against cut": (
        "Norvik central bank raises rates, citing Alphabank strain",
        "Norvik central bank cuts rates, citing Alphabank strain",
    ),
    "dismissed against going on": (
        "Norvik judge dismisses Alphabank investor lawsuit over listing",
        "Norvik judge lets Alphabank investor lawsuit over listing proceed",
    ),
    "other amounts": (
        "Alphabank says hackers drained $5 million from Norvik vaults",
        "Alphabank says hackers drained $47 million from Norvik vaults",
    ),
    "other people": (
        "Powell says Norvik stress poses limited risk to lenders",
        "Waller says Norvik stress poses limited risk to lenders",
    ),
    "other accused, all else everyday words": (
        "SEC charges John Sample with investor fraud scheme",
        "SEC charges Jane Doe with investor fraud scheme",
    ),
    "other protocols, all else everyday words": (
        "Exploit drains Foo bridge protocol tokens",
        "Exploit drains Bar bridge protocol tokens",
    ),
    "up against down": (
        "Norvik miner Alphahash shares surge after quarterly production numbers",
        "Norvik miner Alphahash shares plunge after quarterly production numbers",
    ),
    "other issuers": (
        "Fidelity files amended Norvik staking product paperwork",
        "VanEck files amended Norvik staking product paperwork",
    ),
    "other places": (
        "Japan weighs Alphabank stablecoin pilot licensing framework",
        "Brazil weighs Alphabank stablecoin pilot licensing framework",
    ),
}


@pytest.mark.parametrize(("first", "second"), APART.values(), ids=APART)
def test_different_news_in_like_words(first: str, second: str) -> None:
    assert find_story(DF, second, NOW, [member(first)]) is None
    assert find_story(DF, first, NOW, [member(second)]) is None


def test_one_contradiction_shuts_the_whole_story() -> None:
    story = [
        member(SECOND),
        member("Alphabank drops crypto trading plan after $5M loss", source=DF),
    ]
    other = "Norvik's Alphabank rolls out crypto trading after $7M round"
    assert find_story(NewsSource.SEC, other, NOW, story) is None


def test_two_tellings_of_one_event_do_not_contradict() -> None:
    assert not conflict("Venue loses $80 million in hack", "Venue says it lost more than $80M")
