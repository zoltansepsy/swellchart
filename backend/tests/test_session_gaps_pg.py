"""Integration tests for the session calendar and gap stores on Postgres. They need a database
with the migrations applied: set SWELLCHART_TEST_DATABASE_URL (see the README) or they are
skipped."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import polars as pl
import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.cme import ContractInfo
from swellchart.data.cme_store import PostgresCmeStore
from swellchart.data.frame import Instrument
from swellchart.data.session_store import load_session_calendar
from swellchart.data.store import PostgresCandleStore
from swellchart.domain import BreakKind, Direction, GapKind, GapTier, InstrumentKind, Timeframe
from swellchart.gaps.breaks import FoundBreak
from swellchart.gaps.job import SessionGapDetector, StoreMinutes
from swellchart.gaps.reconcile import Desired
from swellchart.gaps.session_gaps import FoundGap
from swellchart.gaps.store import PostgresGapStore, Scope, SessionBarsWrite
from swellchart.settings import AnalysisSettings
from tests.data_fakes import minute_bars
from tests.session_fakes import open_minutes

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")


def z(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


CLOSE = z(2026, 12, 11, 22)
REOPEN = z(2026, 12, 13, 23)
SCOPE = Scope(z(2026, 12, 1), z(2026, 12, 20))


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=4, open=True) as pool:
        yield pool


@pytest.fixture
def es(pool: ConnectionPool) -> Iterator[Instrument]:
    symbol = f"T{uuid4().hex[:8]}"
    with pool.connection() as conn:
        row = conn.execute(
            "insert into instrument (symbol, venue, kind, tick_size, multiplier, "
            "session_profile_id) values (%s, 'cme', 'continuous', 0.25, 50, 'cme-equity-index') "
            "returning id, key",
            [symbol],
        ).fetchone()
    assert row is not None
    inst = Instrument(
        row[0], row[1], symbol, "cme", InstrumentKind.CONTINUOUS, 0.25, 50, "cme-equity-index", True
    )
    yield inst
    with pool.connection() as conn:
        contract_ids = [
            r[0]
            for r in conn.execute(
                "select instrument_id from futures_contract where continuous_id = %s", [inst.id]
            ).fetchall()
        ]
        ids = [inst.id, *contract_ids]
        conn.execute("delete from event where payload->>'instrument' = %s", [inst.key])
        conn.execute("delete from gap where instrument_id = %s", [inst.id])
        conn.execute("delete from session_break where instrument_id = %s", [inst.id])
        conn.execute("delete from candle where instrument_id = any(%s)", [ids])
        conn.execute("delete from candle_change where instrument_id = any(%s)", [ids])
        conn.execute("delete from candle_version where instrument_id = any(%s)", [ids])
        conn.execute("delete from futures_contract where continuous_id = %s", [inst.id])
        conn.execute("delete from instrument where id = any(%s)", [ids])


def brk(after: float = 6060.0, notes: str | None = None) -> FoundBreak:
    return FoundBreak(
        BreakKind.WEEKEND, CLOSE, REOPEN, "ESH7", 6000.0, after, CLOSE - timedelta(minutes=1),
        REOPEN, notes,
    )  # fmt: skip


def gap(
    after: float = 6060.0, basis: float | None = None, tier: GapTier = GapTier.PRIMARY
) -> FoundGap:
    return FoundGap(
        GapKind.CME_SESSION, tier, REOPEN + timedelta(minutes=1), Direction.UP, 6000.0, after,
        6000.0, "ESH7", basis,
    )  # fmt: skip


def rows(pool: ConnectionPool, sql: str, *params: object) -> list[tuple[Any, ...]]:
    with pool.connection() as conn:
        return conn.execute(sql, list(params)).fetchall()


def events(pool: ConnectionPool, inst: Instrument) -> list[tuple[Any, ...]]:
    return rows(
        pool,
        "select ref_id, payload from event where type = 'gap' and payload->>'instrument' = %s "
        "order by id",
        inst.key,
    )


def test_calendar_loads_the_migration(pool: ConnectionPool) -> None:
    cal = load_session_calendar(pool)
    crypto = cal.schedule("cme-crypto").closed_between(z(2026, 5, 27), z(2026, 6, 2))
    assert [(c.start, c.end, c.kind, c.splits_day) for c in crypto] == [
        (z(2026, 5, 27, 21), z(2026, 5, 27, 22), BreakKind.DAILY_MAINT, True),
        (z(2026, 5, 28, 21), z(2026, 5, 28, 22), BreakKind.DAILY_MAINT, True),
        (z(2026, 5, 29, 21), z(2026, 5, 29, 21, 30), BreakKind.DAILY_MAINT, True),
        (z(2026, 5, 30, 7), z(2026, 5, 30, 9), BreakKind.SAT_MAINT, False),
        (z(2026, 6, 1, 21), z(2026, 6, 1, 21, 2), BreakKind.DAILY_MAINT, True),
    ]
    es_sched = cal.schedule("cme-equity-index")
    (thanks,) = es_sched.closed_between(z(2026, 11, 26, 12), z(2026, 11, 26, 20))
    assert (thanks.start, thanks.end, thanks.kind) == (
        z(2026, 11, 26, 18), z(2026, 11, 26, 23), BreakKind.HOLIDAY,
    )  # fmt: skip
    black = es_sched.closed_between(z(2026, 11, 27, 12), z(2026, 11, 28))
    assert (black[0].start, black[0].end) == (z(2026, 11, 27, 18, 15), z(2026, 11, 29, 23))
    halts = es_sched.closed_between(z(2021, 6, 25, 20), z(2021, 6, 28, 21))
    starts = [c.start for c in halts]
    assert z(2021, 6, 25, 20, 15) in starts
    assert z(2021, 6, 28, 20, 15) not in starts
    for profile in ("cme-crypto", "cme-equity-index", "cme-metals", "cme-energy"):
        assert cal.schedule(profile).profile_id == profile


def test_the_six_continuous_series_have_profiles(pool: ConnectionPool) -> None:
    found = {i.key: i.session_profile_id for i in PostgresCandleStore(pool).instruments()}
    for key, profile in {
        "BTC@cme-continuous": "cme-crypto",
        "MBT@cme-continuous": "cme-crypto",
        "ES@cme-continuous": "cme-equity-index",
        "NQ@cme-continuous": "cme-equity-index",
        "GC@cme-continuous": "cme-metals",
        "CL@cme-continuous": "cme-energy",
    }.items():
        assert found[key] == profile


def test_apply_insert_reapply_revise_rebase_delete(pool: ConnectionPool, es: Instrument) -> None:
    store = PostgresGapStore(pool)
    other = FoundBreak(
        BreakKind.WEEKEND, z(2026, 11, 20, 22), z(2026, 11, 22, 23), "ESZ6", 5000.0, 5001.0,
        None, None,
    )  # fmt: skip
    # a row outside the scope is never touched
    out = store.apply(
        es, Scope(z(2026, 11, 1), z(2026, 12, 1)), [Desired(other, None)], None, emit_events=True
    )
    assert out.breaks_inserted == 1
    first = store.apply(es, SCOPE, [Desired(brk(), gap(basis=1.5))], None, emit_events=True)
    assert (first.breaks_inserted, first.gaps_inserted, first.events) == (1, 1, 1)
    evs = events(pool, es)
    assert len(evs) == 1
    payload = evs[0][1]
    assert isinstance(payload, dict)
    assert payload["action"] == "formed"
    assert payload["tier"] == "primary"
    assert payload["fill_target"] == 6000.0
    (gid, status, fill_pct, tf, source, hidden, basis, sb) = rows(
        pool,
        "select id, status, fill_pct, tf, source, hidden, basis_at_formation, session_break_id "
        "from gap where instrument_id = %s",
        es.id,
    )[0]
    assert (status, fill_pct, tf, source, hidden, basis) == (
        "open",
        0,
        None,
        "computed",
        False,
        1.5,
    )
    assert evs[0][0] == str(gid)
    # nothing changes the second time
    again = store.apply(es, SCOPE, [Desired(brk(), gap(basis=1.5))], None, emit_events=True)
    assert not again.changed
    assert again.events == 0
    assert len(events(pool, es)) == 1
    # rebase: only the basis changes, no event
    store.apply(es, SCOPE, [Desired(brk(), gap(basis=2.5))], None, emit_events=True)
    assert rows(pool, "select basis_at_formation from gap where id = %s", gid) == [(2.5,)]
    assert len(events(pool, es)) == 1
    # revise: the fill state resets
    with pool.connection() as conn:
        conn.execute(
            "update gap set status = 'filled', fill_pct = 1, filled_at = now(), max_excursion = 9 "
            "where id = %s",
            [gid],
        )
    revised = store.apply(
        es, SCOPE, [Desired(brk(6070.0), gap(6070.0, basis=2.5))], None, emit_events=True
    )
    assert (revised.breaks_updated, revised.gaps_revised) == (1, 1)
    assert rows(
        pool,
        "select status, fill_pct, filled_at, max_excursion, zone_high from gap where id = %s",
        gid,
    ) == [("open", 0.0, None, None, 6070.0)]
    assert [e[1]["action"] for e in events(pool, es)] == ["formed", "revised"]
    # demoting a primary gap to minor is still a revision of a primary gap: one event
    minor = replace(gap(6070.0), tier=GapTier.MINOR)
    store.apply(es, SCOPE, [Desired(brk(6070.0), minor)], None, emit_events=True)
    assert [e[1]["action"] for e in events(pool, es)] == ["formed", "revised", "revised"]
    # a raised threshold: the gap goes, the break stays
    gone = store.apply(es, SCOPE, [Desired(brk(6070.0), None)], None, emit_events=True)
    assert (gone.gaps_deleted, gone.breaks_deleted) == (1, 0)
    assert rows(pool, "select count(*) from gap where instrument_id = %s", es.id) == [(0,)]
    assert rows(pool, "select id from session_break where id = %s", sb) == [(sb,)]
    # the break vanishes
    store.apply(es, SCOPE, [], None, emit_events=False)
    assert rows(pool, "select count(*) from session_break where instrument_id = %s", es.id) == [
        (1,)
    ]
    assert rows(
        pool, "select contract_symbol from session_break where instrument_id = %s", es.id
    ) == [("ESZ6",)]  # the row outside the scope


def test_session_bars_are_written_and_replaced(pool: ConnectionPool, es: Instrument) -> None:
    store = PostgresGapStore(pool)
    frame = minute_bars(z(2026, 12, 13, 23), [(1, 2, 0.5, 1.5)] * 2, contract="ESH7")
    frame = frame.with_columns(
        pl.Series("ts_open", [z(2026, 12, 13, 23), z(2026, 12, 14, 23)]).dt.cast_time_unit("us")
    )
    write = SessionBarsWrite(z(2026, 12, 13), z(2026, 12, 16), frame)
    out = store.apply(es, Scope(z(2026, 12, 1), z(2026, 12, 1)), [], write, emit_events=False)
    assert out.session_bars == 2
    store.apply(es, Scope(z(2026, 12, 1), z(2026, 12, 1)), [], write, emit_events=False)
    q = "select count(*) from candle where instrument_id = %s and tf = '1d_session'"
    assert rows(pool, q, es.id) == [(2,)]
    shorter = SessionBarsWrite(z(2026, 12, 13), z(2026, 12, 16), frame.head(1))
    store.apply(es, Scope(z(2026, 12, 1), z(2026, 12, 1)), [], shorter, emit_events=False)
    assert rows(pool, q, es.id) == [(1,)]
    store.apply(es, Scope(z(2026, 12, 1), z(2026, 12, 1)), [], write, emit_events=False)
    # a revision behind the newest bar bumps the candle data version (the store's job, #12)
    revised = frame.with_columns(
        pl.when(pl.col("ts_open") == z(2026, 12, 13, 23))
        .then(9.0)
        .otherwise(pl.col("h"))
        .alias("h")
    )
    store.apply(
        es, Scope(z(2026, 12, 1), z(2026, 12, 1)),
        [], SessionBarsWrite(z(2026, 12, 13), z(2026, 12, 16), revised), emit_events=False,
    )  # fmt: skip
    assert rows(
        pool,
        "select version from candle_version where instrument_id = %s and tf = '1d_session'",
        es.id,
    ) == [(1,)]


def test_concurrent_applies_agree(pool: ConnectionPool, es: Instrument) -> None:
    store = PostgresGapStore(pool)
    errors: list[BaseException] = []

    def work() -> None:
        try:
            store.apply(es, SCOPE, [Desired(brk(), gap())], None, emit_events=True)
        except BaseException as e:
            errors.append(e)

    threads = [threading.Thread(target=work) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert rows(pool, "select count(*) from session_break where instrument_id = %s", es.id) == [
        (1,)
    ]
    assert rows(pool, "select count(*) from gap where instrument_id = %s", es.id) == [(1,)]
    assert len(events(pool, es)) == 1


def test_summary(pool: ConnectionPool, es: Instrument) -> None:
    store = PostgresGapStore(pool)
    store.apply(es, SCOPE, [Desired(brk(), gap())], None, emit_events=False)
    s = store.summary(es.id)
    assert s.breaks == {BreakKind.WEEKEND: 1}
    assert sum(s.gaps.values()) == 1
    assert s.newest_break == CLOSE


def test_end_to_end_roll_across_the_weekend(pool: ConnectionPool, es: Instrument) -> None:
    candles = PostgresCandleStore(pool)
    cme = PostgresCmeStore(pool)
    root = es.symbol
    h = cme.ensure_contract(es, ContractInfo(root, f"{root}H2027", "X", 424242, None, 0.25, 50))
    sched = load_session_calendar(pool).schedule("cme-equity-index")
    z_bars = pl.concat(
        [open_minutes(sched, z(2026, 12, 9, 22), z(2026, 12, 11, 22), 6000, f"{root}Z2026")]
    )
    h_bars = open_minutes(sched, z(2026, 12, 13, 23), z(2026, 12, 14, 6), 6060, f"{root}H2027")
    h_own_friday = open_minutes(
        sched, z(2026, 12, 10, 22), z(2026, 12, 11, 22), 6040, f"{root}H2027"
    )
    with candles.session() as s:
        s.upsert(es.id, Timeframe.M1, pl.concat([z_bars, h_bars]))
        s.upsert(h.id, Timeframe.M1, h_own_friday)
    detector = SessionGapDetector(
        load_session_calendar(pool),
        StoreMinutes(candles),
        cme,
        PostgresGapStore(pool),
        AnalysisSettings,
        candles.instruments,
    )
    end = z(2026, 12, 14, 6)
    report = detector.run(
        replace(es, symbol="ES"), z(2026, 12, 9), end, data_end=end, emit_events=True
    )
    assert report.skipped is None
    (b,) = rows(
        pool,
        "select kind, contract_symbol, last_price_before, first_price_after, notes "
        "from session_break where instrument_id = %s and kind = 'weekend'",
        es.id,
    )
    assert b[:4] == ("weekend", f"{root}H2027", 6040.0, 6060.0)
    assert "measured on" in b[4]
    assert rows(pool, "select tier, kind from gap where instrument_id = %s", es.id) == [
        ("primary", "cme_session")
    ]
    assert len(events(pool, es)) == 1
    assert (
        rows(
            pool,
            "select count(*) from candle where instrument_id = %s and tf = '1d_session'",
            es.id,
        )[0][0]
        >= 2
    )
