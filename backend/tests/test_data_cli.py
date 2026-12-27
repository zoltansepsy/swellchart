from __future__ import annotations

import argparse
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl
import pytest

from swellchart.data.archive import ArchiveError
from swellchart.data.exchanges import ExchangeClient
from swellchart.data.perps import PerpSync
from swellchart.data.resample import resample
from swellchart.data_cli import CliDeps, main, parse_when
from swellchart.domain import Timeframe
from swellchart.settings import AnalysisSettings
from tests.crypto_fakes import (
    FakeExchange,
    MemoryPerpStore,
    MemoryProgressStore,
    bybit_tiers,
    funding_series,
    quote,
)
from tests.data_fakes import (
    BINANCE,
    BITSTAMP,
    BYBIT,
    ETH_BINANCE,
    ETH_BYBIT,
    INSTRUMENTS,
    MemoryCandleStore,
    flat_bars,
    minute_bars,
)

NOW = datetime(2026, 12, 21, 10, 15, 5, tzinfo=UTC)


def make_deps(*, fail: bool = False) -> tuple[CliDeps, dict[str, FakeExchange]]:
    start = datetime(2026, 12, 21, tzinfo=UTC)
    bars = flat_bars(start, 12 * 60)
    exchanges = {
        v: FakeExchange(
            bars,
            venue=v,
            funding=funding_series(NOW - timedelta(days=3), 9),
            quote=quote(next_funding_at=NOW),
            tiers=bybit_tiers(),
        )
        for v in ("binance", "bybit", "bitstamp")
    }
    exchanges["bitstamp"] = FakeExchange(
        flat_bars(datetime(2026, 12, 1, tzinfo=UTC), 20, tf=Timeframe.D1),
        tf=Timeframe.D1,
        paging="window",
        venue="bitstamp",
    )
    if fail:
        exchanges["bybit"].failures = 99

    def client_for(venue: str) -> ExchangeClient:
        return exchanges[venue]

    deps = CliDeps(
        client_for,
        MemoryCandleStore([*INSTRUMENTS, ETH_BINANCE, ETH_BYBIT]),
        MemoryPerpStore(keys={BYBIT.key: BYBIT.id}),
        MemoryProgressStore(),
        AnalysisSettings,
        lambda: NOW,
    )
    return deps, exchanges


def test_when_parsing() -> None:
    assert parse_when("2026-12-01") == datetime(2026, 12, 1, tzinfo=UTC)
    assert parse_when("2026-12-01T10:30") == datetime(2026, 12, 1, 10, 30, tzinfo=UTC)
    assert parse_when("2026-12-01T10:30+01:00") == datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
    with pytest.raises(argparse.ArgumentTypeError):
        parse_when("tomorrow")


def test_backfill_runs_every_source_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    deps, _exchanges = make_deps()
    calls: list[str] = []
    original = FakeExchange.fetch_ohlcv

    def spy(self: FakeExchange, symbol: str, tf: object, since: datetime, limit: int):  # type: ignore[no-untyped-def]
        if not calls or calls[-1] != symbol:
            calls.append(symbol)
        return original(self, symbol, tf, since, limit)  # type: ignore[arg-type]

    monkeypatch.setattr(FakeExchange, "fetch_ohlcv", spy)
    funding: list[str] = []
    tiers: list[str] = []

    def fake_funding(self: PerpSync, now: datetime, since: datetime | None = None) -> int:
        funding.append(self.source.key)
        return 0

    def fake_tiers(self: PerpSync, now: datetime) -> bool:
        tiers.append(self.source.key)
        return True

    monkeypatch.setattr(PerpSync, "funding", fake_funding)
    monkeypatch.setattr(PerpSync, "tiers", fake_tiers)
    assert main(["backfill", "--start", "2026-12-10", "--no-repair"], deps=lambda: deps) == 0
    assert calls == ["BTC/USD", "BTC/USDT", "BTC/USDT:USDT", "ETH/USDT", "ETH/USDT:USDT"]
    assert funding == tiers == [BYBIT.key]


def test_backfill_only_tiers_runs_tiers_for_bybit_only() -> None:
    deps, exchanges = make_deps()
    assert main(["backfill", "--only", "tiers"], deps=lambda: deps) == 0
    assert all(not ex.requests for ex in exchanges.values())
    perps = deps.perps
    assert isinstance(perps, MemoryPerpStore)
    assert list(perps.tiers) == [BYBIT.id]


def test_backfill_stores_bars_and_funding() -> None:
    deps, _ = make_deps()
    assert (
        main(["backfill", BINANCE.key, BYBIT.key, "--start", "2026-12-21"], deps=lambda: deps) == 0
    )
    assert isinstance(deps.candles, MemoryCandleStore)
    assert deps.candles.latest_bar(BINANCE.id, Timeframe.M1) is not None
    assert isinstance(deps.perps, MemoryPerpStore)
    assert deps.perps.funding[BYBIT.id]


def test_unknown_key(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _ = make_deps()
    assert main(["backfill", "NOPE"], deps=lambda: deps) == 2
    assert "swellchart-data: no crypto source NOPE" in capsys.readouterr().err


def test_check(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _ = make_deps()
    assert main(["check"], deps=lambda: deps) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 5
    assert "35 risk tiers" in out[2]
    assert "risk tiers" not in out[4]  # the ether perpetual: bars only
    failing, _ = make_deps(fail=True)
    assert main(["check"], deps=lambda: failing) == 1
    assert "FAILED" in capsys.readouterr().err


def test_status_and_repair(capsys: pytest.CaptureFixture[str]) -> None:
    deps, _ = make_deps()
    main(["backfill", BINANCE.key, "--start", "2026-12-21"], deps=lambda: deps)
    capsys.readouterr()
    assert main(["status", BINANCE.key], deps=lambda: deps) == 0
    assert "latest bar 2026-12-21 10:14" in capsys.readouterr().out
    assert main(["repair", BINANCE.key, "--start", "2026-12-21"], deps=lambda: deps) == 0
    assert "0 minutes missing in total" in capsys.readouterr().out


def test_repair_older_than_the_retention_rebuilds_the_higher_bars() -> None:
    deps, exchanges = make_deps()
    start = datetime(2026, 9, 1, 10, 0, tzinfo=UTC)
    rows = [(100.0, 100.5, 99.5, 100.0)] * 60
    full = minute_bars(start, [*rows[:7], (100.0, 200.0, 100.0, 100.0), *rows[8:]])
    exchanges["binance"].bars = full
    store = deps.candles
    assert isinstance(store, MemoryCandleStore)
    store.upsert(
        BINANCE.id, Timeframe.M1, full.filter(pl.col("ts_open") != start + timedelta(minutes=7))
    )
    assert (
        main(
            ["repair", BINANCE.key, "--start", "2026-09-01", "--end", "2026-09-02"],
            deps=lambda: deps,
        )
        == 0
    )
    m15 = store.frame(BINANCE, Timeframe.M15)
    assert m15.filter(pl.col("ts_open") == start)["h"][0] == 200.0


def test_repair_refuses_a_source_without_a_1m_hole_check(
    capsys: pytest.CaptureFixture[str],
) -> None:
    deps, _ = make_deps()
    store = deps.candles
    assert isinstance(store, MemoryCandleStore)
    daily = flat_bars(datetime(2026, 11, 2, tzinfo=UTC), 30, tf=Timeframe.D1)
    store.upsert(BITSTAMP.id, Timeframe.D1, daily)
    store.upsert(BITSTAMP.id, Timeframe.W1, resample(daily, Timeframe.W1))
    code = main(["repair", BITSTAMP.key, "--start", "2026-11-01"], deps=lambda: deps)
    assert code == 1
    assert "no 1m hole check" in capsys.readouterr().err
    assert store.frame(BITSTAMP, Timeframe.D1).height == 30
    assert store.frame(BITSTAMP, Timeframe.W1).height > 0


def test_repair_keeps_higher_bars_of_weeks_without_1m_bars() -> None:
    deps, _ = make_deps()
    store = deps.candles
    assert isinstance(store, MemoryCandleStore)
    week = datetime(2026, 6, 1, tzinfo=UTC)
    old = flat_bars(week, 120)
    store.upsert(BINANCE.id, Timeframe.M15, resample(old, Timeframe.M15))  # no 1m bars: archived
    before = store.frame(BINANCE, Timeframe.M15)
    assert (
        main(
            ["repair", BINANCE.key, "--start", "2026-06-01", "--end", "2026-06-08"],
            deps=lambda: deps,
        )
        == 0
    )
    assert store.frame(BINANCE, Timeframe.M15).equals(before)


def test_repair_of_a_partly_archived_week_keeps_the_archived_days() -> None:
    deps, exchanges = make_deps()
    store = deps.candles
    assert isinstance(store, MemoryCandleStore)
    monday = datetime(2026, 9, 21, tzinfo=UTC)
    full = flat_bars(monday, 2 * 1440)
    hole = monday + timedelta(days=1, hours=5)
    store.upsert(BINANCE.id, Timeframe.M1, full.filter(pl.col("ts_open") != hole))
    for tf in (Timeframe.M15, Timeframe.D1, Timeframe.W1):
        store.upsert(BINANCE.id, tf, resample(full, tf))
    store.bars[(BINANCE.id, Timeframe.M1)] = store.frame(BINANCE, Timeframe.M1).filter(
        pl.col("ts_open") >= monday + timedelta(days=1)
    )
    before_w1 = store.frame(BINANCE, Timeframe.W1)
    exchanges["binance"].bars = full
    args = ["repair", BINANCE.key, "--start", "2026-09-21", "--end", "2026-09-23"]
    assert main(args, deps=lambda: deps) == 0
    assert hole in store.frame(BINANCE, Timeframe.M1)["ts_open"].to_list()
    assert store.frame(BINANCE, Timeframe.D1).height == 2
    assert (
        store.frame(BINANCE, Timeframe.M15)
        .filter(pl.col("ts_open") < monday + timedelta(days=1))
        .height
        == 96
    )
    assert store.frame(BINANCE, Timeframe.W1).equals(before_w1)


def test_repair_of_a_week_missing_its_first_minutes_rebuilds_the_week() -> None:
    deps, exchanges = make_deps()
    store = deps.candles
    assert isinstance(store, MemoryCandleStore)
    monday = datetime(2026, 9, 21, tzinfo=UTC)
    full = flat_bars(monday + timedelta(minutes=5), 3 * 1440)
    hole = monday + timedelta(days=2, hours=1)
    have = full.filter(pl.col("ts_open") != hole)
    store.upsert(BINANCE.id, Timeframe.M1, have)
    for tf in (Timeframe.M15, Timeframe.D1, Timeframe.W1):
        store.upsert(BINANCE.id, tf, resample(have, tf))
    exchanges["binance"].bars = full.with_columns(
        pl.when(pl.col("ts_open") == hole).then(999.0).otherwise(pl.col("h")).alias("h")
    )
    args = ["repair", BINANCE.key, "--start", "2026-09-21", "--end", "2026-09-25"]
    assert main(args, deps=lambda: deps) == 0
    assert store.frame(BINANCE, Timeframe.W1)["h"][0] == 999.0


def test_backfill_steps_and_repair_hold_the_archive_lock_for_the_instrument() -> None:
    deps, _ = make_deps()
    held: list[set[int]] = []
    inside: list[int] = []

    @contextmanager
    def hold(ids: Collection[int]) -> Iterator[None]:
        held.append(set(ids))
        inside.append(1)
        try:
            yield
        finally:
            inside.pop()

    deps.hold_locks = hold
    assert isinstance(deps.candles, MemoryCandleStore)
    original = deps.candles.read_range

    def watched(*args: Any, **kwargs: Any) -> pl.DataFrame:
        assert inside, "the store was used outside a step's lock"
        return original(*args, **kwargs)

    deps.candles.read_range = watched  # type: ignore[method-assign]
    assert main(["backfill", BINANCE.key, "--start", "2026-12-21"], deps=lambda: deps) == 0
    assert held
    assert all(ids == {BINANCE.id} for ids in held)  # Binance
    held.clear()
    assert main(["repair", BINANCE.key, "--start", "2026-12-21"], deps=lambda: deps) == 0
    assert held
    assert all(ids == {BINANCE.id} for ids in held)
    assert not inside


def test_an_archive_error_is_a_message_not_a_traceback(
    capsys: pytest.CaptureFixture[str],
) -> None:
    deps, _ = make_deps()

    @contextmanager
    def pooler(ids: Collection[int]) -> Iterator[None]:
        raise ArchiveError("DATABASE_URL uses port 6543: the archive needs session mode")
        yield

    deps.hold_locks = pooler
    assert main(["backfill", BINANCE.key, "--start", "2026-12-21"], deps=lambda: deps) == 1
    assert "swellchart-data: DATABASE_URL uses port 6543" in capsys.readouterr().err


def test_a_stage_that_ends_before_the_ether_perpetual_starts_is_fine() -> None:
    """The README loads both ether series with one `--end` per half year."""
    deps, exchanges = make_deps()
    args = ["backfill", ETH_BINANCE.key, ETH_BYBIT.key, "--end", "2018-01-01", "--no-repair"]
    assert main(args, deps=lambda: deps) == 0
    assert not exchanges["bybit"].requests


@pytest.mark.parametrize("end", ["2018-07-01", "2018-07-02T00:01"])
def test_a_backfill_end_inside_a_week_is_refused(
    end: str, capsys: pytest.CaptureFixture[str]
) -> None:
    deps, exchanges = make_deps()
    args = ["backfill", ETH_BINANCE.key, "--start", "2018-06-25", "--end", end, "--no-repair"]
    assert main(args, deps=lambda: deps) == 2
    assert "--end must be a Monday 00:00 UTC" in capsys.readouterr().err
    assert not exchanges["binance"].requests
    assert main([*args, "--any-end"], deps=lambda: deps) == 0
    assert exchanges["binance"].requests
