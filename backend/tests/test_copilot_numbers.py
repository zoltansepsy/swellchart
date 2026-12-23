"""The copilot's number check: extraction, matching and stripping."""

from __future__ import annotations

import gc
import time

import pytest

from swellchart.copilot.numbers import NumberPool, check, extract, mask, strip

EXTRACTION: list[tuple[str, list[tuple[str, str, float, float]]]] = [
    ("Price is 95,432.5 now", [("95,432.5", "number", 95432.5, 0.1)]),
    ("$95,432", [("$95,432", "price", 95432, 1)]),
    ("near 95k", [("95k", "number", 95000, 1000)]),
    ("$1.2M volume", [("$1.2M", "price", 1.2e6, 1e5)]),
    ("1.5 million", [("1.5 million", "number", 1.5e6, 1e5)]),
    ("62%", [("62%", "percent", 62, 1)]),
    ("62 %", [("62 %", "percent", 62, 1)]),
    ("62.5%", [("62.5%", "percent", 62.5, 0.1)]),
    ("12 percent", [("12 percent", "percent", 12, 1)]),
    ("25 bps", [("25 bps", "percent", 0.25, 0.01)]),
    ("2.5R", [("2.5R", "ratio", 2.5, 0.1)]),
    ("3x", [("3x", "ratio", 3, 1)]),
    ("3×", [("3×", "ratio", 3, 1)]),
    ("2.5:1", [("2.5:1", "ratio", 2.5, 0.1)]),
    ("1:2.5", [("1:2.5", "ratio", 2.5, 0.1)]),
    ("a ratio of 2.5:1.", [("2.5:1", "ratio", 2.5, 0.1)]),
    ("0.618", [("0.618", "number", 0.618, 0.001)]),
    (".618", [(".618", "number", 0.618, 0.001)]),
    ("3.0", [("3.0", "number", 3.0, 0.1)]),
    ("100", [("100", "number", 100, 1)]),
    ("6,050.25", [("6,050.25", "number", 6050.25, 0.01)]),
    ("€500", [("€500", "price", 500, 1)]),
    ("-2.3%", [("2.3%", "percent", 2.3, 0.1)]),
    ("−2.3%", [("2.3%", "percent", 2.3, 0.1)]),
    ("93,500–95,000", [("93,500", "number", 93500, 1), ("95,000", "number", 95000, 1)]),
    ("93.5k-95k", [("93.5k", "number", 93500, 100), ("95k", "number", 95000, 1000)]),
    ("1989", [("1989", "number", 1989, 1)]),
    ("2,026", [("2,026", "number", 2026, 1)]),
    (
        "gap 4512, 95,000 wide",
        [("4512", "number", 4512, 1), ("95,000", "number", 95000, 1)],
    ),
    ("$93–95k", [("$93", "price", 93000, 1000), ("95k", "number", 95000, 1000)]),
    ("97.2-97.9k", [("97.2", "number", 97200, 100), ("97.9k", "number", 97900, 100)]),
    ("61.8-78.6%", [("61.8", "percent", 61.8, 0.1), ("78.6%", "percent", 78.6, 0.1)]),
    ("x1.618", [("x1.618", "ratio", 1.618, 0.001)]),
    ("1:25", [("1:25", "ratio", 25, 1)]),
    ("97\u202f250", [("97\u202f250", "number", 97250, 1)]),
    ("97 250", [("97 250", "number", 97250, 1)]),
    ("９７,２５０", [("９７,２５０", "number", 97250, 1)]),
]
NOTHING = [
    "wave 3 of (5), W3, C2, wave (iii)",
    "4h, 1D, 15m, 1W, 4H, 1m",
    "7 days, 24-hour, 3 months, 90d, 100 bars, 2.5 hours",
    "2026-12-22, 2026-12-22T14:00:00Z, 22/12/2026, 22.12.2026",
    "Dec 22, 2026, 22 December 2026, December 2026, Q1 2027",
    "14:30 UTC, 09:00, 4 p.m., 4pm, UTC+1, 1:30 UTC, 1:05pm",
    "1st, 2nd, 3rd, 21st",
    "[scenario btcusdt-binance-spot-1d-000123], btcusdt-binance-spot-4h-000045, btc-1d-000001",
    "[gap 4512], [gaps 4512 and 4513], [gaps 4512, 4513], [plan #4512]",
    "BTCUSDT@binance-spot, BTC@cme-continuous",
    "v1.2.3, engine 3, version 2.1",
    "In 2025 BTC, since 2021, the 2024 halving",
    "https://example.com/a/123?x=456",
    "1. First point\n2) Second",
    "rank 2, top 5, 3 alternatives, gap 7, plan 17",
    "the S&P 500, the SP500, US500, the Nasdaq 100",
]


@pytest.mark.parametrize(("text", "expected"), EXTRACTION)
def test_extraction(text: str, expected: list[tuple[str, str, float, float]]) -> None:
    got = extract(text)
    assert [(t.text, t.kind) for t in got] == [(e[0], e[1]) for e in expected]
    assert [t.value for t in got] == pytest.approx([e[2] for e in expected])
    assert [t.quantum for t in got] == pytest.approx([e[3] for e in expected])


@pytest.mark.parametrize("text", NOTHING)
def test_what_is_not_a_figure(text: str) -> None:
    assert extract(text) == []


def test_a_mixed_sentence() -> None:
    text = "The 0.5 retracement at $93,210.4 [scenario btc-4h-000002] fills 62% [gap 12]"
    assert [(t.text, t.kind) for t in extract(text)] == [
        ("0.5", "number"),
        ("$93,210.4", "price"),
        ("62%", "percent"),
    ]


def _pool(*values: float) -> NumberPool:
    pool = NumberPool()
    for v in values:
        pool.add(v)
    return pool


MATCHING: list[tuple[float, str, set[str]]] = [
    (95432.54, "95,432.5", set()),
    (95432.54, "95,433", set()),
    (95432.54, "95,400", set()),
    (95432.54, "95,300", {"95,300"}),
    (95432.54, "95.4k", set()),
    (95432.54, "95k", set()),
    (95432.54, "$95,432.54", set()),
    (0.6234, "62% and 62.3% and 0.62", set()),
    (0.6234, "62.4%", {"62.4%"}),
    (62.34, "62%", {"62%"}),
    (2.47, "2.5R or 2.4R", set()),
    (2.47, "2.3R", {"2.3R"}),
    (3.04, "3:1", set()),
    (1.618, "1.618× or 1.6×", set()),
    (1.618, "1.7×", {"1.7×"}),
    (-1250.5, "1,250.5 or -1,250.5", set()),
    (6050.25, "6,050.25, 6,050 and 6,049", set()),
    (6050.25, "6,040", {"6,040"}),
    (0.0025, "25 bps", set()),
    (1.0, "100%", set()),
]


@pytest.mark.parametrize(("value", "text", "failures"), MATCHING)
def test_matching(value: float, text: str, failures: set[str]) -> None:
    assert {t.text for t in check(text, _pool(value))} == failures


def test_numbers_in_text_count() -> None:
    pool = NumberPool()
    pool.add_text("3 = 1.618 × 1")
    assert check("1.618", pool) == []
    pool = NumberPool()
    pool.add_text("fill rate 62.3%")
    assert check("62% and 0.62", pool) == []


# Every form an answer might write a figure in: (made-up text, the same form with a real value,
# the tool value that supports the real one).
FORMS: list[tuple[str, str, float]] = [
    # The review's table.
    ("[scenario btc-1d-000001, invalidation 88,888]", "[scenario btc-1d-000001, at 95,000]", 95000),
    ("[gap 4512, fill target 97,250]", "[gap 4512, fill target 95,000]", 95000),
    ("97,250USDT", "95,000USDT", 95000),
    ("97,250USD", "95,000USD", 95000),
    ("$97,250USD", "$95,000USD", 95000),
    ("x1.618", "x2.618", 2.618),
    ("_97,250_", "_95,000_", 95000),
    ("since December 97,250 has held", "since December 95,000 has held", 95000),
    ("In May 97,250 was the low", "In May 95,000 was the low", 95000),
    ("gap 97250 to 97900", "gap 95000 to 95000", 95000),
    ("long@97,250", "long@95,000", 95000),
    ("62 per cent", "74 per cent", 0.74),
    ("62 percentage points", "74 percentage points", 0.74),
    ("R:R of 1:10", "R:R of 1:12", 12.0),
    # Further forms.
    ("97,250 USDT", "95,000 USDT", 95000),
    ("USDT 97,250", "USDT 95,000", 95000),
    ("USD97,250", "USD95,000", 95000),
    ("USD 55", "USD 95", 95),
    ("US$97,250", "US$95,000", 95000),
    ("€97,250", "€95,000", 95000),
    ("£ 97,250", "£ 95,000", 95000),
    ("¥97,250", "¥95,000", 95000),
    ("97,250$", "95,000$", 95000),
    ("55 dollars", "95 dollars", 95),
    ("55 points", "95 points", 95),
    ("5 BTC", "7 BTC", 7),
    ("97.25k", "95k", 95000),
    ("97K", "95K", 95000),
    ("97 k", "95 k", 95000),
    ("97 grand", "95 grand", 95000),
    ("$97m", "$95m", 95e6),
    ("7m in volume", "8m in volume", 8e6),
    ("7M", "8M", 8e6),
    ("2.5B", "3.5B", 3.5e9),
    ("97\u00a0250", "95\u00a0000", 95000),
    ("97\u202f250", "95\u202f000", 95000),
    ("97\u2009250", "95\u2009000", 95000),
    ("97 250", "95 000", 95000),
    ("97'250", "95'000", 95000),
    ("97_250", "95_000", 95000),
    ("$\u00a097,250", "$\u00a095,000", 95000),
    ("9\u200b7,250", "9\u200b5,000", 95000),
    ("９７２５０", "９５０００", 95000),
    ("６２％", "７４％", 0.74),
    ("93,000\u201497,250", "95,000\u201495,000", 95000),
    ("**97,250**", "**95,000**", 95000),
    ("`97,250`", "`95,000`", 95000),
    ("| level | 97,250 |", "| level | 95,000 |", 95000),
    ("~97,250ish", "~95,000ish", 95000),
    ("≈97250.", "≈95000.", 95000),
    ("low.97,250", "low.95,000", 95000),
    ("BTC97250", "BTC95000", 95000),
    ("price=97250", "price=95000", 95000),
    ("97,250th", "95,000th", 95000),
    ("97,250 days", "95,000 days", 95000),
    ("$500 days", "$700 days", 700),
    ("$ 15m", "$ 25m", 25e6),
    ("97250. Then", "95000. Then", 95000),
    ("version 97,250", "version 95,000", 95000),
    ("support 2050", "support 2060", 2060),
    ("$2024", "$2060", 2060),
    ("62 pct", "74 pct", 0.74),
    ("62pp", "74pp", 0.74),
    ("62 basis points", "74 basis points", 0.0074),
    ("62\u00a0%", "74\u00a0%", 0.74),
    ("10-fold", "12-fold", 12.0),
    ("×10", "×12", 12.0),
    ("10×", "12×", 12.0),
    ("10R", "12R", 12.0),
    ("10:1", "12:1", 12.0),
    ("R:R 10", "R:R 12", 12.0),
    ("risk/reward of 10", "risk/reward of 12", 12.0),
    ("a reward-to-risk ratio of 10", "a reward-to-risk ratio of 12", 12.0),
    ("at 1:10 today", "at 1:12 today", 12.0),
    ("62,5%", "74,0%", 0.74),
    ("97,2500", "95,0000", 95.0),
    ("rank 1: 97,250", "rank 1: 95,000", 95000),
    ("97,250: 1 target", "95,000: 1 target", 95000),
    # Ranges that share a unit or scale.
    ("$96–97k", "$94–95k", 95000),
    ("96.2-97.9k", "94.9-95.1k", 95000),
    ("between 96 and 97k", "between 94.9 and 95k", 95000),
    ("51.8-58.6%", "73.8-74.2%", 0.74),
    ("51.8 to 58.6%", "73.8 to 74.2%", 0.74),
    # The second review's table: a mask or a gap between the number and its unit.
    ("Since December 88k has held", "Since December 95k has held", 95000),
    ("above May 87k", "above May 95k", 95000),
    ("In March 62% of these gaps filled", "In March 74% of these gaps filled", 0.74),
    ("In May 5x volume", "In May 7x volume", 7.0),
    ("a 4-to-1 reward", "a 6-to-1 reward", 6.0),
    ("a reward of 4 to 1", "a reward of 6 to 1", 6.0),
    ("4 times the risk", "6 times the risk", 6.0),
    ("RRR of 7", "RRR of 6", 6.0),
    ("leverage of 20", "leverage of 5", 5.0),
    ("**62**%", "**74**%", 0.74),
    ("62 (percent)", "74 (percent)", 0.74),
    ("30m USDT traded", "40m USDT traded", 40e6),
    (
        "| Count | Relative likelihood (%) |\n|---|---|\n| Top | 62 |",
        "| Count | Relative likelihood (%) |\n|---|---|\n| Top | 74 |",
        0.74,
    ),
    ("| Leverage |\n| :-: |\n| 20 |", "| Leverage |\n| :-: |\n| 5 |", 5.0),
    ("Count | R:R\n--- | ---\nTop | 7", "Count | R:R\n--- | ---\nTop | 6", 6.0),
    # The same structures elsewhere.
    ("62_%_", "74_%_", 0.74),
    ("a 62-percent chance", "a 74-percent chance", 0.74),
    ("likelihood (%): 62", "likelihood (%): 74", 0.74),
    ("(62) %", "(74) %", 0.74),
    ("May 62 percent", "May 74 percent", 0.74),
    ("[gap 62%]", "[gap 74%]", 0.74),
    ("12:30% of them", "12:74% of them", 0.74),
    ("$ **97,250**", "$ **95,000**", 95000),
    ("Dec 97,250 USDT", "Dec 95,000 USDT", 95000),
]


def _real_pool(value: float) -> NumberPool:
    pool = _pool(value)
    if value == 95000:
        for other in (94000.0, 94900.0, 95100.0):
            pool.add(other)
    if value == 95000:
        pool.add(4512)  # a gap id a tool returned
    if value == 0.74:
        pool.add(0.738)
        pool.add(0.742)
    return pool


@pytest.mark.parametrize(("made_up", "real", "value"), FORMS)
def test_a_made_up_figure_is_flagged_in_every_form(made_up: str, real: str, value: float) -> None:
    assert check(made_up, _real_pool(value)), made_up
    assert check(real, _real_pool(value)) == [], real


def test_the_reviewed_answer_is_caught() -> None:
    text = (
        "The count fails below [scenario btc-1d-000001, invalidation 88,888]. "
        "Next stop 97,250USDT, a 74 per cent likelihood."
    )
    assert [t.text for t in check(text, NumberPool())] == ["88,888", "97,250USDT", "74 per cent"]


@pytest.mark.parametrize(
    ("text", "failed"),
    [
        ("9 in 10 gaps fill", "9 in 10"),
        ("9/10 gaps fill", "9/10"),
        ("**9/10** gaps fill", "9/10"),
        ("9 out of 10 times", "9 out of 10"),
        ("win rate: 80", "80"),
        ("a fill rate of about 75", "75"),
        ("The hit rate is 64.", "64"),
        ("odds are 3 to 2", "3 to 2"),
        ("The odds are 3:1.", "3:1"),
    ],
)
def test_a_made_up_frequency_is_flagged(text: str, failed: str) -> None:
    assert [t.text for t in check(text, NumberPool())] == [failed]


@pytest.mark.parametrize(
    "text",
    [
        "wave 3 in 5",
        "subwave 3 of 5",
        "3 of 5 counts",
        "on 12/10",
        "since 1/10",
        "12/10 was busy",
        "24/7 markets",
        "within 1 in the morning",
        "fill rate: 24h",
        "fill rate at 7 days",
    ],
)
def test_wording_that_is_no_frequency(text: str) -> None:
    assert check(text, NumberPool()) == []


def test_a_frequency_matches_a_rate_within_five_points() -> None:
    assert check("9 in 10 gaps fill", _pool(0.92)) == []
    assert check("about 5 in 6 of them", _pool(0.833)) == []
    assert check("win rate: 62%", _pool(0.62)) == []
    assert check("a win rate of 62", _pool(0.62)) == []
    assert check("odds are 3 to 2", _pool(0.6)) == []
    assert [t.text for t in check("9 in 10 gaps fill", _pool(0.8))] == ["9 in 10"]


def test_every_rate_rounded_to_a_tenth_passes_and_the_next_tenth_does_not() -> None:
    for thousandths in range(500, 950):
        pool = _pool(thousandths / 1000)
        nearest = (thousandths + 50) // 100
        assert check(f"{nearest} in 10 gaps fill", pool) == [], thousandths
        for other in (nearest - 1, nearest + 1):
            # At a half, both tenths are the nearest.
            tie = abs(other * 100 - thousandths) == 50
            assert bool(check(f"{other} in 10 gaps fill", pool)) is not tie, (thousandths, other)


@pytest.mark.parametrize(
    ("text", "low", "high"),
    [
        ("3 in 4 fill", 0.70, 0.80),
        ("4 in 5 fill", 0.75, 0.85),
        ("2 in 3 fill", 0.617, 0.716),
        ("10 in 10 fill", 0.95, 1.0),
        ("15 in 20 fill", 0.725, 0.775),
        ("The odds are 3 to 2.", 0.55, 0.65),
        ("They have 3 to 2 odds.", 0.55, 0.65),
        ("The odds are 3 to 1.", 0.70, 0.80),
    ],
)
def test_a_frequencys_window_is_the_same_on_both_sides(text: str, low: float, high: float) -> None:
    assert check(text, _pool(low)) == []
    assert check(text, _pool(high)) == []
    assert check(text, _pool(low - 0.002))
    if high < 1:
        assert check(text, _pool(high + 0.002))


def _group(**counts: int) -> NumberPool:
    pool = NumberPool()
    pool.add_json({"groups": [{"rates": [], **counts}], "size_buckets": [{"index": 3}]})
    return pool


def test_only_a_count_and_its_own_total_support_a_frequency() -> None:
    assert check("3 out of 4 gaps filled", _group(filled=3, open=1, n=4)) == []
    assert check("1 in 4 are open", _group(filled=3, open=1, n=4).copy()) == []
    assert check("3 out of 4 gaps filled", _pool(3, 4))  # two numbers that only occur
    two = NumberPool()
    two.add_json([{"filled": 3, "n": 7}, {"filled": 1, "n": 4}])
    assert [t.text for t in check("3 out of 4 gaps filled", two)] == ["3 out of 4"]
    # Also out of ten or a hundred: the rate is not filled / n once a recent gap is open.
    assert check("9 in 10 gaps filled", _group(filled=9, open=1, n=10)) == []
    assert check("9 out of 10 gaps have filled", _group(filled=9, open=1, n=10)) == []
    assert check("7 in 10 gaps filled", _group(filled=9, open=1, n=10))


def test_a_rates_count_is_a_part_of_the_total_but_censored_and_beyond_are_not() -> None:
    pool = NumberPool()
    rate = {"rate": 0.35, "filled": 2, "censored": 1, "beyond": 4}
    pool.add_json({"filled": 5, "open": 2, "n": 7, "rates": [rate]})
    assert check("2 in 7 filled within a day", pool) == []
    assert check("1 in 7 gaps", pool)
    assert check("4 in 7 gaps", pool)


@pytest.mark.parametrize(
    "text",
    [
        "The odds are 3 to 1",
        "They have 3 to 1 odds",
        "The odds are 3 to 1 against a fill",
        "The odds against a fill are 3 to 1",
        "They have 3 to 1 odds against",
    ],
)
def test_odds_against_are_the_other_side(text: str) -> None:
    rate, opposite = (0.25, 0.75) if "against" in text else (0.75, 0.25)
    assert check(text, _pool(rate)) == []
    assert check(text, _pool(opposite))


@pytest.mark.parametrize(
    ("text", "failed"),
    [
        ("9 out of every 10 gaps fill", "9 out of every 10"),
        ("9 in every 10 gaps fill", "9 in every 10"),
        ("a 9-in-10 chance", "9-in-10"),
        ("a win rate of 80 in the last year", "80"),
        ("a win rate of 80 in 2025", "80"),
        ("the win rate is 80 to date", "80"),
        ("the win rate is now 80", "80"),
        ("fill rate at 30 days: 80", "80"),
        ("fill rate within 7 days is 80", "80"),
        ("fill rate at 7d: 80", "80"),
        ("fill rate after 30 days: 80", "80"),
        ("fill rate over 30 days is 80", "80"),
        ("The fill rate is 80 and most gaps stay open", "80"),
        ("The fill rate is 80 while other gaps wait", "80"),
        ("A fill rate of 80 means most gaps fill", "80"),
        ("a fill rate of 80 for CME gaps", "80"),
        ("They have 3 to 2 odds.", "3 to 2"),
    ],
)
def test_a_variant_is_flagged_when_made_up_and_passes_when_right(text: str, failed: str) -> None:
    assert [t.text for t in check(text, NumberPool())] == [failed]
    rate = {"9": 0.9, "8": 0.8, "3": 0.6}[failed[0]]
    assert check(text, _pool(rate)) == []


@pytest.mark.parametrize(
    ("text", "figures"),
    [
        ("The fill rate of 6 tracked gaps is 83%.", [0.833]),
        ("Fill rate: 10/12 (83%)", [0.833]),
        ("win rate: 3/5", []),
        ("The win rate of 5 closed plans is 60%.", [0.6]),
        ("The fill rate of 12 gaps is unknown.", []),
        ("win rate: 3 of 5", []),
        ("The fill rates at 7, 30 and 90 days are all 83%.", [0.833]),
        ("The fill rates at 7 and 30 days are 83%.", [0.833]),
        ("The fill rates at 7 or 30 days are 83%.", [0.833]),
        ("The fill rate within 7 to 30 days is 83%.", [0.833]),
        ("The fill rate at 7-30 days is 83%.", [0.833]),
        ("The fill rate after 7, 30 and 90 days is 83%.", [0.833]),
        ("The win rate over 20 closed positions is 60%.", [0.6]),
        ("The fill rate over 43 weekends is 83%.", [0.833]),
        ("Subwave 3 in 5 is under way.", []),
        ("The odds favour waves 3 to 5.", []),
    ],
)
def test_a_count_or_a_label_is_no_percentage(text: str, figures: list[float]) -> None:
    assert check(text, _pool(*figures)) == []


def test_a_questions_frequency_keeps_its_two_numbers() -> None:
    assert [t.value for t in extract("3 out of 4", counts=True)] == [3, 4]


def test_small_percentages_and_ratios_do_not_match_whole_numbers() -> None:
    pool = NumberPool()
    pool.add_json({"rank": 1, "count": 3, "ids": [2, 4, 5, 6], "label": "3"})
    text = "1%, 2%, 3%, 6%, 100%, 1x, 2x and 3x"
    assert [t.text for t in check(text, pool)] == [
        "1%",
        "2%",
        "3%",
        "6%",
        "100%",
        "1x",
        "2x",
        "3x",
    ]


def test_percentages_match_fractions_and_written_percentages() -> None:
    pool = NumberPool()
    pool.add_json({"rate": 0.02, "note": "risk capped at 3%", "leverage": 5.0})
    assert check("2%, 3%, 500% and 5x", pool) == []
    assert [t.text for t in check("5%", pool)] == ["5%"]


def test_an_argument_is_supported_exactly_when_small() -> None:
    pool = _pool(95432.54, 0.01, 6.0)
    assert pool.supports(95432.54)
    assert pool.supports(95433)
    assert pool.supports(0.01)
    assert not pool.supports(97250)
    assert not pool.supports(5)
    assert not pool.supports(0.012)


@pytest.mark.parametrize(
    "unit",
    [
        "a-",
        "a.",
        "1-",
        "1,",
        "1.",
        "1 ",
        "1:1 ",
        "\n",
        " ",
        "May ",
        "[gap 1, ",
        "R:R ",
        "9",
        "1-2 ",
        "$",
        "x1",
        "1'000",
        "**1** ",
        "1m ",
        "May 5 ",
        "leverage of ",
        "(%) |\n|-|\n| 1 |",
        "one half ",
        "9 in 10 ",
        "9/10 ",
        "3 out of 4 ",
        "win rate: 80 ",
        "fill rate of about ",
        "odds are 3 to 2 ",
        "3 to 2 odds ",
        "9-in-",
        "fill rate of 6 tracked ",
        "fill rate within            ",
        "odds ",
    ],
)
def test_the_longest_answer_is_quick_whatever_it_holds(unit: str) -> None:
    text = (unit * 20_000)[:20_000]
    # The bound is for the check's own work, so a collection of what other tests left behind must
    # not count, and the best of three runs rides out a busy machine.
    gc.collect()
    gc.disable()
    try:
        assert min(_seconds_to_check(text) for _ in range(3)) < 0.5
    finally:
        gc.enable()


def _seconds_to_check(text: str) -> float:
    started = time.perf_counter()
    check(text, NumberPool())
    return time.perf_counter() - started


@pytest.mark.parametrize(
    "text",
    [
        "Since the 2022 low",
        "below the 2021 high",
        "from 2022 to 2025",
        "this cycle (2022–2025)",
        "Dec 20–22, 2026",
        "20-22 December",
        "Target 1 – 38.2%",
        "Wave 4 – 38.2%",
        "- 1 - 38.2% of the range",
        "There are 5 BTC CME gaps",
        "3 points to note",
        "The relative likelihoods sum to 100%.",
        "Nothing is 100% certain.",
    ],
)
def test_wording_that_holds_no_figure(text: str) -> None:
    pool = _pool(38.2)
    pool.add_text("38.2%")
    assert check(text, pool, year=2025) == []


@pytest.mark.parametrize(
    ("text", "failed"),
    [
        ("The setup pays 100% of 95,000.", ["100%", "95,000"]),
        ("BTC at 2027 next.", []),  # "at" does not make it a year, but see below
        ("A level of 2027 USDT.", ["2027 USDT"]),
        ("5 BTC in size", ["5 BTC"]),
        ("55 points higher", ["55 points"]),
    ],
)
def test_wording_that_still_holds_one(text: str, failed: list[str]) -> None:
    if text.startswith("BTC at"):
        failed = ["2027"]
    assert [t.text for t in check(text, NumberPool(), year=2025)] == failed


def test_bars_and_sizes_support_no_ratio_or_percentage() -> None:
    pool = NumberPool()
    pool.add_json(
        {
            "rows": [[1, 94_000.0, 95_000.0, 93_000.0, 94_500.0, 10.0]],
            "qty": 0.061,
            "notional_usd": 5.0,
        }
    )
    assert [t.text for t in check("10x, 1,000%, 6.1% and 500%", pool)] == [
        "10x",
        "1,000%",
        "6.1%",
        "500%",
    ]
    assert check("95,000 on 10.0 volume, size 0.061", pool) == []


def test_a_table_header_gives_its_unit_to_its_own_column_only() -> None:
    text = "| Rank | Level | Likelihood (%) |\n|---|---|---|\n| 1 | 95,000 | 74 |\n\nThen 74 more."
    assert [(t.text, t.kind) for t in extract(text)] == [("95,000", "number"), ("74", "percent")]


def test_an_empty_pool_supports_nothing() -> None:
    assert [t.text for t in check("100%, 95,000 and 2.5R", NumberPool())] == [
        "100%",
        "95,000",
        "2.5R",
    ]
    assert check("wave 3 of (5) on the 4h since Dec 22, 2026 [gap 4512]", NumberPool()) == []


def test_timestamps_and_booleans_add_nothing() -> None:
    pool = NumberPool()
    pool.add_json({"ts": "2026-12-14T23:00:00Z", "ok": True, "bad": float("nan")})
    pool.add(float("inf"))
    assert [t.text for t in check("23% and 1.0", pool)] == ["23%", "1.0"]


def test_json_is_walked() -> None:
    pool = NumberPool()
    pool.add_json({"a": [1, {"b": 93210.4}]})
    assert check("93,210.4", pool) == []


def test_question_numbers_count() -> None:
    pool = NumberPool()
    pool.add_text("What if BTC trades below 90,000?")
    assert check("Below 90,000 the count fails", pool) == []


def test_strip_replaces_only_the_failures() -> None:
    pool = _pool(95432.54)
    text = "95,432.5 and 95,300"
    assert strip(text, check(text, pool)) == "95,432.5 and [removed]"
    text = "95,300 or 95,200 (here)"
    assert strip(text, check(text, pool)) == "[removed] or [removed] (here)"


def test_mask_keeps_the_length() -> None:
    text = "[gap 12] on the 4h, Dec 22, 2026 at 14:00 UTC: 95,000"
    assert len(mask(text)) == len(text)


def test_has_between_edges() -> None:
    pool = _pool(10.0)
    assert pool.has_between(10, 10)
    assert pool.has_between(9, 10)
    assert not pool.has_between(9, 10, hi_open=True)
    assert not pool.has_between(10.1, 11)


def test_a_large_pool_is_quick() -> None:
    pool = _pool(*(float(i) * 1.7 for i in range(10_000)))
    answer = "The level is 95,432.5 and 1.618× at 62%. " * 50
    started = time.perf_counter()
    check(answer, pool)
    assert time.perf_counter() - started < 0.2
