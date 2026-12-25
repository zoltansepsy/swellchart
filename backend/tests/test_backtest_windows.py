"""The measurement of time windows from replay files (#104), on hand-made records."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from swellchart.backtest.windows import build_report, calls_of, figures, main, report_text

T0 = datetime(2020, 1, 1, tzinfo=UTC)
DAY = timedelta(days=1)


def at(day: float) -> str:
    return (T0 + day * DAY).isoformat()


def count(
    days: list[int],
    prices: list[float],
    *,
    in_progress: bool = True,
    pattern: str = "impulse",
    rank: int = 1,
    correction: dict[str, Any] | None = None,
) -> dict[str, Any]:
    kinds = ["low", "high"]
    return {
        "rank": rank,
        "pattern": pattern,
        "direction": "up",
        "in_progress": in_progress,
        "points": [
            [at(d), p, kinds[i % 2]] for i, (d, p) in enumerate(zip(days, prices, strict=True))
        ],
        "correction": correction,
    }


def close(
    day: int, *counts: dict[str, Any], high: float = 101.0, low: float = 99.0
) -> dict[str, Any]:
    return {
        "tf": "1d",
        "as_of": at(day + 1),
        "bar": [at(day), 100.0, high, low, 100.0],
        "counts": list(counts),
    }


# Wave 1 took 10 days, so wave 3 from day 14 is due between day 20.18 and day 30.18.
WAVE3 = count([0, 10, 14, 18], [100, 120, 110, 130])
NAMED = count([0, 10, 14, 25, 30], [100, 120, 110, 150, 140])


def test_a_wave_is_one_call_and_ends_where_a_later_count_names_the_next() -> None:
    (call, fourth) = calls_of([close(18, WAVE3), close(19, WAVE3), close(31, NAMED)])
    assert call.bar == T0 + 18 * DAY
    assert call.related == 10 * DAY
    assert call.ended == T0 + 25 * DAY
    assert call.window.start == T0 + (14 + 6.18) * DAY
    assert fourth.ended is None  # wave 4 of the later count: nobody named its end
    out = figures([call, fourth])
    assert (out["windows"], out["ended"]) == (2, 1)
    assert out["inside"] == 1.0
    # A window as wide from the call's bar (day 18 to 28) holds day 25 too.
    assert out["inside_from_call"] == 1.0
    assert out["median_width_weeks"] == pytest.approx(10 / 7)
    assert out["median_width_of_related"] == pytest.approx(1.0)
    assert out["ended_before_call"] == 0.0
    assert out["window_over_at_call"] == 0.0


def test_an_end_outside_the_window_and_a_window_already_over() -> None:
    late = count([0, 10, 14, 45, 50], [100, 120, 110, 150, 140])
    (call, _) = calls_of([close(40, WAVE3), close(51, late)])
    out = figures([call])
    assert out["inside"] == 0.0
    assert out["inside_from_call"] == 1.0  # day 40 to 50
    assert out["window_over_at_call"] == 1.0


def test_another_pattern_does_not_name_the_end() -> None:
    other = count([0, 10, 14, 25, 30], [100, 120, 110, 150, 140], pattern="leading_diagonal")
    (call, *_) = calls_of([close(18, WAVE3), close(31, other)])
    assert call.ended is None


FINISHED = count(
    [0, 10, 14, 25, 30, 40],
    [100, 120, 110, 150, 140, 200],
    in_progress=False,
    correction={"extreme": [at(44), 170.0, "low", None], "a": None, "b": None},
)


def corrected(*bars: tuple[int, float, float]) -> list[dict[str, Any]]:
    """The finished impulse (100 to 200) shown at day 41, then bars (day, high, low)."""
    rows = [close(40, high=200.0, low=195.0), close(41, FINISHED, high=199.0, low=190.0)]
    return rows + [close(d, high=h, low=low) for d, h, low in bars]


def test_a_correction_ends_at_its_farthest_point_once_most_of_it_is_recovered() -> None:
    # 23.6% of the pattern is 23.6: the dip to 190 is not yet a correction, the fall to 170 is.
    (call,) = calls_of(corrected((42, 198, 175), (43, 185, 170), (44, 192, 180), (45, 196, 188)))
    assert call.pattern == "correction"
    assert call.related == 5 * DAY  # wave 4; wave 2 took 4 days
    assert call.ended == T0 + 43 * DAY


def test_a_new_extreme_before_a_correction_started_leaves_it_out() -> None:
    (call,) = calls_of(corrected((42, 201, 195), (43, 190, 150), (44, 199, 180)))
    assert call.ended is None
    # And a correction still running at the end of the data never ended.
    (call,) = calls_of(corrected((42, 180, 160)))
    assert call.ended is None


def write(folder: Path, closes: list[dict[str, Any]], start: str = "2020-01-01") -> Path:
    folder.mkdir()
    (folder / "a.json").write_text(
        json.dumps(
            {
                "start": start,
                "end": "2021-01-01" if start.startswith("2020") else "2025-02-01",
                "variant": "B",
                "engine_version": "t",
                "settings": {"waves": {"move_on_retrace": 0.382}},
                "closes": closes,
            }
        )
    )
    return folder


def test_the_rule_needs_thirty_ended_waves_and_half_of_them_inside(tmp_path: Path) -> None:
    report = build_report(write(tmp_path / "few", [close(18, WAVE3), close(31, NAMED)]))
    assert report["passes"] is None
    assert report["move_on_retrace"] == 0.382
    assert "No verdict" in report_text(report)

    def many(inside: int) -> list[dict[str, Any]]:
        closes: list[dict[str, Any]] = []
        for i in range(30):
            base = 40 * i
            end = base + (25 if i < inside else 35)
            days = [base, base + 10, base + 14]
            closes.append(close(base + 18, count([*days, base + 18], [100, 120, 110, 130])))
            closes.append(
                close(base + 36, count([*days, end, base + 36], [100, 120, 110, 150, 140]))
            )
        return closes

    assert build_report(write(tmp_path / "half", many(15)))["passes"] is True
    less = build_report(write(tmp_path / "less", many(14)))
    assert less["passes"] is False
    assert less["total"]["ended"] == 30
    assert set(less["timeframes"]) == {"1d"}
    assert "impulse" in less["patterns"]
    assert "Fails" in report_text(less)


def test_data_from_2025_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = write(tmp_path / "late", [close(18, WAVE3)], start="2025-01-01")
    assert main([str(folder)]) == 2
    assert "2024-12-01" in capsys.readouterr().err


def test_the_command_writes_the_report(tmp_path: Path) -> None:
    folder = write(tmp_path / "run", [close(18, WAVE3), close(31, NAMED)])
    out = tmp_path / "report.json"
    assert main([str(folder), "--json", str(out)]) == 0
    assert json.loads(out.read_text())["total"]["ended"] == 1
