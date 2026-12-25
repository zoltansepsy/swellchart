"""When the trend filter has news, and in what words (#112)."""

from __future__ import annotations

import pytest

from swellchart.trend.text import change, percent
from tests.trend_fakes import day

BAND = 0.05
FORBIDDEN = ("profit", "gain", "return", "buy", "sell")


@pytest.mark.parametrize(
    ("value", "text"), [(0, "0%"), (0.004, "under 1%"), (0.62, "62%"), (1, "100%")]
)
def test_percent(value: float, text: str) -> None:
    assert percent(value) == text


@pytest.mark.parametrize(
    ("before", "after", "kind", "summary"),
    [
        (0.62, 0.0, "flat", "Flat · stand aside on the long side, size limit was 62%"),
        (0.0, 0.62, "up", "Up (4 of 4) · size limit 62%, was 0%"),
        (0.62, 0.45, "level", "Up (4 of 4) · size limit 45%, was 62%"),
    ],
)
def test_a_changed_limit(before: float, after: float, kind: str, summary: str) -> None:
    payload = change(day(1, before), day(2, after), BAND)
    assert payload is not None
    assert (payload["kind"], payload["summary"]) == (kind, summary)
    assert (payload["previous_limit"], payload["size_limit"]) == (before, after)
    assert payload["instrument"] == "BTCUSD@bitstamp-spot"
    assert payload["known_at"] == "2024-01-04T00:00:00+00:00"
    assert not any(word in summary.lower() for word in FORBIDDEN)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (day(2, 0.62), day(2, 0.0)),  # the same day, computed again
        (day(3, 0.62), day(2, 0.0)),
        (day(1, 0.62), day(2, 0.62)),
        (day(1, 0.0), day(2, 0.0)),
        (day(1, 0.62), day(2, 0.64)),  # a correction inside the band
    ],
)
def test_no_news(before: object, after: object) -> None:
    assert change(before, after, BAND) is None  # type: ignore[arg-type]
