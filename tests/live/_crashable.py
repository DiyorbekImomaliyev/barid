"""A live run in a process of its own, for ``test_crash`` to kill: ``python _crashable.py WORK REPLAY SPEED``.

It resumes where the durable segments of earlier runs on the replay stop, prints ``ready`` once the
store is open, and replays at SPEED event seconds per second to the end unless it is killed first.
"""

from __future__ import annotations

import sys
from pathlib import Path

from _twin import FAST, TZ

from barid.ingest.replay import ReplayFeed
from barid.ingest.segments import Segments
from barid.live.service import LiveRun
from barid.live.workspace import Workspace


def main(work: Path, replay: Path, speed: float) -> None:
    space = Workspace.open(work)
    after = Segments(space.segments, tz=TZ).position(f"replay {replay.name}")
    live = LiveRun(space, ReplayFeed(replay, speed=speed, after=after), options=FAST)
    print("ready", flush=True)
    try:
        live.run()
    finally:
        live.close()
    print("done", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3]))
