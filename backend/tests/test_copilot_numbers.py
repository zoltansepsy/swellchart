"""The copilot's number check: extraction, matching and stripping."""

from __future__ import annotations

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
    ("gap 4512, 95,000 wide", [("95,000", "number", 95000, 1)]),
]
NOTHING = [
    "wave 3 of (5), W3, C2, wave (iii)",
    "4h, 1D, 15m, 1W, 4H, 1m",
    "7 days, 24-hour, 3 months, 90d, 100 bars, 2.5 hours",
    "2026-12-22, 2026-12-22T14:00:00Z, 22/12/2026, 22.12.2026",
    "Dec 22, 2026, 22 December 2026, December 2026, Q1 2027",
    "14:30 UTC, 09:00, 4 p.m., 4pm, UTC+1",
    "1st, 2nd, 3rd, 21st",
    "[scenario btcusdt-binance-spot-1d-000123], btcusdt-binance-spot-4h-000045, btc-1d-000001",
    "[gap 4512], gap 4512, gap 4512., gaps 4512 and 4513, gaps 4512, 4513, #4512, plan 17, id 300",
    "BTCUSDT@binance-spot, BTC@cme-continuous",
    "v1.2.3, engine 3, version 2.1",
    "In 2025 BTC, 2100",
    "https://example.com/a/123?x=456",
    "1. First point\n2) Second",
    "1:25",
    "rank 2, top 5, 3 alternatives",
    "x2, abc123",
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
    (62.34, "62%", set()),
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
