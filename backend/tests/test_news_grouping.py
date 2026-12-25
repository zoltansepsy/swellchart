"""The same story from several sources."""

from __future__ import annotations

from datetime import timedelta

from swellchart.domain import NewsSource
from swellchart.news.grouping import Member, find_story, words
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
