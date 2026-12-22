"""Stopping the backtest service leaves none of its processes behind."""

from __future__ import annotations

import contextlib
import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).parents[1]


def alive(group: int) -> list[int]:
    """The processes of the group that have not ended."""
    found = []
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            state, _, pgrp = stat.read_text().rsplit(")", 1)[1].split()[:3]
        except OSError:  # it ended while we looked
            continue
        if int(pgrp) == group and state != "Z":
            found.append(int(stat.parent.name))
    return found


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="needs /proc")
@pytest.mark.parametrize("how", [signal.SIGTERM, signal.SIGKILL])
def test_a_stopped_service_takes_its_workers_with_it(how: signal.Signals) -> None:
    # Its own process group: everything it starts is in it, and can be found and ended.
    service = subprocess.Popen(
        [sys.executable, "-m", "tests.backtest_stopped_service"],
        cwd=BACKEND,
        stdout=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        assert service.stdout is not None
        assert select.select([service.stdout], [], [], 60)[0], "the year never started"
        assert service.stdout.readline() == b"busy\n"
        assert len(alive(service.pid)) >= 3  # the service, a busy worker and an idle one
        service.send_signal(how)
        # SIGTERM is handled (a container's first process would otherwise ignore it).
        code = service.wait(timeout=20)
        assert code == (128 + how if how is signal.SIGTERM else -how)
        deadline = time.monotonic() + 20
        while alive(service.pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert alive(service.pid) == []
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(service.pid, signal.SIGKILL)
        service.wait(timeout=10)
