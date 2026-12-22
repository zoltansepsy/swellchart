"""When a fit may be put in force, how it is undone and when it no longer matches (spec: Users and
access: calibration is shared, admins apply it). Pure."""

from __future__ import annotations

from typing import Any

from swellchart.settings import AnalysisSettings


def analysis_context(settings: AnalysisSettings) -> dict[str, Any]:
    """Everything shared that decides which counts exist and what they are scored on."""
    data = settings.model_dump(mode="json")
    gaps = data["gaps"]
    return {
        "waves": data["waves"],
        "swings": data["swings"],
        "lookback": data["data"]["analysis_lookback_bars"],
        "timeframes": data["data"]["timeframes"],
        # The gap settings that decide which gaps a count can be confirmed by.
        "gaps": {
            name: gaps[name]
            for name in (
                "min_session_gap_pct",
                "min_maintenance_gap_pct",
                "min_fvg_atr_multiple",
                "fvg_timeframes",
                "fvg_max_age_bars",
            )
        },
    }
