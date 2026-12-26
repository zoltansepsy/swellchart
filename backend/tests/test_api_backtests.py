"""/backtests: queueing, validation, the report's shape and per-user isolation."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.api.backtests import get_coverage_reader, get_today
from swellchart.backtest.chunks import plan_chunks
from swellchart.backtest.coverage import SeriesCoverage
from swellchart.backtest.estimate import estimate_seconds
from swellchart.backtest.metrics import build_report, max_drawdown_r, plan_stats
from swellchart.backtest.model import ChunkOutput, ChunkSpec, ScenarioOutcome, TradeResult
from swellchart.backtest.store import get_backtest_store
from swellchart.data.store import get_market_reader
from swellchart.domain import (
    BacktestStatus,
    Degree,
    Direction,
    Pattern,
    ScenarioEnd,
    SetupType,
    Timeframe,
    TradeOutcome,
)
from swellchart.settings import AnalysisSettings, BacktestSettings
from tests.account_fakes import MemoryAccountStore
from tests.account_figure_fakes import connect, synced
from tests.backtest_fakes import MemoryBacktestStore, MemoryCoverageReader, month_spans
from tests.conftest import (
    ADMIN_ID,
    TRADER_ID,
    Headers,
    MemoryAnalysisSettingsStore,
    MemoryUserSettingsStore,
)
from tests.data_fakes import MemoryCandleStore
from tests.test_backtest_simulate import trade

TODAY = date(2026, 12, 22)


@pytest.fixture
def store(client: TestClient, user_store: MemoryUserSettingsStore) -> MemoryBacktestStore:
    runs = MemoryBacktestStore()
    app = cast("FastAPI", client.app)
    app.dependency_overrides[get_backtest_store] = lambda: runs
    app.dependency_overrides[get_market_reader] = lambda: MemoryCandleStore()
    app.dependency_overrides[get_today] = lambda: TODAY
    spans = month_spans(datetime(2017, 8, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC))
    data = {key: spans for key in ("BTCUSDT@binance-spot", "BTCUSDT@bybit-perp")}
    app.dependency_overrides[get_coverage_reader] = lambda: MemoryCoverageReader(spans=data)
    user_store.overrides[TRADER_ID] = {"risk": {"account_equity_usd": 10_000, "max_leverage": 4}}
    user_store.overrides[ADMIN_ID] = {"risk": {"account_equity_usd": 99, "max_leverage": 9}}
    return runs


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/backtests"),
        ("GET", "/backtests"),
        ("GET", "/backtests/1"),
        ("GET", "/backtests/1/curve"),
        ("POST", "/backtests/estimate"),
        ("POST", "/backtests/1/cancel"),
    ],
)
def test_every_endpoint_needs_sign_in(
    client: TestClient, store: MemoryBacktestStore, method: str, path: str
) -> None:
    assert client.request(method, path).status_code == 401
    assert store.user_ids == []


def test_queueing_snapshots_the_callers_settings(
    client: TestClient,
    store: MemoryBacktestStore,
    analysis_store: MemoryAnalysisSettingsStore,
    trader: Headers,
) -> None:
    analysis_store.overrides = {"backtest": {"warmup_days": 30}}
    response = client.post("/backtests", json={}, headers=trader)
    assert response.status_code == 202, response.text
    body = response.json()
    assert (body["status"], body["start"], body["end"]) == ("queued", "2018-01-01", "2026-12-22")
    assert (body["equity_usd"], body["progress"], body["report"]) == (10_000, 0, None)
    assert (body["instrument"], body["plan_instrument"]) == (
        "BTCUSDT@binance-spot",
        "BTCUSDT@bybit-perp",
    )
    run = store.runs[body["id"]]
    assert run.user_id == TRADER_ID
    assert run.user_settings["risk"]["max_leverage"] == 4
    assert run.user_settings["risk"]["account_equity_usd"] == 10_000
    # What only changes the interface is no part of a run: an older worker could not read it.
    assert run.user_settings["display"] == {"show_minor_gaps": False}
    assert run.analysis_settings == AnalysisSettings.from_overrides(
        analysis_store.overrides
    ).model_dump(mode="json")
    assert store.events == [(TRADER_ID, {"kind": "queued", "run_id": run.id, "status": "queued"})]


def test_the_range_is_trimmed_to_the_1m_data(
    client: TestClient, store: MemoryBacktestStore, trader: Headers
) -> None:
    spans = month_spans(datetime(2025, 12, 22, tzinfo=UTC), datetime(2026, 12, 23, tzinfo=UTC))
    data = {key: spans for key in ("BTCUSDT@binance-spot", "BTCUSDT@bybit-perp")}
    app = cast("FastAPI", client.app)
    app.dependency_overrides[get_coverage_reader] = lambda: MemoryCoverageReader(spans=data)
    body = client.post("/backtests", json={}, headers=trader).json()
    assert (body["start"], body["end"]) == ("2025-12-22", "2026-12-22")
    assert (body["requested_start"], body["requested_end"]) == ("2018-01-01", "2026-12-22")
    assert "2025-12-22" in body["trim_reason"]
    assert store.runs[body["id"]].start == date(2025, 12, 22)
    nothing = {"start": "2019-01-01", "end": "2020-01-01"}
    store.cancel(TRADER_ID, body["id"], datetime(2026, 12, 22, tzinfo=UTC))
    refused = client.post("/backtests", json=nothing, headers=trader)
    assert refused.status_code == 422
    assert "no 1m price data" in refused.json()["detail"]


def test_choosing_timeframes_shortens_the_estimate(
    client: TestClient, store: MemoryBacktestStore, trader: Headers, admin: Headers
) -> None:
    everything = client.post("/backtests", json={}, headers=trader).json()
    few = client.post("/backtests", json={"timeframes": ["1d", "4h"]}, headers=admin).json()
    assert len(everything["timeframes"]) == 5
    assert set(few["timeframes"]) == {"4h", "1d"}
    assert store.runs[few["id"]].analysis_settings["data"]["timeframes"] == few["timeframes"]
    assert 0 < few["estimated_seconds"] < everything["estimated_seconds"] / 10


def test_the_owner_or_an_admin_cancels(
    client: TestClient, store: MemoryBacktestStore, trader: Headers, admin: Headers
) -> None:
    mine = client.post("/backtests", json={}, headers=admin).json()["id"]
    assert client.post(f"/backtests/{mine}/cancel", headers=trader).status_code == 404
    theirs = client.post("/backtests", json={}, headers=trader).json()["id"]
    response = client.post(f"/backtests/{theirs}/cancel", headers=admin)
    assert response.json() == {"id": theirs, "status": "cancelled"}
    assert client.post(f"/backtests/{theirs}/cancel", headers=trader).status_code == 409
    assert client.get(f"/backtests/{theirs}", headers=trader).json()["status"] == "cancelled"
    assert client.post("/backtests/999/cancel", headers=trader).status_code == 404
    assert client.post("/backtests", json={}, headers=trader).status_code == 202


def test_the_bodys_equity_wins_and_one_is_needed(
    client: TestClient,
    store: MemoryBacktestStore,
    user_store: MemoryUserSettingsStore,
    trader: Headers,
) -> None:
    user_store.overrides.clear()
    assert client.post("/backtests", json={}, headers=trader).status_code == 422
    response = client.post("/backtests", json={"equity_usd": 2_500}, headers=trader)
    assert response.status_code == 202
    assert store.runs[1].user_settings["risk"]["account_equity_usd"] == 2_500


def test_a_bybit_members_figures_are_frozen_in_the_snapshot(
    client: TestClient,
    store: MemoryBacktestStore,
    user_store: MemoryUserSettingsStore,
    account_store: MemoryAccountStore,
    trader: Headers,
) -> None:
    user_store.overrides[TRADER_ID] = {
        "risk": {"account_equity_usd": 10_000, "equity_source": "bybit"}
    }
    assert client.post("/backtests", json={}, headers=trader).status_code == 422
    read = datetime(2026, 12, 20, 9, 55, tzinfo=UTC)
    connect(account_store, TRADER_ID, synced(read))
    assert client.post("/backtests", json={}, headers=trader).status_code == 202
    run = store.runs[1]
    risk = run.user_settings["risk"]
    assert (risk["equity_source"], risk["account_equity_usd"], risk["fee_per_side"]) == (
        "manual",
        20_000,
        0.00055,
    )
    assert run.equity_usd == 20_000
    assert (run.request["equity_source"], run.request["fee_source"]) == ("bybit", "account")
    assert run.request["equity_read_at"] == read.isoformat()
    # The member sees it, on the run and in the list.
    shown = client.get("/backtests/1", headers=trader).json()
    (listed,) = client.get("/backtests", headers=trader).json()["runs"]
    for found in (shown, listed):
        assert (found["equity_source"], found["fee_source"]) == ("bybit", "account")
        assert datetime.fromisoformat(found["equity_read_at"]) == read
    # A run from before these were stored.
    for key in ("equity_source", "equity_read_at", "fee_source"):
        del store.runs[1].request[key]
    old = client.get("/backtests/1", headers=trader).json()
    assert (old["equity_source"], old["equity_read_at"], old["fee_source"]) == (None, None, None)


@pytest.mark.parametrize(
    "body",
    [
        {"start": "2024-01-01", "end": "2024-01-01"},
        {"end": "2026-12-23"},
        {"start": "2001-01-01"},
        {"instrument": "NOPE@nowhere"},
        {"instrument": "BTC@cme-continuous"},
        {"surprise": 1},
        {"equity_usd": 0},
        {"equity_usd": "NaN"},
        {"timeframes": []},
        {"timeframes": ["5m"]},
    ],
)
def test_bad_requests(
    client: TestClient, store: MemoryBacktestStore, trader: Headers, body: dict[str, Any]
) -> None:
    assert client.post("/backtests", json=body, headers=trader).status_code == 422
    assert store.runs == {}


@pytest.mark.parametrize(
    "body",
    [
        {"start": "2024-01-01", "end": "2024-01-01"},
        {"end": "2026-12-23"},
        {"start": "2001-01-01"},
        {"instrument": "NOPE@nowhere"},
        {"instrument": "BTC@cme-continuous"},
        {"surprise": 1},
        {"equity_usd": 1_000},
    ],
)
def test_the_estimate_refuses_what_the_start_refuses(
    client: TestClient, store: MemoryBacktestStore, trader: Headers, body: dict[str, Any]
) -> None:
    assert client.post("/backtests/estimate", json=body, headers=trader).status_code == 422


def test_an_estimate_stores_nothing_and_needs_no_equity(
    client: TestClient,
    store: MemoryBacktestStore,
    user_store: MemoryUserSettingsStore,
    trader: Headers,
) -> None:
    user_store.overrides.clear()
    body = client.post("/backtests/estimate", json={}, headers=trader).json()
    assert (store.runs, store.events) == ({}, [])
    assert (body["start"], body["end"], body["years"]) == ("2018-01-01", "2026-12-22", 9)
    assert (body["workers"], body["service_seen"]) == (4, False)
    assert [t["timeframe"] for t in body["timeframes"]] == AnalysisSettings().data.timeframes
    store.record_service(2, datetime(2026, 12, 22, tzinfo=UTC))
    again = client.post("/backtests/estimate", json={}, headers=trader).json()
    assert (again["workers"], again["service_seen"]) == (2, True)


@pytest.mark.parametrize("chosen", [None, ["1h", "4h", "1d", "1w"]])
def test_the_estimate_matches_the_start(
    client: TestClient, store: MemoryBacktestStore, trader: Headers, chosen: list[str] | None
) -> None:
    spans = month_spans(datetime(2025, 12, 22, tzinfo=UTC), datetime(2026, 12, 23, tzinfo=UTC))
    data = {key: spans for key in ("BTCUSDT@binance-spot", "BTCUSDT@bybit-perp")}
    app = cast("FastAPI", client.app)
    app.dependency_overrides[get_coverage_reader] = lambda: MemoryCoverageReader(spans=data)
    estimate = client.post("/backtests/estimate", json={}, headers=trader).json()
    run = client.post("/backtests", json={"timeframes": chosen}, headers=trader).json()
    for key in ("start", "end", "requested_start", "requested_end", "trim_reason"):
        assert estimate[key] == run[key]
    seconds = sum(
        t["seconds"] for t in estimate["timeframes"] if chosen is None or t["timeframe"] in chosen
    )
    assert abs(seconds - run["estimated_seconds"]) <= 5


def test_a_queued_run_says_why_it_waits(
    client: TestClient, store: MemoryBacktestStore, trader: Headers, admin: Headers
) -> None:
    now = datetime(2026, 12, 22, tzinfo=UTC)
    first = client.post("/backtests", json={}, headers=admin).json()
    assert first["detail"] is None
    mine = client.post("/backtests", json={}, headers=trader).json()["id"]
    store.claim(now, "test")
    waiting = client.get(f"/backtests/{mine}", headers=trader).json()
    assert waiting["detail"] == "Waiting: the backtest service is working on another run."
    assert str(ADMIN_ID) not in str(waiting)
    running = client.get(f"/backtests/{first['id']}", headers=admin).json()
    assert (running["status"], running["detail"]) == ("running", None)


def test_one_active_run_per_user(
    client: TestClient, store: MemoryBacktestStore, trader: Headers, admin: Headers
) -> None:
    now = datetime(2026, 12, 22, tzinfo=UTC)
    assert client.post("/backtests", json={}, headers=trader).status_code == 202
    assert client.post("/backtests", json={}, headers=trader).status_code == 409
    assert client.post("/backtests", json={}, headers=admin).status_code == 202
    store.claim(now, "test")
    store.finish(TRADER_ID, 1, 1, {}, now)
    assert client.post("/backtests", json={}, headers=trader).status_code == 202


def seed_finished_run(client: TestClient, store: MemoryBacktestStore, trader: Headers) -> None:
    now = datetime(2026, 12, 22, tzinfo=UTC)
    client.post("/backtests", json={"start": "2024-01-01", "end": "2025-01-01"}, headers=trader)
    store.claim(now, "test")
    spec = ChunkSpec(2024, datetime(2024, 1, 1, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC), now)
    store.ensure_chunks(TRADER_ID, 1, 1, [spec], "test")
    at = datetime(2024, 3, 1, tzinfo=UTC)
    result = TradeResult(
        trade(made_at=at, window_end=at, proxy=True),
        TradeOutcome.TARGET,
        at,
        at,
        112.0,
        2.0,
        0.0,
        20.0,
        None,
    )
    count = ScenarioOutcome(
        "s1",
        Timeframe.H1,
        Degree.MINOR,
        Pattern.IMPULSE,
        Direction.UP,
        at,
        at,
        0.4,
        1,
        at,
        None,
        None,
        ScenarioEnd.DROPPED,
        at,
        False,
    )
    summary = {
        "perp_first_minute": "2024-02-01T00:00:00+00:00",
        "covered_days": 366.0,
        "missing_minutes": {},
    }
    store.save_chunk(TRADER_ID, 1, 1, 2024, ChunkOutput((result,), (count,), summary), "test", now)
    found = store.get(TRADER_ID, 1)
    assert found is not None
    report = build_report(
        run=found[0],
        trades=[result],
        scenarios=[count],
        chunks=found[1],
        settings=AnalysisSettings(),
        series=(
            SeriesCoverage("w", month_spans(spec.record_start, spec.record_end)),
            SeriesCoverage("p", []),
        ),
    )
    store.finish(TRADER_ID, 1, 1, report, now)


def test_reading_a_finished_run(
    client: TestClient, store: MemoryBacktestStore, trader: Headers
) -> None:
    seed_finished_run(client, store, trader)
    body = client.get("/backtests/1", headers=trader).json()
    assert (body["status"], body["progress"], body["chunks_done"]) == ("succeeded", 1.0, 1)
    assert [c["year"] for c in body["chunks"]] == [2024]
    report = body["report"]
    assert report["plans"]["all"]["plans"] == 1
    assert report["plans"]["proxy"]["wins"] == 1
    assert report["plans"]["by_setup"][SetupType.WAVE_3.value]["total_r"] == 2.0
    assert report["scenarios"]["by_timeframe"]["1h"]["target_first"] == 1
    listed = client.get("/backtests", headers=trader).json()["runs"]
    assert [(r["id"], r["progress"]) for r in listed] == [(1, 1.0)]
    assert "report" not in listed[0]


def test_another_users_run_is_not_found(
    client: TestClient, store: MemoryBacktestStore, trader: Headers, admin: Headers
) -> None:
    seed_finished_run(client, store, trader)
    store.user_ids.clear()
    theirs = client.get("/backtests/1", headers=admin)
    missing = client.get("/backtests/999", headers=admin)
    assert theirs.status_code == missing.status_code == 404
    assert theirs.json() == missing.json() == {"detail": "Backtest not found"}
    assert client.get("/backtests", headers=admin).json() == {"runs": []}
    assert client.get("/backtests/abc", headers=admin).status_code == 422
    assert set(store.user_ids) == {ADMIN_ID}


def test_the_curve_is_the_reports_closed_trades_in_exit_order(
    client: TestClient, store: MemoryBacktestStore, trader: Headers
) -> None:
    seed_finished_run(client, store, trader)
    early, late = datetime(2024, 2, 1, tzinfo=UTC), datetime(2024, 5, 1, tzinfo=UTC)
    run = store.runs[1]

    def closed(at: datetime, plan: int, r: float, outcome: TradeOutcome) -> TradeResult:
        planned = replace(trade(made_at=early, window_end=late), plan_id=plan)
        return TradeResult(planned, outcome, early, at, 100.0, r, 0.0, 10 * r, None)

    still_open = replace(closed(late, 4, 1.0, TradeOutcome.OPEN), exit_at=None, r=None)
    store.trades[(1, 2024)] = (
        closed(late, 1, -1.0, TradeOutcome.STOP),
        closed(early, 2, 2.123456, TradeOutcome.TARGET),
        closed(late, 3, -1.0, TradeOutcome.STOP),
        still_open,
    )
    curve = client.get("/backtests/1/curve", headers=trader).json()
    last = int(late.timestamp())
    assert curve["exit_at"] == [int(early.timestamp()), last, last]
    assert curve["r"] == [2.1235, -1.0, -1.0]
    assert {len(v) for v in curve.values()} == {3}
    stats = plan_stats(list(store.trades[(1, 2024)]), 1.0)
    assert sum(curve["r"]) == pytest.approx(stats.total_r, abs=1e-3)
    assert max_drawdown_r(curve["r"]) == pytest.approx(stats.max_drawdown_r, abs=1e-3)
    assert run.status is BacktestStatus.SUCCEEDED


def test_no_curve_for_an_unknown_unfinished_or_anothers_run(
    client: TestClient, store: MemoryBacktestStore, trader: Headers, admin: Headers
) -> None:
    seed_finished_run(client, store, trader)
    queued = client.post("/backtests", json={}, headers=trader).json()["id"]
    answers = [
        client.get("/backtests/1/curve", headers=admin),
        client.get("/backtests/999/curve", headers=trader),
        client.get(f"/backtests/{queued}/curve", headers=trader),
    ]
    assert [a.status_code for a in answers] == [404, 404, 404]
    assert {a.text for a in answers} == {'{"detail":"Backtest not found"}'}


def test_the_estimate_uses_the_backtest_services_workers(
    client: TestClient, store: MemoryBacktestStore, trader: Headers, admin: Headers
) -> None:
    unreported = client.post("/backtests", json={}, headers=trader).json()
    store.record_service(1, datetime(2026, 12, 22, tzinfo=UTC))
    one = client.post("/backtests", json={}, headers=admin).json()
    assert one["estimated_seconds"] > 3 * unreported["estimated_seconds"]


def test_the_estimate_cannot_split_a_year() -> None:
    chunks = plan_chunks(date(2018, 1, 1), date(2027, 1, 1), BacktestSettings())
    all_five = AnalysisSettings().data.timeframes
    per_year = estimate_seconds(chunks[:1], all_five, runout_days=30, workers=4)
    assert 12.5 * 3600 < per_year < 13.5 * 3600  # measured: 6.3 CPU-hours per replayed year
    # Nine years on four workers take three rounds, not nine quarters of a round.
    total = estimate_seconds(chunks, all_five, runout_days=30, workers=4)
    assert total == pytest.approx(3 * per_year, rel=0.01)


def test_only_an_admins_run_keeps_scoring_data(
    client: TestClient, store: MemoryBacktestStore, admin: Headers, trader: Headers
) -> None:
    ids = [client.post("/backtests", json={}, headers=h).json()["id"] for h in (admin, trader)]
    assert [store.runs[i].request["features"] for i in ids] == [True, False]


def test_a_version_1_report_still_loads(
    client: TestClient, store: MemoryBacktestStore, trader: Headers
) -> None:
    seed_finished_run(client, store, trader)
    new = client.get("/backtests/1", headers=trader).json()["report"]
    assert new["version"] == 3
    assert new["setups"] is None  # the seeded year did not count them
    assert new["calibration"]["plans"]["n"] == 1
    assert new["calibration"]["counts"]["excluded"] == {"not_recorded": 1}
    run = store.runs[1]
    assert run.report is not None
    old = {k: v for k, v in run.report.items() if k != "calibration"} | {"version": 1}
    store.runs[1] = replace(run, report=old)
    body = client.get("/backtests/1", headers=trader).json()["report"]
    assert (body["version"], body["calibration"]) == (1, None)
    second = {k: v for k, v in run.report.items() if k != "setups"} | {"version": 2}
    store.runs[1] = replace(run, report=second)
    body = client.get("/backtests/1", headers=trader).json()["report"]
    assert (body["version"], body["setups"]) == (2, None)
