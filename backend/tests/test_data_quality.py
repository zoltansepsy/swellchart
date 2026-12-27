from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl
import pytest
from hypothesis import given
from hypothesis import strategies as st

from swellchart.data.hours import ALWAYS_OPEN
from swellchart.data.quality import (
    HoleRange,
    find_missing_minutes,
    flag_spikes,
    to_ranges,
    validate_bars,
)
from swellchart.domain import Timeframe
from swellchart.settings import AnalysisSettings
from tests.data_fakes import T0, flat_bars, minute_bars

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def reasons(rows: list[tuple[float, ...]], tf: Timeframe = Timeframe.M1) -> list[str]:
    _, rejected = validate_bars(minute_bars(T0, rows), tf, now=NOW)
    return rejected["reason"].to_list()


OK = (100.0, 101.0, 99.0, 100.5, 1.0)


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        ((100.0, float("nan"), 99.0, 100.0, 1.0), "not_finite"),
        ((100.0, float("inf"), 99.0, 100.0, 1.0), "not_finite"),
        ((100.0, 101.0, 99.0, 100.0, float("nan")), "not_finite"),
        ((0.0, 1.0, 0.0, 0.5, 1.0), "non_positive_price"),
        ((100.0, 99.0, 101.0, 100.0, 1.0), "high_below_low"),
        ((102.0, 101.0, 99.0, 100.0, 1.0), "open_outside_range"),
        ((98.0, 101.0, 99.0, 100.0, 1.0), "open_outside_range"),
        ((100.0, 101.0, 99.0, 102.0, 1.0), "close_outside_range"),
        ((100.0, 101.0, 99.0, 100.0, -1.0), "negative_volume"),
    ],
)
def test_each_rule_rejects_with_its_reason(row: tuple[float, ...], reason: str) -> None:
    valid, rejected = validate_bars(minute_bars(T0, [OK, row]), Timeframe.M1, now=NOW)
    assert valid.height == 1
    assert rejected["reason"].to_list() == [reason]
    assert rejected["ts_open"].to_list() == [T0 + timedelta(minutes=1)]


def test_null_values_are_not_finite() -> None:
    bars = minute_bars(T0, [OK]).with_columns(pl.lit(None, dtype=pl.Float64).alias("h"))
    _, rejected = validate_bars(bars, Timeframe.M1, now=NOW)
    assert rejected["reason"].to_list() == ["not_finite"]


def test_first_failing_rule_wins() -> None:
    assert reasons([(-1.0, float("nan"), 99.0, 100.0, 1.0)]) == ["not_finite"]


def test_duplicates_keep_the_last_row() -> None:
    a = minute_bars(T0, [OK])
    b = minute_bars(T0, [(100.0, 105.0, 99.0, 101.0, 7.0)])
    valid, _ = validate_bars(pl.concat([a, b]), Timeframe.M1, now=NOW)
    assert valid.height == 1
    assert valid["h"].to_list() == [105.0]


def test_a_bar_off_the_grid_is_misaligned() -> None:
    bars = minute_bars(T0 + timedelta(seconds=30), [OK])
    _, rejected = validate_bars(bars, Timeframe.M1, now=NOW)
    assert rejected["reason"].to_list() == ["misaligned"]
    off = minute_bars(T0 + timedelta(minutes=5), [OK])
    _, rejected = validate_bars(off, Timeframe.M15, now=NOW)
    assert rejected["reason"].to_list() == ["misaligned"]


def test_bars_not_yet_closed_are_rejected_within_the_clock_tolerance() -> None:
    now = T0 + timedelta(minutes=1)
    ok, _ = validate_bars(minute_bars(T0, [OK]), Timeframe.M1, now=now - timedelta(seconds=5))
    assert ok.height == 1
    valid, rejected = validate_bars(
        minute_bars(T0, [OK]), Timeframe.M1, now=now - timedelta(seconds=6)
    )
    assert valid.is_empty()
    assert rejected["reason"].to_list() == ["not_closed"]


def test_a_naive_ts_open_raises() -> None:
    naive = pl.DataFrame({"ts_open": [datetime(2026, 12, 21, 10, tzinfo=None)]  # noqa: DTZ001
, "o": [1.0], "h": [1.0],
                          "l": [1.0], "c": [1.0]})  # fmt: skip
    with pytest.raises(ValueError, match="timezone"):
        validate_bars(naive, Timeframe.M1, now=NOW)


# Spikes -----------------------------------------------------------------------------------------

SPIKE = (100.0, 115.0, 100.0, 101.0)


def with_spike_candidate(peer_range: float | None) -> tuple[pl.DataFrame, list[pl.DataFrame]]:
    start = T0
    bars = pl.concat(
        [flat_bars(start, 20, half_range=0.5), minute_bars(start + 20 * _MIN, [SPIKE])]
    )
    if peer_range is None:
        return bars, [flat_bars(start, 20)]
    peer_bar = minute_bars(
        start + 20 * _MIN, [(100.0, 100.0 + peer_range / 2, 100.0 - peer_range / 2, 100.0)]
    )
    return bars, [pl.concat([flat_bars(start, 20), peer_bar])]


_MIN = timedelta(minutes=1)


def test_a_spike_contradicted_by_the_peer_is_flagged() -> None:
    bars, peers = with_spike_candidate(1.0)
    out = flag_spikes(bars, peers=peers)
    assert out["is_spike"].to_list() == [False] * 20 + [True]


def test_a_spike_confirmed_by_the_peer_is_kept() -> None:
    bars, peers = with_spike_candidate(10.0)
    assert not flag_spikes(bars, peers=peers)["is_spike"].any()


def test_of_two_peers_one_confirming_is_enough() -> None:
    bars, confirming = with_spike_candidate(10.0)
    _, contradicting = with_spike_candidate(1.0)
    for peers in ([*confirming, *contradicting], [*contradicting, *confirming]):
        assert not flag_spikes(bars, peers=peers)["is_spike"].any()


def test_a_spike_neither_of_two_peers_confirms_is_flagged() -> None:
    bars, first = with_spike_candidate(1.0)
    _, second = with_spike_candidate(2.0)
    out = flag_spikes(bars, peers=[*first, *second])
    assert out["is_spike"].to_list() == [False] * 20 + [True]


def test_a_bar_without_a_peer_minute_is_not_flagged() -> None:
    bars, peers = with_spike_candidate(None)
    assert not flag_spikes(bars, peers=peers)["is_spike"].any()
    assert not flag_spikes(bars, peers=[])["is_spike"].any()


def test_a_range_of_exactly_ten_times_atr_is_not_flagged() -> None:
    # Flat bars of range 1 give ATR 1; a bar with range 10 is not strictly above 10 x ATR.
    bars = pl.concat(
        [flat_bars(T0, 20, half_range=0.5), minute_bars(T0 + 20 * _MIN, [(100, 105, 95, 100)])]
    )
    peers = [flat_bars(T0, 21, half_range=0.5)]
    assert not flag_spikes(bars, peers=peers)["is_spike"].any()


def test_nothing_is_flagged_during_warm_up() -> None:
    bars = pl.concat([flat_bars(T0, 13), minute_bars(T0 + 13 * _MIN, [SPIKE])])
    peers = [flat_bars(T0, 14)]
    assert not flag_spikes(bars, peers=peers)["is_spike"].any()
    bars = pl.concat([flat_bars(T0, 14), minute_bars(T0 + 14 * _MIN, [SPIKE])])
    peers = [flat_bars(T0, 15)]
    assert flag_spikes(bars, peers=peers)["is_spike"].to_list()[-1]


def test_spikes_do_not_move_the_atr_so_consecutive_spikes_are_both_flagged() -> None:
    bars = pl.concat([flat_bars(T0, 20), minute_bars(T0 + 20 * _MIN, [SPIKE, SPIKE])])
    peers = [flat_bars(T0, 22)]
    assert flag_spikes(bars, peers=peers)["is_spike"].to_list()[-2:] == [True, True]


def test_history_gives_the_same_flags_as_running_on_everything() -> None:
    bars, peers = with_spike_candidate(1.0)
    whole = flag_spikes(bars, peers=peers)
    split = flag_spikes(bars.slice(15), peers=peers, history=whole.slice(0, 15))
    assert split["is_spike"].to_list() == whole["is_spike"].to_list()[15:]


def test_stored_spike_flags_in_history_stay_out_of_the_atr() -> None:
    history = pl.concat([flat_bars(T0, 20), minute_bars(T0 + 20 * _MIN, [SPIKE], spikes=[0])])
    new = minute_bars(T0 + 21 * _MIN, [SPIKE])
    out = flag_spikes(new, peers=[flat_bars(T0 + 21 * _MIN, 1)], history=history)
    assert out["is_spike"].to_list() == [True]


def test_empty_bars_come_back_empty() -> None:
    assert flag_spikes(minute_bars(T0, []), peers=[]).is_empty()


def test_settings_defaults() -> None:
    data = AnalysisSettings().data
    assert data.spike_atr_multiple == 10
    assert data.spike_confirm_ratio == 0.5
    assert data.spike_peers["BTC@cme-continuous"] == ["BTCUSDT@binance-spot", "BTCUSDT@bybit-perp"]
    assert data.spike_peers["ETHUSDT@binance-spot"] == ["ETHUSDT@bybit-perp"]
    assert data.spike_peers["ETHUSDT@bybit-perp"] == ["ETHUSDT@binance-spot"]
    assert data.hole_check_instruments == [
        "BTCUSDT@binance-spot",
        "BTCUSDT@bybit-perp",
        "ETHUSDT@binance-spot",
        "ETHUSDT@bybit-perp",
    ]
    assert data.stale_after_bars == 2
    assert data.analysis_lookback_bars == 5000


# Holes ------------------------------------------------------------------------------------------


class ClosedBetween:
    def __init__(self, start: datetime, end: datetime) -> None:
        self.start, self.end = start, end

    def is_open(self, ts: datetime) -> bool:
        return not (self.start <= ts < self.end)

    def trading_time_between(self, start: datetime, end: datetime) -> timedelta:
        raise NotImplementedError


def test_missing_interior_minutes_are_found() -> None:
    present = flat_bars(T0, 10)["ts_open"].filter(
        pl.Series([i not in (3, 4, 7) for i in range(10)])
    )
    missing = find_missing_minutes(present, T0, T0 + 10 * _MIN, ALWAYS_OPEN)
    assert missing == [T0 + 3 * _MIN, T0 + 4 * _MIN, T0 + 7 * _MIN]


def test_closed_minutes_are_not_holes() -> None:
    present = flat_bars(T0, 3)["ts_open"]
    closed = ClosedBetween(T0 + 5 * _MIN, T0 + 10 * _MIN)
    missing = find_missing_minutes(present, T0, T0 + 12 * _MIN, closed)
    assert missing == [T0 + 3 * _MIN, T0 + 4 * _MIN, T0 + 10 * _MIN, T0 + 11 * _MIN]


def test_an_empty_span_has_no_holes() -> None:
    assert find_missing_minutes(flat_bars(T0, 1)["ts_open"], T0, T0, ALWAYS_OPEN) == []


def test_to_ranges_groups_consecutive_minutes() -> None:
    ms = [T0 + i * _MIN for i in (5, 1, 2, 3, 9)]
    assert to_ranges(ms) == [
        HoleRange(T0 + _MIN, T0 + 4 * _MIN, 3),
        HoleRange(T0 + 5 * _MIN, T0 + 6 * _MIN, 1),
        HoleRange(T0 + 9 * _MIN, T0 + 10 * _MIN, 1),
    ]
    assert to_ranges([]) == []


@given(st.sets(st.integers(min_value=0, max_value=50)))
def test_ranges_cover_exactly_the_minutes(indexes: set[int]) -> None:
    ms = [T0 + i * _MIN for i in indexes]
    covered = [r.start + i * _MIN for r in to_ranges(ms) for i in range(r.minutes)]
    assert covered == sorted(ms)
