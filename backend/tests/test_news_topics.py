"""The relevance and topic rules, on headlines that are invented or from official sources."""

from __future__ import annotations

import pytest

from swellchart.domain import NewsAbout, NewsSource, NewsTopic
from swellchart.news.topics import label

CD, FED, BEA, SEC, CFTC, CB = (
    NewsSource.COINDESK,
    NewsSource.FED,
    NewsSource.BEA,
    NewsSource.SEC,
    NewsSource.CFTC,
    NewsSource.COINBASE_STATUS,
)
BTC, ETH, CRYPTO, MACRO = (
    NewsAbout.BITCOIN,
    NewsAbout.ETHER,
    NewsAbout.CRYPTO,
    NewsAbout.US_MACRO,
)

# (source, title, an about that must be there or not, whether it must be)
ABOUT = [
    (CD, "Example Americas FX news wrap 5 Jan: Bitcoin and the dollar firm", None, True),
    (CD, "Here's what happened in crypto on Friday", None, True),
    (CD, "Live updates: Bitcoin slips back to $47,000", BTC, True),
    (CD, "Bitcoin jumps above $42,000 as buyers return", BTC, True),
    (CD, "Bitcoin Cash splits once more", BTC, False),
    (SEC, "SEC Approves Spot Ether ETF Options", ETH, True),
    (CD, "Banks work together", ETH, False),
    (CD, "Two Fund Firms to Close Five US Crypto ETFs", CRYPTO, True),
    (CD, "Coinbase confirms exploit on New Year's Eve", CRYPTO, True),
    (CD, "Ripple moves up XRP’s quantum upgrade plan", CRYPTO, False),
    (CD, "Software Maker Warns of Unpatched File-Sharing Flaw", CRYPTO, False),
    (CD, "Example Venue Reopens Withdrawals After $9.4 Million Hack", CRYPTO, True),
    (CD, "Example Project Plans Shutdown and Relaunch After Hack", CRYPTO, False),
    (SEC, "Example Venue Reopens Withdrawals After $9.4 Million Hack", CRYPTO, False),
    (FED, "Federal Reserve issues FOMC statement", MACRO, True),
    (FED, "Minutes of the Federal Open Market Committee, December 8-9, 2026", MACRO, True),
    (
        FED,
        "Federal Reserve Board issues enforcement action with former employee of Example Bank",
        MACRO,
        False,
    ),
    (CD, "Fed up with fees", MACRO, False),
    (CD, "US Says Trade Truce With China Extended to March 1", MACRO, True),
    (CD, "Japan services PPI misses at 2.1%", MACRO, False),
    (CD, "Canada November GDP +0.1%", MACRO, False),
    (CD, "Bitcoin joins us in 2027", MACRO, False),
    (BEA, "Personal Income and Outlays, November 2026", MACRO, True),
    (BEA, "GDP, (Third Estimate), Industries, Corporate Profits, 3rd Quarter 2026", MACRO, True),
    (BEA, "GDP by County and Personal Income by County, 2025", MACRO, False),
    (BEA, "U.S. International Trade in Goods and Services, October 2026", MACRO, False),
    (CB, "Scheduled Maintenance: Coinbase.com", CRYPTO, True),
    (CB, "Degraded Performance - Global Derivatives Spot Trading", CRYPTO, True),
    (CB, "Delayed Sends and Receives - Solana", CRYPTO, True),
    (CB, "Elevated errors - API", CRYPTO, True),
    (CB, "Unable to buy or sell", CRYPTO, True),
    (CB, "Scheduled Maintenance - Developer Platform Payments", CRYPTO, False),
    (CD, "CPI rose 0.4% in October", MACRO, True),
    (CD, "Core PCE cools for a second month", MACRO, True),
    (CD, "UK CPI rose 0.4% in October", MACRO, False),
    (CD, "Jesse Powell says Kraken board ignored him", MACRO, False),
    (CD, "Chair Powell signals patience", MACRO, True),
    (CD, "US CPI rose 0.4% in October", MACRO, True),
    (CD, "CPI for Nigeria climbs again", MACRO, False),
    (CD, "CPI in Hong Kong slows", MACRO, False),
    (CD, "Singapore CPI below estimates", MACRO, False),
    (CD, "Türkiye CPI surprises", MACRO, False),
    (CD, "PPI South Africa eases", MACRO, False),
    (CD, "CPI Aerostructures wins helicopter contract", MACRO, False),
    (CD, "CPI Card Group beats estimates", MACRO, False),
    (CD, "Chain restaurants hit by data breach", CRYPTO, False),
    (CD, "Onchain Exchange Drained After Exploit", CRYPTO, True),
    (CD, "Fed Chair signals patience", MACRO, True),
    (CD, "Powell Industries posts record orders", MACRO, False),
    (FED, "Federal Reserve announces winners of its student essay contest", MACRO, False),
    (FED, "Federal Reserve announces College Fed Challenge teams", MACRO, False),
    (FED, "Federal Reserve Board announces Fed education week for teachers", MACRO, False),
    (FED, "Federal Reserve Board names new director of an example division", MACRO, False),
    (FED, "Federal Reserve appoints members of an FOMC advisory group", MACRO, False),
    (CD, "Trump appoints a new Fed governor", MACRO, True),
    (CD, "Example Bridge Halted After Exploit Moves 4B EXM", CRYPTO, True),
    (CD, "Game Studio Pauses Its Chain, Citing Cyberattack", CRYPTO, False),  # "chain" alone
    (CD, "Audit Missed Flaw Before 12.5M EXM Theft", CRYPTO, True),
    (CD, "Example Router Exploit Spreads to Solana", CRYPTO, True),
    (CD, "Car Maker Says Hackers Stole 3M Records", CRYPTO, False),
    (SEC, "Example Bridge Halted After Exploit", CRYPTO, False),
    (CB, "Coinbase Support and Help Center", CRYPTO, True),
    (CB, "Delayed Bitcoin Sends", BTC, True),
]


@pytest.mark.parametrize(("source", "title", "about", "there"), ABOUT)
def test_about(source: NewsSource, title: str, about: NewsAbout | None, there: bool) -> None:
    found = label(source, title).about
    if about is None:
        assert found == ()
    else:
        assert (about in found) is there


TOPICS = [
    (CB, "Scheduled Maintenance: Coinbase.com", NewsTopic.EXCHANGE),
    (CB, "Elevated errors - API", NewsTopic.HACK_OUTAGE),
    (CB, "Emergency maintenance", NewsTopic.HACK_OUTAGE),
    (FED, "College Fed Challenge winners announced", NewsTopic.OTHER),
    (BEA, "Personal Income and Outlays, November 2026", NewsTopic.MACRO),
    (FED, "Federal Reserve issues FOMC statement", NewsTopic.MACRO),
    (FED, "Federal Reserve Board announces approval of an application", NewsTopic.REGULATION),
    (CD, "Protocol Hack Suit Tests Circle's Duty to Freeze USDC", NewsTopic.HACK_OUTAGE),
    (CD, "Bitcoin ETFs draw $150M on New Year's Eve", NewsTopic.ETF),
    (CD, "Country moves to ban new bitcoin mining machines", NewsTopic.REGULATION),
    (CD, "US Treasury sets rules for state oversight of stablecoins", NewsTopic.REGULATION),
    (SEC, "SEC Announces an Example Roundtable", NewsTopic.REGULATION),
    (CFTC, "CFTC Names an Example Director", NewsTopic.REGULATION),
    (CD, "Bitcoin, Asian stocks find cheer in US-China trade truce", NewsTopic.MACRO),
    (CD, "Kraken to delist three tokens", NewsTopic.EXCHANGE),
    (CD, "Bitcoin jumps above $42,000 as buyers return", NewsTopic.OTHER),
    (CD, "A proposed bitcoin quantum fix gets a second look", NewsTopic.OTHER),
    (CD, "Central Bank Weighs Two Paths to Blockchain Settlement", NewsTopic.OTHER),
    (CD, "Sanctioned banking giant rolls out bitcoin trading", NewsTopic.OTHER),
]


@pytest.mark.parametrize(("source", "title", "topic"), TOPICS)
def test_topic(source: NewsSource, title: str, topic: NewsTopic) -> None:
    assert label(source, title).topic is topic


@pytest.mark.parametrize(
    ("source", "name"), [(FED, "Federal Reserve Board"), (SEC, "SEC"), (CFTC, "CFTC")]
)
def test_the_publishers_own_name_is_left_out(source: NewsSource, name: str) -> None:
    assert MACRO not in label(source, f"{name} names a new director").about
    if source is not FED:
        assert label(source, f"{name} hires").about == ()
