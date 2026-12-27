"""When a price move is sudden, and what is usual for an hour. Invented candles."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from swellchart.moves.rule import Bar, Direction, Earlier, Move, bars, find, may_follow
from swellchart.moves.usual import usual_sizes
from tests.move_fakes import MINUTE, PRICE, QUIET, frame, history, minutes, path
from tests.news_fakes import NOW

FLAT = (60, PRICE)


def found(
    main: list[float], second: list[float] | None = None, usual: dict[int, float] = QUIET
) -> Move | None:
    return find(minutes(NOW, main), minutes(NOW, second or main), NOW, usual)


def test_a_sharp_fall() -> None:
    move = found(path(FLAT, (3, PRICE * 0.984)))
    assert move is not None
    assert (move.direction, move.window_minutes) == (Direction.DOWN, 5)
    assert (move.from_price, move.to_price) == (PRICE, pytest.approx(PRICE * 0.984))  # type: ignore[comparison-overlap]
    assert move.size == pytest.approx(0.016)
    assert (move.usual, move.threshold) == (0.001, 0.012)
    # From the last minute that still had the high.
    assert (move.started_at, move.ended_at) == (NOW - 3 * MINUTE, NOW)


def test_a_sharp_rise() -> None:
    move = found(path(FLAT, (4, PRICE * 1.015)))
    assert move is not None
    assert move.direction is Direction.UP
    assert move.size == pytest.approx(0.015)


def test_too_small_and_a_slow_drift_are_not_moves() -> None:
    assert found(path(FLAT, (3, PRICE * 0.989))) is None
    assert found(path(FLAT, (120, PRICE * 0.97))) is None


def test_the_longer_window() -> None:
    move = found(path(FLAT, (12, PRICE * 0.978)))
    assert move is not None
    assert move.window_minutes == 15
    assert move.threshold == 0.020


def test_a_wild_hour_asks_for_more() -> None:
    closes = path(FLAT, (3, PRICE * 0.984))
    assert found(closes, usual={5: 0.003, 15: 0.006}) is None
    move = found(path(FLAT, (3, PRICE * 0.98)), usual={5: 0.003, 15: 0.006})
    assert move is not None
    assert move.threshold == pytest.approx(0.018)


def test_one_market_alone_is_not_a_move() -> None:
    fall = path(FLAT, (3, PRICE * 0.984))
    assert found(fall, path((63, PRICE))) is None
    assert found(fall, path(FLAT, (3, PRICE * 0.994))) is None  # less than half
    assert found(fall, path(FLAT, (3, PRICE * 1.016))) is None  # the other way
    assert found(fall, path(FLAT, (3, PRICE * 0.991))) is not None


def test_both_markets_need_the_newest_minute() -> None:
    fall = minutes(NOW, path(FLAT, (3, PRICE * 0.984)))
    assert find(fall, fall[:-1], NOW, QUIET) is None
    assert find(fall[:-1], fall, NOW, QUIET) is None


def test_a_spike_of_one_minute() -> None:
    quiet = minutes(NOW, path((60, PRICE)))
    wick = Bar(quiet[-3].ts, PRICE, PRICE * 0.95, PRICE)
    series = [*quiet[:-3], wick, *quiet[-2:]]
    # On one market only it is nothing. On both, the price did come up that far from the low.
    assert find(series, quiet, NOW, QUIET) is None
    assert find(quiet, series, NOW, QUIET) is None
    move = find(series, series, NOW, QUIET)
    assert move is not None
    assert move.direction is Direction.UP
    # A minute flagged as a spike is left out altogether.
    cleaned = bars(frame(series, spikes=[wick.ts]))
    assert wick.ts not in [b.ts for b in cleaned]
    assert find(cleaned, cleaned, NOW, QUIET) is None


def test_the_window_is_of_time_not_of_candles() -> None:
    before = minutes(NOW - 30 * MINUTE, path((60, PRICE)))
    after = minutes(NOW, path((2, PRICE * 0.97), start=PRICE * 0.97))
    series = [*before, *after]  # 28 minutes are missing
    assert find(series, series, NOW, QUIET) is None


def move_at(closes: list[float], end: datetime) -> tuple[Move, list[Bar]]:
    series = minutes(end, closes)
    move = find(series, series, end, QUIET)
    assert move is not None
    return move, series


def earlier(after: timedelta, to: float = PRICE * 0.984) -> Earlier:
    """A fall found `after` before NOW."""
    return Earlier(Direction.DOWN, NOW - after, to, 0.012)


def test_inside_the_pause_only_a_move_that_goes_further() -> None:
    low = PRICE * 0.984
    last = earlier(timedelta(minutes=20))
    again, series = move_at(path((60, low), (3, low * 0.985), start=low), NOW)
    assert not may_follow(again, last, series, NOW, QUIET)  # not twice the threshold further
    further, series = move_at(path((60, low), (3, low * 0.975), start=low), NOW)
    assert may_follow(further, last, series, NOW, QUIET)
    # A turn counts once it is twice the size a move has to be.
    bounce, series = move_at(path((60, low), (3, low * 1.015), start=low), NOW)
    assert not may_follow(bounce, last, series, NOW, QUIET)
    turn, series = move_at(path((60, low), (3, low * 1.03), start=low), NOW)
    assert may_follow(turn, last, series, NOW, QUIET)
    assert may_follow(again, None, series, NOW, QUIET)


def test_after_the_pause_the_price_must_have_calmed() -> None:
    last = earlier(timedelta(minutes=80))
    calm, series = move_at(path((180, PRICE), (3, PRICE * 0.984)), NOW)
    assert may_follow(calm, last, series, NOW, QUIET)
    # One long fall since before the pause ended: still the same move.
    falling, series = move_at(path((60, PRICE), (100, PRICE * 0.6)), NOW)
    assert not may_follow(falling, last, series, NOW, QUIET)
    # A pause that ended before the candles read begin says nothing.
    assert may_follow(falling, earlier(timedelta(hours=9)), series, NOW, QUIET)


def test_usual_is_the_median_for_the_hour() -> None:
    usual = usual_sizes(frame(history(NOW)), NOW)
    assert usual == {5: pytest.approx(0.0005, rel=0.01), 15: pytest.approx(0.0005, rel=0.01)}  # type: ignore[comparison-overlap]


def test_usual_needs_two_weeks() -> None:
    assert usual_sizes(frame(history(NOW, days=13)), NOW) is None
    assert usual_sizes(frame(history(NOW, days=14)), NOW) is not None


def wide(bar: Bar) -> Bar:
    return Bar(bar.ts, PRICE * 1.01, PRICE * 0.99, PRICE)


def test_usual_takes_the_hours_beside_and_days_of_the_same_kind() -> None:
    hour = datetime(2026, 12, 25, 0, 0, tzinfo=UTC)  # a Friday, the first hour of the day
    past = history(hour, days=21)

    def usual_with(wild: set[int], *, weekend: bool) -> float:
        series = [
            wide(b) if b.ts.hour in wild and (b.ts.weekday() >= 5) is weekend else b for b in past
        ]
        sizes = usual_sizes(frame(series), hour)
        assert sizes is not None
        return sizes[5]

    assert usual_with({23, 0, 1}, weekend=False) == pytest.approx(0.01, rel=0.02)
    assert usual_with({23, 0, 1}, weekend=True) == pytest.approx(0.0005, rel=0.01)
    assert usual_with({11, 12, 13}, weekend=False) == pytest.approx(0.0005, rel=0.01)


def test_usual_leaves_spikes_and_the_hour_itself_out() -> None:
    past = history(NOW + timedelta(hours=1))
    series = [wide(b) if b.ts >= NOW else b for b in past]
    assert usual_sizes(frame(series), NOW) == usual_sizes(frame(history(NOW)), NOW)
    spikes = [b.ts for b in past if b.ts.hour == 12]
    series = [wide(b) if b.ts in set(spikes) else b for b in past]
    sizes = usual_sizes(frame(series, spikes), NOW)
    assert sizes is not None
    assert sizes[5] == pytest.approx(0.0005, rel=0.01)
