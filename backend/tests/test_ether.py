"""Ether's spot pair and perpetual (#142): the feeds run, and nothing that is made for Bitcoin only
starts to run for them, also once they are watched."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import timedelta
from typing import Any

import httpx
import pytest

from swellchart.data.step import BarData, LoadBars
from swellchart.data.timeframes import DURATION
from swellchart.data_cli import main
from swellchart.domain import FeedState, InstrumentKind, Timeframe
from swellchart.gaps.fvg import fvg_instruments
from swellchart.gaps.fvg_step import DetectFvgs, FvgResult
from swellchart.market_context import sources
from swellchart.market_context.model import SourceError
from swellchart.pipeline import BarClose, Step, run_bar_close
from swellchart.planner.step import PlanResult, PlanTrades, plan_instrument_for
from swellchart.settings import AnalysisSettings
from swellchart.swings.step import DetectSwings, SwingResult
from swellchart.swings.store import MemoryPivotStore
from swellchart.trend.model import SERIES_KEY
from swellchart.waves.step import SearchWaves, WaveResult, settings_hash
from swellchart.worker import jobs
from tests.alert_fakes import NOW
from tests.data_fakes import (
    BINANCE,
    BYBIT,
    ETH_BINANCE,
    ETH_BYBIT,
    INSTRUMENTS,
    T0,
    MemoryCandleStore,
    ins,
    minute_bars,
)
from tests.swing_fakes import OhlcOrder
from tests.test_alert_proximity import World, at_distance
from tests.test_data_cli import make_deps
from tests.test_worker_jobs import make

ETHER = [ETH_BINANCE, ETH_BYBIT]
KEYS = [i.key for i in ETHER]


class Untouched:
    """A store no step may reach."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"touched {name}")


@pytest.mark.parametrize("products", [["BTC"], ["BTC", "ES"]])
def test_the_wave_settings_fingerprint_is_unchanged(products: list[str]) -> None:
    """A change would throw away every stored Bitcoin count. The value is the one from before
    ether; ["BTC", "ES"] is what a system with S&P 500 futures has stored."""
    settings = AnalysisSettings.model_validate({"data": {"cme_products": products}})
    assert settings_hash(settings) == "72cde7b4833c2aee"
    assert not set(KEYS) & set(settings.waves.instruments)


@pytest.mark.parametrize("key", KEYS)
def test_a_closed_ether_bar_gives_no_waves_no_fair_value_gaps_and_no_plan(key: str) -> None:
    candles = MemoryCandleStore([*INSTRUMENTS, *ETHER])
    instrument = next(i for i in ETHER if i.key == key)
    rows = [(100.0 + i % 7, 103.0 + i % 7, 98.0 + i % 7, 101.0 + i % 7) for i in range(200)]
    hour = DURATION[Timeframe.H1]
    with candles.session() as s:
        s.upsert(instrument.id, Timeframe.H1, minute_bars(T0, rows, tf=Timeframe.H1))
    steps: list[Step] = [
        LoadBars(candles),
        DetectFvgs(Untouched(), Untouched(), Untouched()),  # type: ignore[arg-type]
        DetectSwings(MemoryPivotStore(), candles, order_factory=lambda *_: OhlcOrder()),
        SearchWaves(Untouched()),
        PlanTrades(plans=Untouched(), market=Untouched(), perps=Untouched()),
    ]
    bar = BarClose(key, Timeframe.H1, T0 + 200 * hour, AnalysisSettings())
    results = run_bar_close(bar, steps).results
    assert not results["data"].bars.is_empty()
    fvgs, waves, plans = results["fvgs"], results["waves"], results["plans"]
    assert isinstance(fvgs, FvgResult)
    assert fvgs.skipped
    assert isinstance(waves, WaveResult)
    assert (waves.ran, waves.reason) == ("skipped", "not a wave instrument")
    assert isinstance(plans, PlanResult)
    assert (plans.ran, plans.setups, plans.proposed) == ("skipped", (), 0)


def test_no_ether_series_is_a_fair_value_gap_or_plan_series() -> None:
    settings = AnalysisSettings()
    assert not set(KEYS) & set(fvg_instruments(settings.data))
    assert [plan_instrument_for(k, settings) for k in KEYS] == [None, None]


def test_a_searched_count_of_ether_would_still_give_no_plan() -> None:
    """The plan step's own fence, apart from the waves step skipping ether."""
    key = ETH_BINANCE.key
    as_of = T0 + DURATION[Timeframe.H1]
    frame = minute_bars(T0, [(100.0, 101.0, 99.0, 100.0)], tf=Timeframe.H1)
    waves = WaveResult(key, Timeframe.H1, as_of, "searched", "test", False, False, (), ())
    bar = BarClose(
        key,
        Timeframe.H1,
        as_of,
        AnalysisSettings(),
        {
            "data": BarData(ETH_BINANCE, Timeframe.H1, frame),
            "swings": SwingResult(ETH_BINANCE, Timeframe.H1, as_of, {}),
            "waves": waves,
        },
    )
    step = PlanTrades(plans=Untouched(), market=Untouched(), perps=Untouched())
    result = step(bar)
    assert (result.ran, result.reason) == ("skipped", "no plan instrument")


def test_an_open_gap_of_ether_gives_no_proximity_alert() -> None:
    w = World()
    eth = ins(8, "ETH@cme-continuous", InstrumentKind.CONTINUOUS, tick=0.5, multiplier=50)
    w.instruments = [*ETHER, eth]
    base = w.gaps[0]
    w.gaps = [replace(base, id=i.id, instrument_id=i.id) for i in w.instruments]
    for i in w.instruments:
        w.store.follows[i.id] = set(w.store.follows[next(iter(w.store.follows))])
    w.feed = FeedState.LIVE
    assert w.run(at_distance(0.005), NOW) == 0
    assert w.store.rows == []


def test_the_trend_filter_and_the_market_readings_ask_for_bitcoin_only() -> None:
    assert SERIES_KEY == "BTCUSD@bitstamp-spot"
    asked: list[str] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(451)

    for fetch in (
        sources.fetch_binance_ratio,
        sources.fetch_bybit_ratio,
        sources.fetch_volatility,
    ):
        with pytest.raises(SourceError):
            fetch(httpx.MockTransport(refuse), NOW - timedelta(hours=6), NOW, NOW)
    assert len(asked) == 3
    assert all("BTC" in url and "ETH" not in url for url in asked)


def test_the_worker_polls_ether_and_asks_no_funding_for_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.ERROR):
        market, _, _ = make(MemoryCandleStore([*INSTRUMENTS, *ETHER]))
    assert [f.source.key for f in market.feeds] == [BINANCE.key, BYBIT.key, *KEYS]
    assert [p.source.key for p in market.perps] == [BYBIT.key]
    assert set(KEYS) <= market.dispatcher.lanes
    assert caplog.text == ""


def test_before_the_migration_the_worker_runs_without_ether(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.ERROR):
        market, _, _ = make()
    assert [f.source.key for f in market.feeds] == [BINANCE.key, BYBIT.key]
    assert "ETHUSDT@binance-spot is not in the database: run the migrations" in caplog.text


def test_a_perpetual_without_facts_does_not_stop_the_worker(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(jobs, "DEFAULT_PERP_SPECS", {})
    with caplog.at_level(logging.ERROR):
        market, _, _ = make()
    assert [f.source.key for f in market.feeds] == [BINANCE.key, BYBIT.key]
    assert market.perps == []
    assert f"{BYBIT.key} is marked as a perpetual but has no lot and tick sizes" in caplog.text


def test_a_backfill_of_a_perpetual_without_facts_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("swellchart.data_cli.DEFAULT_PERP_SPECS", {})
    deps, _ = make_deps()
    assert main(["backfill", BYBIT.key, "--only", "tiers"], deps=lambda: deps) == 1
    assert "has no lot and tick sizes" in capsys.readouterr().err
