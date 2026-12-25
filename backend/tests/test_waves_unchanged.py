"""Settings added for a new behaviour are off by default, and off means unchanged: this replays the
waves step and compares everything it wrote with a digest taken before the first of them (#104).

The digest is not to be regenerated to make a change pass: a difference means that the default
output changed, which needs its own decision and an engine version bump.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from tests.scenario_fakes import WaveRig
from tests.test_waves_step import make_rows

GOLDEN = Path(__file__).parent / "golden" / "engine" / "off.json"
CLOSES = 60


def _plain(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        # The engine version is left out: bumping it is not a change of output.
        return {str(k): _plain(v) for k, v in value.items() if k != "engine_version"}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def written(seed: int) -> dict[str, Any]:
    rows = make_rows(seed)
    rig = WaveRig(rows, clock=lambda: 0.0)
    for i in range(len(rows) - CLOSES, len(rows)):
        rig.run(i)
    store = rig.scenarios
    content = {
        "snapshots": [_plain(s.to_row()) for _, s in sorted(store.snapshots.items())],
        "events": [
            _plain({"id": e.scenario_id, "ts": e.ts, "type": e.type.value, "payload": e.payload})
            for e in store.event_rows
        ],
        "feed": [_plain({"id": f.ref_id, "payload": f.payload}) for f in store.feed],
    }
    text = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return {
        **{k: len(v) for k, v in content.items()},
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


@pytest.mark.parametrize("seed", [0, 1])
def test_the_default_output_is_unchanged(seed: int) -> None:
    assert written(seed) == json.loads(GOLDEN.read_text())[str(seed)]
