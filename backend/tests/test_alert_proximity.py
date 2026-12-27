"""Gap proximity: fire within 1%, re-arm beyond 2% (acceptance)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

from swellchart.alerts.proximity import GapProximityJob, gap_distance, proximity_step
from swellchart.data.health import FeedRow
from swellchart.domain import (
    AlertReason,
    AlertStatus,
    FeedState,
    GapKind,
    GapStatus,
    GapTier,
    ReleaseEvent,
)
from swellchart.gaps.ledger import PriceNow
from swellchart.gaps.read_store import GapRow
from swellchart.releases.model import Release
from tests.alert_fakes import NOW, WEB, MemoryAlertStore
from tests.conftest import ADMIN_ID, TRADER_ID
from tests.data_fakes import CME_BTC, CME_ES, INSTRUMENTS
from tests.gap_read_fakes import MemoryGapReader, gap_row


def test_distance() -> None:
    assert gap_distance(99.0, 100.0) == pytest.approx(0.01)
    assert gap_distance(101.0, 100.0) == pytest.approx(0.01)


def test_the_step_fires_and_rearms() -> None:
    state = False
    seen = []
    for d in (0.012, 0.010, 0.005, 0.015, 0.020, 0.009):
        state, alert = proximity_step(state, d, 0.01, 0.02)
        seen.append((state, alert))
    assert seen == [
        (False, False),
        (True, True),
        (True, False),
        (True, False),
        (False, False),
        (True, True),
    ]


def test_a_rearm_distance_below_near_counts_as_near() -> None:
    assert proximity_step(True, 0.01, 0.01, 0.005) == (True, False)
    assert proximity_step(True, 0.0101, 0.01, 0.005) == (False, False)


def gap(gap_id: int = 1, **changes: Any) -> GapRow:
    values: dict[str, Any] = {
        "instrument_id": CME_BTC.id,
        "formed_at": NOW - timedelta(days=8),
        "zone_low": 95_665.0,
        "zone_high": 96_000.0,
        "fill_target": 95_665.0,
    }
    return gap_row(gap_id, **{**values, **changes})


class World:
    def __init__(self) -> None:
        self.store = MemoryAlertStore()
        self.gaps = [gap()]
        self.price = 100_000.0
        self.feed: FeedState | None = FeedState.LIVE
        self.delay: timedelta | None = None
        self.releases: list[Release] = []
        self.instruments = list(INSTRUMENTS)
        for user in (TRADER_ID, ADMIN_ID):
            self.store.link(user)
        self.store.follows[CME_BTC.id] = {TRADER_ID}

    def feeds(self) -> dict[int, FeedRow]:
        if self.feed is None:
            return {}
        # A row for every market, so that only the job's own choice keeps one out.
        return {
            i.id: FeedRow(
                i.id, timedelta(minutes=15), NOW, NOW, self.feed, NOW, source_delay=self.delay
            )
            for i in self.instruments
        }

    def run(self, price: float, at: datetime = NOW) -> int:
        self.price = price
        job = GapProximityJob(
            self.store,
            MemoryGapReader(self.gaps),
            lambda: self.instruments,
            self.feeds,
            lambda instrument_id: PriceNow(self.price, at),
            web_url=WEB,
            releases=lambda now: self.releases,
        )
        return job.run(at).fired


def at_distance(d: float) -> float:
    return 95_665.0 / (1 - d)


def test_users_with_their_own_distances_fire_at_different_prices() -> None:
    w = World()
    w.store.follows[CME_BTC.id] = {TRADER_ID, ADMIN_ID}
    w.store.settings[ADMIN_ID] = {"alerts": {"gap_proximity_pct": 0.005}}
    assert w.run(at_distance(0.009)) == 1
    assert [r.draft.user_id for r in w.store.rows] == [TRADER_ID]
    assert w.run(at_distance(0.004)) == 1
    assert [r.draft.user_id for r in w.store.rows] == [TRADER_ID, ADMIN_ID]
    message = w.store.rows[0].draft.message
    assert "Near a CME gap · BTC · CME continuous" in message
    assert "0.9% from the open session gap of 2026-12-14" in message
    assert "(fill target 95,665, BTCZ6)." in message
    assert w.store.rows[0].draft.link == "http://app.test/gaps?gap=1"


def test_the_alert_says_that_a_release_is_close() -> None:
    w = World()
    w.releases = [Release(NOW + timedelta(minutes=40), ReleaseEvent.CPI)]
    assert w.run(at_distance(0.009)) == 1
    assert "CPI in 40 minutes (13:45 UTC): moves are larger" in w.store.rows[0].draft.message


def test_rearm_then_fire_again_and_dedupe() -> None:
    w = World()
    assert w.run(at_distance(0.009)) == 1
    assert w.run(at_distance(0.015)) == 0  # not yet re-armed
    assert w.run(at_distance(0.009)) == 0
    assert w.run(at_distance(0.025)) == 0  # re-arms
    soon = NOW + timedelta(minutes=10)
    assert w.run(at_distance(0.009), soon) == 1
    assert w.store.rows[-1].reason is AlertReason.DUPLICATE
    assert w.run(at_distance(0.025), soon) == 0
    assert w.run(at_distance(0.009), NOW + timedelta(minutes=45)) == 1
    assert w.store.rows[-1].status is AlertStatus.PENDING


@pytest.mark.parametrize("feed", [None, FeedState.STALE])
def test_a_stale_or_missing_feed_is_not_checked(feed: FeedState | None) -> None:
    w = World()
    w.feed = feed
    assert w.run(at_distance(0.001)) == 0
    assert w.store.fired == {}


def test_only_open_primary_btc_session_gaps_count() -> None:
    w = World()
    w.gaps = [
        gap(1, instrument_id=CME_ES.id),
        gap(2, tier=GapTier.MINOR),
        gap(3, kind=GapKind.FVG),
        gap(4, status=GapStatus.FILLED, filled_at=NOW),
    ]
    assert w.run(at_distance(0.001)) == 0


def test_a_filled_gap_forgets_its_state_and_the_switch_is_respected() -> None:
    w = World()
    assert w.run(at_distance(0.009)) == 1
    w.gaps = [gap(status=GapStatus.FILLED, filled_at=NOW)]
    assert w.run(at_distance(0.009)) == 0
    assert w.store.fired == {}
    off = World()
    off.store.settings[TRADER_ID] = {"alerts": {"gap_proximity": False}}
    assert off.run(at_distance(0.001)) == 0


def test_held_by_quiet_hours_still_disarms() -> None:
    w = World()
    w.store.settings[TRADER_ID] = {"alerts": {"quiet_hours": ["13:00", "14:00"]}}
    assert w.run(at_distance(0.009)) == 1
    assert w.store.rows[0].reason is AlertReason.QUIET_HOURS
    assert (TRADER_ID, 1) in w.store.fired


@pytest.mark.parametrize("how", ["unlinked", "switched off"])
def test_a_member_who_is_told_nothing_is_still_rearmed(how: str) -> None:
    w = World()
    assert w.run(at_distance(0.009)) == 1
    link = w.store.links[TRADER_ID]
    if how == "unlinked":
        del w.store.links[TRADER_ID]
    else:
        w.store.settings[TRADER_ID] = {"alerts": {"gap_proximity": False}}
    assert w.run(at_distance(0.10)) == 0
    assert w.store.fired == {}
    w.store.links[TRADER_ID] = link
    w.store.settings.pop(TRADER_ID, None)
    assert w.run(at_distance(0.009), NOW + timedelta(hours=1)) == 1


def test_a_late_feed_gives_the_prices_time_and_the_delay() -> None:
    w = World()
    w.delay = timedelta(hours=8)
    assert w.run(at_distance(0.009)) == 1
    message = w.store.rows[0].draft.message
    assert "at 13:05 UTC was 0.9% from the open session gap" in message
    assert "This data arrives about 8 h late." in message
    w = World()
    assert w.run(at_distance(0.009)) == 1
    message = w.store.rows[0].draft.message
    assert " is 0.9% from the open session gap" in message
    assert "late" not in message
