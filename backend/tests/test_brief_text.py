"""The brief's message."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from swellchart.copilot.brief.facts import GapFills, Lead, Section
from swellchart.copilot.brief.text import MAX_BRIEF_CHARS, BriefView, render_brief
from swellchart.copilot.numbers import NumberPool, check
from swellchart.domain import (
    BriefLeadStatus,
    GapStatus,
    NewsAbout,
    NewsSource,
    NewsTopic,
    ReleaseEvent,
    Timeframe,
)
from swellchart.news.model import Headline, Marked, Row
from swellchart.releases.model import BriefReleases, Release
from swellchart.settings import AnalysisSettings
from tests.alert_fakes import plan_brief_of
from tests.brief_fakes import BAR, DAY, H4, brief_world, day_up, four_down
from tests.data_fakes import BINANCE, BYBIT, CME_BTC
from tests.gap_read_fakes import gap_row

BUDAPEST = ZoneInfo("Europe/Budapest")
NOW = BAR + timedelta(minutes=2)
LEAD = Lead(BriefLeadStatus.WRITTEN, "The daily count points up, the 4h count down.", "m", 1, 1)


def section() -> Section:
    w = brief_world()
    w.reader.sets[BAR - DAY] = [day_up(), four_down("btc-4h-000009")]
    built = w.builder().counts(BINANCE, BAR, AnalysisSettings(), BAR)
    return replace(built, lead=LEAD)


FILL = GapFills(
    CME_BTC,
    (
        gap_row(
            status=GapStatus.FILLED,
            formed_at=datetime(2026, 12, 14, 23, tzinfo=UTC),
            filled_at=datetime(2026, 12, 21, 14, 30, tzinfo=UTC),
            fill_target=101_250.0,
        ),
    ),
    False,
)


def view(
    tz: ZoneInfo = BUDAPEST,
    sections: tuple[Section, ...] | None = None,
    **changes: object,
) -> BriefView:
    values: dict[str, object] = {
        "now": NOW,
        "due": NOW,
        "tz": tz,
        "sections": (section(),) if sections is None else sections,
        "unavailable": (),
        "gaps": (FILL,),
        "plans": ((BYBIT, plan_brief_of()),),
    }
    values.update(changes)
    return BriefView(**values)  # type: ignore[arg-type]


GOLDEN = """<b>Daily brief · 22 Dec</b>

<b>BTCUSDT · Binance spot · 104,250.00</b>
In short: The daily count points up, the 4h count down.
Top counts, with relative likelihood:
1d · Impulse up, wave ③ in progress · 62% · superseded below 93,000.00
4h · Zigzag down, wave (C) in progress · 41% · invalid above 98,500.00
No count: 1w, 1h, 15m
Since 21 Dec 09:00 CET:
4h: new top count. Before: Zigzag down, wave (C) in progress
No change: 1d
1d implies up, 4h implies down.

<b>CME gaps filled</b>
BTC · CME continuous: session gap up of 15 Dec, filled 21 Dec 15:30 CET at 101,250

<b>Your armed plans</b>
BTCUSDT · Bybit perp · 4h · Long: entry 104,250.0, stop 101,900.0, T1 108,300.0

Relative likelihood only ranks the counts against each other. "In short" is written by AI from \
the lines below it."""


def test_the_message_in_a_members_zone() -> None:
    text = render_brief(view())
    assert text.summary == "Daily brief · 22 Dec"
    assert text.body == GOLDEN


def test_times_and_dates_follow_the_zone() -> None:
    body = render_brief(view(ZoneInfo("America/New_York"))).body
    assert "Since 21 Dec 03:00 EST:" in body
    assert "session gap up of 14 Dec, filled 21 Dec 09:30 EST" in body


def test_every_count_line_passes_the_number_check() -> None:
    s = section()
    pool = NumberPool()
    pool.add_json(s.facts.model_dump(mode="json"))
    body = render_brief(view(sections=(s,), gaps=(), plans=())).body
    counts = body.split("\n\n")[1]
    assert check(counts, pool, year=2026) == []


def test_dynamic_text_is_escaped() -> None:
    s = section()
    s = replace(
        s,
        facts=s.facts.model_copy(update={"name": 'A<B & "C"'}),
        lead=replace(s.lead, text="x < y & z"),
    )
    body = render_brief(view(sections=(s,), unavailable=("D<E",))).body
    assert "A&lt;B &amp; &quot;C&quot;" in body
    assert "x &lt; y &amp; z" in body
    assert "D&lt;E: not available right now" in body


def test_long_lists_are_capped() -> None:
    plans = tuple((BYBIT, plan_brief_of()) for _ in range(8))
    fills = replace(FILL, gaps=tuple(replace(FILL.gaps[0], id=i) for i in range(7)))
    body = render_brief(view(plans=plans, gaps=(fills,))).body
    assert "and 3 more" in body
    assert "and 2 more" in body


def test_empty_states_and_notes() -> None:
    s = section()
    s = replace(
        s,
        facts=s.facts.model_copy(update={"compared": False, "changes": ()}),
        lead=Lead(BriefLeadStatus.SKIPPED),
        behind=(H4, Timeframe.M15),
        stale=True,
    )
    body = render_brief(view(sections=(s,), gaps=(replace(FILL, gaps=(), stale=True),))).body
    for line in (
        "Not up to date yet: 4h, 15m",
        "The data feed is stale",
        "No count: 1w, 1h, 15m",
        "No counts were stored a day earlier.",
        "None filled.",
        "BTC · CME continuous: the data feed is stale",
    ):
        assert line in body
    assert "In short" not in body
    bare = render_brief(view(sections=(), gaps=(), plans=())).body
    assert "Top counts" not in bare
    assert "CME" not in bare
    assert "No armed plans." in bare
    assert "Relative likelihood" not in bare


def test_the_releases_of_the_next_24_hours() -> None:
    releases = BriefReleases(
        (
            Release(datetime(2026, 12, 22, 19, 0, tzinfo=UTC), ReleaseEvent.FOMC_STATEMENT),
            Release(datetime(2026, 12, 23, 13, 30, tzinfo=UTC), ReleaseEvent.CPI),
        ),
        (ReleaseEvent.JOBS_REPORT,),
    )
    body = render_brief(view(releases=releases)).body
    assert (
        "\n\n<b>US releases in the next 24 hours</b>\n"
        "20:00 CET · Fed statement\n"
        "23 Dec 14:30 CET · CPI\n"
        "No coming US jobs report date is stored: the calendar may be out of date.\n\n"
        "<b>CME gaps filled</b>"
    ) in body
    assert "releases" not in render_brief(view(releases=BriefReleases())).body


def headline(title: str, source: NewsSource = NewsSource.COINDESK) -> Marked:
    at = datetime(2026, 12, 22, 5, 30, tzinfo=UTC)
    row = Row(
        1, source, "a", 1, title, None, "https://coindesk.com/a", at, at, at, True, at,
        (NewsAbout.BITCOIN,), NewsTopic.ETF,
    )  # fmt: skip
    return Marked(Headline((row,)), row)


def test_the_news_block() -> None:
    releases = BriefReleases((), (ReleaseEvent.CPI,))
    body = render_brief(view(releases=releases, news=(headline("x&" + "y" * 200),))).body
    cut = "x&amp;" + "y" * 117 + "…"
    block = f"\n\n<b>In the news</b>\n06:30 CET · {cut} · CoinDesk\n\n<b>CME gaps filled</b>"
    assert block in body
    assert body.index("US releases") < body.index("In the news")
    assert "In the news" not in render_brief(view()).body


def test_the_news_is_dropped_before_any_market() -> None:
    s = section()
    many = tuple(
        replace(s, facts=s.facts.model_copy(update={"name": f"Market{i} " + "m" * 40}))
        for i in range(30)
    )
    news = tuple(headline("t" * 120) for _ in range(5))
    body = render_brief(view(sections=many, news=news)).body
    # As many markets as without any news.
    assert body == render_brief(view(sections=many)).body
    assert "More in the app: " in body


@pytest.mark.parametrize("n", [5, 30])
def test_a_long_message_stays_within_the_limit(n: int) -> None:
    s = section()
    many = tuple(
        replace(
            s,
            facts=s.facts.model_copy(update={"name": f"Market{i} " + "m" * 40}),
            lead=replace(s.lead, text="w " * 150),
        )
        for i in range(n)
    )
    body = render_brief(view(sections=many)).body
    assert len(body) <= MAX_BRIEF_CHARS
    assert body.count("<b>") == body.count("</b>")
    assert not re.search(r"<(?!/?b>)", body)
    assert "Your armed plans" in body
    assert "In short:" not in body
    shown = [i for i in range(n) if f"<b>Market{i} " in body]
    assert shown == list(range(len(shown)))
    if len(shown) < n:
        assert f"More in the app: Market{len(shown)} " in body


@pytest.mark.parametrize("level", [0.0, -26_820.57])
def test_a_level_at_or_below_zero_is_said_in_words(level: float) -> None:
    s = section()
    counts = tuple(c.model_copy(update={"invalidation": level}) for c in s.facts.counts)
    s = replace(s, facts=s.facts.model_copy(update={"counts": counts}))
    body = render_brief(view(sections=(s,), gaps=(), plans=())).body
    assert "62% · invalidation: no level above zero\n" in body
    assert "invalid above" not in body
    assert "superseded below" not in body
    assert "26,820" not in body


def test_a_late_market_is_said_to_be_late() -> None:
    assert render_brief(view(late={})).body == GOLDEN
    s = section()
    late = {BINANCE.id: "about 8 h", CME_BTC.id: "about 8 h"}
    body = render_brief(view(sections=(s,), late=late)).body
    assert "The data arrives about 8 h late\nTop counts" in body
    assert "BTC · CME continuous: the data arrives about 8 h late, so later fills" in body
