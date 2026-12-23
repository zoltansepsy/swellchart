"""A position's warnings from the session to the outbox (M9·1): one each time it is flagged."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import pytest

from swellchart.account.model import PositionFlag
from swellchart.account.stream import StreamError
from swellchart.alerts.rules import drafts_for_events
from swellchart.alerts.store import dedupe
from tests.bybit_fakes import POSITION
from tests.data_fakes import BYBIT
from tests.test_account_session import World
from tests.test_alert_rules import account_context, account_event


def outbox(flagged: list[tuple[PositionFlag, datetime]], opened_at: str | None) -> list[str]:
    """The keys that are not suppressed, as the engine would see the store's events."""
    sent: list[str] = []
    latest: dict[tuple[UUID, str], datetime] = {}
    for flag, at in flagged:
        if not flag.on:
            continue
        payload: dict[str, Any] = {
            "symbol": flag.symbol,
            "position_idx": flag.position_idx,
            "side": "long",
            "instrument_id": BYBIT.id,
            "opened_at": opened_at,
            "flagged_at": at.isoformat(),
            "mark": "43100",
            "liq": "43000",
        }
        drafts = drafts_for_events([account_event(flag.flag, **payload)], account_context())
        for draft, duplicate in dedupe(drafts, latest, at):
            if not duplicate:
                latest[(draft.user_id, draft.dedupe_key)] = at
                sent.append(draft.dedupe_key)
    return sent


@pytest.mark.parametrize(
    ("flag", "first", "between"),
    [
        ("no_stop", {"stopLoss": ""}, {"stopLoss": "41000"}),
        (
            "near_liquidation",
            {"markPrice": "43100", "liqPrice": "43000"},
            {"markPrice": "50000", "liqPrice": "43000"},
        ),
    ],
)
@pytest.mark.parametrize("open_time", [1703000000000, 0])
def test_a_warning_that_begins_again_is_sent_again(
    flag: str, first: dict[str, str], between: dict[str, str], open_time: int
) -> None:
    world = World()
    world.stream.refuse = [StreamError("connect")] * 100
    world.fake.pages["/v5/order/realtime"] = {"USDT": [[]]}

    def holding(changes: dict[str, str]) -> None:
        row = POSITION | {"openTime": open_time} | changes
        world.fake.pages["/v5/position/list"] = {"USDT": [[row]]}

    def rounds(n: int) -> None:
        for _ in range(n):
            world.next_full()
            world.step(1)

    holding(first)
    world.step(5)
    rounds(2)
    holding(between)
    rounds(1)
    holding(first)
    rounds(2)
    flagged = [(f, at) for f, at in world.store.flagged if f.flag == flag and f.on]
    assert len(flagged) == 2
    assert flagged[1][1] - flagged[0][1] < timedelta(minutes=30)  # inside the dedupe window
    opened_at = None if open_time == 0 else "2023-12-19T15:33:20+00:00"
    assert len(set(outbox(flagged, opened_at))) == 2
