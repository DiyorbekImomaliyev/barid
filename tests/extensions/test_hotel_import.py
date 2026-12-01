"""The hotel-import Relate extension: the allow-list, validation, stay planning, and imports into a store.

The sample feeds carry the personal columns a real PMS export has (a guest's name, a confirmation
number, contact details, a passport number, payment data, notes), filled with invented values. The
tests prove none of them reaches the graph, that the store check ``no_personal_data`` passes after an
import and fails when such a field is written by hand, and that the import is idempotent.
"""

from __future__ import annotations

import csv
import datetime as dt
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import relate

from barid.catalog import Catalog

REPO = Path(__file__).resolve().parents[2]
PACKAGE = REPO / "extensions" / "hotel-import"
ROOMS = PACKAGE / "samples" / "rooms.csv"
EVENTS = PACKAGE / "samples" / "events.csv"
HOTEL = REPO / "stores" / "qa-doh-hotel.rl"
CAMPUS = REPO / "stores" / "qa-doh-campus.rl"

FAKE_VALUES = (
    *("Test Guest", "example.invalid", "CNF-", "X000", "+000 0000", "1900-01-01", "Example Co", "RACK"),
    *("test note", "Test Event", "Test Contact", "DEP-"),
)
"""Every invented personal value in the samples (or a stem of it): none may reach the graph."""

PERSONAL_COLUMNS = {
    "guest_name", "confirmation_no", "email", "phone", "nationality", "passport_no", "date_of_birth",
    "company", "vip_code", "rate_code", "payment_method", "card_last4", "notes",
}  # fmt: skip


def _extension() -> ModuleType:
    spec = importlib.util.spec_from_file_location("hotel_import", PACKAGE / "hotel_import.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their annotations through it
    spec.loader.exec_module(module)
    return module


ext = _extension()
D = dt.date.fromisoformat


def _rooms(known: dict[str, tuple[dt.date, dt.date]] | None = None) -> Any:
    guest = {str(n): f"HTL-R{n}" for n in range(1201, 1207)}
    guest |= {v: v for v in list(guest.values())}
    function = frozenset({"HTL-BALLROOM", "HTL-MEET-1", "HTL-MEET-2", "HTL-MEET-3"})
    return ext.Rooms("QA-DOH-HTL", guest, function, known or {})


def _screened(path: Path, allowed: frozenset[str]) -> list[dict[str, str]]:
    return ext.screen(ext.read_feed(path), allowed)[0]


# --------------------------------------------------------------------------- the allow-list


IDENTITY_COLUMNS = {
    "guest_name", "confirmation_no", "email", "phone", "nationality", "passport_no", "date_of_birth",
    "payment_method", "contact_name", "contact_email", "contact_phone",
}  # fmt: skip
"""The sample columns that name, reach or identify a person: the store check catches each by its name.
The others (notes, a company, a rate code) are free text or harmless alone; only the allow-list stops them."""


def test_the_store_check_and_the_allow_lists_agree() -> None:
    db = relate.connect(":memory:")
    allowed = sorted(ext.ROOM_FIELDS | ext.EVENT_FIELDS)
    db.execute(
        "CREATE (n:Event {id: 'allowed'}) SET n += $props", {"props": dict.fromkeys(allowed, 1)}
    ).consume()
    db.execute(
        "CREATE (n:Event {id: 'leaked'}) SET n += $props", {"props": dict.fromkeys(IDENTITY_COLUMNS, 1)}
    ).consume()
    flagged = {(row["element"], row["property"]) for row in db.execute(_checks()["check_no_personal_data"])}
    db.close()
    assert flagged == {("leaked", column) for column in IDENTITY_COLUMNS}


def test_screening_drops_every_field_off_the_list_and_keeps_no_value_of_one() -> None:
    rows, dropped = ext.screen(ext.read_feed(ROOMS), ext.ROOM_FIELDS)
    assert set(dropped) == PERSONAL_COLUMNS and set(dropped.values()) == {len(rows)}
    assert all(set(row) <= ext.ROOM_FIELDS for row in rows)
    kept = json.dumps(rows)
    assert not [value for value in FAKE_VALUES if value in kept]
    events, dropped = ext.screen(ext.read_feed(EVENTS), ext.EVENT_FIELDS)
    assert set(dropped) == {"event_name", "contact_name", "contact_email", "contact_phone"} | {
        "organiser",
        "deposit_ref",
        "notes",
    }
    assert not [value for value in FAKE_VALUES if value in json.dumps(events)]


def test_field_names_are_read_as_the_allow_list_spells_them() -> None:
    assert ext.field_name(" Room ID ") == "room_id"
    assert ext.field_name("Departure-Date") == "departure_date"
    assert ext.field_name(None) == ext.field_name("") == "(unnamed)"


# --------------------------------------------------------------------------- validation and planning


def test_each_rejected_row_has_a_reason_and_no_value() -> None:
    accepted, rejected = ext.nights(_screened(ROOMS, ext.ROOM_FIELDS), _rooms())
    assert len(accepted) == 24
    assert rejected == {
        ext.NO_ROOM: [25],
        ext.SECOND_ROW: [26],
        ext.BAD_STATUS: [27],
        ext.RENTED_OOO: [28],
        ext.BAD_NIGHT: [29],
    }
    rows = [{"room_id": "1201", "business_date": "2026-12-01", "status": "rented"} | extra for extra in (
        {"arrival_date": "2026-12-02", "departure_date": "2026-12-04"},
        {"arrival_date": "2026-12-01", "departure_date": "2026-12-02", "adults": "two"},
        {"arrival_date": "2026-12-01"},
        {"arrival_date": "2026-12-01", "departure_date": "2026-12-02", "ooo": "maybe"},
    )]  # fmt: skip
    assert ext.nights(rows, _rooms())[1] == {
        ext.OUTSIDE_STAY: [1],
        ext.BAD_COUNT: [2],
        ext.BAD_STAY: [3],
        ext.BAD_OOO: [4],
    }


def _stay(room: int, status: str, arrive: str, depart: str, guests: int | None) -> Any:
    return ext.Stay(f"RS-HTL-R{room}-{arrive}", f"HTL-R{room}", status, D(arrive), D(depart), guests)


SAMPLE_STAYS = [
    _stay(1201, "rented", "2026-11-01", "2026-11-06", 2),  # still in after the feed
    _stay(1202, "rented", "2026-11-02", "2026-11-04", 1),
    _stay(1203, "out_of_order", "2026-11-01", "2026-11-03", None),
    _stay(1203, "rented", "2026-11-04", "2026-11-07", 3),
    _stay(1204, "rented", "2026-11-01", "2026-11-03", 1),  # left two nights before its departure_date
    _stay(1206, "rented", "2026-11-01", "2026-11-05", 4),  # extended: the latest row's departure wins
]


def test_the_nights_become_stays_out_of_order_blocks_and_known_spans() -> None:
    accepted, _ = ext.nights(_screened(ROOMS, ext.ROOM_FIELDS), _rooms())
    stays, span = ext.plan_stays(accepted)
    assert stays == SAMPLE_STAYS
    assert span == {f"HTL-R{n}": (D("2026-11-01"), D("2026-11-04")) for n in range(1201, 1207)}


def test_a_stay_never_spans_a_night_it_was_not_stated_for() -> None:
    def night(day: str) -> Any:
        return ext.Night("HTL-R1201", D(day), "rented", D("2026-12-01"), D("2026-12-09"), 1)

    gap = [night("2026-12-01"), night("2026-12-02"), night("2026-12-05")]
    vacant = ext.Night("HTL-R1201", D("2026-12-06"), "vacant")
    stays, _ = ext.plan_stays([*gap, vacant])
    assert [(s.arrive, s.depart) for s in stays] == [
        (D("2026-12-01"), D("2026-12-03")),
        (D("2026-12-05"), D("2026-12-06")),
    ]


def test_the_json_shape_reads_as_the_csv_does(tmp_path: Path) -> None:
    with ROOMS.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    feed = tmp_path / "rooms.json"
    feed.write_text(json.dumps(rows))
    from_json = ext.nights(_screened(feed, ext.ROOM_FIELDS), _rooms())
    assert from_json == ext.nights(_screened(ROOMS, ext.ROOM_FIELDS), _rooms())
    feed.write_text('{"rows": []}')
    with pytest.raises(ext.RefusedError, match="not a JSON array of objects"):
        ext.read_feed(feed)


def test_known_nights_widen_only_without_a_gap() -> None:
    span = {"HTL-R1201": (D("2026-12-01"), D("2026-12-04"))}
    assert ext.widen(span, {}) == span
    assert ext.widen(span, span) == {}
    assert ext.widen(span, {"HTL-R1201": (D("2026-11-20"), D("2026-11-30"))}) == {
        "HTL-R1201": (D("2026-11-20"), D("2026-12-04"))
    }
    with pytest.raises(ext.RefusedError, match="import the nights between them first"):
        ext.widen(span, {"HTL-R1201": (D("2026-11-20"), D("2026-11-29"))})


def test_the_difference_ends_or_removes_what_the_feed_no_longer_states() -> None:
    span = {"HTL-R1201": (D("2026-12-01"), D("2026-12-04")), "HTL-R1202": (D("2026-12-01"), D("2026-12-04"))}
    planned = [
        _stay(1201, "rented", "2026-12-01", "2026-12-03", 2),
        _stay(1202, "rented", "2026-12-02", "2026-12-04", 1),
    ]
    existing = [
        _stay(1201, "rented", "2026-12-01", "2026-12-05", 2),  # departs earlier now: updated
        _stay(1202, "rented", "2026-12-02", "2026-12-04", 1),  # unchanged
        _stay(1201, "rented", "2026-11-28", "2026-12-02", 1),  # not in the room on the first night: ended
        _stay(1202, "out_of_order", "2026-12-04", "2026-12-06", None),  # not stated any more: removed
    ]  # fmt: skip
    changes = ext.diff(planned, existing, span)
    assert (changes.new, changes.updated, changes.ended, changes.unchanged) == (0, 1, 1, 1)
    assert changes.remove == ["RS-HTL-R1202-2026-12-04"]
    assert [row["depart"] for row in changes.upsert] == ["2026-12-03", "2026-12-01"]


def test_a_stay_the_feed_contradicts_ends_no_later_than_the_stay_that_arrived_earlier() -> None:
    span = {"HTL-R1201": (D("2026-11-01"), D("2026-11-04"))}
    planned = [_stay(1201, "rented", "2026-10-30", "2026-11-03", 2)]
    existing = [
        _stay(1201, "rented", "2026-10-28", "2026-11-05", 1),  # still in on the first night: ended at 10-30
        _stay(1201, "rented", "2026-10-31", "2026-11-05", 1),  # began after the new stay arrived: removed
    ]
    changes = ext.diff(planned, existing, span)
    assert changes.remove == ["RS-HTL-R1201-2026-10-31"]
    assert [(r["id"], r["depart"]) for r in changes.upsert] == [
        ("RS-HTL-R1201-2026-10-30", "2026-11-03"),
        ("RS-HTL-R1201-2026-10-28", "2026-10-30"),
    ]


def test_a_stored_stay_over_before_the_first_night_is_seen_and_cut_back() -> None:
    span = {"HTL-R1201": (D("2026-11-01"), D("2026-11-04"))}
    planned = [_stay(1201, "rented", "2026-10-28", "2026-11-03", 2)]
    existing = [
        _stay(1201, "rented", "2026-10-25", "2026-10-30", 1),  # leaves after the new stay arrived: ended
        _stay(1201, "rented", "2026-10-29", "2026-11-01", 1),  # began after it arrived: removed
        _stay(1201, "rented", "2026-10-20", "2026-10-28", 1),  # left before it arrived: untouched
    ]
    changes = ext.diff(planned, existing, span)
    assert changes.remove == ["RS-HTL-R1201-2026-10-29"]
    assert [(r["id"], r["depart"]) for r in changes.upsert] == [
        ("RS-HTL-R1201-2026-10-28", "2026-11-03"),
        ("RS-HTL-R1201-2026-10-25", "2026-10-28"),
    ]


def test_bookings_keep_the_kind_times_and_count_only() -> None:
    accepted, rejected = ext.bookings(_screened(EVENTS, ext.EVENT_FIELDS), _rooms())
    assert rejected == {ext.NO_SPACE: [3], ext.BAD_KIND: [4], ext.BAD_SPAN: [5]}
    assert [b.row() for b in accepted] == [
        {
            "id": "EV-HTL-BALLROOM-2026-11-03T1800",
            "room": "HTL-BALLROOM",
            "kind": "wedding",
            "start": "2026-11-03T18:00:00+03:00",
            "end": "2026-11-03T23:30:00+03:00",
            "first_day": "2026-11-03",
            "last_day": "2026-11-03",
            "attendance": 350,
        },
        {
            "id": "EV-HTL-MEET-1-2026-11-02T0900",
            "room": "HTL-MEET-1",
            "kind": "conference",
            "start": "2026-11-02T09:00:00+03:00",
            "end": "2026-11-02T17:00:00+03:00",
            "first_day": "2026-11-02",
            "last_day": "2026-11-02",
            "attendance": 40,
        },
    ]
    naive = [
        {
            "space_id": "HTL-BALLROOM",
            "start": "2026-11-03T18:00",
            "end": "2026-11-03T19:00",
            "type": "banquet",
        }
    ]
    assert ext.bookings(naive, _rooms())[1] == {ext.BAD_TIME: [1]}


def test_statements_and_calls_stay_inside_the_caps() -> None:
    changes = ext.Changes(upsert=[s.row() for s in SAMPLE_STAYS], remove=["a", "b", "c"])
    known = {"HTL-R1201": (D("2026-11-01"), D("2026-11-04"))}
    items = ext.statements(changes, known, ext.Changes(), 2)
    assert [item["statement"] for item in items] == [ext.REMOVE_STAYS] * 2 + [ext.UPSERT_STAYS] * 3 + [
        ext.KNOWN_NIGHTS
    ]
    assert all(len(item["parameters"]["rows"]) <= 2 for item in items)
    assert sum(len(c) for c in ext.calls(items, 10**6, 1)) == len(items)  # one per call, never dropped


# --------------------------------------------------------------------------- imports into a store


class LocalHost:
    """Answers the host's tools from a store opened in this process, as Relate's host does."""

    def __init__(self, db: relate.Connection) -> None:
        self.db = db
        self.caps = {"maxRowsPerStatement": 4, "maxStatements": 8, "maxRequestBytes": 1 << 20}
        self.writes = 0
        self.reports: list[str] = []

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool == "read_cypher":
            found = self.db.execute(arguments["statement"], arguments.get("parameters", {}))
            return {"rows": [dict(row) for row in found.fetchall()]}
        if tool == "batch_cypher":
            for item in arguments["statements"]:
                self.db.execute(item["statement"], item["parameters"]).consume()
                self.writes += 1
            return {"results": []}
        if tool == "report_output":
            self.reports.append(arguments["text"])
            return {}
        raise AssertionError(f"unexpected tool {tool}")


def _copy(tmp_path: Path) -> Path:
    copy = tmp_path / HOTEL.name
    shutil.copyfile(HOTEL, copy)  # never open a committed store writable
    return copy


def _hotel_copy(tmp_path: Path) -> relate.Connection:
    if not HOTEL.exists():
        pytest.skip("the hotel store is not built")
    return relate.connect(str(_copy(tmp_path)))  # the copy already carries the schema


ENVELOPE = {"file": str(ROOMS), "events": str(EVENTS), "building": ""}
SNAPSHOT = (
    "MATCH (n) WHERE n:RoomStay OR n:Event OR n:GuestRoom "
    "RETURN n.id AS id, properties(n) AS props, COUNT { (n)--() } AS degree ORDER BY id"
)


def _snapshot(db: relate.Connection) -> str:
    return json.dumps([dict(row) for row in db.execute(SNAPSHOT).fetchall()], default=str)


@pytest.fixture(scope="module")
def imported(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[relate.Connection, Any, Any]]:
    """A copy of the simulated hotel with the samples imported twice: the store, then both reports."""
    db = _hotel_copy(tmp_path_factory.mktemp("hotel"))
    first = ext.run(LocalHost(db), ENVELOPE)
    before = _snapshot(db)
    host = LocalHost(db)
    again = ext.run(host, ENVELOPE)
    assert host.writes == 0 and _snapshot(db) == before  # a second run writes nothing
    yield db, first, again
    db.close()


def _checks() -> dict[str, str]:
    return {q.id: q.statement for q in Catalog.load(REPO / "queries").of_kind("checks")}


def test_the_import_writes_the_stays_bookings_and_known_nights(imported: Any) -> None:
    db, first, again = imported
    assert (first.stays.new, first.bookings.new, len(first.known)) == (6, 2, 6)
    assert (again.stays.unchanged, again.bookings.unchanged, len(again.known)) == (6, 2, 0)
    assert again.stays.upsert == again.stays.remove == again.bookings.upsert == []
    stays = db.execute(
        "MATCH (s:RoomStay)-[:IN_ROOM]->(r:GuestRoom) WHERE s.arrive >= date('2026-11-01') "
        "RETURN s.id AS id, r.id AS room, s.status AS status, s.arrive AS arrive, s.depart AS depart, "
        "s.guests AS guests ORDER BY id"
    ).fetchall()
    assert [ext.Stay(**dict(row)) for row in stays] == SAMPLE_STAYS
    labels = db.execute(
        "MATCH (s:RoomStay {id: 'RS-HTL-R1201-2026-11-01'}) RETURN labels(s) AS l, s.primary_label AS p"
    )
    assert dict(labels.fetchall()[0]) == {"l": ["RoomStay", "Addressable"], "p": "RoomStay"}
    text = first.text()
    assert "29 rows read, 24 accepted, 5 rejected" in text and "stays: 6 new, 0 updated" in text
    assert not [value for value in FAKE_VALUES if value in text]


def test_no_personal_value_reaches_the_graph_and_the_store_checks_pass(imported: Any) -> None:
    db, _, _ = imported
    graph = json.dumps(
        [
            dict(r)
            for r in db.execute(
                "MATCH (n) WHERE n:RoomStay OR n:Event OR n:GuestRoom RETURN properties(n) AS p"
            )
        ],
        default=str,
    )
    assert not [value for value in FAKE_VALUES if value in graph]
    checks = _checks()
    for check in ("check_no_personal_data", "check_stays_do_not_overlap"):
        assert db.execute(checks[check]).fetchall() == [], check


def test_the_privacy_check_fails_on_a_personal_field_written_by_hand(tmp_path: Path) -> None:
    db = _hotel_copy(tmp_path)
    ext.run(LocalHost(db), ENVELOPE)
    check = _checks()["check_no_personal_data"]
    assert db.execute(check).fetchall() == []
    db.execute(
        "MATCH (s:RoomStay {id: 'RS-HTL-R1202-2026-11-02'}) SET s.guest_name = 'Test Guest 02'"
    ).consume()
    db.execute(
        "MATCH (s:RoomStay {id: 'RS-HTL-R1206-2026-11-01'}) SET s.confirmation = 'CNF-000005'"
    ).consume()
    db.execute("MATCH (e:Event {id: 'EV-HTL-BALLROOM-2026-11-03T1800'}) SET e.contact_email = 'x'").consume()
    found = {(row["element"], row["property"]) for row in db.execute(check).fetchall()}
    assert found == {
        ("RS-HTL-R1202-2026-11-02", "guest_name"),
        ("RS-HTL-R1206-2026-11-01", "confirmation"),
        ("EV-HTL-BALLROOM-2026-11-03T1800", "contact_email"),
    }
    db.close()


def test_a_stored_stay_the_feed_contradicts_leaves_no_overlap(tmp_path: Path) -> None:
    db = _hotel_copy(tmp_path)
    feed = tmp_path / "earlier.csv"
    feed.write_text(
        "room_id,business_date,status,arrival_date,departure_date\n"
        "1204,2026-11-01,rented,2026-10-28,2026-11-03\n"
        "1204,2026-11-02,rented,2026-10-28,2026-11-03\n"
    )
    report = ext.run(LocalHost(db), {"file": str(feed), "events": "", "building": ""})
    assert report.stays.new == 1 and report.stays.remove == ["RS-HTL-R1204-2026-10-29"]
    assert db.execute(_checks()["check_stays_do_not_overlap"]).fetchall() == []
    db.close()


def test_a_stored_stay_over_before_the_feed_leaves_no_overlap_and_a_rerun_writes_nothing(
    tmp_path: Path,
) -> None:
    db = _hotel_copy(tmp_path)
    feed = tmp_path / "reach.csv"
    # the store holds 1205 stays 10-21..10-26, 10-26..10-27 and 10-28..11-01; the feed's guest arrived 10-24
    feed.write_text(
        "room_id,business_date,status,arrival_date,departure_date\n"
        "1205,2026-11-01,rented,2026-10-24,2026-11-03\n"
        "1205,2026-11-02,rented,2026-10-24,2026-11-03\n"
    )
    envelope = {"file": str(feed), "events": "", "building": ""}
    ext.run(LocalHost(db), envelope)
    assert db.execute(_checks()["check_stays_do_not_overlap"]).fetchall() == []
    host = LocalHost(db)
    ext.run(host, envelope)
    assert host.writes == 0
    db.close()


def test_a_refused_feed_writes_nothing(tmp_path: Path) -> None:
    db = _hotel_copy(tmp_path)
    ext.run(LocalHost(db), ENVELOPE)
    before = _snapshot(db)
    later = tmp_path / "later.csv"
    later.write_text("room_id,business_date,status\n1201,2026-12-20,vacant\n")
    with pytest.raises(SystemExit, match="import the nights between them first"):
        ext.walk(LocalHost(db), {"file": str(later), "events": "", "building": ""})
    with pytest.raises(SystemExit, match="pass the room-status feed"):
        ext.walk(LocalHost(db), {"file": "", "events": "", "building": ""})
    assert _snapshot(db) == before
    db.close()


# --------------------------------------------------------------------------- read back through the catalogue


def _query(db: relate.Connection, query_id: str, **params: Any) -> list[dict[str, Any]]:
    statement = Catalog.load(REPO / "queries").get(query_id).statement
    return [dict(row) for row in db.execute(statement, params).fetchall()]


def test_agent_room_stays_reads_the_import_back(imported: Any) -> None:
    db, _, _ = imported
    rows = _query(db, "agent_room_stays", space="HTL-L12", since="2026-11-01", until="2026-11-04", limit=500)
    rows = [
        r for r in rows if r["stay"] in {s.id for s in SAMPLE_STAYS}
    ]  # the floor's other stays are the store's
    assert [(r["stay"], r["status"], r["arrive"], r["depart"], r["nights"], r["guests"]) for r in rows] == [
        (s.id, s.status, s.arrive.isoformat(), s.depart.isoformat(), (s.depart - s.arrive).days, s.guests)
        for s in SAMPLE_STAYS
    ]
    assert {(r["known_from"], r["known_until"]) for r in rows} == {("2026-08-01", "2026-11-04")}


SAMPLE_ROOMS = {f"HTL-R{n}" for n in range(1201, 1207)}
GUEST_ROOMS = [
    ("HTL-R1201", "2026-11-01T00:00:00", "2026-11-01T15:00:00", 0, "arrival", "RS-HTL-R1201-2026-11-01"),
    ("HTL-R1201", "2026-11-01T15:00:00", "2026-11-05T00:00:00", 2, "rented", "RS-HTL-R1201-2026-11-01"),
    ("HTL-R1202", "2026-11-01T12:00:00", "2026-11-02T00:00:00", 0, "vacant", None),
    ("HTL-R1202", "2026-11-02T00:00:00", "2026-11-02T15:00:00", 0, "arrival", "RS-HTL-R1202-2026-11-02"),
    ("HTL-R1202", "2026-11-02T15:00:00", "2026-11-04T12:00:00", 1, "rented", "RS-HTL-R1202-2026-11-02"),
    ("HTL-R1202", "2026-11-04T12:00:00", "2026-11-05T00:00:00", 0, "vacant", None),
    ("HTL-R1203", "2026-11-01T00:00:00", "2026-11-03T00:00:00", 0, "out_of_order", "RS-HTL-R1203-2026-11-01"),
    ("HTL-R1203", "2026-11-03T00:00:00", "2026-11-04T00:00:00", 0, "vacant", None),
    ("HTL-R1203", "2026-11-04T00:00:00", "2026-11-04T15:00:00", 0, "arrival", "RS-HTL-R1203-2026-11-04"),
    ("HTL-R1203", "2026-11-04T15:00:00", "2026-11-05T00:00:00", 3, "rented", "RS-HTL-R1203-2026-11-04"),
    ("HTL-R1204", "2026-11-01T12:00:00", "2026-11-01T15:00:00", 0, "arrival", "RS-HTL-R1204-2026-11-01"),
    ("HTL-R1204", "2026-11-01T15:00:00", "2026-11-03T12:00:00", 1, "rented", "RS-HTL-R1204-2026-11-01"),
    ("HTL-R1204", "2026-11-03T12:00:00", "2026-11-05T00:00:00", 0, "vacant", None),
    ("HTL-R1205", "2026-11-01T12:00:00", "2026-11-05T00:00:00", 0, "vacant", None),
    ("HTL-R1206", "2026-11-01T12:00:00", "2026-11-01T15:00:00", 0, "arrival", "RS-HTL-R1206-2026-11-01"),
    ("HTL-R1206", "2026-11-01T15:00:00", "2026-11-05T00:00:00", 4, "rented", "RS-HTL-R1206-2026-11-01"),
]
"""The sample's rooms from 1 to 4 November, with the building's check-in 15:00 and check-out 12:00.

The nights of the sample's rooms begin at the check-out hour: the simulated hotel's own stays leave then.
"""


def _use(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (r["space"], r["starts_at"], r["ends_at"], r["expected_people"], r["state"], r["ref"]) for r in rows
    ]


def test_agent_expected_use_derives_each_guest_room_state(imported: Any) -> None:
    db, _, _ = imported
    rows = _query(
        db, "agent_expected_use", space="HTL-L12", since="2026-11-01", until="2026-11-04", limit=500
    )
    ours = [u for u in _use(rows) if u[0] in SAMPLE_ROOMS and (u[5] is None or u[5][-10:] >= "2026-11-01")]
    assert ours == GUEST_ROOMS and {r["source"] for r in rows} == {"pms"}
    later = _query(
        db, "agent_expected_use", space="HTL-R1205", since="2026-11-01", until="2026-11-09", limit=50
    )
    assert [u for u in _use(later) if u[5] is None] == [
        GUEST_ROOMS[13]
    ]  # past its known nights a room's state is unknown: no row


def test_agent_expected_use_reads_a_function_room_booking(imported: Any) -> None:
    db, _, _ = imported
    rows = _query(
        db, "agent_expected_use", space="HTL-L01-BALL", since="2026-11-03", until="2026-11-03", limit=50
    )
    assert [(r["source"], *use) for r, use in zip(rows, _use(rows), strict=True)] == [
        (
            "booking",
            "HTL-BALLROOM",
            "2026-11-03T18:00:00",
            "2026-11-03T23:30:00",
            350,
            "booked",
            "EV-HTL-BALLROOM-2026-11-03T1800",
        )
    ]


def test_agent_expected_use_asks_a_lecture_hall_the_same_question() -> None:
    if not CAMPUS.exists():
        pytest.skip("the campus store is not built")
    db = relate.connect(str(CAMPUS), read_only=True)
    rows = _query(
        db, "agent_expected_use", space="LH-R001", since="2025-03-25", until="2025-04-06", limit=500
    )
    stays = _query(db, "agent_room_stays", space="LH-R001", since="2025-03-25", until="2025-04-06", limit=50)
    db.close()
    closed = [r for r in rows if r["state"] == "closed"]
    assert [(r["starts_at"], r["ends_at"], r["source"]) for r in closed] == [
        ("2025-03-28T00:00:00", "2025-04-05T00:00:00", "calendar")  # the Eid al-Fitr closure
    ]
    classes = [r for r in rows if r["state"] == "scheduled"]
    assert classes and {r["source"] for r in classes} == {"timetable"}
    assert not [r for r in classes if "2025-03-28" <= r["starts_at"][:10] <= "2025-04-04"]
    assert list(rows[0]) == ["space", "starts_at", "ends_at", "expected_people", "state", "source", "ref"]
    assert stays == []


# --------------------------------------------------------------------------- through the real host


def _relate(*args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["relate", "--no-agent-mode", *args], capture_output=True, text=True, env=env, check=False
    )


@pytest.mark.cli
@pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")
def test_import_through_the_relate_host(tmp_path: Path) -> None:
    if not HOTEL.exists():
        pytest.skip("the hotel store is not built")
    env = {
        **os.environ,
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "DO_NOT_TRACK": "1",
        "RELATE_AGENT_MODE": "0",
    }
    checked = _relate("extension", "check", str(PACKAGE), env=env)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    installed = _relate("extension", "install", "hotel-import", "--from", str(PACKAGE), env=env)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    store = _copy(tmp_path)
    for attempt in ("first", "again"):
        run = _relate("run", "hotel-import", str(ROOMS), "--events", str(EVENTS), "-d", str(store), env=env)
        assert run.returncode == 0, run.stdout + run.stderr
        assert ("stays: 0 new, 0 updated, 0 removed, 6 unchanged" in run.stdout) == (attempt == "again")
        assert not [value for value in FAKE_VALUES if value in run.stdout]
    db = relate.connect(str(store), read_only=True)
    assert db.execute(
        "MATCH (s:RoomStay) WHERE s.arrive >= date('2026-11-01') RETURN count(*) AS n"
    ).fetchall()[0]["n"] == len(SAMPLE_STAYS)
    assert db.execute(_checks()["check_no_personal_data"]).fetchall() == []
    db.close()
    refused = _relate("run", "hotel-import", str(ROOMS), "--building", "NO-SUCH", "-d", str(store), env=env)
    assert refused.returncode == 1 and "has no guest rooms" in refused.stdout + refused.stderr
