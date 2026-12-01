"""What the live feed states in the graph: each stream's health, and the site's ``LiveState``.

Stream health sits on the stream's own node (``Point`` or ``Meter``: ``health``,
``health_since``, ``last_ts``, ``late_count``, ``reject_count``), so ``agent_stream_health``
reads it beside the data gaps fault detection found. ``LiveState`` (``LIVE-<site>``, ``OF_SITE``
the site) says how far the twin has got: ``watermark`` (every window before it is closed and
durable), ``clock`` (the latest reading), ``derived_to`` (fault detection and the inbox have run
through it), the counts, the commands applied, and ``committed_at``, the wall time of the commit,
from which a reader shows commit lag. Every other time is event time.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

import relate

from barid.schema import Label, Rel

__all__ = [
    "LiveCounts",
    "StreamHealth",
    "live_state",
    "live_state_id",
    "parse_stamp",
    "stamp",
    "stream_health",
    "write_health",
    "write_live_state",
]

_HEALTH = f"""
UNWIND $rows AS r
MATCH (s:{Label.ADDRESSABLE} {{id: r.node}})
SET s.health = r.health,
    s.health_since = CASE WHEN r.since IS NULL THEN null ELSE datetime(r.since) END,
    s.last_ts = CASE WHEN r.last_ts IS NULL THEN null ELSE datetime(r.last_ts) END,
    s.late_count = r.late,
    s.reject_count = r.rejects
"""
_LIVE_STATE = f"""
MATCH (site:{Label.SITE} {{id: $site}})
MERGE (l:{Label.LIVE_STATE} {{id: $id}})
  ON CREATE SET l:{Label.ADDRESSABLE}, l.primary_label = '{Label.LIVE_STATE}'
SET l += $counts,
    l.watermark = datetime($watermark),
    l.clock = datetime($clock),
    l.derived_to = CASE WHEN $derived_to IS NULL THEN l.derived_to ELSE datetime($derived_to) END,
    l.committed_at = datetime($committed_at),
    l.source = $source,
    l.store = $store,
    l.position = $position,
    l.last_command = coalesce($last_command, l.last_command)
MERGE (l)-[:{Rel.OF_SITE}]->(site)
RETURN l.id AS id
"""
_READ_LIVE = f"""
MATCH (l:{Label.LIVE_STATE} {{id: $id}})
RETURN toString(l.watermark) AS watermark, toString(l.clock) AS clock, toString(l.derived_to) AS derived_to,
       toString(l.committed_at) AS committed_at, l.readings AS readings, l.duplicates AS duplicates,
       l.rejects AS rejects, l.late AS late, l.revisions AS revisions, l.commands AS commands,
       l.commands_refused AS commands_refused, l.last_command AS last_command, l.source AS source,
       l.store AS store, l.position AS position
LIMIT 1
"""
_READ_HEALTH = f"""
MATCH (s:{Label.ADDRESSABLE})
WHERE (s:{Label.POINT} OR s:{Label.METER}) AND s.health IS NOT NULL
RETURN s.id AS node, s.health AS health, toString(s.health_since) AS since,
       coalesce(s.late_count, 0) AS late, coalesce(s.reject_count, 0) AS rejects
ORDER BY node
LIMIT 200000
"""


def live_state_id(site: str) -> str:
    return f"LIVE-{site}"


def stamp(at: dt.datetime, tz: str) -> str:
    """Event time as Relate's ``datetime()`` reads it, in the site's named zone."""
    local = at.astimezone(ZoneInfo(tz))
    return f"{local.isoformat()}[{tz}]"


def parse_stamp(text: object) -> dt.datetime | None:
    """A ``toString()`` of a zoned datetime (``...+03:00[Asia/Qatar]``) as an aware datetime."""
    if text is None:
        return None
    return dt.datetime.fromisoformat(str(text).split("[", 1)[0])


@dataclass(frozen=True, slots=True)
class StreamHealth:
    node: str
    health: str
    since: dt.datetime | None
    last_ts: dt.datetime | None
    late: int
    rejects: int


@dataclass(frozen=True, slots=True)
class LiveCounts:
    readings: int
    duplicates: int
    rejects: int
    late: int
    revisions: int
    commands: int
    commands_refused: int

    def props(self) -> dict[str, int]:
        return {
            "readings": self.readings,
            "duplicates": self.duplicates,
            "rejects": self.rejects,
            "late": self.late,
            "revisions": self.revisions,
            "commands": self.commands,
            "commands_refused": self.commands_refused,
        }


def write_health(db: relate.Connection, rows: Sequence[StreamHealth], *, tz: str) -> int:
    if not rows:
        return 0
    params = [
        {
            "node": r.node,
            "health": r.health,
            "since": None if r.since is None else stamp(r.since, tz),
            "last_ts": None if r.last_ts is None else stamp(r.last_ts, tz),
            "late": r.late,
            "rejects": r.rejects,
        }
        for r in rows
    ]
    db.execute(_HEALTH, {"rows": params}).consume()
    return len(rows)


def write_live_state(
    db: relate.Connection,
    *,
    site: str,
    tz: str,
    watermark: dt.datetime,
    clock: dt.datetime,
    derived_to: dt.datetime | None,
    counts: LiveCounts,
    source: str,
    store: str,
    position: int | None,
    last_command: str | None,
    committed_at: dt.datetime,
) -> None:
    rows = db.execute(
        _LIVE_STATE,
        {
            "site": site,
            "id": live_state_id(site),
            "counts": counts.props(),
            "watermark": stamp(watermark, tz),
            "clock": stamp(clock, tz),
            "derived_to": None if derived_to is None else stamp(derived_to, tz),
            "committed_at": committed_at.astimezone(dt.UTC).isoformat(),
            "source": source,
            "store": store,
            "position": position,
            "last_command": last_command,
        },
    ).fetchall()
    if not rows:
        msg = f"no Site {site} in the store to hang its LiveState on"
        raise LookupError(msg)


def live_state(db: relate.Connection, site: str) -> dict[str, Any] | None:
    rows = db.execute(_READ_LIVE, {"id": live_state_id(site)}).fetchall()
    return dict(rows[0]) if rows else None


def stream_health(db: relate.Connection) -> Mapping[str, dict[str, Any]]:
    """The health the graph holds per stream node, to carry over a restart."""
    return {str(r["node"]): dict(r) for r in db.execute(_READ_HEALTH).fetchall()}
