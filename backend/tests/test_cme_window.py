"""CmeIngest.window and ContractResolver over the ES scenario (rolls, per-contract series)."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta

import polars as pl
import pytest

from swellchart.data.cme import CmeProduct, product_for
from swellchart.data.cme_ingest import WindowResult
from swellchart.data.databento_client import DatabentoError
from swellchart.data.resample import resample
from swellchart.domain import DatabentoSchema, DatabentoSType, Timeframe
from tests.databento_fakes import (
    ES_END,
    ES_START,
    ESH,
    ESZ,
    NOW,
    FakeDatabento,
    Rig,
    cme_definitions,
    es_bars,
    es_client,
    rig,
)

ES = product_for("ES@cme-continuous")
M1, W1 = Timeframe.M1, Timeframe.W1


def test_the_resolver_fetches_definitions_once() -> None:
    r = rig(es_client())
    guard = r.guard()
    seen = {ESZ: ES_START, ESH: ES_START}
    out = r.resolver.resolve(ES, seen, ES_END, guard)
    assert {i: inst.key for i, inst in out.items()} == {
        ESZ: "ESZ2026@cme-future",
        ESH: "ESH2027@cme-future",
    }
    request = r.client.fetched()[0]
    assert request.schema is DatabentoSchema.DEFINITION
    assert request.stype_in is DatabentoSType.INSTRUMENT_ID
    assert request.symbols == (str(ESZ), str(ESH))
    assert request.start == ES_START - timedelta(days=1)
    inst = out[ESZ]
    assert (inst.kind.value, inst.watched, inst.tick_size, inst.multiplier) == (
        "future",
        False,
        0.25,
        50,
    )
    (stored,) = [c for c in r.cme.contracts(5) if c.info.databento_id == ESZ]
    assert stored.info.raw_symbol == "ESZ6"
    assert stored.info.expiration == datetime(2026, 12, 18, 14, 30, tzinfo=UTC)
    # Cached: no new request. A new resolver over the same store loads it instead.
    r.resolver.resolve(ES, seen, ES_END, guard)
    assert len(r.client.fetched()) == 1
    again = rig(r.client, r.candles)
    again.cme._contracts, again.cme._parent = r.cme._contracts, r.cme._parent
    again.resolver.resolve(ES, seen, ES_END, again.guard())
    assert len(r.client.fetched()) == 1


def test_a_reused_id_is_resolved_afresh() -> None:
    r = rig(es_client())
    r.resolver.resolve(ES, {ESZ: ES_START}, ES_END, r.guard())
    later = datetime(2026, 12, 20, tzinfo=UTC)  # two days after ESZ2026 expired
    definitions = cme_definitions(
        [
            (ESZ, "ESM7", "F", datetime(2027, 6, 18, tzinfo=UTC), 2027, 6, 0.25, 50.0, later),
        ]
    )
    r.client.definitions = pl.concat([r.client.definitions, definitions])
    out = r.resolver.resolve(
        ES, {ESZ: later + timedelta(hours=1)}, later + timedelta(days=1), r.guard()
    )
    assert out[ESZ].key == "ESM2027@cme-future"
    assert len(r.client.fetched()) == 2


def test_symbology_is_the_fallback(caplog: pytest.LogCaptureFixture) -> None:
    client = es_client(raw_symbols={ESZ: [(date(2026, 12, 1), date(2026, 12, 20), "ESZ6")]})
    client.hidden_definitions = {ESZ}
    r = rig(client)
    with caplog.at_level(logging.WARNING):
        out = r.resolver.resolve(ES, {ESZ: ES_START}, ES_END, r.guard())
    assert out[ESZ].key == "ESZ2026@cme-future"
    assert out[ESZ].tick_size == 0.25  # the root's own
    assert "no definition" in caplog.text
    assert "not checked" in caplog.text
    (stored,) = r.cme.contracts(5)
    assert stored.info.expiration is None
    assert r.resolver.issues() == []


def test_an_unresolvable_id_stops_the_run() -> None:
    client = es_client()
    client.hidden_definitions = {ESZ}
    r = rig(client)
    with pytest.raises(DatabentoError, match="no contract for Databento ids"):
        r.resolver.resolve(ES, {ESZ: ES_START}, ES_END, r.guard())


def test_an_instrument_that_is_not_a_future_is_refused() -> None:
    client = es_client()
    client.definitions = client.definitions.with_columns(pl.lit("S").alias("instrument_class"))
    r = rig(client)
    with pytest.raises(DatabentoError, match="not a future"):
        r.resolver.resolve(ES, {ESZ: ES_START}, ES_END, r.guard())


def test_tick_sizes_are_checked_against_the_definitions(caplog: pytest.LogCaptureFixture) -> None:
    ts = ES_START - timedelta(hours=2)
    exp = datetime(2026, 12, 18, tzinfo=UTC)
    gc = cme_definitions([(7, "GCZ6", "F", exp, 2026, 12, 0.01, 100.0, ts)])
    r = rig(FakeDatabento(es_bars(), gc))
    product = product_for("GC@cme-continuous")
    with caplog.at_level(logging.ERROR):
        out = r.resolver.resolve(product, {7: ES_START}, ES_END, r.guard())
        r.resolver.resolve(product, {7: ES_START}, ES_END, r.guard())
    (issue,) = r.resolver.issues()
    assert (issue.contract_symbol, issue.field, issue.expected, issue.actual) == (
        "GCZ2026",
        "tick_size",
        0.1,
        0.01,
    )
    assert caplog.text.count("tick_size") == 1
    assert out[7].tick_size == 0.01  # the contract takes the definition's value
    assert r.by_key("GC@cme-continuous").tick_size == 0.1


def test_matching_definitions_raise_no_issue() -> None:
    r = rig(es_client())
    r.resolver.resolve(ES, {ESZ: ES_START, ESH: ES_START}, ES_END, r.guard())
    assert r.resolver.issues() == []


# Rolls -----------------------------------------------------------------------------------------


def window(r: Rig) -> WindowResult:
    return r.ingest.window(ES, ES_START, ES_END, r.guard(), now=NOW, resample=True)


def test_one_roll_at_the_change_of_front_month() -> None:
    r = rig(es_client())
    w = window(r)
    cont = r.by_key("ES@cme-continuous")
    (roll,) = r.cme.rolls(cont.id, ES_START, ES_END)
    assert w.rolls == (roll,)
    assert (roll.ts, roll.from_contract, roll.to_contract) == (
        datetime(2026, 12, 11, tzinfo=UTC),
        "ESZ2026",
        "ESH2027",
    )
    minutes_before = int((roll.ts - ES_START) / timedelta(minutes=1))
    assert roll.last_price_from == 6000 + (minutes_before - 1) * 0.25 + 0.25
    assert roll.first_price_to == 6000 + minutes_before * 0.25 + 40
    # Re-running leaves exactly one roll.
    window(r)
    assert len(r.cme.rolls(cont.id, ES_START, ES_END)) == 1


def test_every_continuous_bar_carries_its_contract() -> None:
    r = rig(es_client())
    window(r)
    cont = r.by_key("ES@cme-continuous")
    bars = r.candles.frame(cont, M1)
    assert bars.height == int((ES_END - ES_START) / timedelta(minutes=1))
    assert bars["contract_symbol"].null_count() == 0
    expected = (
        pl.when(pl.col("ts_open") < datetime(2026, 12, 11, tzinfo=UTC))
        .then(pl.lit("ESZ2026"))
        .otherwise(pl.lit("ESH2027"))
    )
    assert bars.filter(pl.col("contract_symbol") != expected).is_empty()


def test_a_roll_back_is_stored_and_warned(caplog: pytest.LogCaptureFixture) -> None:
    bars = es_bars()
    # v.0 is ESH first, then ESZ again.
    flipped = bars.with_columns(
        pl.when(pl.col("symbol") == "ES.v.0")
        .then(pl.lit("ES.v.1"))
        .otherwise(pl.lit("ES.v.0"))
        .alias("symbol")
    ).sort("ts_open", "symbol")
    r = rig(FakeDatabento(flipped, es_client().definitions))
    with caplog.at_level(logging.WARNING):
        w = window(r)
    assert [(x.from_contract, x.to_contract) for x in w.rolls] == [("ESH2027", "ESZ2026")]
    assert "rolls back" in caplog.text


def test_resampling_never_crosses_a_roll() -> None:
    roll_at = datetime(2026, 12, 10, 22, 37, tzinfo=UTC)
    client = FakeDatabento(es_bars(roll_at=roll_at), es_client().definitions)
    r = rig(client)
    window(r)
    cont = r.by_key("ES@cme-continuous")
    h4 = r.candles.frame(cont, Timeframe.H4).filter(
        (pl.col("ts_open") >= datetime(2026, 12, 10, 20, tzinfo=UTC))
        & (pl.col("ts_open") < datetime(2026, 12, 11, tzinfo=UTC))
    )
    assert h4["ts_open"].to_list() == [datetime(2026, 12, 10, 20, tzinfo=UTC), roll_at]
    assert h4["contract_symbol"].to_list() == ["ESZ2026", "ESH2027"]
    minutes = r.candles.frame(cont, M1)
    z_run = minutes.filter(
        (pl.col("ts_open") >= datetime(2026, 12, 10, 20, tzinfo=UTC))
        & (pl.col("ts_open") < roll_at)
    )
    assert h4["h"][0] == z_run["h"].max()
    assert h4["c"][0] == z_run["c"][-1]
    h_run = minutes.filter(
        (pl.col("ts_open") >= roll_at) & (pl.col("ts_open") < datetime(2026, 12, 11, tzinfo=UTC))
    )
    assert h4["o"][1] == h_run["o"][0]
    assert h4["l"][1] == h_run["l"].min()
    day = r.candles.frame(cont, Timeframe.D1).filter(
        (pl.col("ts_open") >= datetime(2026, 12, 10, tzinfo=UTC))
        & (pl.col("ts_open") < datetime(2026, 12, 11, tzinfo=UTC))
    )
    assert day["ts_open"].to_list() == [datetime(2026, 12, 10, tzinfo=UTC), roll_at]
    assert day["contract_symbol"].to_list() == ["ESZ2026", "ESH2027"]
    # Every higher timeframe equals the resampled minutes, contract runs included.
    for tf in (Timeframe.M15, Timeframe.H1, Timeframe.H4, Timeframe.D1, W1):
        assert r.candles.frame(cont, tf).equals(resample(minutes, tf))


def test_per_contract_series() -> None:
    r = rig(es_client())
    window(r)
    cont = r.by_key("ES@cme-continuous")
    z = r.candles.frame(r.by_key("ESZ2026@cme-future"), M1)
    h = r.candles.frame(r.by_key("ESH2027@cme-future"), M1)
    total = int((ES_END - ES_START) / timedelta(minutes=1))
    assert z.height == total  # v.0 before the roll, v.1 after
    assert h.height == total
    assert set(z["contract_symbol"]) == {"ESZ2026"}
    union = pl.concat(
        [
            z.filter(pl.col("ts_open") < datetime(2026, 12, 11, tzinfo=UTC)),
            h.filter(pl.col("ts_open") >= datetime(2026, 12, 11, tzinfo=UTC)),
        ]
    ).sort("ts_open")
    assert union.equals(r.candles.frame(cont, M1))


def test_an_empty_window_stores_nothing() -> None:
    r = rig(es_client())
    w = r.ingest.window(
        ES,
        ES_END + timedelta(days=1),
        ES_END + timedelta(days=2),
        r.guard(),
        now=NOW,
        resample=True,
    )
    assert w.continuous is None
    assert w.bars == 0
    assert r.cme.rolls(5, ES_START, ES_END + timedelta(days=3)) == []


def test_missing_instrument() -> None:
    r = rig(es_client())
    nq = CmeProduct("ZZ", datetime(2017, 12, 1, tzinfo=UTC))
    with pytest.raises(LookupError, match="run the migrations"):
        r.ingest.window(nq, ES_START, ES_END, r.guard(), now=NOW, resample=True)
