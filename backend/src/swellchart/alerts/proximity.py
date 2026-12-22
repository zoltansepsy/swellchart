"""Gap proximity alerts for open BTC primary gaps (spec: Alerts): fire within the near distance,
re-arm beyond the re-arm distance. State is per user and gap."""

from __future__ import annotations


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
