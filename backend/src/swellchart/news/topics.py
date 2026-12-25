"""Which headlines are relevant, and their coarse topic: word lists, on the title alone. Starting
values, so that they can be read and checked. A change applies to new headlines only."""

from __future__ import annotations

import re
from dataclasses import dataclass

from swellchart.domain import NewsAbout, NewsSource, NewsTopic
from swellchart.news.model import Labels


@dataclass(frozen=True, slots=True)
class Rule:
    name: str
    pattern: re.Pattern[str]
    plain_words: str


def _rule(name: str, pattern: str, plain_words: str) -> Rule:
    return Rule(name, re.compile(pattern), plain_words)


ROUNDUP = _rule(
    "roundup",
    r"(?i)\b(?:news wrap|session wrap|market news|what happened in crypto)\b",
    "a summary of many stories",
)
BITCOIN = _rule(
    "bitcoin", r"(?i)\b(?:bitcoins?(?! cash)|btc|xbt|satoshis?)\b", "Bitcoin, not Bitcoin Cash"
)
ETHER = _rule("ether", r"(?i)\b(?:ethereum|ether|eth)\b", "Ether")
CRYPTO = _rule(
    "crypto",
    r"(?i:\b(?:crypto\w*|digital assets?|stablecoins?|tokeni[sz]\w+|blockchains?|defi|usdt|usdc)\b)"
    r"|\b(?:Tether|Circle|Binance|Coinbase|Bybit|OKX|Kraken|Deribit|Bitfinex|Bitstamp|Grayscale)\b",
    "the market as a whole: its words and its big firms",
)
HACK = _rule(
    "hack_outage",
    r"(?i)\b(?:hack(?:s|ed|er|ers)?|exploit(?:s|ed)?|cyber-?attack|breach(?:ed)?|stolen|stole"
    r"|theft|drained|outage|(?:halts?|pauses?|suspends?|freezes?) (?:trading|withdrawals|deposits)"
    r"|withdrawals? (?:halted|paused|suspended|stay frozen))\b",
    "a hack, theft or outage",
)
AMOUNT = _rule("amount", r"(?i)\$\s?[\d.,]+\s?(?:m|bn?|million|billion)\b", "a large sum")
FED = _rule(
    "us_macro",
    r"\b(?:FOMC|Fed(?! Up| up)|Federal Reserve)\b"
    r"|(?i:\b(?:federal open market committee|federal funds|non-?farm|payrolls|jobless claims"
    r"|core pce)\b)",
    "the Federal Reserve and the big US releases",
)
US = _rule("us", r"\bUS\b|\bU\.S\.|\bUnited States\b", "the United States")
ECONOMY = _rule(
    "economy",
    r"(?i)\b(?:cpi|ppi|pce|gdp|inflation|(?:consumer|producer) prices|jobs report|unemployment"
    r"|retail sales|durable goods|home sales|consumer (?:confidence|sentiment)|interest rates?"
    r"|rate (?:cuts?|hikes?)|tariffs?|trade (?:truce|war|deal)|export controls?|debt ceiling"
    r"|government shutdown|treasury yields?)\b",
    "economic data, rates and trade",
)
BEA = _rule(
    "bea",
    r"(?i)^personal income and outlays\b|^gdp\b.*\bestimate\)",
    "PCE inflation and the national GDP estimates",
)
COINBASE = _rule(
    "coinbase_status",
    r"(?i)\bcoinbase\.com\b|\b(?:trading|exchange|log-?in|sign-?in|fiat|bitcoin|btc|ethereum|eth)\b",
    "the exchange itself, not one coin's transfers",
)
ETF = _rule("etf", r"(?i)\b(?:etfs?|etps?|exchange-traded (?:fund|product)s?)\b", "a listed fund")
REGULATION = _rule(
    "regulation",
    r"\b(?:SEC|CFTC|DOJ|FCA|ESMA|MiCA|FinCEN|OFAC)\b"
    r"|(?i:\b(?:regulat\w+|lawsuits?|suit|sues?|sued|court|judge|charge[ds]|indict\w*|sanctions"
    r"|ban(?:s|ned)?|legislation|bill|senate|congress|lawmakers?|rules?|ruling|licen[cs]e\w*"
    r"|settles|settled|fine[ds]|penalt(?:y|ies))\b)",
    "law, courts and regulators",
)
EXCHANGE = _rule(
    "exchange",
    r"\b(?:Binance|Coinbase|Bybit|OKX|Kraken|Deribit|Bitfinex|Bitstamp)\b"
    r"|(?i:\b(?:exchanges?|delist\w*|lists|listing)\b)",
    "an exchange and its listings",
)

# The publisher's own name is in every one of its titles: it says nothing about the story.
_OWN_NAME = {
    NewsSource.FED: re.compile(r"\bFederal Reserve(?: Board)?\b"),
    NewsSource.SEC: re.compile(r"\bSEC\b"),
    NewsSource.CFTC: re.compile(r"\bCFTC\b"),
}


def _has(rule: Rule, title: str) -> bool:
    return rule.pattern.search(title) is not None


def _about(source: NewsSource, title: str) -> tuple[NewsAbout, ...]:
    if _has(ROUNDUP, title):
        return ()
    found: set[NewsAbout] = set()
    if _has(BITCOIN, title):
        found.add(NewsAbout.BITCOIN)
    if _has(ETHER, title):
        found.add(NewsAbout.ETHER)
    if source is NewsSource.BEA:
        if _has(BEA, title):
            found.add(NewsAbout.US_MACRO)
    elif source is NewsSource.COINBASE_STATUS:
        if _has(COINBASE, title):
            found.add(NewsAbout.CRYPTO)
    else:
        crypto_site = source in (NewsSource.COINDESK, NewsSource.DEFIANT)
        if _has(CRYPTO, title) or (crypto_site and _has(HACK, title) and _has(AMOUNT, title)):
            found.add(NewsAbout.CRYPTO)
        if _has(FED, title) or (_has(US, title) and _has(ECONOMY, title)):
            found.add(NewsAbout.US_MACRO)
    return tuple(a for a in NewsAbout if a in found)


def _topic(source: NewsSource, title: str, about: tuple[NewsAbout, ...]) -> NewsTopic:
    if source is NewsSource.COINBASE_STATUS:
        return NewsTopic.HACK_OUTAGE
    if source is NewsSource.BEA:
        return NewsTopic.MACRO
    if source is NewsSource.FED:
        return NewsTopic.MACRO if NewsAbout.US_MACRO in about else NewsTopic.REGULATION
    if _has(HACK, title):
        return NewsTopic.HACK_OUTAGE
    if _has(ETF, title):
        return NewsTopic.ETF
    if source in (NewsSource.SEC, NewsSource.CFTC) or _has(REGULATION, title):
        return NewsTopic.REGULATION
    if NewsAbout.US_MACRO in about:
        return NewsTopic.MACRO
    if _has(EXCHANGE, title):
        return NewsTopic.EXCHANGE
    return NewsTopic.OTHER


def label(source: NewsSource, title: str) -> Labels:
    text = title.replace("’", "'")
    if (own := _OWN_NAME.get(source)) is not None:
        text = own.sub(" ", text)
    about = _about(source, text)
    return Labels(about, _topic(source, text, about))
