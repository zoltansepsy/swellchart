"""PostgresNestReader and the waves step with nesting on Postgres. They need a database with the
migrations applied: set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped.

The pool has a single connection: a connection taken while another is held (inside the step's
transaction or its advisory lock) would wait for the pool and fail with a timeout."""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.frame import Instrument
from swellchart.data.store import PostgresCandleStore
from swellchart.domain import Degree, GapKind, Guideline, InstrumentKind, Timeframe
from swellchart.pipeline import BarClose, run_bar_close
from swellchart.settings import AnalysisSettings
from swellchart.waves.nest_store import PostgresNestReader
from swellchart.waves.position import Zone
from swellchart.waves.refs import ConfluenceRef, GapRef
from swellchart.waves.step import SearchWaves, WaveResult
from swellchart.waves.store import PostgresScenarioStore
from tests.data_fakes import BINANCE, minute_bars
from tests.nest_fakes import parents_for, seed_set, snap
from tests.scenario_fakes import H1, PERCENT, WaveRig
from tests.swing_fakes import close
from tests.test_waves_step_nesting import N
from tests.test_waves_step_nesting import rows as _rows  # noqa: F401  (a fixture)

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

D1, H4, W1 = Timeframe.D1, Timeframe.H4, Timeframe.W1
AS_OF = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
DAY = timedelta(days=1)


@dataclass
class Env:
    pool: ConnectionPool
    spot: Instrument
    cme: Instrument
    settings: AnalysisSettings


def _insert_instrument(
    pool: ConnectionPool, symbol: str, venue: str, kind: str, tick: float
) -> int:
    with pool.connection() as conn:
        row = conn.execute(
            "insert into instrument (symbol, venue, kind, tick_size) values (%s, %s, %s, %s) "
            "returning id",
            [symbol, venue, kind, tick],
        ).fetchone()
    assert row is not None
    return int(row[0])


@pytest.fixture
def env() -> Iterator[Env]:
    assert URL is not None
    symbol = f"T{uuid4().hex[:10]}"
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=3, open=True) as pool:
        spot_id = _insert_instrument(pool, symbol, "test", "spot", 0.01)
        cme_id = _insert_instrument(pool, "BTC", f"t{uuid4().hex[:8]}", "continuous", 5)
        spot = dataclasses.replace(BINANCE, id=spot_id, key=f"{symbol}@test-spot", symbol=symbol)
        with pool.connection() as conn:
            row = conn.execute("select key from instrument where id = %s", [cme_id]).fetchone()
        assert row is not None
        cme = dataclasses.replace(
            BINANCE, id=cme_id, key=row[0], symbol="BTC", kind=InstrumentKind.CONTINUOUS
        )
        settings = AnalysisSettings.from_overrides(
            {
                "data": {"wave_series_btc": spot.key, "analysis_lookback_bars": 400},
                "swings": {"sensitivity": {"1h": list(PERCENT)}},
                "waves": {"instruments": [spot.key]},
            }
        )
        yield Env(pool, spot, cme, settings)
        ids = [spot_id, cme_id]
        with pool.connection() as conn:
            conn.execute(
                "update scenario set parent_id = null where instrument_id = any(%s)", [ids]
            )
            conn.execute(
                "delete from event where type = 'scenario' and ref_id in "
                "(select id from scenario_head where instrument_id = any(%s))",
                [ids],
            )
            conn.execute(
                "delete from scenario_event where scenario_id in "
                "(select id from scenario_head where instrument_id = any(%s))",
                [ids],
            )
            for table in ("scenario_head", "scenario", "wave_state", "gap", "candle"):
                conn.execute(f"delete from {table} where instrument_id = any(%s)", [ids])  # noqa: S608
            conn.execute("delete from instrument where id = any(%s)", [ids])


def _gap(
    pool: ConnectionPool,
    instrument_id: int,
    kind: str,
    fill_target: float,
    *,
    tier: str = "primary",
    tf: str | None = None,
    formed: datetime = AS_OF - 3 * DAY,
    status: str = "open",
    filled_at: datetime | None = None,
    source: str = "computed",
) -> int:
    with pool.connection() as conn:
        row = conn.execute(
            "insert into gap (instrument_id, kind, tier, tf, formed_at, direction, zone_low, "
            "zone_high, fill_target, status, filled_at, source) "
            "values (%s, %s, %s, %s, %s, 'up', %s, %s, %s, %s, %s, %s) returning id",
            [
                instrument_id, kind, tier, tf, formed, fill_target - 1, fill_target + 1,
                fill_target, status, filled_at, source,
            ],
        ).fetchone()  # fmt: skip
    assert row is not None
    return int(row[0])


def test_the_reader_loads_what_was_known_at_as_of(env: Env) -> None:
    pool = env.pool
    store = PostgresScenarioStore(pool)
    sid = env.spot.key.split("@")[0].lower()
    legs = [(0, 100), (10, 120), (20, 110), (30, 140)]
    d1 = snap(f"{sid}-1d-000001", D1, Degree.PRIMARY, legs, instrument=env.spot)
    w1 = snap(f"{sid}-1w-000001", W1, Degree.CYCLE, legs, instrument=env.spot)
    seed_set(store, D1, [d1], AS_OF - DAY, instrument_id=env.spot.id)
    seed_set(store, W1, [w1], AS_OF + DAY, instrument_id=env.spot.id)  # newer than as_of
    cme, spot = env.cme.id, env.spot.id
    open_ = _gap(pool, cme, "cme_session", 1100.0)
    partial = _gap(pool, cme, "cme_session", 1110.0, status="partial")
    _gap(pool, cme, "cme_session", 1120.0, status="filled", filled_at=AS_OF - DAY)  # filled before
    after = _gap(pool, cme, "cme_session", 1130.0, status="filled", filled_at=AS_OF + DAY)
    _gap(pool, cme, "cme_session", 1140.0, formed=AS_OF + timedelta(hours=1))  # formed after
    _gap(pool, cme, "cme_session", 1150.0, source="seed", status="open")
    _gap(pool, cme, "maintenance", 1160.0, tier="minor")
    maint = _gap(pool, cme, "maintenance", 1170.0)
    fvg1 = _gap(pool, spot, "fvg", 105.0, tf="1h")
    fvg4 = _gap(pool, spot, "fvg", 106.0, tf="4h")
    _gap(pool, spot, "fvg", 107.0, tf="1w")  # not an FVG timeframe
    # Basis: the newest CME minute before as_of, against the spot bar that opens as it closes.
    candles = PostgresCandleStore(pool)
    with candles.session() as s:
        s.upsert(
            cme,
            Timeframe.M1,
            minute_bars(AS_OF - timedelta(minutes=5), [(1100, 1101, 1099, 1100.5)]),
        )
        s.upsert(
            spot,
            Timeframe.M1,
            minute_bars(AS_OF - timedelta(minutes=4), [(100.5, 101, 100, 100.8)]),
        )
        s.upsert(
            cme, Timeframe.M1, minute_bars(AS_OF + timedelta(minutes=2), [(9999, 9999, 9999, 9999)])
        )  # after

    inputs = PostgresNestReader(pool).load(env.spot, H4, AS_OF, env.settings)
    ids = {g.gap_id for g in inputs.gaps}
    assert {open_, partial, after, maint, fvg1, fvg4} <= ids
    ours = {open_, partial, after, maint, fvg1, fvg4}
    assert {g.gap_id for g in inputs.gaps if g.gap_id in ours} == ours
    assert not {
        g.gap_id for g in inputs.gaps if g.fill_target in (1120.0, 1140.0, 1150.0, 1160.0, 107.0)
    }
    assert cme in inputs.cme_ids
    assert inputs.basis[cme] == pytest.approx(1000.0)
    assert set(inputs.sets) == {D1}
    assert inputs.skipped == (W1,)
    assert [s.id for s in inputs.sets[D1]] == [f"{sid}-1d-000001"]
    assert set(inputs.states) == {D1, W1}
    assert PostgresNestReader(pool).states(env.spot.id)[D1].as_of == AS_OF - DAY


def test_the_basis_is_none_without_a_recent_cme_minute(env: Env) -> None:
    inputs = PostgresNestReader(env.pool).load(env.spot, H4, AS_OF, env.settings)
    assert inputs.basis[env.cme.id] is None


def test_a_snapshot_with_parent_refs_and_gaps_round_trips(env: Env) -> None:
    store = PostgresScenarioStore(env.pool)
    sid = env.spot.key.split("@")[0].lower()
    ref = ConfluenceRef(
        "cme_gap", "12", "CME gap fill target, 2025-10-13 (gap 12)", 1.0, 130.5, None, None, 1130.5
    )
    fvg = ConfluenceRef(
        "fvg", "13", "4h FVG 2025-10-13 08:00 UTC (gap 13)", 0.5, None, 129.0, 130.0, None, H4
    )
    gap = GapRef(21, GapKind.CME_SESSION, "CME gap fill target, 2025-10-06 (gap 21)", 99.4, 0.006)
    parent = snap(
        f"{sid}-1d-000001",
        D1,
        Degree.PRIMARY,
        [(0, 100), (10, 120), (20, 110), (30, 140)],
        instrument=env.spot,
    )
    child = snap(
        f"{sid}-4h-000001", H4, Degree.INTERMEDIATE, [(0, 100), (10, 120), (20, 110), (30, 125)],
        instrument=env.spot, parent_id=parent.id, gaps_beyond=(gap,),
        targets=(Zone(130.0, 131.0, ("3 = 1 × 1", "1d: ③ = 1 × ①"), 3.5, (ref, fvg)),),
    )  # fmt: skip
    seed_set(store, D1, [parent], AS_OF, instrument_id=env.spot.id)
    seed_set(store, H4, [child], AS_OF, instrument_id=env.spot.id)
    got = store.get(child.id)
    assert got == dataclasses.replace(child, as_of=AS_OF)
    assert got is not None
    assert got.parent_id == parent.id
    assert got.targets[0].confluence == (ref, fvg)
    assert [s.id for s in store.list_current(env.spot.id, env.spot.key, [D1, H4])] == [
        parent.id,
        child.id,
    ]


def test_the_waves_step_runs_nested_on_a_pool_of_one(
    env: Env, rows: list[tuple[float, ...]]
) -> None:
    rig = WaveRig(rows)
    bar = BarClose(BINANCE.key, H1, close(N - 1), rig.config)
    run_bar_close(bar, rig.steps[:2])  # data and swings on the in-memory rig
    data = dataclasses.replace(bar.results["data"], instrument=env.spot)
    swings = dataclasses.replace(bar.results["swings"], instrument=env.spot)

    def run() -> WaveResult:
        b = BarClose(env.spot.key, H1, close(N - 1), env.settings, {"data": data, "swings": swings})
        return SearchWaves(PostgresScenarioStore(env.pool))(b)

    first = run()
    assert first.ran == "searched"
    top = next(s for s in first.scenarios if s.in_progress and s.pattern.value == "impulse")
    parents_as_of = close(N - 1) - timedelta(hours=4)
    parents = parents_for(top, parents_as_of, instrument=env.spot)
    seed_set(PostgresScenarioStore(env.pool), H4, parents, parents_as_of, instrument_id=env.spot.id)
    nested = run()
    assert (nested.ran, nested.reason) == ("searched", "nesting changed")
    kids = [s for s in nested.scenarios if s.parent_id is not None]
    assert kids
    assert any(s.breakdown[Guideline.FIT_WITH_PARENT.value] == 1.0 for s in kids)
    again = run()
    assert again.ran == "tracked"
