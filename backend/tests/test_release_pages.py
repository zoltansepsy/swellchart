"""The two schedule pages. The Fed's is cut from the recorded page; the BLS ones are written by
hand, their dates made up."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from pathlib import Path

import pytest

from swellchart.domain import ContextSourceError, ReleaseEvent
from swellchart.releases.model import CalendarError, Release
from swellchart.releases.pages import (
    STATEMENT_TIME,
    dates_without_time,
    eastern,
    parse_bls,
    parse_fed,
    rows_unread,
)

FIXTURES = Path(__file__).parent / "fixtures" / "releases"
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def at(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def meeting(month: str, days: str) -> str:
    return (
        f'<div class="x fomc-meeting__month y"><strong>{month}</strong></div>'
        f'<div class="fomc-meeting__date col">{days}</div>'
    )


def fed(*meetings: str, year: int = 2026) -> str:
    return f"<h4><a>{year} FOMC Meetings</a></h4>" + "".join(meetings)


FOUR = [meeting(m, "1-2") for m in ("January", "March", "July", "September")]


def changed(call: object) -> None:
    with pytest.raises(CalendarError) as caught:
        call()  # type: ignore[operator]
    assert caught.value.kind is ContextSourceError.CHANGED


def test_the_recorded_fed_page() -> None:
    found = parse_fed(read("fed.html"), NOW)
    assert {r.event for r in found} == {ReleaseEvent.FOMC_STATEMENT}
    days = [(r.ts.year, r.ts.month, r.ts.day) for r in found]
    assert [d for d in days if d[0] == 2026] == [
        (2026, m, d)
        for m, d in ((1, 28), (3, 18), (4, 29), (6, 17), (7, 29), (9, 16), (10, 28), (12, 9))
    ]
    assert [d for d in days if d[0] == 2027] == [
        (2027, m, d)
        for m, d in ((1, 27), (3, 17), (4, 28), (6, 9), (7, 28), (9, 15), (10, 27), (11, 17))
    ]
    # 2025 is last year and kept; its notation vote on 22 August is not a meeting.
    assert (2025, 9, 17) in days
    assert (2025, 8, 22) not in days
    assert found == sorted(found)


def test_years_before_last_are_left_out() -> None:
    found = parse_fed(read("fed.html"), datetime(2027, 1, 2, tzinfo=UTC))
    assert min(r.ts.year for r in found) == 2026


@pytest.mark.parametrize(
    ("month", "days", "expected"),
    [
        ("Apr/May", "30-1", date(2026, 5, 1)),
        ("Jan/Feb", "31-1", date(2026, 2, 1)),
        ("Dec/Jan", "31-1", date(2027, 1, 1)),
        ("November", "5", date(2026, 11, 5)),
        ("June", "9 – 10 *", date(2026, 6, 10)),
    ],
)
def test_the_statement_is_due_on_the_last_day(month: str, days: str, expected: date) -> None:
    found = parse_fed(fed(*FOUR, meeting(month, days)), NOW)
    assert Release(eastern(expected, STATEMENT_TIME), ReleaseEvent.FOMC_STATEMENT) in found


def test_a_cancelled_meeting_is_left_out() -> None:
    found = parse_fed(fed(*FOUR, meeting("October", "6-7 (cancelled)")), NOW)
    assert len(found) == 4


@pytest.mark.parametrize(
    "page",
    [
        fed(*FOUR, '<div class="fomc-meeting__month"><strong>May</strong></div>'),
        fed('<div class="fomc-meeting__month"><strong>May</strong></div>', *FOUR),
        fed('<div class="fomc-meeting__date">1-2</div>', *FOUR),
        "".join(FOUR),
        fed(*FOUR, meeting("May", "to be announced")),
        fed(*FOUR, meeting("Smarch", "1-2")),
        fed(*FOUR, meeting("May", "30-1")),
        fed(*FOUR, meeting("April", "31")),
        fed(*FOUR[:3]),
        fed(*FOUR, year=2025),
        "<html><body>Access Denied</body></html>",
    ],
    ids=[
        "trailing month",
        "two months",
        "date without month",
        "no year",
        "unknown days",
        "unknown month",
        "ends before it starts",
        "no such day",
        "too few",
        "no panel for this year",
        "another page",
    ],
)
def test_a_fed_page_that_cannot_be_read(page: str) -> None:
    changed(lambda: parse_fed(page, NOW))


@pytest.mark.parametrize(
    ("name", "event", "days"),
    [
        ("cpi.html", ReleaseEvent.CPI, [(1, 13), (2, 10), (3, 10), (4, 13)]),
        ("empsit.html", ReleaseEvent.JOBS_REPORT, [(1, 8), (2, 5), (3, 5), (4, 2)]),
    ],
)
def test_a_bls_page(name: str, event: ReleaseEvent, days: list[tuple[int, int]]) -> None:
    found = parse_bls(read(name), event, NOW)
    assert [(r.ts.month, r.ts.day) for r in found] == days
    assert {r.event for r in found} == {event}
    assert found[0].ts == eastern(date(2027, *days[0]), time(8, 30))


def table(*rows: str, head: str = "Consumer Price Index") -> str:
    return f"Schedule of Releases for the {head}\nReference Month Release Date Release Time\n" + (
        "\n".join(rows)
    )


ROWS = [
    "December 2026\tJan. 13, 2027\t08:30 AM",
    "January 2027\tFeb. 10, 2027\t08:30 AM",
    "February 2027\tMar. 10, 2027\t08:30 AM",
]


def test_a_table_pasted_as_text_and_repeats_removed() -> None:
    found = parse_bls(table(*ROWS, ROWS[0], "x Sept. 14, 2027 1:00 p.m"), ReleaseEvent.CPI, NOW)
    assert [r.ts for r in found] == [
        at(2027, 1, 13, 13, 30),
        at(2027, 2, 10, 13, 30),
        at(2027, 3, 10, 13, 30),
        at(2027, 9, 14, 17, 0),
    ]


@pytest.mark.parametrize(
    "text",
    [
        table(*ROWS, head="Employment Situation"),
        "Access Denied. Automated retrieval is not allowed.",
        table(*ROWS[:2]),
        table(*ROWS, "March 2027 Apr. 11, 2027 08:30 AM"),
        table(*ROWS, "March 2027 Apr. 13, 2027 25:00 AM"),
        table(*ROWS, "March 2027 Apr. 31, 2027 08:30 AM"),
        table(*ROWS, "March 2027 Apr. 13, 2027 05:30 AM"),
        table(*ROWS, "March 2027 Apr. 13, 2027 08:75 AM"),
    ],
    ids=["wrong page", "refused", "two rows", "sunday", "25 o'clock", "no such day", "too early",
         "no such minute"],
)  # fmt: skip
def test_a_bls_page_that_cannot_be_read(text: str) -> None:
    changed(lambda: parse_bls(text, ReleaseEvent.CPI, NOW))


@pytest.mark.parametrize(
    ("day", "utc"),
    [((2026, 3, 6), (13, 30)), ((2026, 3, 9), (12, 30)),
     ((2026, 10, 30), (12, 30)), ((2026, 11, 2), (13, 30))],
)  # fmt: skip
def test_a_bls_release_across_the_clock_changes(
    day: tuple[int, int, int], utc: tuple[int, int]
) -> None:
    assert eastern(date(*day), time(8, 30)) == at(*day, *utc)


@pytest.mark.parametrize(
    ("day", "hour"),
    [((2026, 1, 28), 19), ((2026, 3, 18), 18), ((2026, 10, 28), 18), ((2026, 12, 9), 19)],
)
def test_a_statement_across_the_clock_changes(day: tuple[int, int, int], hour: int) -> None:
    assert eastern(date(*day), STATEMENT_TIME) == at(*day, hour)


@pytest.mark.parametrize(
    "heading", ["2025 FOMC meetings (revised)", "FOMC Meetings in 2025", "2025 schedule"]
)
def test_a_year_heading_that_is_not_understood(heading: str) -> None:
    changed(lambda: parse_fed(fed(*FOUR) + f"<h4>{heading}</h4>" + "".join(FOUR), NOW))


def test_headings_in_any_case() -> None:
    page = fed(*FOUR) + "<h4>2027 fomc MEETINGS</h4>" + "".join(FOUR)
    assert {r.ts.year for r in parse_fed(page, NOW)} == {2026, 2027}


def test_more_meetings_than_a_year_has() -> None:
    changed(lambda: parse_fed(fed(*FOUR, *FOUR, *FOUR, meeting("May", "1")), NOW))


@pytest.mark.parametrize(
    "row",
    ["Mar. 10, 2027* 08:30 AM", "Mar. 10 2027 08:30 AM", "Mar. 10 08:30 AM"],
    ids=["footnote", "no comma", "no year"],
)
def test_a_bls_row_that_is_not_understood(row: str) -> None:
    text = table(*ROWS, f"x {row}", "x Apr. 13, 2027 08:30 AM")
    changed(lambda: parse_bls(text, ReleaseEvent.CPI, NOW))


def test_the_name_nearest_the_table_says_whose_page_it_is() -> None:
    menu = "Menu: Consumer Price Index, Employment Situation\n"
    jobs = menu + table(*ROWS, head="Employment Situation")
    assert len(parse_bls(jobs, ReleaseEvent.JOBS_REPORT, NOW)) == 3
    changed(lambda: parse_bls(jobs, ReleaseEvent.CPI, NOW))


@pytest.mark.parametrize(
    "row",
    ["Dec. 10, 2027* 08:30 AM", "Dec. 10 2027 08:30 AM", "Dec. 10 08:30 AM"],
    ids=["footnote", "no comma", "no year"],
)
@pytest.mark.parametrize("first", [True, False], ids=["first row", "last row"])
def test_an_unreadable_row_at_either_end(row: str, first: bool) -> None:
    rows = [f"x {row}", *ROWS] if first else [*ROWS, f"x {row}"]
    # Read all the same, so that the weekly update goes on; `load` refuses it, the worker warns.
    assert len(parse_bls(table(*rows), ReleaseEvent.CPI, NOW)) == 3
    [near] = rows_unread(table(*rows))
    assert row in near


def test_an_unreadable_row_among_the_others_says_which() -> None:
    text = table(*ROWS[:2], "x Mar. 2, 2027* 08:30 AM", ROWS[2])
    with pytest.raises(CalendarError) as caught:
        parse_bls(text, ReleaseEvent.CPI, NOW)
    assert "Mar. 2, 2027*" in caught.value.detail


def test_a_sentence_about_the_next_release_does_not_stop_the_page() -> None:
    text = table(*ROWS) + "\nThe next release is March 10, 2027 at 8:30 AM."
    assert len(parse_bls(text, ReleaseEvent.CPI, NOW)) == 3
    assert len(rows_unread(text)) == 1


def test_opening_hours_are_not_a_row() -> None:
    text = table(*ROWS, "Our offices are open 8:30 AM to 5:00 PM.")
    assert len(parse_bls(text, ReleaseEvent.CPI, NOW)) == 3
    assert dates_without_time(text) == []


@pytest.mark.parametrize("time_", ["08:30", "TBD"])
def test_a_date_without_a_time_is_pointed_out(time_: str) -> None:
    text = table(*ROWS, f"March 2027 Apr. 13, 2027 {time_}")
    assert len(parse_bls(text, ReleaseEvent.CPI, NOW)) == 3
    [near] = dates_without_time(text)
    assert f"Apr. 13, 2027 {time_}" in near


@pytest.mark.parametrize("note", ["(virtual)", "(Virtual Meeting)*"])
def test_a_meeting_with_another_note_is_kept(note: str) -> None:
    found = parse_fed(fed(*FOUR, meeting("April", f"28-29 {note}")), NOW)
    assert Release(eastern(date(2026, 4, 29), STATEMENT_TIME), ReleaseEvent.FOMC_STATEMENT) in found


@pytest.mark.parametrize(
    "note",
    [
        "(notation vote)",
        "(canceled)",
        "(Unscheduled)",
        "(meeting cancelled)",
        "(conference call, unscheduled)",
        "(notation votes)",
        "( notation vote )",
    ],
)
def test_no_statement_is_due_for_these(note: str) -> None:
    assert len(parse_fed(fed(*FOUR, meeting("April", f"28 {note}")), NOW)) == 4


@pytest.mark.parametrize("days", ["(virtual)", "28-29 (virtual", "to be announced (virtual)"])
def test_a_note_around_days_that_cannot_be_read(days: str) -> None:
    changed(lambda: parse_fed(fed(*FOUR, meeting("April", days)), NOW))


def test_a_quote_has_an_upper_limit() -> None:
    text = table(*ROWS, f"mar{'x' * 3000} 13, 2027 TBD")
    [near] = dates_without_time(text)
    assert len(near) == 120
