"""The copilot never reads the news (#140): headlines are other people's text. Only the daily
brief has them, and keeps them away from the model."""

from __future__ import annotations

from pathlib import Path

import swellchart.copilot


def test_no_copilot_tool_reads_the_news() -> None:
    root = Path(swellchart.copilot.__file__).parent
    found = [
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if path.parent.name != "brief"
        and any(
            named in path.read_text()
            for named in (
                "swellchart.news",
                "swellchart.api.news",
                "api import news",
                "swellchart import news",
                "news_headline",
                "news_source",
            )
        )
    ]
    assert found == []
