from __future__ import annotations

import math
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import databento
import polars as pl
import pytest
import requests

from swellchart.data.databento_client import (
    DEFINITION_SCHEMA,
    OHLCV_SCHEMA,
    DatabentoError,
    DatabentoNotConfigured,
    DatabentoRequest,
    DatabentoUnavailable,
    HistoricalDatabentoClient,
    RetryingDatabento,
    definition_frame,
    make_databento_client,
    ohlcv_frame,
    parse_dataset_end,
    parse_resolution,
)
from swellchart.domain import DatabentoSchema, DatabentoSType
from tests.databento_fakes import dbn_definition, dbn_ohlcv

T = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)


def to_pl(data: bytes) -> pl.DataFrame:
    return databento.DBNStore.from_bytes(data).to_pl(
        price_type="float", pretty_ts=True, map_symbols=True
    )


def test_ohlcv_frame() -> None:
    rows = [
        (T, 4242, 95000.0, 95010.0, 94990.0, 95005.0, 7),
        (T.replace(minute=1), 4242, 95005.0, 95020.0, 95000.0, 95010.0, 3),
    ]
    frame = ohlcv_frame(to_pl(dbn_ohlcv("BTC.v.0", rows)))
    assert dict(frame.schema) == OHLCV_SCHEMA
    assert frame["ts_open"].to_list() == [T, T.replace(minute=1)]
    assert frame.row(0, named=True) == {
        "ts_open": T,
        "instrument_id": 4242,
        "symbol": "BTC.v.0",
        "o": 95000.0,
        "h": 95010.0,
        "l": 94990.0,
        "c": 95005.0,
        "v": 7.0,
    }


def test_ohlcv_frame_empty() -> None:
    assert ohlcv_frame(pl.DataFrame()).schema == OHLCV_SCHEMA
    frame = ohlcv_frame(to_pl(dbn_ohlcv("BTC.v.0", [])))
    assert frame.is_empty()
    assert dict(frame.schema) == OHLCV_SCHEMA


def test_definition_frame() -> None:
    exp = datetime(2027, 1, 29, 21, 0, tzinfo=UTC)
    data = dbn_definition(
        "4242",
        instrument_id=4242,
        ts=T,
        raw_symbol="BTCF7",
        tick=5.0,
        multiplier=5.0,
        expiration=exp,
        year=2027,
        month=1,
    )
    frame = definition_frame(to_pl(data))
    assert dict(frame.schema) == DEFINITION_SCHEMA
    assert frame.row(0, named=True) == {
        "ts_recv": T,
        "instrument_id": 4242,
        "symbol": "4242",
        "raw_symbol": "BTCF7",
        "instrument_class": "F",
        "expiration": exp,
        "maturity_year": 2027,
        "maturity_month": 1,
        "min_price_increment": 5.0,
        "unit_of_measure_qty": 5.0,
    }
    assert definition_frame(pl.DataFrame()).schema == DEFINITION_SCHEMA


def test_parse_dataset_end() -> None:
    info = {
        "end": "2026-12-21T11:00:00.000000000Z",
        "schema": {"ohlcv-1m": {"end": "2026-12-21T10:13:00.123456789Z"}},
    }
    assert parse_dataset_end(info, DatabentoSchema.OHLCV_1M) == datetime(
        2026, 12, 21, 10, 13, 0, 123456, tzinfo=UTC
    )
    assert parse_dataset_end(info, DatabentoSchema.DEFINITION) == datetime(
        2026, 12, 21, 11, 0, tzinfo=UTC
    )
    assert parse_dataset_end(
        {"end": "2026-12-21T11:00:00+00:00"}, DatabentoSchema.OHLCV_1M
    ) == datetime(2026, 12, 21, 11, 0, tzinfo=UTC)
    with pytest.raises(DatabentoError):
        parse_dataset_end({}, DatabentoSchema.OHLCV_1M)
    with pytest.raises(DatabentoError):
        parse_dataset_end({"end": "tomorrow"}, DatabentoSchema.OHLCV_1M)


def test_parse_resolution() -> None:
    res = {
        "result": {
            "4242": [
                {"d0": "2026-12-20", "d1": "2026-12-21", "s": "BTCZ6"},
                {"d0": "2026-12-21", "d1": "2026-12-22", "s": ""},
            ],
            "abc": [{"d0": "2026-12-20", "d1": "2026-12-21", "s": "X"}],
        }
    }
    assert parse_resolution(res) == {4242: [(date(2026, 12, 20), date(2026, 12, 21), "BTCZ6")]}
    assert parse_resolution({}) == {}


class Stub:
    """A stand-in for `databento.Historical` recording the keyword arguments of each call."""

    def __init__(self, store: Any = None, error: Exception | None = None, cost: Any = 0.5) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.error = error

        def record(name: str, result: Any) -> Any:
            def call(**kwargs: Any) -> Any:
                self.calls.append((name, kwargs))
                if self.error is not None:
                    raise self.error
                return result

            return call

        self.metadata = SimpleNamespace(
            get_cost=record("cost", cost),
            get_dataset_range=record("range", {"end": "2026-12-21T10:13:00Z"}),
        )
        self.timeseries = SimpleNamespace(get_range=record("range_get", store))
        self.symbology = SimpleNamespace(
            resolve=record(
                "resolve",
                {"result": {"1": [{"d0": "2026-12-20", "d1": "2026-12-21", "s": "ESZ6"}]}},
            )
        )


def request(schema: DatabentoSchema = DatabentoSchema.OHLCV_1M) -> DatabentoRequest:
    return DatabentoRequest(
        schema,
        ("BTC.v.0", "BTC.v.1"),
        DatabentoSType.CONTINUOUS,
        T,
        T.replace(hour=11),
    )


def test_fetch_and_estimate_pass_the_request() -> None:
    rows = [(T, 4242, 95000.0, 95010.0, 94990.0, 95005.0, 7)]
    store = databento.DBNStore.from_bytes(dbn_ohlcv("BTC.v.0", rows))
    stub = Stub(store)
    client = HistoricalDatabentoClient(stub)
    frame = client.fetch(request())
    assert frame["symbol"].to_list() == ["BTC.v.0"]
    kwargs = stub.calls[0][1]
    assert kwargs == {
        "dataset": "GLBX.MDP3",
        "start": T,
        "end": T.replace(hour=11),
        "symbols": ["BTC.v.0", "BTC.v.1"],
        "schema": "ohlcv-1m",
        "stype_in": "continuous",
        "stype_out": "instrument_id",
    }
    assert client.estimate_cost(request()) == 0.5
    assert stub.calls[1][1] == {k: v for k, v in kwargs.items() if k != "stype_out"}
    assert client.available_end(DatabentoSchema.OHLCV_1M) == datetime(
        2026, 12, 21, 10, 13, tzinfo=UTC
    )
    out = client.resolve_raw_symbols([1], date(2026, 12, 20), date(2026, 12, 22))
    assert out == {1: [(date(2026, 12, 20), date(2026, 12, 21), "ESZ6")]}
    assert stub.calls[-1][1]["stype_in"] == "instrument_id"
    assert stub.calls[-1][1]["symbols"] == ["1"]


def test_nan_cost_is_an_error() -> None:
    for bad in (math.nan, -1.0, math.inf):
        with pytest.raises(DatabentoError):
            HistoricalDatabentoClient(Stub(cost=bad)).estimate_cost(request())


@pytest.mark.parametrize(
    "error",
    [
        databento.BentoServerError(http_status=503, http_body="", message="down", headers={}),
        databento.BentoClientError(http_status=429, http_body="", message="slow", headers={}),
        requests.exceptions.ConnectionError("no route"),
        databento.BentoError("stream ended"),
    ],
)
def test_transient_errors(error: Exception) -> None:
    with pytest.raises(DatabentoUnavailable):
        HistoricalDatabentoClient(Stub(error=error)).estimate_cost(request())


def test_a_refused_request_is_not_transient() -> None:
    error = databento.BentoClientError(
        http_status=422, http_body="", message="bad symbol", headers={}
    )
    with pytest.raises(DatabentoError) as info:
        HistoricalDatabentoClient(Stub(error=error)).estimate_cost(request())
    assert not isinstance(info.value, DatabentoUnavailable)
    assert "422" in str(info.value)


@pytest.mark.parametrize("key", [None, "", "  "])
def test_no_key(key: str | None) -> None:
    with pytest.raises(DatabentoNotConfigured):
        make_databento_client(key)


def test_a_client_is_made_without_a_request() -> None:
    assert isinstance(make_databento_client("db-test"), HistoricalDatabentoClient)


class Flaky:
    def __init__(self, failures: int, error: DatabentoError | None = None) -> None:
        self.failures = failures
        self.error = error or DatabentoUnavailable("down")
        self.calls = 0

    def estimate_cost(self, request: DatabentoRequest) -> float:
        self.calls += 1
        if self.failures > 0:
            self.failures -= 1
            raise self.error
        return 1.0


def test_retrying_backs_off() -> None:
    sleeps: list[float] = []
    inner = Flaky(2)
    client = RetryingDatabento(inner, sleep=sleeps.append)  # type: ignore[arg-type]
    assert client.estimate_cost(request()) == 1.0
    assert sleeps == [2, 4]
    assert inner.calls == 3


def test_retrying_gives_up_and_skips_real_errors() -> None:
    sleeps: list[float] = []
    inner = Flaky(10)
    with pytest.raises(DatabentoUnavailable):
        RetryingDatabento(inner, attempts=3, sleep=sleeps.append).estimate_cost(request())  # type: ignore[arg-type]
    assert sleeps == [2, 4]
    assert inner.calls == 3
    refused = Flaky(1, DatabentoError("bad"))
    with pytest.raises(DatabentoError):
        RetryingDatabento(refused, sleep=sleeps.append).estimate_cost(request())  # type: ignore[arg-type]
    assert refused.calls == 1
