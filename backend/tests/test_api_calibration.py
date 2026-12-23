"""/calibration: who may do what, fits of the caller's own runs, applying and undoing."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart import ENGINE_VERSION
from swellchart.backtest.store import get_backtest_store
from swellchart.calibration.features import FeatureFiles
from swellchart.calibration.service import CalibrationService
from swellchart.calibration.store import get_calibration_store
from swellchart.domain import BacktestStatus
from swellchart.users import Member
from tests.archive_fakes import MemoryStorage
from tests.backtest_fakes import MemoryBacktestStore
from tests.calibration_fakes import (
    MemoryCalibrationStore,
    SyntheticRun,
    stored_run,
    succeeded_fit,
    synthetic_run,
)
from tests.conftest import (
    ADMIN_ID,
    TRADER_ID,
    Account,
    Accounts,
    Headers,
    MemoryAnalysisSettingsStore,
    MemoryMemberStore,
)
from tests.data_fakes import BINANCE, BYBIT

OTHER_ADMIN_ID = uuid.UUID("33333333-3333-4333-8333-333333333333")


@pytest.fixture(scope="module")
def run() -> SyntheticRun:
    return synthetic_run()


class Rig:
    def __init__(self, client: TestClient, analysis: MemoryAnalysisSettingsStore) -> None:
        self.client = client
        self.analysis = analysis
        self.backtests = MemoryBacktestStore()
        self.store = MemoryCalibrationStore(analysis)
        storage = MemoryStorage()
        self.files = FeatureFiles(storage, self.backtests)
        app = cast("FastAPI", client.app)
        app.dependency_overrides[get_backtest_store] = lambda: self.backtests
        app.dependency_overrides[get_calibration_store] = lambda: self.store

    def stored(self, run: SyntheticRun, *, features: bool = True) -> int:
        files = self.files if features else None
        return stored_run(self.backtests, files, run, ADMIN_ID, BINANCE.id, BYBIT.id)

    def drain(self) -> int:
        return CalibrationService(self.store, self.backtests, lambda: self.files).drain()


@pytest.fixture
def rig(client: TestClient, analysis_store: MemoryAnalysisSettingsStore) -> Rig:
    return Rig(client, analysis_store)


@pytest.fixture
def other_admin(
    accounts: Accounts,
    members: MemoryMemberStore,
    headers_for: Callable[[uuid.UUID], Headers],
) -> Headers:
    accounts[OTHER_ADMIN_ID] = Account("second@example.com", "one-time")
    members.add(Member(OTHER_ADMIN_ID, "admin", "Second", must_change_password=False))
    return headers_for(OTHER_ADMIN_ID)


ADMIN_ONLY = [
    ("GET", "/calibration/history", None),
    ("POST", "/calibration/fits", {"backtest_id": 1}),
    ("GET", "/calibration/fits", None),
    ("GET", "/calibration/fits/1", None),
    ("POST", "/calibration/fits/1/apply", {"weights": False, "expected_current": None}),
    ("POST", "/calibration/revert", {"expected_current": 1}),
]


@pytest.mark.parametrize(("method", "path", "body"), [("GET", "/calibration", None), *ADMIN_ONLY])
def test_every_endpoint_needs_sign_in(
    client: TestClient, rig: Rig, method: str, path: str, body: object
) -> None:
    assert client.request(method, path, json=body).status_code == 401


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ONLY)
def test_a_trader_cannot_fit_apply_or_read_the_history(
    client: TestClient, rig: Rig, trader: Headers, method: str, path: str, body: object
) -> None:
    assert client.request(method, path, json=body, headers=trader).status_code == 403
    assert not rig.store.fits
    assert not rig.store.rows


def test_nothing_applied(client: TestClient, rig: Rig, trader: Headers) -> None:
    body = client.get("/calibration", headers=trader).json()
    assert body == {"current": None, "latest_change_id": None}


def test_fit_apply_and_undo(
    client: TestClient, rig: Rig, run: SyntheticRun, admin: Headers, trader: Headers
) -> None:
    timeframes = run.inputs.run.analysis_settings["data"]["timeframes"]
    rig.analysis.overrides = {"data": {"timeframes": timeframes}}  # as the run replayed
    run_id = rig.stored(run)
    queued = client.post("/calibration/fits", json={"backtest_id": run_id}, headers=admin)
    assert queued.status_code == 202, queued.text
    fit_id = queued.json()["id"]
    assert (queued.json()["status"], queued.json()["detail"]) == ("queued", None)

    early = client.get(f"/calibration/fits/{fit_id}", headers=admin).json()
    assert early["report"] is None
    assert early["blocked"] == {
        "curves": "The fit has not succeeded.",
        "weights": "The fit has not succeeded.",
    }
    assert rig.drain() == 1

    done = client.get(f"/calibration/fits/{fit_id}", headers=admin).json()
    assert done["status"] == "succeeded", done["error"]
    assert done["blocked"] == {"curves": None, "weights": None}
    assert done["report"]["tuning"]["status"] == "tuned"
    listed = client.get("/calibration/fits", headers=admin).json()["fits"]
    assert [f["id"] for f in listed] == [fit_id]
    assert "report" not in listed[0]
    assert early["excluded"] is None
    excluded = done["report"]["excluded"]
    assert set(excluded) == {"counts", "plans"}
    assert listed[0]["excluded"] == done["excluded"] == excluded

    applied = client.post(
        f"/calibration/fits/{fit_id}/apply",
        json={"weights": True, "expected_current": None},
        headers=admin,
    )
    assert applied.status_code == 200, applied.text
    change = applied.json()["latest_change_id"]
    assert rig.analysis.overrides["waves"]["guideline_weights"]

    seen = client.get("/calibration", headers=trader).json()["current"]
    assert (seen["valid"], seen["stale_reasons"], seen["applied_by"]) == (True, [], None)
    assert seen["curves"]
    assert client.get("/calibration", headers=admin).json()["current"]["applied_by"] == "Owner"

    # A second apply from an out-of-date page is refused.
    stale = client.post(
        f"/calibration/fits/{fit_id}/apply",
        json={"weights": False, "expected_current": None},
        headers=admin,
    )
    assert stale.status_code == 409

    rig.analysis.overrides["waves"]["confidence_temperature"] = 0.5
    seen = client.get("/calibration", headers=trader).json()["current"]
    assert seen["valid"] is False
    assert any("confidence_temperature" in r for r in seen["stale_reasons"])
    del rig.analysis.overrides["waves"]["confidence_temperature"]

    undone = client.post("/calibration/revert", json={"expected_current": change}, headers=admin)
    assert undone.status_code == 200, undone.text
    assert undone.json()["current"] is None
    assert undone.json()["latest_change_id"] != change
    assert rig.analysis.overrides == {"data": {"timeframes": timeframes}}  # the weights are back
    history = client.get("/calibration/history", headers=admin).json()["changes"]
    assert [c["kind"] for c in history] == ["reverted", "applied"]
    assert [c["applied_by"] for c in history] == ["Owner", "Owner"]


def test_only_the_callers_own_runs_and_fits(
    client: TestClient, rig: Rig, run: SyntheticRun, admin: Headers, other_admin: Headers
) -> None:
    run_id = rig.stored(run)
    refused = client.post("/calibration/fits", json={"backtest_id": run_id}, headers=other_admin)
    assert refused.status_code == 404
    rig.store.fits[1] = succeeded_fit(run, user_id=ADMIN_ID, tune_weights=False)
    assert client.get("/calibration/fits/1", headers=other_admin).status_code == 404
    assert client.get("/calibration/fits", headers=other_admin).json() == {"fits": []}
    body = {"weights": False, "expected_current": None}
    applied = client.post("/calibration/fits/1/apply", json=body, headers=other_admin)
    assert applied.status_code == 404
    assert not rig.store.rows


def test_a_fit_needs_a_succeeded_run_of_this_engine(
    client: TestClient, rig: Rig, run: SyntheticRun, admin: Headers
) -> None:
    run_id = rig.stored(run)
    kept = rig.backtests.runs[run_id]

    def refusal() -> str:
        response = client.post("/calibration/fits", json={"backtest_id": run_id}, headers=admin)
        assert response.status_code == 409, response.text
        return str(response.json()["detail"])

    rig.backtests.runs[run_id] = replace(kept, status=BacktestStatus.RUNNING)
    assert "succeeded" in refusal()
    rig.backtests.runs[run_id] = replace(kept, engine_version="0.0.1")
    assert ENGINE_VERSION in refusal()
    assert not rig.store.fits


def test_tuning_needs_every_years_scoring_data(
    client: TestClient, rig: Rig, run: SyntheticRun, admin: Headers
) -> None:
    run_id = rig.stored(run, features=False)
    body = {"backtest_id": run_id}
    refused = client.post("/calibration/fits", json=body, headers=admin)
    assert refused.status_code == 409
    assert "2018" in refused.json()["detail"]
    curves_only = client.post("/calibration/fits", json=body | {"tune": False}, headers=admin)
    assert curves_only.status_code == 202
    again = client.post("/calibration/fits", json=body | {"tune": False}, headers=admin)
    assert again.status_code == 409


def test_a_queued_fit_says_it_waits_for_a_running_backtest(
    client: TestClient, rig: Rig, run: SyntheticRun, admin: Headers
) -> None:
    run_id = rig.stored(run)
    other = rig.backtests.runs[run_id]
    rig.backtests.runs[99] = replace(
        other, id=99, user_id=TRADER_ID, status=BacktestStatus.RUNNING,
        started_at=datetime(2026, 12, 22, tzinfo=UTC),
    )  # fmt: skip
    queued = client.post("/calibration/fits", json={"backtest_id": run_id}, headers=admin)
    assert "running backtest" in queued.json()["detail"]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/calibration/fits", {"backtest_id": 1, "user_id": str(ADMIN_ID)}),
        ("/calibration/fits/1/apply", {"weights": False}),
        ("/calibration/fits/1/apply", {"expected_current": None}),
        ("/calibration/revert", {}),
        ("/calibration/revert", {"expected_current": None}),
    ],
)
def test_bodies_are_strict(
    client: TestClient, rig: Rig, admin: Headers, path: str, body: object
) -> None:
    assert client.post(path, json=body, headers=admin).status_code == 422
