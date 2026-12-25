"""The release calendar's jobs: reading the pages, what alerts and the brief ask, and the
heads-ups."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from psycopg import errors

from swellchart.alerts.model import AlertDraft
from swellchart.domain import AlertType, ContextSourceError, ReleaseEvent
from swellchart.env import Env
from swellchart.releases.fetch import SOURCES
from swellchart.releases.job import (
    CalendarRefreshJob,
    ReleaseHeadsUpJob,
    brief_releases,
    releases_now,
)
from swellchart.releases.model import BriefReleases, CalendarError, Release, SourceState
from swellchart.releases.store import MemoryReleaseStore, ReadResult
from swellchart.settings import AnalysisSettings
from swellchart.worker import release_jobs
from tests.alert_fakes import WEB, MemoryAlertStore
from tests.conftest import ADMIN_ID, TRADER_ID

FIXTURES = Path(__file__).parent / "fixtures" / "releases"
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
CPI, FED, JOBS = ReleaseEvent.CPI, ReleaseEvent.FOMC_STATEMENT, ReleaseEvent.JOBS_REPORT
PAGES = {
    SOURCES[0].url: (FIXTURES / "fed.html").read_text(encoding="utf-8"),
    SOURCES[1].url: (FIXTURES / "cpi.html").read_text(encoding="utf-8"),
    SOURCES[2].url: (FIXTURES / "empsit.html").read_text(encoding="utf-8"),
}


class Sites:
    def __init__(self) -> None:
        self.asked: list[str] = []
        self.refusing: set[str] = set()
        self.client = httpx.Client(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.asked.append(url)
        if url in self.refusing:
            return httpx.Response(403, text="no")
        return httpx.Response(200, text=PAGES[url])


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def refresh_job(store: MemoryReleaseStore, sites: Sites, clock: Clock) -> CalendarRefreshJob:
    return CalendarRefreshJob(store, client=sites.client, clock=clock, contact=None)


def test_one_refused_page_does_not_stop_the_others(caplog: pytest.LogCaptureFixture) -> None:
    store, sites, clock = MemoryReleaseStore(), Sites(), Clock()
    sites.refusing = {SOURCES[1].url}
    results = refresh_job(store, sites, clock).run()
    assert isinstance(results[CPI], CalendarError)
    assert isinstance(results[FED], ReadResult)
    assert isinstance(results[JOBS], ReadResult)
    assert {r.event for r in store.releases(NOW)} == {FED, JOBS}
    assert store.sources()[CPI].error is ContextSourceError.REFUSED
    assert "cpi could not be read (refused: HTTP 403)" in caplog.text
    assert "releases load cpi FILE" in caplog.text


def test_stored_dates_survive_a_failure_and_a_restart_asks_nothing_again() -> None:
    store, sites, clock = MemoryReleaseStore(), Sites(), Clock()
    refresh_job(store, sites, clock).run()
    stored = store.releases(NOW)
    clock.now += timedelta(days=1)
    assert refresh_job(store, sites, clock).run() == {}
    assert len(sites.asked) == 3
    clock.now += timedelta(days=6)
    sites.refusing = set(PAGES)
    assert len(refresh_job(store, sites, clock).run()) == 3
    assert store.releases(NOW) == stored
    # A refusal is not repeated the next day; `force` asks anyway.
    clock.now += timedelta(days=1)
    assert refresh_job(store, sites, clock).run() == {}
    assert set(refresh_job(store, sites, clock).run(force=True, only=FED)) == {FED}


def test_a_cut_page_deletes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    store, sites, clock = MemoryReleaseStore(), Sites(), Clock()
    refresh_job(store, sites, clock).run()
    stored = store.releases(NOW)
    url = SOURCES[1].url
    head, rows = PAGES[url].split("<tbody>")
    first_three = rows.split("</tr>")[:3]
    cut = f"{head}<tbody>{'</tr>'.join(first_three)}</tr></tbody></table></body></html>"
    four = [r for r in stored if r.event is CPI]
    extra = Release(four[-1].ts + timedelta(days=30), CPI)
    store.save_read(CPI, [*four, extra], NOW)
    monkeypatch.setitem(PAGES, url, cut)
    result = refresh_job(store, sites, clock).run(force=True, only=CPI)[CPI]
    assert isinstance(result, CalendarError)
    assert "would remove 2 dates and add 0" in result.detail
    assert store.releases(NOW) == sorted([*stored, extra])
    assert store.sources()[CPI].error is ContextSourceError.CHANGED


def test_the_worker_warns_of_a_removal_and_of_a_date_without_a_time(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    store, sites, clock = MemoryReleaseStore(), Sites(), Clock()
    url = SOURCES[1].url
    refresh_job(store, sites, clock).run(only=CPI)
    last = store.releases(NOW)[-1]
    page = PAGES[url].replace("<td>08:30 AM</td></tr>\n  </tbody>", "<td>TBD</td></tr>\n  </tbody>")
    monkeypatch.setitem(PAGES, url, page)
    result = refresh_job(store, sites, clock).run(force=True, only=CPI)[CPI]
    assert result == ReadResult((), (last,))
    warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("has a date without a time" in m for m in warned)
    assert any("no longer lists" in m for m in warned)


def test_the_worker_stores_a_page_with_an_unreadable_last_row(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    store, sites, clock = MemoryReleaseStore(), Sites(), Clock()
    url = SOURCES[1].url
    monkeypatch.setitem(PAGES, url, PAGES[url].replace("Apr. 13, 2027", "Apr. 13 2027"))
    result = refresh_job(store, sites, clock).run(only=CPI)[CPI]
    assert isinstance(result, ReadResult)
    assert len(result.added) == 3
    assert "has a row not understood" in caplog.text


def cpi(ahead: timedelta) -> Release:
    return Release(NOW + ahead, CPI)


def test_the_releases_near_a_time() -> None:
    store = MemoryReleaseStore()
    hour = timedelta(hours=1)
    store.save_read(CPI, [cpi(2 * hour), cpi(-hour), cpi(3 * hour)], NOW - 2 * hour)
    near = releases_now(store, AnalysisSettings)
    assert near(NOW) == [cpi(2 * hour)]
    wide = AnalysisSettings.from_overrides({"context": {"warn_after_minutes": 90}})
    assert releases_now(store, lambda: wide)(NOW) == [cpi(2 * hour), cpi(-hour)]


@pytest.mark.parametrize("error", [errors.AdminShutdown("row with text"), ValueError("odd")])
def test_asking_for_near_releases_never_raises(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken(MemoryReleaseStore):
        def releases(self, start: datetime, end: datetime | None = None) -> list[Release]:
            raise error

    assert releases_now(Broken(), AnalysisSettings)(NOW) == ()
    assert "not read for an alert" in caplog.text


def test_what_the_brief_is_told() -> None:
    store = MemoryReleaseStore()
    assert brief_releases(store, NOW) == BriefReleases((), tuple(ReleaseEvent))
    store.save_read(CPI, [cpi(timedelta(hours=23)), cpi(timedelta(hours=24))], NOW)
    store.save_read(FED, [Release(NOW + timedelta(days=30), FED)], NOW)
    assert brief_releases(store, NOW) == BriefReleases((cpi(timedelta(hours=23)),), (JOBS,))


def scheduled(env: Env, store: MemoryReleaseStore, sites: Sites) -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone="UTC")
    release_jobs.add_release_jobs(scheduler, env, clock=Clock(), store=store, client=sites.client)
    return scheduler


def test_the_calendar_is_read_daily_and_at_start() -> None:
    store, sites = MemoryReleaseStore(), Sites()
    scheduler = scheduled(Env(_env_file=None), store, sites)
    jobs = scheduler.get_jobs()
    assert {j.id for j in jobs} == {"release_calendar", "release_calendar_start"}
    daily = next(j for j in jobs if j.id == "release_calendar")
    assert "hour='6', minute='20'" in str(daily.trigger)
    daily.func()
    assert len(sites.asked) == 3


def test_a_failing_calendar_job_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    class Broken(MemoryReleaseStore):
        def sources(self) -> dict[ReleaseEvent, SourceState]:
            raise RuntimeError("boom")

    scheduler = scheduled(Env(_env_file=None), Broken(), Sites())
    caplog.set_level(logging.ERROR)
    scheduler.get_jobs()[0].func()
    assert "release calendar job failed" in caplog.text


# Heads-ups ---------------------------------------------------------------------------------------

DUE = NOW + timedelta(hours=2)


class Heads:
    def __init__(self, **settings: object) -> None:
        self.alerts = MemoryAlertStore()
        self.releases = MemoryReleaseStore()
        self.releases.save_read(CPI, [Release(DUE, CPI)], NOW)
        self.member(TRADER_ID, **{"release_heads_up": True, **settings})

    def member(self, user: UUID, **settings: object) -> None:
        self.alerts.link(user)
        self.alerts.settings[user] = {"alerts": settings}

    def run(self, now: datetime) -> int:
        job = ReleaseHeadsUpJob(self.alerts, self.releases, web_url=WEB, clock=lambda: now)
        return job.run()


def test_the_heads_up_is_off_by_default() -> None:
    heads = Heads(release_heads_up=False)
    assert heads.run(DUE - timedelta(minutes=30)) == 0


def test_one_heads_up_per_release_and_again_when_it_moves() -> None:
    heads = Heads()
    assert heads.run(DUE - timedelta(minutes=61)) == 0
    assert heads.run(DUE - timedelta(minutes=60)) == 1
    assert heads.run(DUE - timedelta(minutes=59)) == 0
    [row] = heads.alerts.rows
    draft = row.draft
    assert (draft.type, draft.summary) == (AlertType.RELEASE_HEADS_UP, "CPI in 60 minutes")
    assert draft.dedupe_key == f"release:cpi:{DUE.isoformat()}"
    assert (draft.link, draft.feeds, draft.event_id) == (f"{WEB}/chart", (), None)
    heads.releases.save_read(CPI, [Release(DUE + timedelta(minutes=30), CPI)], NOW)
    assert heads.run(DUE - timedelta(minutes=30)) == 1


def test_the_members_own_lead_and_not_after_the_release() -> None:
    heads = Heads(release_heads_up_minutes=1440)
    assert heads.run(DUE) == 0
    assert heads.run(DUE - timedelta(hours=2)) == 1


def test_none_in_quiet_hours_and_sent_when_they_end() -> None:
    # 12:00 to 13:45 UTC is quiet; the release is at 14:00.
    heads = Heads(quiet_hours=["12:00", "13:45"])
    assert heads.run(DUE - timedelta(minutes=60)) == 0
    assert heads.run(DUE - timedelta(minutes=15)) == 1
    assert heads.alerts.rows[0].draft.summary == "CPI in 15 minutes"
    assert Heads(quiet_hours=["12:00", "15:00"]).run(DUE) == 0


def test_one_members_database_error_does_not_stop_the_next(
    caplog: pytest.LogCaptureFixture,
) -> None:
    heads = Heads()
    heads.member(ADMIN_ID, release_heads_up=True)
    commit = heads.alerts.commit_release_alerts
    failed: list[UUID] = []

    def once(drafts: Sequence[AlertDraft], now: datetime) -> int:
        if not failed:
            failed.append(drafts[0].user_id)
            raise errors.CheckViolation("Failing row contains (CPI in 60 minutes)")
        return commit(drafts, now)

    heads.alerts.commit_release_alerts = once  # type: ignore[method-assign]
    caplog.set_level(logging.DEBUG)
    assert heads.run(DUE - timedelta(minutes=60)) == 1
    assert "failed: CheckViolation" in caplog.text
    assert "CPI in 60" not in caplog.text


def test_the_heads_up_job_needs_a_token() -> None:
    store, sites = MemoryReleaseStore(), Sites()
    env = Env(_env_file=None, telegram_bot_token="123:abc")
    scheduler = BackgroundScheduler(timezone="UTC")
    release_jobs.add_release_jobs(
        scheduler,
        env,
        clock=Clock(),
        store=store,
        client=sites.client,
        alerts=MemoryAlertStore(),
    )
    job = next(j for j in scheduler.get_jobs() if j.id == "release_heads_up")
    assert "second='40'" in str(job.trigger)
    job.func()
