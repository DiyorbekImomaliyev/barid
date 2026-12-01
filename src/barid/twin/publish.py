"""Publish a window of the twin's readings as a live stream, at a chosen speed.

The twin's series (``stores/timeseries/<store>/``) are cut to a window and sent one reading per
message, in event-time order, as ``queries/contract/reading.schema.json`` states them. Pacing
follows event time: at speed 3600 an hour of readings goes out each second; speed 0 sends as
fast as the sink takes them. Where the messages go is the sink's business (a broker, a replay
file; :mod:`barid.ingest`), so the twin knows nothing of MQTT.

A *scene* is a window with a fault planted on top of the twin's readings, the way the twin's
scenarios plant faults in its simulation. :data:`LECTURE_HALL_NIGHT` is the demo's: the twin as
published on 31 December 2025 carries on into the first Friday of 2026, and at 01:00 the
Lecture Hall's first air unit starts and cools its empty auditoria until dawn. Every value in
it is simulated.
"""

from __future__ import annotations

import datetime as dt
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import pandas as pd

__all__ = [
    "LECTURE_HALL_NIGHT",
    "SCENES",
    "Plant",
    "Published",
    "Scene",
    "payloads",
    "publish",
    "window_readings",
]

_QATAR = ZoneInfo("Asia/Qatar")


class Sink(Protocol):
    def send(self, payload: Mapping[str, Any]) -> None: ...


@dataclass(frozen=True, slots=True)
class Plant:
    """One stream's planted value over the scene's planted hours."""

    stream: str
    value: float


@dataclass(frozen=True, slots=True)
class Scene:
    id: str
    title: str
    store: str
    """The twin whose series are published (``stores/timeseries/<store>/``)."""
    site: str
    start: dt.datetime
    end: dt.datetime
    """The window published, end excluded."""
    planted_from: dt.datetime
    planted_until: dt.datetime
    plants: tuple[Plant, ...]
    live_store: str
    """The store the live twin runs on: the twin as it stood when the window starts."""
    note: str = ""
    expect: tuple[str, ...] = field(default=())
    """The findings the scene should raise (``rule:equipment:first seen``)."""


def _local(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=_QATAR)


LECTURE_HALL_NIGHT = Scene(
    id="lecture-hall-night",
    title="LH-AHU-1 cools the empty auditoria through the first Friday night of 2026",
    store="qa-doh-campus",
    site="QA-DOH",
    start=_local("2026-01-01T00:00"),
    end=_local("2026-01-02T08:00"),
    planted_from=_local("2026-01-02T01:00"),
    planted_until=_local("2026-01-02T06:00"),
    plants=(
        Plant("LH-AHU-1.FAN_STATUS", 1.0),
        Plant("LH-AHU-1.CHW_VLV", 7.2),
        Plant("LH-AHU-1.SAT", 14.4),
        Plant("LH-AHU-1-M-CHW", 32.0),
    ),
    live_store="qa-doh-campus-2025",
    note=(
        "The campus twin, as published on 2025-12-31, carries on from 1 January 2026. From 01:00 on "
        "Friday 2 January, a closed day, LH-AHU-1 runs as at its 06:00 start-up before the hall "
        "fills (its median December 2025 06:00 hour: valve 7.2 %, supply air 14.4 degC, "
        "32 kWh_th an hour) until 06:00. Simulated, planted on the twin's own readings."
    ),
    expect=("ahu_cooling_on_weekend:LH-AHU-1:20260102T0100",),
)

SCENES: dict[str, Scene] = {scene.id: scene for scene in (LECTURE_HALL_NIGHT,)}


def window_readings(
    series: Path,
    start: dt.datetime,
    end: dt.datetime,
    *,
    streams: Sequence[str] | None = None,
    scene: Scene | None = None,
) -> pd.DataFrame:
    """The readings in ``[start, end)`` in publication order (time, then stream), scene planted."""
    lo, hi = pd.Timestamp(start), pd.Timestamp(end)
    parts = [
        pd.read_parquet(
            path,
            columns=["timestamp", "stream_id", "value"],
            filters=[("timestamp", ">=", lo), ("timestamp", "<", hi)],
        )
        for path in sorted(series.glob("*.parquet"))
    ]
    if not parts:
        msg = f"no Parquet series under {series}"
        raise FileNotFoundError(msg)
    frame = pd.concat(parts, ignore_index=True)
    frame["stream_id"] = frame["stream_id"].astype(str)
    frame["value"] = frame["value"].astype(float)
    if streams is not None:
        frame = frame.loc[frame["stream_id"].isin(list(streams))].reset_index(drop=True)
    if scene is not None:
        frame = _plant(frame, scene)
    return frame.sort_values(["timestamp", "stream_id"], kind="stable").reset_index(drop=True)


def _plant(frame: pd.DataFrame, scene: Scene) -> pd.DataFrame:
    stamps = pd.DatetimeIndex(frame["timestamp"])
    planted = (stamps >= pd.Timestamp(scene.planted_from)) & (stamps < pd.Timestamp(scene.planted_until))
    out = frame.copy()
    for plant in scene.plants:
        rows = planted & (out["stream_id"] == plant.stream).to_numpy()
        if not rows.any():
            msg = f"scene {scene.id}: no reading of {plant.stream} in its planted hours"
            raise ValueError(msg)
        out.loc[rows, "value"] = plant.value
    return out


def payloads(frame: pd.DataFrame, site: str, *, first_seq: int = 0) -> Iterator[dict[str, Any]]:
    """One message payload per reading, numbered from ``first_seq``."""
    for seq, (stamp, stream, value) in enumerate(
        zip(frame["timestamp"], frame["stream_id"], frame["value"], strict=True), start=first_seq
    ):
        yield {
            "v": 1,
            "site": site,
            "stream": str(stream),
            "ts": pd.Timestamp(stamp).isoformat(),
            "value": float(value),
            "seq": seq,
        }


@dataclass(frozen=True, slots=True)
class Published:
    messages: int
    first: str | None
    last: str | None
    wall_s: float


def publish(
    messages: Iterable[Mapping[str, Any]],
    sink: Sink,
    *,
    speed: float = 0.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Published:
    """Send ``messages`` to ``sink``, each when its event time comes round at ``speed``."""
    started = clock()
    origin: dt.datetime | None = None
    count, first, last = 0, None, None
    for payload in messages:
        at = dt.datetime.fromisoformat(str(payload["ts"]))
        origin = origin or at
        if speed > 0:
            wait = started + (at - origin).total_seconds() / speed - clock()
            if wait > 0:
                sleep(wait)
        sink.send(payload)
        count += 1
        first = first or str(payload["ts"])
        last = str(payload["ts"])
    return Published(count, first, last, round(clock() - started, 3))
