"""What a Tree News message becomes and whether it is shown. Every example is invented."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from swellchart.domain import NewsAbout, NewsHeldBack, NewsKind, NewsSource, NewsTopic
from swellchart.news.sources import name_of
from swellchart.news.store import MemoryNewsStore
from swellchart.news.tree import intake, parse, rules
from swellchart.news.tree.accounts import ACCOUNTS, account_of
from tests.news_fakes import NOW
from tests.tree_fakes import article, notice, number, post, quoting, truth

SHOWN = None
ACCOUNT, REPLY, REPOST = NewsHeldBack.ACCOUNT, NewsHeldBack.REPLY, NewsHeldBack.REPOST
THREAD, WORDS = NewsHeldBack.THREAD, NewsHeldBack.WORDS
OUTLET, KIND = NewsHeldBack.OUTLET, NewsHeldBack.KIND
WU, ZACH, SEC, DESK = "WuBlockchain", "zachxbt", "SECGov", "DeItaone"
NOBODY = "invented_person"


def blog(title: str, host: str) -> dict[str, Any]:
    return article(title, f"https://{host}/invented-story")


EXAMPLES: list[tuple[str, dict[str, Any], NewsHeldBack | None]] = [
    ("bitcoin", post(WU, "Bitcoin does something"), SHOWN),
    ("btc", post(DESK, "BTC spikes on invented news"), SHOWN),
    ("ether", post(WU, "Ethereum developers set a date"), SHOWN),
    ("crypto word", post(DESK, "Invented bank to hold crypto for clients"), SHOWN),
    ("stablecoin", post(WU, "A new stablecoin is announced"), SHOWN),
    ("exchange name and a coin", post("binance", "Binance will list a bitcoin pair"), SHOWN),
    ("own name only, exchange", post("binance", "Binance will list a new token"), WORDS),
    ("own name, greeting", post("binance", "Good morning from Binance! Tag a friend"), WORDS),
    ("own name, hiring", post("coinbase", "Coinbase is hiring"), WORDS),
    ("another exchange's name", post("binance", "Kraken halts withdrawals"), SHOWN),
    ("the fed's contest", post("federalreserve",
                               "Federal Reserve Board announces winners of its student contest"),
     WORDS),
    ("the fed's own house", post("federalreserve", "FOMC names a new education lead"), WORDS),
    ("own name in a notice", notice("OKX scheduled system upgrade"), WORDS),
    ("fed", post(DESK, "Fed holds interest rates"), SHOWN),
    ("fomc", post(DESK, "FOMC minutes are out"), SHOWN),
    ("us cpi", post(DESK, "US CPI comes in at 3%"), SHOWN),
    ("us tariffs", post(DESK, "United States announces new tariffs"), SHOWN),
    ("etf", post("EricBalchunas", "A spot bitcoin ETF starts trading"), SHOWN),
    ("handle without case", post("wublockchain", "Bitcoin does something"), SHOWN),
    ("hack by a researcher", post(ZACH, "Invented bridge exploited for $12M"), SHOWN),
    ("hack by a reporter", post(WU, "Wallet drained in an invented attack"), SHOWN),
    ("hack by an official", post(SEC, "Hackers drained a wallet of $3 million"), WORDS),
    ("official, no word", post(SEC, "The Commission meets on Tuesday"), WORDS),
    ("own name only", post("CFTC", "CFTC names a new director"), WORDS),
    ("chatter", post(WU, "Good morning everyone"), WORDS),
    ("abroad", post(DESK, "Japan CPI rises"), WORDS),
    ("roundup", post(WU, "Crypto market news wrap: bitcoin and more"), WORDS),
    ("bitcoin cash is not bitcoin", post(DESK, "Bitcoin Cash moves"), WORDS),
    ("unknown account", post(NOBODY, "Bitcoin to the moon"), ACCOUNT),
    ("unknown, hack", post(NOBODY, "Invented exchange hacked"), ACCOUNT),
    ("look-alike handle", post("SECGov_", "SEC approves a bitcoin ETF"), ACCOUNT),
    ("reply flag", post(WU, "Bitcoin indeed", isReply=True), REPLY),
    ("reply by its start", post(WU, "@invented_person bitcoin indeed"), REPLY),
    ("repost flag", post(WU, "Bitcoin indeed", isRetweet=True), REPOST),
    ("repost by its start", post(WU, "RT @invented_person: bitcoin"), REPOST),
    ("thread", post(WU, "Also, bitcoin", isSelfReply=True), THREAD),
    ("thread before reply", post(WU, "Also, bitcoin", isSelfReply=True, isReply=True), THREAD),
    ("form before account", post(NOBODY, "Bitcoin indeed", isReply=True), REPLY),
    ("quote with nothing to cut", post(WU, "Bitcoin indeed", isQuote=True), REPOST),
    ("quote cut off", post(WU, "Bitcoin indeed\n>> @x: other words", isQuote=True), SHOWN),
    ("the word is in the quote", post(WU, "Look at this\n>> @x: bitcoin"), WORDS),
    ("exchange notice", notice(), SHOWN),
    ("listing notice", notice("Invented exchange will list a bitcoin pair"), SHOWN),
    ("notice without a word", notice("Scheduled system upgrade"), WORDS),
    ("notice from a status page", notice(url="https://status.coinbase.com/incidents/x"), OUTLET),
    ("treasury", article("Treasury acts on crypto mixers", "https://home.treasury.gov/a"), SHOWN),
    ("justice", article("Crypto founder charged", "https://www.justice.gov/a"), SHOWN),
    ("sec page", article("SEC charges a crypto firm", "https://www.sec.gov/a"), OUTLET),
    ("fed page", article("Federal Reserve issues FOMC statement",
                         "https://www.federalreserve.gov/a"), OUTLET),
    ("government without a word", article("New staff", "https://www.justice.gov/b"), WORDS),
    ("coindesk", blog("Bitcoin does something", "www.coindesk.com"), SHOWN),
    ("cointelegraph", blog("Bitcoin does something", "cointelegraph.com"), SHOWN),
    ("any outlet", blog("Ether does something", "news.example.com"), SHOWN),
    ("article without a word", blog("Good morning", "news.example.com"), WORDS),
    ("article of a roundup", blog("Crypto market news wrap", "news.example.com"), WORDS),
    ("article on x", blog("Bitcoin does something", "x.com"), KIND),
    ("article on a subdomain of x", blog("Bitcoin does something", "news.twitter.com"), KIND),
    ("article by number", blog("Bitcoin does something", "127.0.0.1"), KIND),
    ("article without a dot", blog("Bitcoin does something", "intranet"), KIND),
    ("article not https", article("Bitcoin", "http://news.example.com/a"), KIND),
    ("article with a login", article("Bitcoin", "https://u@news.example.com/a"), KIND),
    ("no source, no post", {"_id": "u1", "title": "Bitcoin", "url": "https://example.com"}, KIND),
    ("unknown source word", {"_id": "u2", "title": "Bitcoin", "source": "Proposals"}, KIND),
    ("x link without a number", {"_id": "u3", "title": "Bitcoin", "link": "https://x.com/a"}, KIND),
]  # fmt: skip


@pytest.mark.parametrize(("name", "message", "held"), EXAMPLES, ids=[e[0] for e in EXAMPLES])
def test_the_examples(name: str, message: dict[str, Any], held: NewsHeldBack | None) -> None:
    item = parse.read(message)
    assert isinstance(item, parse.Parsed)
    found, labels = rules.judge(item)
    assert found is held
    # Shown is having a subject.
    assert bool(labels.about) is (held is None)


def test_there_are_many_examples() -> None:
    assert len(EXAMPLES) >= 50


def test_a_post() -> None:
    message = post(WU, "  Bitcoin&amp;Ether <b>move</b>‮\n now ")
    item = parse.read(message)
    assert isinstance(item, parse.Parsed)
    assert (item.key, item.kind, item.author) == (number(), NewsKind.POST, WU)
    assert item.title == "Bitcoin&Ether move now"
    assert item.link == f"https://x.com/{WU}/status/{number()}"
    assert (item.published_at, item.relayed_at) == (NOW, NOW)
    found, labels = rules.judge(item)
    assert (found, labels.about) == (None, (NewsAbout.BITCOIN, NewsAbout.ETHER))


@pytest.mark.parametrize(
    ("change", "title"),
    [
        ({"en": "Bitcoin in English"}, "Bitcoin in English"),
        ({"body": "", "title": "Name (@WuBlockchain): Bitcoin joined"}, "Bitcoin joined"),
        ({"body": "Bitcoin up\n\nQuote [@x] other words"}, "Bitcoin up"),
        ({"body": "Name (@wublockchain): Bitcoin up"}, "Bitcoin up"),
        (
            {"body": "Bitcoin fund with Alice (@alice): approved"},
            "Bitcoin fund with Alice (@alice): approved",
        ),
        ({"body": "Bitcoin &amp;amp; more"}, "Bitcoin &amp; more"),
        ({"body": "Bitcoin " * 100}, ("Bitcoin " * 100)[:299].rstrip() + "…"),
    ],
)
def test_the_text_of_a_post(change: dict[str, str], title: str) -> None:
    item = parse.read(post() | change)
    assert isinstance(item, parse.Parsed)
    assert item.title == title


@pytest.mark.parametrize("message", [post(text=""), post(text="​  "), notice(title=" <i></i> ")])
def test_an_item_without_text_is_skipped(message: dict[str, Any]) -> None:
    found = parse.read(message)
    assert isinstance(found, parse.Skipped)
    assert found.no_text


@pytest.mark.parametrize(
    "raw",
    [
        "pong",
        "[1]",
        "null",
        "{",
        "[" * 100_000,
        b"\xff\xfe",
        '{"user": "x"}',
        '{"title": 5, "body": {}}',
        '{"title": "Bitcoin"}',  # no id and no link: nothing to tell two apart
    ],
)
def test_what_is_not_an_item(raw: str | bytes) -> None:
    found = parse.read_raw(raw)
    assert isinstance(found, parse.Skipped)
    assert not found.no_text


def test_field_names_are_made_safe_for_the_log() -> None:
    found = parse.read({"<b>Bitcoin went up today, says who?": 1, "a" * 100: 2})
    assert isinstance(found, parse.Skipped)
    assert all(re.fullmatch(r"[A-Za-z0-9_?]{1,30}", f) for f in found.fields)


@pytest.mark.parametrize(
    "url",
    [
        "http://www.okx.com/a",
        "https://okx.com.example.net/a",
        "https://user:pass@okx.com/a",
        "javascript:alert(1)",
        "https://оkx.com/a",  # a Cyrillic letter
        "https://example.com/a",
        "https://[",
    ],
)
def test_a_link_is_kept_only_when_listed_and_https(url: str) -> None:
    item = parse.read(notice(url=url))
    assert isinstance(item, parse.Parsed)
    assert item.link is None


def test_hostile_types_do_not_raise() -> None:
    for change in (
        {"time": 1e300},
        {"time": "now"},
        {"info": "no"},
        {"source": ["x"]},
        {"_id": {}, "link": "https://x.com/a/status/99999999999999999999"},
    ):
        parse.read(post() | change)
    long = parse.read(notice(ident="i" * 1000, url=""))
    assert isinstance(long, parse.Parsed)
    assert long.key.startswith("sha256:")


def test_an_article_is_told_apart_by_trees_id() -> None:
    item = parse.read(article("Bitcoin", "https://decrypt.co/1/story?id=2&utm_source=x#top"))
    assert isinstance(item, parse.Parsed)
    assert (item.key, item.published_at) == ("a1", None)
    assert item.link == "https://decrypt.co/1/story?id=2#top"


def test_the_topic_of_a_hack() -> None:
    item = parse.read(post(ZACH, "Invented bridge exploited for $12M"))
    assert isinstance(item, parse.Parsed)
    assert rules.judge(item)[1].topic is NewsTopic.HACK_OUTAGE


def test_the_account_list_is_well_formed() -> None:
    handles = [a.handle.lower() for a in ACCOUNTS]
    assert len(set(handles)) == len(handles)
    assert 20 <= len(handles) <= 60
    for account in ACCOUNTS:
        assert re.fullmatch(r"[A-Za-z0-9_]{1,15}", account.handle), account.handle
        assert 10 <= len(account.why) <= 100
        assert account_of(account.handle.upper()) is account
    assert account_of(None) is None


@pytest.mark.parametrize(
    "body",
    [
        "Bitcoin look\n&gt;&gt; @x: ether words",
        "Bitcoin look<br>>> @x: ether words",
        "Bitcoin look<p>>> @x: ether words</p>",
        "Bitcoin look\r\n  ↘️ Quote @x: ether words",
        "Bitcoin look\u2028↘ Quote [@x] ether words",
        "Bitcoin look >>@x: ether words",
        "Bitcoin look\n> @x ether words",
        "Bitcoin look\nQuote: ether words",
        "Bitcoin look<blockquote>ether words</blockquote>",
        "Bitcoin look\n>\u200b> @x ether words",
    ],
)
def test_a_quote_is_cut_off(body: str) -> None:
    item = parse.read(post() | {"body": body, "info": {"isQuote": True}})
    assert isinstance(item, parse.Parsed)
    assert (item.title, item.quoted) == ("Bitcoin look", False)


@pytest.mark.parametrize(
    "body",
    [
        ">> @x: bitcoin words",
        "Quote [@x]: bitcoin words",
        "&gt;&gt; bitcoin words",
        "↘️ Quote @x: bitcoin words",
    ],
)
def test_a_quote_alone_is_not_the_accounts_text(body: str) -> None:
    found = parse.read(post() | {"body": body})
    assert isinstance(found, parse.Skipped)
    assert found.no_text


def test_a_quote_in_one_field_only_holds_the_post() -> None:
    item = parse.read(post() | {"en": "Bitcoin in English", "body": "Bitcoin\n>> @x: words"})
    assert isinstance(item, parse.Parsed)
    assert rules.judge(item)[0] is REPOST


@pytest.mark.parametrize(
    ("title", "held"),
    [
        ("Name (@nobody)", ACCOUNT),
        ("Name (@nobody): Bitcoin (@WuBlockchain)", ACCOUNT),
        ("Name (@wublockchain)", SHOWN),
        ("Name (@WuBlockchain): with (@other)", SHOWN),
    ],
)
def test_a_title_that_names_another_account(title: str, held: NewsHeldBack | None) -> None:
    item = parse.read(post() | {"title": title})
    assert isinstance(item, parse.Parsed)
    assert rules.judge(item)[0] is held


@pytest.mark.parametrize(
    "url",
    [
        None,
        "https://evil.example/a",
        "http://www.okx.com/a",
        "http://www.justice.gov/a",
        "https://x@www.justice.gov/a",
        "javascript://www.justice.gov/a",
    ],
)
def test_no_notice_or_government_item_without_a_checked_link(url: str | None) -> None:
    message = notice("Binance halts bitcoin withdrawals", url=url or "")
    for source in ("Exchanges", None):
        item = parse.read(message | {"source": source})
        assert isinstance(item, parse.Parsed)
        assert (item.kind, rules.judge(item)[0]) == (NewsKind.UNKNOWN, KIND)
    blogged = parse.read(message | {"source": "Blogs"})
    assert isinstance(blogged, parse.Parsed)
    assert blogged.kind not in (NewsKind.NOTICE, NewsKind.GOVERNMENT)


def test_a_government_host_is_no_exchange_notice() -> None:
    item = parse.read(notice(url="https://www.justice.gov/a"))
    assert isinstance(item, parse.Parsed)
    assert item.kind is NewsKind.GOVERNMENT


@pytest.mark.parametrize(
    ("title", "topic"),
    [
        ("Binance launches a USDT leveraged ETF contract", NewsTopic.EXCHANGE),
        ("Binance lists a spot bitcoin ETF contract", NewsTopic.ETF),
    ],
)
def test_an_exchange_notice_is_not_etf_news(title: str, topic: NewsTopic) -> None:
    item = parse.read(notice(title, url="https://www.binance.com/en/support/a"))
    assert isinstance(item, parse.Parsed)
    found, labels = rules.judge(item)
    assert (found, labels.topic) == (None, topic)


def test_tracking_parts_of_a_link_are_left_out() -> None:
    url = "https://www.okx.com/help/a?utm_source=t&id=7&ref=abc&fbclid=1&refresh=1#part"
    item = parse.read(notice(url=url))
    assert isinstance(item, parse.Parsed)
    assert item.link == "https://www.okx.com/help/a?id=7&refresh=1#part"
    bare = parse.read(notice(url="https://www.okx.com/help/a?utm_source=t", ident=""))
    assert isinstance(bare, parse.Parsed)
    assert (bare.key, bare.link) == ("https://www.okx.com/help/a",) * 2


@pytest.mark.parametrize(
    ("link", "name"),
    [
        ("https://www.coindesk.com/a", "CoinDesk"),
        ("https://news.example.com/a", "news.example.com"),
        ("https://coindesk.com.example.net/a", "coindesk.com.example.net"),
        ("https://www.okx.com/help", "OKX"),
        (f"https://x.com/{WU}/status/1", "Tree News"),
        (None, "Tree News"),
    ],
)
def test_the_name_is_the_links_site(link: str | None, name: str) -> None:
    assert name_of(NewsSource.TREE, link) == name
    assert name_of(NewsSource.SEC, link) == "SEC"


def read(message: dict[str, Any]) -> parse.Parsed:
    found = parse.read(message)
    assert isinstance(found, parse.Parsed)
    return found


def of(source: str, title: str, url: str = "", **more: Any) -> dict[str, Any]:
    return {"_id": "t1", "source": source, "title": title, "en": title, "url": url, **more}


def name(item: parse.Parsed) -> str:
    return name_of(NewsSource.TREE, item.link, item.author)


@pytest.mark.parametrize(
    ("source", "title", "shown"),
    [
        ("REUTERS", "REUTERS: Bitcoin does something", "Bitcoin does something"),
        ("The Street", "THE STREET: Bitcoin does something", "Bitcoin does something"),
        ("REUTERS", "MEDIA: Bitcoin does something", "MEDIA: Bitcoin does something"),
        (None, "REUTERS: Bitcoin does something", "REUTERS: Bitcoin does something"),
    ],
)
def test_the_outlets_name_is_no_part_of_the_headline(
    source: str | None, title: str, shown: str
) -> None:
    message = of("Blogs", title, "https://news.example.com/a", sourceName=source)
    assert read(message).title == shown


def test_the_outlets_name_is_no_subject() -> None:
    message = of("Blogs", "CRYPTOSLATE: Ten recipes", "https://a.example/a")
    assert rules.judge(read(message | {"sourceName": "CRYPTOSLATE"}))[0] is WORDS


@pytest.mark.parametrize(
    ("source", "url", "kind", "shown_as"),
    [
        ("Terminal", "", NewsKind.ARTICLE, "Terminal headline, via Tree News"),
        ("Bloomberg", "", NewsKind.ARTICLE, "Bloomberg headline, via Tree News"),
        ("Binance EN", "", NewsKind.NOTICE, "Binance notice, via Tree News"),
        (
            "Binance EN",
            "https://tree.news/preview_article?id=1",
            NewsKind.NOTICE,
            "Binance notice, via Tree News",
        ),
        (
            "usGov",
            "https://www.whitehouse.gov/invented",
            NewsKind.GOVERNMENT,
            "US government release, via Tree News",
        ),
        ("usGov", "", NewsKind.GOVERNMENT, "US government release, via Tree News"),
    ],
)
def test_what_tree_itself_says_of_the_origin(
    source: str, url: str, kind: NewsKind, shown_as: str
) -> None:
    item = read(of(source, "Invented bitcoin statement", url))
    assert (item.kind, item.link, name(item)) == (kind, url or None, shown_as)
    assert rules.judge(item)[0] is None


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/a",
        "https://tree.news/other?id=1",
        "http://tree.news/preview_article?id=1",
    ],
)
def test_a_binance_notice_keeps_no_other_link(url: str) -> None:
    item = read(of("Binance EN", "Invented bitcoin notice", url))
    assert (item.kind, item.link) == (NewsKind.NOTICE, None)


def test_a_binance_notice_of_its_own_name_alone() -> None:
    assert rules.judge(read(of("Binance EN", "Binance will list a new token")))[0] is WORDS


@pytest.mark.parametrize("source", ["Exchanges", "Binance EN", "Blogs"])
def test_a_page_that_members_wrote_is_held_back(source: str) -> None:
    url = "https://www.binance.com/en/square/post/1"
    item = read(of(source, "Invented bitcoin claim", url, sourceName="X"))
    assert (item.kind, rules.judge(item)[0]) == (NewsKind.UNKNOWN, KIND)


def test_an_article_on_trees_own_pages_is_named_by_the_outlet() -> None:
    url = "https://view.tree.news/stories/invented"
    message = of("Blogs", "INVENTED DAILY: Bitcoin story", url, sourceName="INVENTED DAILY")
    item = read(message)
    assert (item.kind, item.title) == (NewsKind.ARTICLE, "Bitcoin story")
    assert name(item) == "INVENTED DAILY, via Tree News"


@pytest.mark.parametrize(
    ("url", "with_title"),
    [
        ("https://news.example.com/", True),
        ("https://news.example.com/list#2", True),
        ("https://news.example.com/a?id=2", False),
    ],
)
def test_two_articles_of_one_address_stay_two(url: str, with_title: bool) -> None:
    keys = {read(article("Bitcoin one", url, ident=n)).key for n in ("a", "b")}
    assert keys == {"a", "b"}
    without = {read(article(t, url, ident="")).key for t in ("Bitcoin one", "Bitcoin two")}
    assert len(without) == (2 if with_title else 1)


@pytest.mark.parametrize(
    "title",
    [
        "What is an invented bitcoin vault?",
        "How to store your bitcoin at home",
        "Why did my invented bitcoin order stall",
        "What is staking and how does it work for ether?",
    ],
)
def test_an_explanation_is_no_news(title: str) -> None:
    assert rules.judge(read(article(title, "https://blog.example.com/a")))[0] is WORDS


@pytest.mark.parametrize(
    "title",
    [
        "What is behind the bitcoin fall",
        "How bitcoin miners are leaving",
        "Why bitcoin rose today",
    ],
)
def test_a_question_in_the_news_stays(title: str) -> None:
    assert rules.judge(read(article(title, "https://news.example.com/a")))[0] is None


def test_a_quoted_post_kept_apart_shows_the_accounts_words() -> None:
    item = read(quoting("Bitcoin indeed", "invented words of someone else about ether"))
    found, labels = rules.judge(item)
    assert (found, item.title, labels.about) == (None, "Bitcoin indeed", (NewsAbout.BITCOIN,))
    assert item.note == "Quotes a post by @invented_other"
    assert item.link == f"https://x.com/{WU}/status/{number()}"


def test_a_quoted_text_that_is_in_the_title_is_not_apart() -> None:
    item = read(quoting("Bitcoin indeed invented quoted words", "invented quoted words"))
    assert (rules.judge(item)[0], item.note) == (REPOST, None)


def test_a_posts_first_paragraph_is_its_title() -> None:
    text = "Invented bitcoin headline https://example.com/a\n\nThe rest names ether."
    item = read(post(WU, text))
    assert item.title == "Invented bitcoin headline"
    assert rules.judge(item)[1].about == (NewsAbout.BITCOIN,)


def test_a_post_on_truth_social() -> None:
    item = read(truth())
    assert (item.kind, item.author, item.published_at) == (NewsKind.POST, "realDonaldTrump", NOW)
    assert item.link == f"https://truthsocial.com/@realDonaldTrump/{item.key}"
    assert (name(item), rules.judge(item)[0]) == ("Tree News", None)
    assert rules.judge(read(truth("invented_person")))[0] is ACCOUNT
    again = truth()
    again["info"]["isRetweet"] = True
    assert rules.judge(read(again))[0] is REPOST


def test_a_copy_from_a_chat_server_is_held_back() -> None:
    message = post(WU, "Bitcoin news") | {"link": "https://discord.com/channels/1/2/3"}
    assert rules.judge(read(message | {"source": "Twitter"}))[0] is KIND


@pytest.mark.parametrize(
    ("raw", "login"),
    [
        ({"time": 1, "user": {"username": "invented"}}, True),
        ({"user": {}, "title": "Bitcoin"}, False),
        ({"user": "invented"}, False),
        ([1], False),
    ],
)
def test_the_answer_to_a_login(raw: object, login: bool) -> None:
    assert parse.is_login(json.dumps(raw)) is login


def test_a_repeat_that_tree_marks() -> None:
    store = MemoryNewsStore()

    def held(n: str, title: str, repeats: str | None = None) -> NewsHeldBack | None:
        message = article(title, f"https://news.example.com/{n}", ident=n)
        item = read(message | ({"old": True, "repeatOf": repeats} if repeats else {}))
        store.save_pushed([intake.pushed(item, received_at=NOW, seen_after=None, live=True)])
        return store.pushed[store.stored[-1].id][1]

    assert held("a", "Bitcoin one") is None
    assert held("b", "Bitcoin one again", "a") is NewsHeldBack.REPEAT
    assert held("c", "Bitcoin one once more", "b") is NewsHeldBack.REPEAT
    assert held("d", "Good morning") is WORDS
    # The one it repeats was never shown: this one is, and the next of the same is not.
    assert held("e", "Bitcoin two", "d") is None
    assert held("f", "Bitcoin two again", "d") is NewsHeldBack.REPEAT
    # Never stored at all.
    assert held("g", "Bitcoin three", "zz") is None
    assert held("h", "Bitcoin three again", "zz") is NewsHeldBack.REPEAT
    assert held("i", "Bitcoin four") is None
    store.forget()
    assert held("j", "Bitcoin three", "zz") is None
