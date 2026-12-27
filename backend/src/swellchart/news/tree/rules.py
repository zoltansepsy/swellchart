"""Which items of Tree News are shown (#140). Code, not settings. An item passes every step or is
held back with the first reason: kind, form, who, what, outlet. The store adds the last one, a text
that was already shown within a day."""

from __future__ import annotations

import re

from swellchart.domain import NewsAbout, NewsHeldBack, NewsKind, NewsSource, NewsTopic
from swellchart.news.model import Labels
from swellchart.news.topics import NOT_POLICY, label
from swellchart.news.tree.accounts import CRYPTO_ROLES, Account, account_of
from swellchart.news.tree.parse import DIRECT_HOSTS, Parsed, on_host

# An exchange's name in its own notices, by the host of the notice's link.
_EXCHANGE_NAMES = {
    "binance.com": "(?i:binance)",
    "coinbase.com": "(?i:coinbase(?: assets)?)",
    "kraken.com": "(?i:kraken)",
    "bybit.com": "(?i:bybit)",
    "okx.com": "(?i:okx)",
    "deribit.com": "(?i:deribit)",
    "bitfinex.com": "(?i:bitfinex)",
    "bitstamp.net": "(?i:bitstamp)",
    "upbit.com": "(?i:upbit)",
    "bithumb.com": "(?i:bithumb)",
}


def _own_name(item: Parsed, account: Account | None) -> str:
    """A pattern for the name of who wrote the item: it is in much of what they write and says
    nothing about the story."""
    if account is not None:
        return account.own
    if item.kind is NewsKind.NOTICE:
        if item.author == "TreeBinance":
            return _EXCHANGE_NAMES["binance.com"]
        host = item.host or ""
        return next((p for h, p in _EXCHANGE_NAMES.items() if on_host(host, (h,))), "")
    return ""


# A page that explains something to a customer, mostly of a company's blog: no news.
_HOW_TO = re.compile(
    r"(?i)^(?:how to\b|what is (?:a|an|the best way)\b"
    r"|(?:how|what|why)\b.*(?:\b(?:you|your|my)\b|how does it work|what does it mean))"
)


def _labels(item: Parsed, account: Account | None) -> Labels:
    crypto_site = account is not None and account.role in CRYPTO_ROLES
    found = label(NewsSource.TREE, item.title, crypto_site=crypto_site)
    about, topic = found.about, found.topic
    if own := _own_name(item, account):
        rest = re.sub(rf"\b(?:{own})\b", " ", item.title)
        about = label(NewsSource.TREE, rest, crypto_site=crypto_site).about
    fed = account is not None and account.handle == "federalreserve"
    if fed and NOT_POLICY.pattern.search(item.title):
        about, topic = tuple(a for a in about if a is not NewsAbout.US_MACRO), NewsTopic.OTHER
    # An exchange's "ETF" contract is not news of a listed fund.
    coins = {NewsAbout.BITCOIN, NewsAbout.ETHER}
    if item.kind is NewsKind.NOTICE and topic is NewsTopic.ETF and not coins & set(about):
        topic = NewsTopic.EXCHANGE
    if item.kind is NewsKind.ARTICLE and _HOW_TO.search(item.title):
        about = ()
    return Labels(about, topic)


def judge(item: Parsed) -> tuple[NewsHeldBack | None, Labels]:
    """The labels of a held back item have no subject, so that no reader shows it."""
    account = account_of(item.author) if item.kind is NewsKind.POST else None
    labels = _labels(item, account)
    held = _held_back(item, listed=account is not None, relevant=bool(labels.about))
    return held, labels if held is None else Labels((), labels.topic)


def _held_back(item: Parsed, *, listed: bool, relevant: bool) -> NewsHeldBack | None:
    if item.kind is NewsKind.UNKNOWN:
        return NewsHeldBack.KIND
    if item.thread:  # before reply: a later part of a thread is a reply to oneself
        return NewsHeldBack.THREAD
    if item.reply:
        return NewsHeldBack.REPLY
    if item.repost or item.quoted:
        return NewsHeldBack.REPOST
    if item.kind is NewsKind.POST and (item.other_name or not listed):
        return NewsHeldBack.ACCOUNT
    if not relevant:
        return NewsHeldBack.WORDS
    # Read directly already: the same news twice.
    official = item.kind in (NewsKind.NOTICE, NewsKind.GOVERNMENT)
    if official and on_host(item.host or "", DIRECT_HOSTS):
        return NewsHeldBack.OUTLET
    return None
