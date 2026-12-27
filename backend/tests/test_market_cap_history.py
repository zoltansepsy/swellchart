"""CoinMarketCap (#142): the answer, the live job and the history loader. Invented answers only."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from psycopg import OperationalError

from swellchart.data_cli import main
from swellchart.domain import MarketCapError, MarketCapSource
from swellchart.market_cap.backfill import FIRST, PAUSE, RETRY_PAUSE, backfill, slots
from swellchart.market_cap.checks import Standing, standing
from swellchart.market_cap.cli import MarketCapCliDeps
from swellchart.market_cap.job import MainJob
from swellchart.market_cap.model import MAIN, SPARE, Sample, SourceError
from swellchart.market_cap.source import fetch_coinmarketcap
from swellchart.market_cap.store import MemoryMarketCapStore
from swellchart.settings import AnalysisSettings
from tests.market_cap_fakes import STEP, Cmc, answer, quote

NOW = datetime(2027, 1, 13, 12, 2, tzinfo=UTC)
NOON = datetime(2027, 1, 13, 12, 0, tzinfo=UTC)
MONDAY = datetime(2027, 1, 4, tzinfo=UTC)
WEEK = timedelta(days=7)


def test_the_answer_is_read_and_a_zero_ether_share_is_unknown() -> None:
    cmc = Cmc()
    cmc.body = json.dumps(
        answer([quote(NOON - STEP, 1.4e11, eth=0), quote(NOON, 1.5e11), quote(NOON + STEP, 1)])
    ).encode()
    old, new = fetch_coinmarketcap(cmc.transport, NOON - timedelta(hours=1), NOON).samples
    assert old == Sample(NOON - STEP, 1.4e11, 55.6, None)
    assert new.eth_percent == 10.9
    [request] = cmc.asked
    assert request.url.path == "/data-api/v3/global-metrics/quotes/historical"
    assert dict(request.url.params) == {
        "format": "chart",
        "interval": "5m",
        "timeStart": str(int((NOON - timedelta(hours=1)).timestamp())),
        "timeEnd": str(int(NOON.timestamp())),
    }
    assert request.headers["User-Agent"] == "market-data/1.0"
    assert not {"from", "referer", "authorization", "cookie", "origin"} & set(request.headers)


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (403, None, MarketCapError.REFUSED),
        (429, None, MarketCapError.REFUSED),
        (502, None, MarketCapError.UNREACHABLE),
        (200, b"<!DOCTYPE html><title>Just a moment</title>", MarketCapError.REFUSED),
        (
            200,
            b'{"status": {"error_code": "500", "error_message": "Too many items requested."}}',
            MarketCapError.CHANGED,
        ),
        (200, b'{"status": {"error_code": "0"}, "data": {}}', MarketCapError.CHANGED),
        (200, b"[]", MarketCapError.CHANGED),
    ],
)
def test_answers_that_are_not_data(status: int, body: bytes | None, error: MarketCapError) -> None:
    cmc = Cmc()
    cmc.statuses, cmc.body = [status], body
    with pytest.raises(SourceError) as caught:
        fetch_coinmarketcap(cmc.transport, NOON - STEP, NOON)
    assert caught.value.kind is error


def rows() -> list[dict[str, Any]]:
    """Five rows: a total that is null, a time that is missing, shares missing, and two good."""
    good = [quote(NOON - n * STEP, 1.8e12 + n) for n in range(4, -1, -1)]
    good[0]["quote"][0]["totalMarketCap"] = None
    del good[1]["timestamp"]
    good[2]["btcDominance"] = None
    del good[3]["ethDominance"]
    return good


def test_an_unreadable_row_is_skipped_and_a_missing_share_is_unknown() -> None:
    cmc = Cmc()
    cmc.body = json.dumps(answer(rows())).encode()
    got = fetch_coinmarketcap(cmc.transport, NOON - timedelta(hours=1), NOON)
    assert got.unreadable == 2
    assert [(s.btc_percent, s.eth_percent) for s in got.samples] == [
        (None, 10.9),
        (55.6, None),
        (55.6, 10.9),
    ]
    store = MemoryMarketCapStore()
    live(store, cmc, NOW)
    state = store.state(MAIN)
    assert state is not None
    assert state.error is None
    assert store.count(MAIN, NOON - timedelta(hours=1), NOW) == 3
    load = Load(cmc=cmc)
    assert load.run(start=NOON - timedelta(hours=1), end=NOON + STEP)
    assert load.store.count(MAIN, NOON - timedelta(hours=1), NOW) == 3
    assert "Rows that could not be read: 2." in load.said[-1]


def test_an_answer_without_a_readable_row_is_a_changed_one() -> None:
    cmc = Cmc()
    cmc.body = json.dumps(answer([{"timestamp": None}, {}])).encode()
    with pytest.raises(SourceError) as caught:
        fetch_coinmarketcap(cmc.transport, NOON - STEP, NOON)
    assert caught.value.kind is MarketCapError.CHANGED


def live(store: MemoryMarketCapStore, cmc: Cmc, now: datetime) -> None:
    MainJob(store, transport=cmc.transport, settings=AnalysisSettings, clock=lambda: now).run()


def asked_from(cmc: Cmc) -> datetime:
    return datetime.fromtimestamp(int(cmc.asked[-1].url.params["timeStart"]), UTC)


def test_the_live_job_asks_the_last_hour_and_fills_what_is_missing() -> None:
    store, cmc = MemoryMarketCapStore(), Cmc()
    cmc.newest = NOON - 2 * STEP
    cmc.missing = {NOON - 5 * STEP}
    live(store, cmc, NOW)
    assert asked_from(cmc) == NOW - timedelta(hours=1)
    assert store.count(MAIN, NOW - timedelta(hours=1), NOW) == 9
    cmc.newest, cmc.missing = None, set()
    live(store, cmc, NOW + STEP)
    stored = store.samples(MAIN, NOW - timedelta(hours=1), NOW + STEP)
    assert [s.ts for s in stored] == [NOON - timedelta(minutes=55) + n * STEP for n in range(13)]
    assert store.state(SPARE) is None
    assert len(cmc.asked) == 2


def test_after_a_break_it_asks_since_the_newest_sample_but_no_more_than_a_week() -> None:
    store, cmc = MemoryMarketCapStore(), Cmc()
    live(store, cmc, NOW)
    live(store, cmc, NOW + timedelta(days=2))
    assert asked_from(cmc) == NOON
    assert store.count(MAIN, NOON, NOW + timedelta(days=2)) == 2 * 288 + 1
    live(store, cmc, NOW + timedelta(days=30))
    assert asked_from(cmc) == NOW + timedelta(days=23)


def totals_at(store: MemoryMarketCapStore, *at: datetime) -> list[float]:
    return [x.total_usd for moment in at for x in store.samples(MAIN, moment, moment)]


def test_the_live_job_keeps_a_short_crash_and_leaves_out_a_spike() -> None:
    store, cmc = MemoryMarketCapStore(), Cmc()
    crash = [NOON - 6 * STEP, NOON - 5 * STEP]
    cmc.totals = dict.fromkeys(crash, 1.5e12)
    cmc.totals[NOON - 3 * STEP] = 3.3e13
    live(store, cmc, NOW)
    assert totals_at(store, *crash) == [1.5e12, 1.5e12]
    assert totals_at(store, NOON - 3 * STEP) == []


def test_the_live_job_waits_with_a_jump_at_the_newest_end() -> None:
    store, cmc = MemoryMarketCapStore(), Cmc()
    cmc.totals = {NOON: 2.5e12}
    live(store, cmc, NOW)
    assert totals_at(store, NOON) == []
    state = store.state(MAIN)
    assert state is not None
    assert [x.total_usd for x in state.memory.held] == [2.5e12]
    cmc.totals[NOON + STEP] = 2.5e12
    live(store, cmc, NOW + STEP)
    assert totals_at(store, NOON, NOON + STEP) == [2.5e12, 2.5e12]


def test_the_very_first_samples_wait_until_others_agree() -> None:
    store, cmc = MemoryMarketCapStore(), Cmc()
    two = [quote(NOON - STEP, 1.8e12), quote(NOON, 1.81e12)]
    cmc.body = json.dumps(answer(two)).encode()
    live(store, cmc, NOW)
    assert store.last(MAIN) is None
    state = store.state(MAIN)
    assert state is not None
    assert state.error is None
    cmc.body = json.dumps(answer([*two, quote(NOON + STEP, 1.82e12)])).encode()
    live(store, cmc, NOW + STEP)
    assert store.count(MAIN, NOON - STEP, NOW + STEP) == 3


def test_the_live_job_takes_over_a_changed_value_of_the_last_hour_only() -> None:
    store, cmc = MemoryMarketCapStore(), Cmc()
    live(store, cmc, NOW)
    recent = NOON - 2 * STEP
    cmc.totals = {recent: 1.85e12}
    live(store, cmc, NOW)
    assert totals_at(store, recent) == [1.85e12]
    # After a break the answer starts at the newest stored sample, hours old: it stays as it is.
    before = totals_at(store, NOON)
    cmc.totals[NOON] = 1.9e12
    live(store, cmc, NOW + timedelta(hours=3))
    assert totals_at(store, NOON) == before


def test_a_source_with_nothing_new_is_behind_and_a_frozen_one_is_stored() -> None:
    store, cmc = MemoryMarketCapStore(), Cmc()
    cmc.newest = NOON
    live(store, cmc, NOW)
    later = NOW + timedelta(hours=2)
    live(store, cmc, later)
    state = store.state(MAIN)
    assert state is not None
    assert standing(state, NOON, later) == Standing("not_updating", "behind", NOON)
    # And with an answer that holds nothing at all.
    cmc.body = json.dumps(answer([])).encode()
    live(store, cmc, later)
    state = store.state(MAIN)
    assert state is not None
    assert state.error is None
    assert standing(state, NOON, later) == Standing("not_updating", "behind", NOON)

    store, cmc = MemoryMarketCapStore(), Cmc()
    cmc.totals = {NOON - timedelta(hours=3) + n * STEP: 1.8e12 for n in range(73)}
    for hours in (2, 1, 0):
        live(store, cmc, NOW - timedelta(hours=hours))
    last = store.last(MAIN)
    state = store.state(MAIN)
    assert last is not None
    assert state is not None
    assert last.ts == NOON  # stored as the source says
    since = NOON - timedelta(hours=2, minutes=55)
    assert standing(state, last.ts, NOW) == Standing("not_updating", "unchanged", since)


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (json.dumps(answer([])).encode(), MarketCapError.CHANGED),
        (json.dumps(answer([quote(NOON, 1.0)])).encode(), MarketCapError.ABSURD),
    ],
)
def test_an_answer_with_nothing_to_keep(body: bytes, error: MarketCapError) -> None:
    store, cmc = MemoryMarketCapStore(), Cmc()
    cmc.body = body
    live(store, cmc, NOW)
    state = store.state(MAIN)
    assert state is not None
    assert state.error is error
    assert store.last(MAIN) is None


def test_a_database_failure_is_not_blamed_on_the_source() -> None:
    class Broken(MemoryMarketCapStore):
        def before(self, source: MarketCapSource, ts: datetime) -> Sample | None:
            raise OperationalError("connection lost")

    store = Broken()
    with pytest.raises(OperationalError):
        live(store, Cmc(), NOW)
    assert store.state(MAIN) is None


class Load:
    def __init__(self, store: MemoryMarketCapStore | None = None, cmc: Cmc | None = None) -> None:
        self.store = store or MemoryMarketCapStore()
        self.cmc = cmc or Cmc()
        self.pauses: list[float] = []
        self.said: list[str] = []

    def run(self, start: datetime = MONDAY, end: datetime = MONDAY + 2 * WEEK) -> bool:
        return backfill(
            self.store,
            start=start,
            end=end,
            transport=self.cmc.transport,
            sleep=self.pauses.append,
            say=self.said.append,
        )


def test_the_history_loads_week_by_week_and_goes_on_where_it_was() -> None:
    load = Load()
    assert load.run(end=MONDAY + WEEK)
    assert load.store.count(MAIN, MONDAY, MONDAY + 3 * WEEK) == 2016
    assert load.run()
    assert load.store.count(MAIN, MONDAY, MONDAY + 2 * WEEK) == 4032
    assert len(load.cmc.asked) == 2  # the first week was not asked again
    assert load.run()
    assert len(load.cmc.asked) == 2
    assert load.store.state(MAIN) is None  # the live job's state is its own


def test_one_request_every_three_seconds_and_a_few_holes_are_not_asked_again() -> None:
    load = Load()
    load.cmc.missing = {MONDAY + n * STEP for n in range(100, 103)}
    assert load.run()
    assert load.pauses == [PAUSE]
    assert load.run()
    assert len(load.cmc.asked) == 2


def test_history_leaves_out_spikes_and_wild_runs_also_at_the_edge_of_a_week() -> None:
    load = Load()
    edge = MONDAY + WEEK
    wild = [edge - STEP, edge]
    load.cmc.totals = {**dict.fromkeys(wild, 3.3e13), MONDAY + 3 * STEP: 1.0}
    assert load.run()
    assert load.store.samples(MAIN, wild[0], wild[1]) == []
    assert load.store.samples(MAIN, MONDAY + 3 * STEP, MONDAY + 3 * STEP) == []
    assert "1 with numbers that cannot be right, 2 spikes." in load.said[-1]


def test_history_names_every_jump_it_keeps() -> None:
    load = Load()
    step = MONDAY + 100 * STEP
    load.cmc.totals = {step + n * STEP: 2.5e12 for n in range(5000)}
    assert load.run()
    named = [line for line in load.said if line.startswith("  jump at ")]
    assert named == [
        f"  jump at {step:%Y-%m-%d %H:%M}: {load.cmc.total(step - STEP):,.0f} to "
        "2,500,000,000,000 USD"
    ]
    assert load.said[-1].endswith("Jumps of more than 10 % kept: 1.")


def test_a_hole_in_a_full_week_is_loaded_and_a_hole_of_the_source_is_said() -> None:
    load = Load()
    hole = [MONDAY + n * STEP for n in range(500, 506)]
    load.cmc.missing = set(hole)
    assert load.run(end=MONDAY + WEEK)
    assert load.run(end=MONDAY + WEEK)  # asked again, once a run
    assert len(load.cmc.asked) == 2
    assert load.said[-2].endswith("0 new samples; the source has no more, 6 stay missing")
    load.cmc.missing = set()
    assert load.run(end=MONDAY + WEEK)
    assert load.store.count(MAIN, MONDAY, MONDAY + WEEK) == 2016


def test_a_single_hole_is_loaded_with_a_range_of_its_own() -> None:
    load = Load()
    hole = MONDAY + 500 * STEP
    load.cmc.missing = {hole}
    assert load.run(end=MONDAY + WEEK)
    load.cmc.missing = set()
    assert load.run(end=MONDAY + WEEK)  # one missing sample does not reload a week
    assert len(load.cmc.asked) == 1
    assert load.run(start=hole - STEP, end=hole + STEP)
    assert load.store.count(MAIN, hole, hole + STEP) == 1


@pytest.mark.parametrize("status", [403, 429])
def test_a_refusal_stops_the_loading(status: int) -> None:
    load = Load()
    load.cmc.statuses = [200, status]
    assert not load.run(end=MONDAY + 3 * WEEK)
    assert len(load.cmc.asked) == 2
    assert "refused this client" in load.said[-1]
    assert load.store.count(MAIN, MONDAY, MONDAY + 3 * WEEK) == 2016


def test_an_unreachable_source_is_tried_again() -> None:
    load = Load()
    load.cmc.statuses = [503]
    assert load.run(end=MONDAY + WEEK)
    assert load.pauses == [RETRY_PAUSE]
    load = Load()
    load.cmc.statuses = [503, 503, 503]
    assert not load.run(end=MONDAY + WEEK)
    assert "cannot be reached" in load.said[-1]


def test_an_address_that_only_answers_empty_stops_the_loading() -> None:
    load = Load()
    load.cmc.newest = FIRST - WEEK
    assert not load.run(end=MONDAY + 10 * WEEK)
    assert len(load.cmc.asked) == 3


def test_slots() -> None:
    assert slots(MONDAY, MONDAY + WEEK) == 2016
    assert slots(MONDAY + timedelta(seconds=1), MONDAY + 2 * STEP) == 1
    assert slots(MONDAY, MONDAY) == 0


def test_the_commands(capsys: pytest.CaptureFixture[str]) -> None:
    store, cmc = MemoryMarketCapStore(), Cmc()

    def deps() -> MarketCapCliDeps:
        return MarketCapCliDeps(store, lambda: NOW, lambda _: None, cmc.transport)

    def run(*argv: str) -> int:
        return main(["market-cap", *argv], market_cap_deps=deps)

    assert run("backfill", "--start", "2027-01-13T09:00", "--end", "2027-01-13T10:00") == 0
    assert run("backfill", "--start", "2027-01-13T10:30") == 0  # to an hour ago
    last = store.last(MAIN)
    assert last is not None
    assert last.ts == NOON - timedelta(hours=1)
    capsys.readouterr()
    assert run("status") == 0
    out = capsys.readouterr().out
    assert "coinmarketcap: 19 samples, first 2027-01-13 09:00, last 2027-01-13 11:00 UTC" in out
    assert "2027: 19 samples, about 6 five-minute samples missing" in out
    assert "coinlore: nothing stored" in out
