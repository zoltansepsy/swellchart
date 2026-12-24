"""A member's account as the app uses it now (M9·2, #36): the figures in force and the open
positions. One per request or worker round."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from swellchart.account.figures import Figures, figures
from swellchart.account.model import StoredConnection, StoredPosition
from swellchart.account.store import AccountReader
from swellchart.settings import RiskSettings


@dataclass(frozen=True, slots=True)
class LiveAccount:
    figures: Figures
    connection: StoredConnection | None
    positions: tuple[StoredPosition, ...]
    now: datetime


def read_live(
    reader: AccountReader,
    user_id: UUID,
    risk: RiskSettings,
    overrides: Mapping[str, Any],
    now: datetime,
) -> LiveAccount:
    """The positions are read only when something is connected."""
    connection = reader.connection(user_id)
    positions = () if connection is None else tuple(reader.positions(user_id))
    return LiveAccount(figures(risk, overrides, connection, now), connection, positions, now)
