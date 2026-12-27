"""The market cap is never a signal (#142): only its own route and job read it. No alert, count,
plan, back-test, copilot tool or brief does."""

from __future__ import annotations

import re
from pathlib import Path

import swellchart

# What may name the package or its tables: itself, its route and job, and where those are wired.
OWN = re.compile(
    r"market_cap/.*|api/market_cap\.py|api/app\.py|worker/market_cap_jobs\.py|worker/__main__\.py"
    r"|data_cli\.py"  # the history loader
)
NAMES = re.compile(
    r"swellchart\.market_cap|swellchart\.api\.market_cap|swellchart\.worker\.market_cap"
    r"|import .*\bmarket_cap\b|market_cap_sample|market_cap_source|/market-cap"
)


def test_no_analysis_code_reads_the_market_cap() -> None:
    root = Path(swellchart.__file__).parent
    found = [
        name
        for path in root.rglob("*.py")
        if not OWN.fullmatch(name := path.relative_to(root).as_posix())
        # domain.py names the columns its enums mirror.
        and name != "domain.py"
        and NAMES.search(path.read_text())
    ]
    assert found == []
