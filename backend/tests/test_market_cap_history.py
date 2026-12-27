"""CoinMarketCap (#142): the answer, the live job and the history loader. Invented answers only."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from psycopg import OperationalError

from swellchart.data_cli import main
from swellchart.domain import MarketCapError, MarketCapSource
from swellchart.market_cap.backfill import FIRST, PAUSE, RETRY_PAUSE, backfill, slots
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
    old, new = fetch_coinmarketcap(cmc.transport, NOON - timedelta(hours=1), NOON)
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


def test_one_request_every_three_seconds_and_small_holes_are_not_asked_again() -> None:
    load = Load()
    load.cmc.missing = {MONDAY + n * STEP for n in range(100, 105)}
    assert load.run()
    assert load.pauses == [PAUSE]
    assert load.run()
    assert len(load.cmc.asked) == 2


def test_history_leaves_out_spikes_also_at_the_edge_of_a_week() -> None:
    load = Load()
    edge = MONDAY + WEEK
    load.cmc.totals = {edge: 3.0e12, MONDAY + STEP: 1.0}
    assert load.run()
    assert load.store.samples(MAIN, edge, edge) == []
    assert load.store.samples(MAIN, MONDAY + STEP, MONDAY + STEP) == []
    assert load.said[-1].endswith("1 with numbers that cannot be right, 1 single spikes.")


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
