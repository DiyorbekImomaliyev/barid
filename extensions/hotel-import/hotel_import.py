#!/usr/bin/env python3
"""hotel-import: load a hotel's room-status feed into a Relate store, without any guest identity.

``relate run hotel-import ROOMS -d STORE`` spawns this file. The Relate host owns the store
and is the MCP server; this process is the client and reaches the store only through the
host's tools, all of it in one transaction (``commit: whole-import``): a feed refused part-way
leaves the store as it was.

ROOMS is the nightly room-status export of a property-management system (PMS): one row per
room and business date, as CSV with a header or as a JSON array of objects. ``--events`` adds
the function-space bookings of a sales and catering system in the same two shapes. The store
must already hold the hotel (a Barid store built by the hotel twin or by ``brick-import``).

**Privacy by construction.** Each feed passes an allow-list of fields before anything else
reads it: every other field, whatever it holds (a guest's name, a confirmation number, contact
details, a nationality, payment data, free-text notes), is dropped on the spot and only its
name is counted for the report. No rejection reason quotes a value, since a value in the wrong
column is exactly where personal data hides. A stay's id is built from the room and the arrival
date alone, never from the booking number: confirmation numbers are short and sequential, so
even a hash of one could be reversed by trying them all.

**What a feed means.** For each room it lists, a room feed is the PMS's record of the nights
from its first to its last business date: a rented night belongs to a stay, an out-of-order
night to an out-of-order block, and a vacant night is the absence of both. The import makes
the store agree with the feed for those rooms and nights (new stays, changed departures, a
stay the feed no longer shows ended or removed) and records the nights each room is known for
(``stays_from``, ``stays_until``), so a reader can tell a vacant night from an unknown one. An
events feed is likewise the record of each space's bookings from its first to its last day.

Only the difference is written, so a second run of the same feed writes nothing and says so.
Python 3.9 or newer and the standard library are all it needs.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import sys
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

# The MCP revision this package speaks — the manifest's `protocol` and the
# handshake's `protocolVersion`. A host that answers another revision fails
# the handshake instead of downgrading.
PROTOCOL_VERSION = "2025-06-18"
NAME = "hotel-import"
VERSION = "0.1.0"


def read_envelope() -> dict[str, Any]:
    """The host's request envelope: the manifest's resolved flag values, one
    JSON line on stdin, written before the session starts."""
    line = sys.stdin.readline()
    if not line:
        raise SystemExit("mcp: the host wrote no request envelope")
    return json.loads(line)


class Client:
    """The minimal MCP client: one JSON-RPC line per message, ids echoed.

    The host is the MCP server — it alone owns the store — so every call
    below is a `tools/call` on its five-tool table. The handshake publishes
    the mount's caps and the store's capacity; both stay on the client after
    `start()` so a walk can size its work against them.
    """

    def __init__(self) -> None:
        self._next_id = 0
        self.caps: dict[str, Any] = {}
        self.capacity: dict[str, Any] = {}

    def _send(self, message: dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
        sys.stdout.flush()

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        while True:
            line = sys.stdin.readline()
            if not line:
                raise SystemExit(f"mcp: the host closed the session before answering {method}")
            message = json.loads(line)
            if message.get("id") != request_id:
                continue  # a notification, or an answer nobody asked for
            if "error" in message:
                raise SystemExit(f"mcp: {method} refused: {json.dumps(message['error'])}")
            return message.get("result", {})

    def start(self) -> dict[str, Any]:
        """Read the envelope, run the initialize handshake, confirm it."""
        envelope = read_envelope()
        result = self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": NAME, "version": VERSION},
            },
        )
        answered = result.get("protocolVersion")
        if answered != PROTOCOL_VERSION:
            raise SystemExit(f"mcp: the host speaks {answered!r}, not {PROTOCOL_VERSION!r}")
        self.caps = result.get("caps", {})
        self.capacity = result.get("capacity", {})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return envelope

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """One `tools/call`; returns the tool's JSON result."""
        result = self.request("tools/call", {"name": tool, "arguments": arguments})
        for block in result.get("content", []):
            if block.get("type") == "text":
                return json.loads(block["text"])
        raise SystemExit(f"mcp: '{tool}' answered no text content")


# --------------------------------------------------------------------------
# Everything above is the glue `relate extension init hotel-import --lang py`
# generates (the Transport contract). Below: the Barid import.
# --------------------------------------------------------------------------

ROOM_FIELDS = frozenset(
    {"room_id", "business_date", "status", "arrival_date", "departure_date", "ooo", "adults", "children"}
)
"""The only room-feed fields that are read: the room, the night, its status and the stay's dates and head
count. Everything else in a row is dropped before validation."""

EVENT_FIELDS = frozenset({"space_id", "start", "end", "type", "attendance"})
"""The only events-feed fields that are read. An event's name is not among them: a sales and catering
system names a wedding after the couple."""

EVENT_KINDS = frozenset({"banquet", "conference", "wedding"})
"""The function-space booking kinds of Barid's graph (``Event.kind``)."""

ONE_DAY = dt.timedelta(days=1)
TRUE = frozenset({"true", "t", "yes", "y", "1"})
FALSE = frozenset({"false", "f", "no", "n", "0", ""})

NO_ROOM = "room_id names no guest room of the building"
NO_SPACE = "space_id names no function room of the building"
BAD_NIGHT = "business_date is not a date (YYYY-MM-DD)"
BAD_STATUS = "status is neither vacant nor rented"
BAD_OOO = "ooo is neither true nor false"
RENTED_OOO = "a rented room is marked out of order"
BAD_STAY = "a rented night needs arrival_date and departure_date (YYYY-MM-DD)"
OUTSIDE_STAY = "business_date is not a night of the stay"
BAD_COUNT = "a head count is not a whole number of zero or more"
BAD_TIME = "start and end need a date, a time and a UTC offset"
BAD_SPAN = "end is not after start"
BAD_KIND = "type is not banquet, conference or wedding"
SECOND_ROW = "a second row for the same room or space and time"

Row = dict[str, Any]
Rejected = dict[str, list[int]]
"""Rejection reason -> the 1-based numbers of the data rows it rejected."""
Span = tuple[dt.date, dt.date]


class RefusedError(Exception):
    """The import cannot go ahead; nothing has reached the store."""


class _RowError(Exception):
    """One row fails validation; the message is its reason."""


# --------------------------------------------------------------------------- reading and screening


def read_feed(path: Path) -> list[Row]:
    """The rows of a CSV file with a header, or of a JSON array of objects (``.json``)."""
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() != ".json":
        return list(csv.DictReader(io.StringIO(text)))
    try:
        doc = json.loads(text)
    except ValueError as err:
        raise RefusedError(f"{path.name} is not JSON: {err}") from None
    if not isinstance(doc, list) or not all(isinstance(row, dict) for row in doc):
        raise RefusedError(f"{path.name} is not a JSON array of objects")
    return doc


def field_name(key: object) -> str:
    """A column name as the allow-list spells it: trimmed, lower case, words joined by ``_``."""
    if not isinstance(key, str) or not key.strip():
        return "(unnamed)"
    return "_".join(key.strip().lower().replace("-", " ").split())


def screen(rows: Iterable[Row], allowed: frozenset[str]) -> tuple[list[dict[str, str]], Counter[str]]:
    """Keep only the allowed fields of each row; count the rows carrying each dropped field.

    This is the first thing done with a row, so a dropped value is never parsed, compared,
    logged or written; only the field's name survives, in the count.
    """
    kept: list[dict[str, str]] = []
    dropped: Counter[str] = Counter()
    for row in rows:
        clean: dict[str, str] = {}
        for key, value in row.items():
            name = field_name(key)
            if name in allowed:
                clean[name] = "" if value is None else str(value).strip()
            else:
                dropped[name] += 1
        kept.append(clean)
    return kept, dropped


# --------------------------------------------------------------------------- the building


@dataclass(frozen=True)
class Rooms:
    """The hotel's rooms in the store: what a feed's rows may name."""

    building: str
    guest: dict[str, str]
    """PMS room number (or the store's room id) -> the guest room's id."""
    function: frozenset[str]
    """Ids of the building's other rooms: ballroom, meeting rooms, restaurants."""
    known: dict[str, Span]
    """Guest room id -> the nights the store already knows its stays for."""


HOTELS = "MATCH (b:Building {use_type: 'hotel'}) RETURN b.id AS id ORDER BY id LIMIT 2"
ROOMS = (
    "MATCH (:Building {id: $building})-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(:Zone)-[:HAS_ROOM]->(r:Room) "
    "RETURN r.id AS id, r.number AS number, r:GuestRoom AS guest, "
    "toString(r.stays_from) AS stays_from, toString(r.stays_until) AS stays_until"
)


def rooms_of(client: Any, building: str) -> Rooms:
    """The building's rooms; with no ``building`` given, the store's one hotel."""
    if not building:
        hotels = [row["id"] for row in client.call("read_cypher", {"statement": HOTELS}).get("rows", [])]
        if len(hotels) != 1:
            several = "the store holds several hotels: pass --building"
            raise RefusedError(several if hotels else "the store holds no hotel building")
        building = hotels[0]
    found = client.call("read_cypher", {"statement": ROOMS, "parameters": {"building": building}})
    guest: dict[str, str] = {}
    function: set[str] = set()
    known: dict[str, Span] = {}
    for row in found.get("rows", []):
        if not row["guest"]:
            function.add(row["id"])
            continue
        guest[row["id"]] = row["id"]
        if row.get("number"):
            guest[str(row["number"])] = row["id"]
        if row.get("stays_from") and row.get("stays_until"):
            first, last = row["stays_from"], row["stays_until"]
            known[row["id"]] = (dt.date.fromisoformat(first), dt.date.fromisoformat(last))
    if not guest:
        raise RefusedError(f"building {building!r} has no guest rooms in this store")
    return Rooms(building, guest, frozenset(function), known)


# --------------------------------------------------------------------------- room nights and stays


@dataclass(frozen=True)
class Night:
    """One room on one business date, as the feed states it."""

    room: str
    night: dt.date
    state: str
    """``vacant``, ``rented`` or ``out_of_order``."""
    arrival: dt.date | None = None
    departure: dt.date | None = None
    guests: int | None = None


@dataclass(frozen=True)
class Stay:
    """A ``RoomStay``: the nights from ``arrive`` up to, not including, ``depart``."""

    id: str
    room: str
    status: str
    arrive: dt.date
    depart: dt.date
    guests: int | None

    def row(self) -> Row:
        return {
            "id": self.id,
            "room": self.room,
            "status": self.status,
            "arrive": self.arrive.isoformat(),
            "depart": self.depart.isoformat(),
            "guests": self.guests,
        }


def stay_id(room: str, arrive: dt.date) -> str:
    """The room and the arrival date: all a stay's id needs, and nothing a booking number is read from."""
    return f"RS-{room}-{arrive.isoformat()}"


def _date(value: str | None, reason: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value or "")
    except ValueError:
        raise _RowError(reason) from None


def _count(value: str | None) -> int | None:
    if not value:
        return None
    if not (value.isascii() and value.isdigit()):
        raise _RowError(BAD_COUNT)
    return int(value)


def _night(row: dict[str, str], rooms: Rooms) -> Night:
    room = rooms.guest.get(row.get("room_id", ""))
    if room is None:
        raise _RowError(NO_ROOM)
    night = _date(row.get("business_date"), BAD_NIGHT)
    status = row.get("status", "").lower()
    if status not in ("vacant", "rented"):
        raise _RowError(BAD_STATUS)
    ooo = row.get("ooo", "").lower()
    if ooo not in TRUE | FALSE:
        raise _RowError(BAD_OOO)
    if status == "vacant":
        return Night(room, night, "out_of_order" if ooo in TRUE else "vacant")
    if ooo in TRUE:
        raise _RowError(RENTED_OOO)
    arrival = _date(row.get("arrival_date"), BAD_STAY)
    departure = _date(row.get("departure_date"), BAD_STAY)
    if not arrival <= night < departure:
        raise _RowError(OUTSIDE_STAY)
    counts = [c for c in (_count(row.get("adults")), _count(row.get("children"))) if c is not None]
    return Night(room, night, "rented", arrival, departure, sum(counts) if counts else None)


def nights(rows: list[dict[str, str]], rooms: Rooms) -> tuple[list[Night], Rejected]:
    """The valid rows as nights, and the others by reason; one row per room and night."""
    accepted: list[Night] = []
    rejected: Rejected = {}
    seen: set[tuple[str, dt.date]] = set()
    for number, row in enumerate(rows, 1):
        try:
            night = _night(row, rooms)
            if (night.room, night.night) in seen:
                raise _RowError(SECOND_ROW)
        except _RowError as err:
            rejected.setdefault(str(err), []).append(number)
            continue
        seen.add((night.room, night.night))
        accepted.append(night)
    return accepted, rejected


def _runs(members: list[Night]) -> Iterator[list[Night]]:
    """Consecutive nights, in order: a stay or a block never spans a night it was not stated for."""
    run: list[Night] = []
    for night in members:
        if run and night.night != run[-1].night + ONE_DAY:
            yield run
            run = []
        run.append(night)
    if run:
        yield run


def plan_stays(accepted: list[Night]) -> tuple[list[Stay], dict[str, Span]]:
    """The stays and out-of-order blocks the nights state, and the nights each room is stated for.

    Inside a room's span the nights are the truth: a stay runs over the nights the room was
    rented under it, so a guest who moved room or left early ends where the rows end. At the
    span's edges the PMS's own dates carry on: a stay in the room on the first night arrived
    on its ``arrival_date``, and one still there on the last night departs on its
    ``departure_date`` (the latest row's, so an extension wins).
    """
    span: dict[str, Span] = {}
    for n in accepted:
        first, last = span.get(n.room, (n.night, n.night))
        span[n.room] = (min(first, n.night), max(last, n.night))
    groups: dict[tuple[str, str, dt.date | None], list[Night]] = {}
    for n in sorted(accepted, key=lambda n: (n.room, n.night)):
        if n.state != "vacant":
            groups.setdefault((n.room, n.state, n.arrival), []).append(n)
    stays: list[Stay] = []
    for (room, state, arrival), members in groups.items():
        first_night, last_night = span[room]
        for run in _runs(members):
            first, last = run[0], run[-1]
            arrive = arrival if arrival and first.night == first_night else first.night
            depart = last.departure if last.departure and last.night == last_night else last.night + ONE_DAY
            stays.append(Stay(stay_id(room, arrive), room, state, arrive, depart, last.guests))
    return sorted(stays, key=lambda s: s.id), span


def widen(span: dict[str, Span], known: dict[str, Span]) -> dict[str, Span]:
    """The rooms whose known nights change, and to what; refused if that would leave a gap."""
    changed: dict[str, Span] = {}
    for room, (first, last) in sorted(span.items()):
        was_first, was_last = known.get(room, (first, last))
        if first > was_last + ONE_DAY or last < was_first - ONE_DAY:
            raise RefusedError(
                f"room {room}: the feed states {first}..{last} but the store knows "
                f"{was_first}..{was_last}; import the nights between them first, so no night is left unknown"
            )
        widened = (min(first, was_first), max(last, was_last))
        if widened != known.get(room):
            changed[room] = widened
    return changed


# --------------------------------------------------------------------------- function-space bookings


@dataclass(frozen=True)
class Booking:
    """An ``Event`` that ``BOOKS`` a function room, in the wall time of its own UTC offset."""

    id: str
    room: str
    kind: str
    start: dt.datetime
    end: dt.datetime
    attendance: int | None

    def row(self) -> Row:
        return {
            "id": self.id,
            "room": self.room,
            "kind": self.kind,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "first_day": self.start.date().isoformat(),
            "last_day": (self.end - dt.timedelta(microseconds=1)).date().isoformat(),
            "attendance": self.attendance,
        }


def _instant(value: str | None) -> dt.datetime:
    try:
        moment = dt.datetime.fromisoformat((value or "").split("[")[0].replace("Z", "+00:00"))
    except ValueError:
        raise _RowError(BAD_TIME) from None
    if moment.tzinfo is None:
        raise _RowError(BAD_TIME)
    return moment


def _booking(row: dict[str, str], rooms: Rooms) -> Booking:
    space = row.get("space_id", "")
    if space not in rooms.function:
        raise _RowError(NO_SPACE)
    start, end = _instant(row.get("start")), _instant(row.get("end"))
    if end <= start:
        raise _RowError(BAD_SPAN)
    kind = row.get("type", "").lower()
    if kind not in EVENT_KINDS:
        raise _RowError(BAD_KIND)
    event_id = f"EV-{space}-{start.strftime('%Y-%m-%dT%H%M')}"
    return Booking(event_id, space, kind, start, end, _count(row.get("attendance")))


def bookings(rows: list[dict[str, str]], rooms: Rooms) -> tuple[list[Booking], Rejected]:
    """The valid rows as bookings, and the others by reason; one row per space and start."""
    accepted: list[Booking] = []
    rejected: Rejected = {}
    seen: set[str] = set()
    for number, row in enumerate(rows, 1):
        try:
            booking = _booking(row, rooms)
            if booking.id in seen:
                raise _RowError(SECOND_ROW)
        except _RowError as err:
            rejected.setdefault(str(err), []).append(number)
            continue
        seen.add(booking.id)
        accepted.append(booking)
    return sorted(accepted, key=lambda b: b.id), rejected


def booking_span(accepted: list[Booking]) -> dict[str, Span]:
    """Each space's first and last booked day: the days the feed is the record of."""
    span: dict[str, Span] = {}
    for b in accepted:
        day = b.start.date()
        first, last = span.get(b.room, (day, day))
        span[b.room] = (min(first, day), max(last, day))
    return span


# --------------------------------------------------------------------------- the difference to write


@dataclass
class Changes:
    """What one feed changes in the store; only ``upsert`` and ``remove`` are written."""

    upsert: list[Row] = field(default_factory=list)
    remove: list[str] = field(default_factory=list)
    new: int = 0
    updated: int = 0
    ended: int = 0
    unchanged: int = 0

    def summary(self, noun: str) -> str:
        ended = f", {self.ended} ended" if self.ended else ""
        return (
            f"{noun}: {self.new} new, {self.updated} updated{ended}, {len(self.remove)} removed, "
            f"{self.unchanged} unchanged"
        )


def diff(
    planned: Sequence[Stay | Booking], existing: Sequence[Stay | Booking], span: dict[str, Span]
) -> Changes:
    """Write what is new or changed; end or remove what the feed no longer states.

    An existing record the feed does not state, inside the feed's span, is gone from the source.
    A stay that began before the span is ended where the span starts, since the feed shows it no
    longer there, or where a stay the feed states in the same room arrived, if that is earlier, so
    the two never overlap; a stay that would end before it began, and anything else, is removed.
    """
    have = {r.id: r for r in existing}
    want = {r.id for r in planned}
    changes = Changes()
    arrivals: dict[str, dt.date] = {}
    for record in planned:
        if isinstance(record, Stay):
            arrivals[record.room] = min(record.arrive, arrivals.get(record.room, record.arrive))
    for record in planned:
        if record.id not in have:
            changes.new += 1
        elif have[record.id] != record:
            changes.updated += 1
        else:
            changes.unchanged += 1
            continue
        changes.upsert.append(record.row())
    for record in existing:
        if record.id in want:
            continue
        first = span[record.room][0]
        cut = min(first, arrivals.get(record.room, first))
        if isinstance(record, Stay) and record.depart <= cut:
            continue  # over before the feed's stays begin: nothing to resolve
        if isinstance(record, Stay) and record.arrive < cut:
            changes.ended += 1
            changes.upsert.append(replace(record, depart=cut).row())
        else:
            changes.remove.append(record.id)
    changes.remove.sort()
    return changes


EXISTING_STAYS = (
    "UNWIND $rooms AS x MATCH (:GuestRoom {id: x.room})<-[:IN_ROOM]-(s:RoomStay) "
    "WHERE s.depart > date(x.first) AND s.arrive <= date(x.last) "
    "RETURN s.id AS id, x.room AS room, s.status AS status, toString(s.arrive) AS arrive, "
    "toString(s.depart) AS depart, s.guests AS guests"
)
EXISTING_BOOKINGS = (
    "UNWIND $rooms AS x MATCH (:Room {id: x.room})<-[:BOOKS]-(e:Event) "
    "WHERE e.first_day >= date(x.first) AND e.first_day <= date(x.last) "
    "RETURN e.id AS id, x.room AS room, e.kind AS kind, toString(e.start) AS start, toString(e.end) AS end, "
    "e.attendance AS attendance"
)


def _spans(span: dict[str, Span]) -> list[Row]:
    return [{"room": r, "first": a.isoformat(), "last": b.isoformat()} for r, (a, b) in sorted(span.items())]


def existing_stays(client: Any, span: dict[str, Span], planned: Sequence[Stay] = ()) -> list[Stay]:
    """The stored stays in the feed's rooms from the earliest night the feed reaches back to."""
    reach = dict(span)
    for stay in planned:
        first, last = reach[stay.room]
        reach[stay.room] = (min(first, stay.arrive), last)
    found = client.call("read_cypher", {"statement": EXISTING_STAYS, "parameters": {"rooms": _spans(reach)}})
    return [
        Stay(
            r["id"],
            r["room"],
            r["status"],
            dt.date.fromisoformat(r["arrive"]),
            dt.date.fromisoformat(r["depart"]),
            r.get("guests"),
        )
        for r in found.get("rows", [])
    ]


def existing_bookings(client: Any, span: dict[str, Span]) -> list[Booking]:
    parameters = {"rooms": _spans(span)}
    found = client.call("read_cypher", {"statement": EXISTING_BOOKINGS, "parameters": parameters})
    return [
        Booking(
            r["id"],
            r["room"],
            r["kind"],
            _instant(r["start"]),
            _instant(r["end"]),
            r.get("attendance"),
        )
        for r in found.get("rows", [])
    ]


# --------------------------------------------------------------------------- statements

REMOVE_STAYS = "UNWIND $rows AS id MATCH (s:RoomStay {id: id}) DETACH DELETE s"
UPSERT_STAYS = (
    "UNWIND $rows AS r MATCH (room:GuestRoom {id: r.room}) MERGE (s:RoomStay {id: r.id}) "
    "SET s.status = r.status, s.arrive = date(r.arrive), s.depart = date(r.depart), s.guests = r.guests, "
    "s:Addressable, s.primary_label = 'RoomStay' "
    "MERGE (s)-[:IN_ROOM]->(room)"
)
KNOWN_NIGHTS = (
    "UNWIND $rows AS r MATCH (room:GuestRoom {id: r.room}) "
    "SET room.stays_from = date(r.first), room.stays_until = date(r.last)"
)
REMOVE_BOOKINGS = "UNWIND $rows AS id MATCH (e:Event {id: id}) DETACH DELETE e"
UPSERT_BOOKINGS = (
    "UNWIND $rows AS r MATCH (room:Room {id: r.room}) MERGE (e:Event {id: r.id}) "
    "SET e.kind = r.kind, e.start = datetime(r.start), e.end = datetime(r.end), "
    "e.first_day = date(r.first_day), e.last_day = date(r.last_day), e.attendance = r.attendance, "
    "e:Addressable, e.primary_label = 'Event' "
    "MERGE (e)-[:BOOKS]->(room)"
)


def statements(
    stays: Changes, known: dict[str, Span], events: Changes, rows_per: int
) -> list[dict[str, Any]]:
    """Removals first, then upserts, then each room's known nights, each at most ``rows_per`` rows."""
    work = [
        (REMOVE_STAYS, stays.remove),
        (REMOVE_BOOKINGS, events.remove),
        (UPSERT_STAYS, stays.upsert),
        (UPSERT_BOOKINGS, events.upsert),
        (KNOWN_NIGHTS, _spans(known)),
    ]
    return [
        {"statement": text, "parameters": {"rows": rows[i : i + rows_per]}}
        for text, rows in work
        for i in range(0, len(rows), rows_per)
    ]


def calls(items: list[dict[str, Any]], max_statements: int, max_bytes: int) -> Iterator[list[dict[str, Any]]]:
    """Group statements into ``batch_cypher`` calls that stay inside the host's caps."""
    call: list[dict[str, Any]] = []
    size = 0
    for item in items:
        weight = len(json.dumps(item, separators=(",", ":")))
        if call and (len(call) >= max_statements or size + weight > max_bytes):
            yield call
            call, size = [], 0
        call.append(item)
        size += weight
    if call:
        yield call


# --------------------------------------------------------------------------- the walk and its report


@dataclass
class Feed:
    """One feed as read: what passed the allow-list and validation, and what did not."""

    name: str
    digest: str
    rows: int
    accepted: int
    rejected: Rejected
    dropped: Counter[str]

    def summary(self) -> str:
        rejected = sum(len(v) for v in self.rejected.values())
        dropped = ", ".join(sorted(self.dropped)) or "none"
        return (
            f"{self.name} (sha256 {self.digest[:12]}): {self.rows} rows read, {self.accepted} accepted, "
            f"{rejected} rejected; fields dropped by the allow-list: {dropped}"
        )

    def reasons(self) -> list[str]:
        lines: list[str] = []
        for reason, rows in sorted(self.rejected.items()):
            numbers = ", ".join(map(str, rows[:5])) + (", ..." if len(rows) > 5 else "")
            lines.append(f"  rejected {len(rows)}: {reason} (rows {numbers})")
        return lines


@dataclass
class Report:
    building: str
    rooms: Feed
    stays: Changes
    known: dict[str, Span]
    events: Feed | None = None
    bookings: Changes = field(default_factory=Changes)

    def text(self) -> str:
        """The run's summary: one line, as ``relate run`` prints ``report_output`` text."""
        lines = [f"{NAME}: {self.building} from {self.rooms.summary()}", *self.rooms.reasons()]
        lines.append(f"{self.stays.summary('stays')}; {len(self.known)} rooms' known nights widened")
        if self.events is not None:
            lines += [f"events from {self.events.summary()}", *self.events.reasons()]
            lines.append(self.bookings.summary("bookings"))
        return ". ".join(line.strip() for line in lines)


def _feed(path: Path, allowed: frozenset[str]) -> tuple[list[dict[str, str]], Feed]:
    rows, dropped = screen(read_feed(path), allowed)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return rows, Feed(path.name, digest, len(rows), 0, {}, dropped)


def run(client: Any, envelope: dict[str, Any]) -> Report:
    """Read, screen and validate the feeds, compare them with the store, write the difference."""
    if not envelope.get("file"):
        raise RefusedError(f"pass the room-status feed: relate run {NAME} ROOMS -d STORE")
    rooms = rooms_of(client, envelope.get("building", ""))
    rows, room_feed = _feed(Path(envelope["file"]), ROOM_FIELDS)  # the child inherits the user's directory
    accepted, room_feed.rejected = nights(rows, rooms)
    room_feed.accepted = len(accepted)
    planned, span = plan_stays(accepted)
    known = widen(span, rooms.known)
    stays = diff(planned, existing_stays(client, span, planned) if span else [], span)
    report = Report(rooms.building, room_feed, stays, known)

    if envelope.get("events"):
        rows, report.events = _feed(Path(envelope["events"]), EVENT_FIELDS)
        booked, report.events.rejected = bookings(rows, rooms)
        report.events.accepted = len(booked)
        days = booking_span(booked)
        report.bookings = diff(booked, existing_bookings(client, days) if days else [], days)

    caps = client.caps
    work = statements(stays, known, report.bookings, int(caps.get("maxRowsPerStatement", 1000)))
    max_statements = int(caps.get("maxStatements", 4096))
    for call in calls(work, max_statements, int(caps.get("maxRequestBytes", 1 << 24)) // 2):
        client.call("batch_cypher", {"statements": call})
    return report


def walk(client: Any, envelope: dict[str, Any]) -> None:
    """Import the feeds and report the counts, or exit with the reason nothing was written."""
    try:
        report = run(client, envelope)
    except (RefusedError, OSError) as err:
        raise SystemExit(f"{NAME}: {err}") from None
    client.call(
        "report_output",
        {
            "text": report.text(),
            "starters": [
                "MATCH (r:GuestRoom)<-[:IN_ROOM]-(s:RoomStay) RETURN s.status AS status, count(*) AS stays, "
                "min(s.arrive) AS first, max(s.depart) AS last LIMIT 10",
                "MATCH (r:GuestRoom) WHERE r.stays_from IS NOT NULL RETURN r.number AS room, "
                "r.stays_from AS known_from, r.stays_until AS known_until ORDER BY room LIMIT 50",
                "MATCH (e:Event)-[:BOOKS]->(r:Room) RETURN r.id AS space, e.kind AS kind, "
                "count(*) AS bookings ORDER BY bookings DESC LIMIT 20",
            ],
        },
    )


def main() -> None:
    client = Client()
    walk(client, client.start())


if __name__ == "__main__":
    main()
