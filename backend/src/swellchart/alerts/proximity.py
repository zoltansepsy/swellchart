"""Gap proximity alerts for open BTC primary gaps (spec: Alerts): fire within the near distance,
re-arm beyond the re-arm distance. State is per user and gap."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from swellchart.alerts import messages
from swellchart.alerts.model import Fire, Rearm
from swellchart.alerts.rules import make_draft, wants, with_releases
from swellchart.alerts.store import AlertStore
from swellchart.data.frame import Instrument
from swellchart.data.health import FeedRow, delay_text
from swellchart.domain import (
    AlertType,
    FeedState,
    GapKind,
    GapSource,
    GapStatus,
    GapTier,
    InstrumentKind,
)
from swellchart.gaps.ledger import PriceNow
from swellchart.gaps.read_store import GapFilter, GapReader, GapRow
from swellchart.releases.model import Release

log = logging.getLogger(__name__)

MAX_GAPS = 500
_LABELS = {GapKind.CME_SESSION: "session", GapKind.MAINTENANCE: "maintenance"}


def gap_distance(fill_target: float, price: float) -> float:
    """|distance_pct| as the gap ledger shows it: |fill_target - price| / price."""
    return abs(fill_target - price) / price


def proximity_step(fired: bool, distance: float, near: float, rearm: float) -> tuple[bool, bool]:
    """(fired after this check, alert now). Fires when armed and distance <= near; re-arms when
    fired and distance >= max(rearm, near) and distance > near."""
    if not fired:
        near_now = distance <= near
        return near_now, near_now
    if distance >= max(rearm, near) and distance > near:
        return False, False
    return True, False


@dataclass(frozen=True, slots=True)
class ProximityReport:
    checked: int = 0  # (user, gap) pairs
    fired: int = 0
    rearmed: int = 0
    skipped_stale: int = 0  # instruments


class GapProximityJob:
    def __init__(
        self,
        store: AlertStore,
        gaps: GapReader,
        instruments: Callable[[], list[Instrument]],
        feeds: Callable[[], dict[int, FeedRow]],
        price: Callable[[int], PriceNow | None],
        *,
        web_url: str | None,
        # Never raises (`releases.job.releases_now`).
        releases: Callable[[datetime], Sequence[Release]] = lambda now: (),
    ) -> None:
        self._store = store
        self._gaps = gaps
        self._instruments = instruments
        self._feeds = feeds
        self._price = price
        self._web_url = web_url
        self._releases = releases

    def run(self, now: datetime) -> ProximityReport:
        btc = [
            i
            for i in self._instruments()
            if i.symbol == "BTC" and i.kind is InstrumentKind.CONTINUOUS and i.watched
        ]
        totals = [0, 0, 0, 0]
        if not btc:
            return ProximityReport()
        feeds = self._feeds()
        for instrument in btc:
            feed = feeds.get(instrument.id)
            if feed is None or feed.status is FeedState.STALE:
                totals[3] += 1
                continue
            checked, fired, rearmed = self._check(instrument, now, delay_text(feed.source_delay))
            totals[0] += checked
            totals[1] += fired
            totals[2] += rearmed
        return ProximityReport(*totals)

    def _open_gaps(self, instrument: Instrument) -> list[GapRow]:
        page = self._gaps.list_gaps(
            GapFilter(
                instrument_ids=(instrument.id,),
                kinds=(GapKind.CME_SESSION, GapKind.MAINTENANCE),
                tiers=(GapTier.PRIMARY,),
                statuses=(GapStatus.OPEN, GapStatus.PARTIAL),
                hidden="all",
                source=GapSource.COMPUTED,
            ),
            limit=MAX_GAPS,
            offset=0,
        )
        return [g for g in page.rows if g.filled_at is None]

    def _check(
        self, instrument: Instrument, now: datetime, delay: str | None
    ) -> tuple[int, int, int]:
        price = self._price(instrument.id)
        if price is None or price.price <= 0:
            return 0, 0, 0
        gaps = self._open_gaps(instrument)
        followers = self._store.followers([instrument.id]).get(instrument.id, frozenset())
        recipients = self._store.recipients(followers) if followers and gaps else {}
        releases = self._releases(now) if recipients else ()
        fired = self._store.proximity_fired([g.id for g in gaps])
        changes: list[Fire | Rearm] = []
        drafts = []
        checked = rearmed = 0
        # Re-arm every fired pair, also of a member who is told nothing now (unlinked, alert
        # switched off): the price moving away must not depend on that.
        by_id = {g.id: g for g in gaps}
        for (user_id, gap_id), user_settings in list(fired.items()):
            distance = gap_distance(by_id[gap_id].fill_target, price.price)
            state, _ = proximity_step(
                True,
                distance,
                user_settings.gap_proximity_pct,
                user_settings.gap_proximity_rearm_pct,
            )
            if not state:
                changes.append(Rearm(user_id, gap_id))
                del fired[(user_id, gap_id)]
                rearmed += 1
        for _, r in sorted(recipients.items()):
            s = r.settings
            if s is None or not wants(s, AlertType.GAP_PROXIMITY):
                continue
            for gap in gaps:
                checked += 1
                distance = gap_distance(gap.fill_target, price.price)
                was = (r.user_id, gap.id) in fired
                _, alert = proximity_step(
                    was, distance, s.gap_proximity_pct, s.gap_proximity_rearm_pct
                )
                if not alert:
                    continue
                changes.append(Fire(r.user_id, gap.id, distance))
                text = messages.gap_proximity(
                    instrument,
                    price=price.price,
                    distance=distance,
                    kind_label=_LABELS[gap.kind],
                    formed_at=gap.formed_at,
                    fill_target=gap.fill_target,
                    contract_symbol=gap.contract_symbol,
                    at=messages.stamp(price.at, ZoneInfo(s.timezone), now),
                    delay=delay,
                )
                text = with_releases(
                    text, AlertType.GAP_PROXIMITY, releases, now, ZoneInfo(s.timezone)
                )
                link = messages.screen_link(self._web_url, "/gaps", gap=str(gap.id))
                drafts.append(
                    make_draft(
                        r,
                        now,
                        type=AlertType.GAP_PROXIMITY,
                        dedupe_key=f"gap_near:{gap.id}",
                        summary=text.summary,
                        message=messages.with_link(text.body, link),
                        link=link,
                        ref_id=str(gap.id),
                        event_id=None,
                        feeds=(instrument.id,),
                    )
                )
        result = self._store.commit_proximity(
            changes, drafts, [g.id for g in gaps], instrument.id, now
        )
        if result.alerts:
            log.info("gap proximity: %s alerts for %s", result.alerts, instrument.key)
        return checked, result.alerts, rearmed
