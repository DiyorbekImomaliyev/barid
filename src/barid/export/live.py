"""``live-run.json``: a recorded run of the live twin, which the Live screen plays when none is served.

The export replays the scene a store's twin publishes (:data:`barid.twin.publish.SCENES`; for the
campus, LH-AHU-1 cooling the empty Lecture Hall through the first Friday night of 2026) through a
fresh live twin, as ``barid live demo`` does: the scene's readings are written to a replay file,
the live twin starts from a copy of the scene's store in a scratch folder, and it ingests, commits,
derives and posts cards until the replay ends. After every commit the recording keeps what the
Live screen polls (the ``web_live_state`` columns) and the cards that commit posted; at the end it
keeps each posted card as ``agent_inbox`` returns it, so the screen draws it as any card.

A recording is reproducible byte for byte: the replay is unpaced and flushed once per ``STEP`` of
event time, so every run commits the same states in the same order, and nothing from the wall clock
is kept (the screen stamps a frame when it plays it, so its commit lag is the player's, never a
measurement). Floats are kept to six significant figures, so a platform's last-digit rounding
cannot change a byte. Simulated: the scene plants a fault on the twin's own readings.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import relate

from barid.catalog import Catalog
from barid.ingest.derive import live_state
from barid.ingest.replay import ReplayFeed, ReplayWriter
from barid.live.service import LiveOptions, LiveRun
from barid.live.workspace import Workspace
from barid.schema import Label
from barid.twin.publish import SCENES, Scene, payloads, publish, window_readings

__all__ = ["FILENAME", "FORMAT", "NO_RUN", "STEP", "live_entry", "live_recording", "scene_for"]

FILENAME = "live-run.json"
FORMAT = "barid-live-run/1"
"""Bumped when the Live screen must read the recording differently."""
STEP = dt.timedelta(hours=6)
"""Event time per flush: a dozen commits to watch, few enough derives to keep the export quick."""

_STATE = (
    "watermark",
    "clock",
    "derived_to",
    "readings",
    "duplicates",
    "rejects",
    "late",
    "revisions",
    "commands",
    "commands_refused",
    "last_command",
)
"""The ``web_live_state`` columns a frame keeps: all but the ids, the source and the wall clock."""

_CARDS = f"MATCH (c:`{Label.INBOX_ITEM}`) RETURN c.id AS id ORDER BY id LIMIT 100000"
_SITE_NAME = f"MATCH (s:`{Label.SITE}` {{id: $site}}) RETURN s.name AS name LIMIT 1"
NO_RUN = "This site's twin publishes no live scene, so its bundle holds no recorded run of the live twin."
"""What a site bundle's manifest says when it has no ``live-run.json`` (the Live screen says it too)."""
_INBOX = "agent_inbox"


def scene_for(store_id: str) -> Scene | None:
    """The scene whose twin is the store ``store_id`` (``stores/<id>.rl``), if any."""
    return next((scene for scene in SCENES.values() if scene.store == store_id), None)


def _tidy(value: Any) -> Any:
    """Floats to six significant figures, recursively; everything else as it is."""
    if isinstance(value, float):
        return float(f"{value:.6g}")
    if isinstance(value, dict):
        return {str(k): _tidy(v) for k, v in value.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    if isinstance(value, list | tuple):
        return [_tidy(v) for v in value]  # pyright: ignore[reportUnknownVariableType]
    return value


def _card_ids(db: relate.Connection) -> set[str]:
    return {str(row["id"]) for row in db.execute(_CARDS).fetchall()}


class _Recorder:
    """Called by the live twin for the time of each commit; keeps the state the commit before it left.

    The live twin asks for ``committed_at`` once per commit, inside the commit's transaction and
    before it rewrites ``LiveState``, so the state read there is the previous commit's.
    """

    def __init__(self) -> None:
        self.run: LiveRun | None = None
        self.frames: list[dict[str, Any]] = []
        self._seen: set[str] | None = None
        self._commits = 0

    def keep(self) -> None:
        run = self.run
        if run is None:
            return
        state = live_state(run.db, run.site)
        if state is None:
            return
        cards = _card_ids(run.db)
        posted = sorted(cards - self._seen) if self._seen is not None else []
        self._seen = cards
        self.frames.append({**{key: state[key] for key in _STATE}, "posted": posted})

    def now(self) -> dt.datetime:
        self.keep()
        self._commits += 1
        # Any instant serves: the recording keeps no wall clock.
        return dt.datetime(2000, 1, 1, tzinfo=dt.UTC) + dt.timedelta(seconds=self._commits)


def _replay(scene: Scene, stores: Path, folder: Path) -> tuple[Path, int]:
    replay = folder / f"{scene.id}.jsonl"
    frame = window_readings(stores / "timeseries" / scene.store, scene.start, scene.end, scene=scene)
    header = {"scene": scene.id, "title": scene.title, "store": scene.store, "simulated": True}
    writer = ReplayWriter(replay, header)
    try:
        published = publish(payloads(frame, scene.site), writer)
    finally:
        writer.close()
    return replay, published.messages


def live_entry(recording: bytes | None) -> dict[str, Any]:
    """What a site bundle's manifest says of its live run: the file, the site and the scene it
    plays, or that there is none and why."""
    if recording is None:
        return {"file": None, "site": None, "scene": None, "reason": NO_RUN}
    run = json.loads(recording)
    return {"file": FILENAME, "site": run["site"]["id"], "scene": run["scene"]["id"], "reason": None}


def live_recording(scene: Scene, stores: Path, queries: Path, *, step: dt.timedelta = STEP) -> bytes:
    """Replay ``scene`` through a fresh live twin on a copy of its store and return the recording.

    ``stores`` holds the committed stores and their series (``stores/``), which are only read;
    the live twin works in a scratch folder that is removed afterwards.
    """
    inbox = Catalog.load(queries).get(_INBOX).statement
    with tempfile.TemporaryDirectory(prefix="barid-live-run-") as tmp:
        folder = Path(tmp)
        replay, messages = _replay(scene, stores, folder)
        hours = (scene.end - scene.start) / dt.timedelta(hours=1)
        per_flush = max(1, math.ceil(messages * (step / dt.timedelta(hours=1)) / hours))
        space = Workspace.create(folder / "twin", scene.live_store, stores=stores, fresh=True)
        recorder = _Recorder()
        options = LiveOptions(flush_messages=per_flush, flush_seconds=0.0, poll_seconds=0.0)
        now: Callable[[], dt.datetime] = recorder.now
        run = LiveRun(space, ReplayFeed(replay, speed=0.0), options=options, now=now)
        recorder.run = run
        try:
            summary = run.run()
            recorder.keep()
            posted = {card.card for card in summary.cards}
            rows = run.db.execute(inbox, {"building": None, "limit": 5000}).fetchall()
            cards: list[dict[str, Any]] = [dict(row) for row in rows if row["id"] in posted]
            site = run.site
            named = run.db.execute(_SITE_NAME, {"site": site}).fetchall()
        finally:
            run.close()
    recording = {
        "format": FORMAT,
        "kind": "recorded run of the live twin",
        "simulated": True,
        # Whose run this is, so a screen never plays it under another site's name.
        "site": {"id": site, "name": named[0]["name"] if named else None, "bundle": scene.store},
        "scene": {
            "id": scene.id,
            "title": scene.title,
            "note": scene.note,
            "site": site,
            "store": scene.live_store,
            "from": scene.start.isoformat(),
            "to": scene.end.isoformat(),
            "expect": [f"C-{finding}" for finding in scene.expect],
        },
        "source": f"replay {replay.name}",
        "messages": messages,
        "step_hours": step / dt.timedelta(hours=1),
        "frames": recorder.frames,
        "cards": sorted(cards, key=lambda card: str(card["id"])),
    }
    text = json.dumps(_tidy(recording), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return (text + "\n").encode()
