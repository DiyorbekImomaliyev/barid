"""The live tests' twin: a tiny committed store, the feed that carries on from it, and fingerprints.

The store is one air unit (fan, chilled-water valve, supply air) serving one zone (its air
temperature) with a chilled-water meter, on a site whose weekend is Friday and Saturday. Its
committed series run Monday 5 to Wednesday 7 January 2026, hourly, with the unit off. The feed
carries on from Thursday 00:00 to Friday 08:00; from 01:00 to 06:00 on Friday the unit runs and
cools, so the weekend rule finds ``SCENE_FINDING`` and the inbox gets ``SCENE_CARD``.

A fingerprint is what a run leaves that must not depend on how the readings arrived: the durable
readings, the findings, data gaps, cards, decisions and notes, every stream's health, the
LiveState counts that describe the data (not duplicates, revisions or wall times), the ledger
as a set of events, and the notices: each card's, by channel and state, and the notices file
line by line (not what a notice says, which is the card as it stood when it was posted).
"""

from __future__ import annotations

import datetime as dt
import json
import math
import random
import shutil
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from barid.ingest.replay import ReplayFeed
from barid.ingest.wire import encode, reading_topic
from barid.live.service import LiveOptions, LiveRun, Summary
from barid.live.workspace import Workspace
from barid.schema import stamp_labels
from barid.store import open_store

TZ = "Asia/Qatar"
QATAR = ZoneInfo(TZ)
STORE = "tiny"
SITE = "S"
STREAMS = ("ccv", "fan", "m1", "sat", "zt")
HOUR = dt.timedelta(hours=1)


def local(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=QATAR)


COMMITTED = (local("2026-01-05T00:00"), local("2026-01-08T00:00"))
LIVE = (local("2026-01-08T00:00"), local("2026-01-09T08:00"))
PLANTED = (local("2026-01-09T01:00"), local("2026-01-09T06:00"))
SCENE_FINDING = "ahu_cooling_on_weekend:A1:20260109T0100"
SCENE_CARD = f"C-{SCENE_FINDING}"
FAST = LiveOptions(flush_messages=len(STREAMS), flush_seconds=0.0, poll_seconds=0.01)
"""One event hour per flush, so every hour closes a window as it would on a paced feed."""

GRAPH = """
CREATE (site:Site {id: 'S', name: 'Test campus', tz: 'Asia/Qatar', weekend_dows: [5, 6]}),
       (b:Building {id: 'B', name: 'Test hall'}), (f:Floor {id: 'F', level: 0}),
       (z:Zone {id: 'Z1', setpoint_c: 23.0}), (v:VAV {id: 'V1'}), (ahu:AHU {id: 'A1'}),
       (m:Meter {id: 'M1', stream_id: 'm1', kind: 'chilledwater', unit: 'kWh_th'})
CREATE (b)-[:LOCATED_AT]->(site), (b)-[:HAS_FLOOR]->(f), (f)-[:HAS_ZONE]->(z),
       (ahu)-[:FEEDS]->(v), (v)-[:SERVES]->(z), (m)-[:METERS]->(ahu)
WITH ahu, z
UNWIND [
  ['fan', 'Fan_On_Off_Status', 'Supply_Fan', 'on/off', ahu],
  ['ccv', 'Valve_Position_Command', 'Chilled_Water_Coil', '%', ahu],
  ['sat', 'Supply_Air_Temperature_Sensor', null, 'degC', ahu],
  ['zt', 'Zone_Air_Temperature_Sensor', null, 'degC', z]
] AS p
WITH p, p[4] AS owner
CREATE (:Point {id: 'P-' + p[0], stream_id: p[0], brick_class: p[1], part_class: p[2], unit: p[3]})
       -[:POINT_OF]->(owner)
"""


def value(stream: str, at: dt.datetime) -> float:
    """The twin's reading of ``stream`` at ``at``: off, except the planted Friday night."""
    on = PLANTED[0] <= at < PLANTED[1]
    return {
        "fan": 1.0 if on else 0.0,
        "ccv": 40.0 if on else 0.0,
        "sat": 14.0 if on else 22.0,
        "zt": 24.0 + 0.1 * (at.hour % 3),
        "m1": 30.0 if on else 0.0,
    }[stream]


def hours(start: dt.datetime, end: dt.datetime) -> list[dt.datetime]:
    out, at = [], start
    while at < end:
        out.append(at)
        at += HOUR
    return out


def build_committed(stores: Path) -> Path:
    """``stores/tiny`` (a folder store) and ``stores/timeseries/tiny``, as a build leaves them."""
    db = open_store(stores / STORE)
    try:
        db.execute(GRAPH).consume()
        stamp_labels(db)
    finally:
        db.close()
    stamps = hours(*COMMITTED)
    frame = pd.DataFrame(
        {
            "timestamp": pd.DatetimeIndex([t for t in stamps for _ in STREAMS]).tz_convert(TZ),
            "stream_id": [s for _ in stamps for s in STREAMS],
            "value": [value(s, t) for t in stamps for s in STREAMS],
        }
    )
    series = stores / "timeseries" / STORE
    series.mkdir(parents=True)
    frame.to_parquet(series / "series.parquet")
    return stores


def payload(stream: str, at: dt.datetime, seq: int = 0, **override: Any) -> dict[str, Any]:
    reading = override.pop("value") if "value" in override else value(stream, at)
    return {
        "v": 1,
        "site": SITE,
        "stream": stream,
        "ts": at.isoformat(),
        "value": reading,
        "seq": seq,
    } | override


def feed(
    start: dt.datetime = LIVE[0], end: dt.datetime = LIVE[1], *, streams: Sequence[str] = STREAMS
) -> list[dict[str, Any]]:
    """The live feed in publication order: time, then stream."""
    return [payload(s, t, i) for i, (t, s) in enumerate((t, s) for t in hours(start, end) for s in streams)]


def write_replay(path: Path, messages: Iterable[dict[str, Any] | tuple[str, bytes]]) -> Path:
    """A replay file of ``messages``: payload dicts, or (topic, raw bytes) for a malformed one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as out:
        out.write(json.dumps({"barid_replay": 1, "scene": "tests", "store": STORE}) + "\n")
        for message in messages:
            if isinstance(message, tuple):
                topic, raw = message
                out.write(json.dumps({"topic": topic, "raw": raw.decode("utf-8", errors="replace")}) + "\n")
            else:
                topic = reading_topic(str(message.get("site", SITE)), str(message.get("stream", "x")))
                out.write(json.dumps({"payload": message, "topic": topic}, sort_keys=True) + "\n")
    return path


def workspace(stores: Path, root: Path) -> Workspace:
    return Workspace.create(root, STORE, stores=stores, fresh=True)


def run(space: Workspace, replay: Path, *, options: LiveOptions = FAST, after: int | None = None) -> Summary:
    live = LiveRun(space, ReplayFeed(replay, after=after), options=options)
    try:
        return live.run()
    finally:
        live.close()


def copy(space: Workspace, root: Path) -> Workspace:
    shutil.copytree(space.root, root)
    return Workspace.open(root)


def fuzz(rng: random.Random, at: dt.datetime) -> list[tuple[str, bytes]]:
    """Malformed, NaN, out-of-range and misaddressed messages about ``at``, with the topics they come on."""
    good = payload("sat", at)
    topic = reading_topic(SITE, "sat")
    out: list[tuple[str, bytes]] = [
        (topic, b""),
        (topic, b"{"),
        (topic, b"null"),
        (topic, b"[1, 2]"),
        (topic, b"\xff\xfe\x00garbage"),
        (topic, json.dumps(good | {"value": math.nan}).encode()),
        (topic, json.dumps(good | {"value": math.inf}).encode()),
        (topic, json.dumps(good | {"value": 1e9}).encode()),
        (topic, json.dumps(good | {"value": "hot"}).encode()),
        (topic, json.dumps(good | {"ts": "yesterday"}).encode()),
        (topic, json.dumps(good | {"ts": "2026-01-08T01:00:00"}).encode()),
        (topic, json.dumps(good | {"ts": "2026-01-08T01:17:00+03:00"}).encode()),
        (topic, json.dumps(good | {"v": 2}).encode()),
        (topic, json.dumps(good | {"seq": -1}).encode()),
        (topic, json.dumps(good | {"extra": 1}).encode()),
        (topic, json.dumps({k: v for k, v in good.items() if k != "stream"}).encode()),
        (reading_topic(SITE, "zt"), encode(good)),
        (reading_topic("ELSEWHERE", "sat"), encode(good | {"site": "ELSEWHERE"})),
        ("barid/v1/S/other", encode(good)),
    ]
    alphabet = b'{}[]":,0123456789.-+eE truefalsnul\\\x00\xff'
    for _ in range(300):
        base = bytearray(encode(good))
        for _ in range(rng.randint(1, 6)):
            i = rng.randrange(len(base))
            choice = rng.random()
            if choice < 0.4:
                base[i] = rng.choice(alphabet)
            elif choice < 0.7:
                del base[i]
            else:
                base.insert(i, rng.choice(alphabet))
        out.append((topic, bytes(base)))
    for _ in range(200):
        fields: dict[str, Any] = dict(good)
        key = rng.choice([*fields, "unit", "quality"])
        fields[key] = rng.choice([None, "", -1, 2**70, 1e308, -1e308, [], {}, "NaN", True])
        out.append((topic, json.dumps(fields).encode()))
    return out


# --- fingerprints -----------------------------------------------------------------------------------

_SECTIONS = {
    "findings": """
        MATCH (f:Finding) OPTIONAL MATCH (f)-[:DETECTED_BY]->(r:Rule)
        RETURN f.id AS id, labels(f) AS labels, f.status AS status, toString(f.first_seen) AS first_seen,
               toString(f.last_seen) AS last_seen, f.severity AS severity, f.reason AS reason, r.id AS rule
        ORDER BY id""",
    "cards": """
        MATCH (c:InboxItem) OPTIONAL MATCH (c)-[:RAISED_FOR]->(f)
        RETURN c.id AS id, f.id AS finding, c.title AS title, c.status AS status, c.summary AS summary,
               toString(c.opened_at) AS opened_at
        ORDER BY id""",
    "decisions": """
        MATCH (d) WHERE d:Decision OR d:Note
        RETURN d.id AS id, labels(d) AS labels, d.verdict AS verdict, d.reason AS reason ORDER BY id""",
    "health": """
        MATCH (s) WHERE (s:Point OR s:Meter) AND s.health IS NOT NULL
        RETURN s.id AS id, s.health AS health, toString(s.health_since) AS since,
               toString(s.last_ts) AS last_ts, s.late_count AS late, s.reject_count AS rejects
        ORDER BY id""",
    "live": """
        MATCH (l:LiveState)
        RETURN l.id AS id, toString(l.watermark) AS watermark, toString(l.clock) AS clock,
               toString(l.derived_to) AS derived_to, l.readings AS readings, l.rejects AS rejects,
               l.late AS late, l.commands AS commands, l.commands_refused AS commands_refused,
               l.last_command AS last_command
        ORDER BY id""",
    "ledger": """
        MATCH (e:LedgerEvent) RETURN e.kind AS kind, e.subject AS subject, e.payload_json AS payload
        ORDER BY kind, subject, payload""",
    "notices": """
        MATCH (n:Notice) OPTIONAL MATCH (n)-[:NOTICE_OF]->(c)
        RETURN n.id AS id, c.id AS card, n.channel AS channel, n.state AS state
        ORDER BY id""",
}


def notices_file(space: Workspace) -> list[str]:
    """The ids of the notices file's lines, in order."""
    path = space.notices / "notices.jsonl"
    return [json.loads(line)["id"] for line in path.read_text().splitlines()] if path.exists() else []


def facts(space: Workspace, section: str) -> list[dict[str, Any]]:
    db = open_store(space.store, read_only=True)
    try:
        return [dict(r) for r in db.execute(_SECTIONS[section]).fetchall()]
    finally:
        db.close()


def fingerprint(space: Workspace, *, leave_out: Iterable[str] = ()) -> dict[str, Any]:
    """Everything a run leaves that must not depend on the order, the copies or the crashes."""
    db = open_store(space.store, read_only=True)
    try:
        out: dict[str, Any] = {
            name: [dict(r) for r in db.execute(q).fetchall()] for name, q in _SECTIONS.items()
        }
    finally:
        db.close()
    frames = [pd.read_parquet(p) for p in sorted(space.segments.glob("*.parquet"))]
    readings = (
        pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["timestamp", "stream_id"])
    )
    out["readings"] = sorted(
        (str(s), pd.Timestamp(t).isoformat(), float(v))
        for s, t, v in zip(
            readings["stream_id"], readings["timestamp"], readings.get("value", []), strict=False
        )
    )
    for kind, folder in (("rejects", space.rejects), ("late", space.late)):
        letters = [
            json.loads(line) for p in sorted(folder.glob("*.jsonl")) for line in p.read_text().splitlines()
        ]
        out[kind] = sorted((str(x["reason"]), str(x["payload"])) for x in letters)
    out["notices_file"] = notices_file(space)
    for name in leave_out:
        section, _, field = name.partition(".")
        if field:
            out[section] = [{k: v for k, v in row.items() if k != field} for row in out[section]]
        else:
            out.pop(section)
    return out
