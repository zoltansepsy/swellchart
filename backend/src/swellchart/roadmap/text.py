"""A road map in words: zones, the tray's summary and the event payload."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from swellchart.alerts.messages import price_text, stage_heading, zone_text
from swellchart.roadmap.model import Stage, Transition


def summary(name: str, stages: Sequence[Stage], tick: float, t: Transition) -> str:
    number, stage = t.stage + 1, stages[t.stage]
    if t.kind == "entered":
        said = f"stage {number} reached, {zone_text(stage.low, stage.high, tick)}"
    elif t.kind == "stage_done":
        after = stages[number]
        heading = stage_heading(after.direction.value, after.low, after.high, tick)
        said = f"stage {number} done, now stage {number + 1}, {heading}"
    elif t.kind == "completed":
        said = "all stages done"
    else:
        assert t.crossed is not None  # noqa: S101
        way = "above" if t.crossed.side == "above" else "below"
        said = f"cancelled, price went {way} {price_text(t.crossed.price, tick)}"
    return f"{name}: {said}"


def _zone(stage: Stage) -> dict[str, Any]:
    return {"direction": stage.direction.value, "low": stage.low, "high": stage.high}


def payload(
    road_map_id: int,
    name: str,
    stages: Sequence[Stage],
    instrument: str,
    tick: float,
    t: Transition,
) -> dict[str, Any]:
    """The `road_map` event's payload. It holds all an alert needs, so nothing is looked up."""
    follows = t.kind == "stage_done" and t.stage + 1 < len(stages)
    return {
        "kind": t.kind,
        "road_map_id": road_map_id,
        "name": name,
        "instrument": instrument,
        "stage": t.stage + 1,
        "stages": len(stages),
        **_zone(stages[t.stage]),
        "price": t.price,
        "at": t.at.isoformat(),
        "visit": t.visit,
        "extreme": t.extreme,
        "level": t.level,
        "own": t.crossed is not None and t.crossed.own,
        "next": _zone(stages[t.stage + 1]) if follows else None,
        "summary": summary(name, stages, tick, t),
    }


def changed(road_map_id: int) -> dict[str, Any]:
    """The payload that only says to ask the API again."""
    return {"kind": "changed", "road_map_id": road_map_id}
