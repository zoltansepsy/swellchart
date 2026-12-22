"""From a stored run to a calibrated figure on a count, and back, through the API (synthetic data;
the Postgres twin is in `test_calibration_store_pg`)."""

from __future__ import annotations

from dataclasses import replace
from typing import cast

from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart import ENGINE_VERSION
from swellchart.api.calibrated import get_calibrator
from swellchart.data.store import get_market_reader
from swellchart.domain import Degree, Timeframe
from swellchart.gaps.read_store import get_gap_reader
from swellchart.settings import AnalysisSettings
from swellchart.waves.position import Zone
from swellchart.waves.step import settings_hash
from swellchart.waves.store import MemoryScenarioStore, get_scenario_store
from tests.calibration_fakes import PLANTED, synthetic_run
from tests.conftest import Headers, MemoryAnalysisSettingsStore
from tests.data_fakes import BINANCE, MemoryCandleStore
from tests.gap_read_fakes import MemoryGapReader
from tests.nest_fakes import seed_set, snap
from tests.test_api_calibration import Rig


def test_fit_apply_show_go_stale_and_revert(
    client: TestClient,
    analysis_store: MemoryAnalysisSettingsStore,
    admin: Headers,
    trader: Headers,
) -> None:
    run = synthetic_run()
    rig = Rig(client, analysis_store)
    scenarios = MemoryScenarioStore()
    app = cast(FastAPI, client.app)
    del app.dependency_overrides[get_calibrator]  # the real one, on the rig's store
    app.dependency_overrides[get_scenario_store] = lambda: scenarios
    app.dependency_overrides[get_market_reader] = lambda: MemoryCandleStore()
    app.dependency_overrides[get_gap_reader] = lambda: MemoryGapReader()
    timeframes = run.inputs.run.analysis_settings["data"]["timeframes"]
    analysis_store.overrides = {"data": {"timeframes": timeframes}}

    run_id = rig.stored(run)
    queued = client.post("/calibration/fits", json={"backtest_id": run_id}, headers=admin)
    assert queued.status_code == 202, queued.text
    assert rig.drain() == 1
    fit = client.get(f"/calibration/fits/{queued.json()['id']}", headers=admin).json()
    tuning = fit["report"]["tuning"]
    assert tuning["weights_tuned"][PLANTED.value] > 1
    assert tuning["verdict"] == "better"

    applied = client.post(
        f"/calibration/fits/{fit['id']}/apply",
        json={"weights": True, "expected_current": None},
        headers=admin,
    )
    assert applied.status_code == 200, applied.text
    settings = AnalysisSettings.from_overrides(analysis_store.load_overrides())
    assert settings.waves.guideline_weights[PLANTED] > 1
    current = client.get("/calibration", headers=trader).json()["current"]
    assert current["valid"] is True

    # A count made under the applied settings, at a likelihood the curve covers.
    curve = next(c for c in current["curves"] if c["basis"] == "counts" and "1h" in c["covers"])
    block = curve["blocks"][len(curve["blocks"]) // 2]
    made = snap(
        "btc-1h-000001",
        Timeframe.H1,
        Degree.MINOR,
        [(0, 100), (1, 110), (2, 104), (3, 112)],
        confidence=(block["low"] + block["high"]) / 2,
        targets=(Zone(130, 140, ("x",), 1.0, ()),),
    )
    made = replace(made, engine_version=ENGINE_VERSION, settings_hash=settings_hash(settings))
    seed_set(scenarios, Timeframe.H1, [made], made.as_of)

    def shown() -> dict[str, object] | None:
        params = {"instrument": BINANCE.key, "tf": "1h"}
        listed = client.get("/scenarios", params=params, headers=trader).json()["scenarios"]
        figure: dict[str, object] | None = listed[0]["calibrated"]
        return figure

    figure = shown()
    assert figure is not None
    assert (figure["sample_size"], figure["method"]) == (block["n"], "rescored")

    analysis_store.overrides["waves"]["confidence_temperature"] = 0.5
    assert shown() is None
    reasons = client.get("/calibration", headers=trader).json()["current"]["stale_reasons"]
    assert any(r.startswith("waves.confidence_temperature") for r in reasons)
    del analysis_store.overrides["waves"]["confidence_temperature"]
    assert shown() == figure

    change = applied.json()["latest_change_id"]
    undone = client.post("/calibration/revert", json={"expected_current": change}, headers=admin)
    assert undone.status_code == 200, undone.text
    assert shown() is None
    assert analysis_store.overrides == {"data": {"timeframes": timeframes}}
    history = client.get("/calibration/history", headers=admin).json()["changes"]
    assert [c["kind"] for c in history] == ["reverted", "applied"]
