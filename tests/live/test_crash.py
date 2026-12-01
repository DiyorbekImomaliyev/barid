"""F9: ``kill -9`` at random points, twenty times over one night, then a run to the end.

Each kill can land anywhere: inside a segment write (a ``.tmp`` is left), between the segment and
the graph commit, inside a graph transaction, inside a derive. Every restart recovers from what is
durable, and the last run leaves exactly what one clean run leaves.
"""

from __future__ import annotations

import os
import random
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

from _twin import feed, fingerprint, write_replay

from barid.live.workspace import Workspace

CHILD = Path(__file__).with_name("_crashable.py")
KILLS = 20
SPEED = 7200.0
"""Two event hours a second: twenty kills, 0.6 s apart on average, land across the 32-hour night."""


def start(space: Workspace, replay: Path) -> subprocess.Popen[str]:
    child = subprocess.Popen(
        [sys.executable, str(CHILD), str(space.root), str(replay), str(SPEED)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env=os.environ | {"BARID_LOG_LEVEL": "error"},
    )
    assert child.stdout is not None
    assert child.stdout.readline().strip() == "ready", "the child opened the store"
    return child


def test_f9_twenty_kills_at_random_points_leave_the_fingerprint_of_one_clean_run(
    space: Workspace, tmp_path: Path, reference: dict[str, Any]
) -> None:
    rng = random.Random(9)  # noqa: S311
    replay = write_replay(tmp_path / "feed.jsonl", feed())
    killed = 0
    for _ in range(KILLS):
        child = start(space, replay)
        try:
            child.wait(timeout=rng.uniform(0.0, 1.2))
        except subprocess.TimeoutExpired:
            child.send_signal(signal.SIGKILL)
            killed += 1
        assert child.wait(timeout=30) in (0, -signal.SIGKILL)
    child = start(space, replay)
    assert child.wait(timeout=300) == 0
    assert child.stdout is not None and child.stdout.read().strip() == "done"
    assert killed >= KILLS // 2, "most runs died mid-night"
    assert not list(space.segments.glob("*.tmp")), "a half-written segment never survives a restart"
    assert fingerprint(space) == reference
