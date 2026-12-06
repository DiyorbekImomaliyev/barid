"""Grouping a hotel's guest-room findings by rule, episode and shared cause, on a tiny hotel.

Five floors of four guest rooms; rooms 1 and 2 of each floor hang on the east riser, rooms 3
and 4 on the west one, and one fresh-air unit serves them all. The rules are test rules with no
binding query, so every guest room counts as judged.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator

import pytest
import relate

from barid.catalog import Catalog
from barid.fdd.binding import QUERIES
from barid.fdd.groups import FindingGroup, group_room_findings
from barid.schema import Label, stamp_labels
from barid.store import open_store

HOTEL = """
CREATE (s:Site {id: 'S', tz: 'Asia/Qatar'}),
       (b:Building {id: 'B', name: 'Tower'})-[:LOCATED_AT]->(s),
       (east:Collection {id: 'RISER-E', name: 'East riser'}),
       (west:Collection {id: 'RISER-W', name: 'West riser'}),
       (mau:MAU {id: 'MAU', name: 'Corridor fresh-air unit'}),
       (:Rule {id: 'test_setback', title: 'Setback', diagnosis: 'setback'}),
       (:Rule {id: 'test_humidity', title: 'Humidity', diagnosis: 'humidity', safety_floor: true})
WITH b, east, west, mau
UNWIND [1, 2, 3, 4, 5] AS level
CREATE (b)-[:HAS_FLOOR]->(fl:Floor {id: 'L' + toString(level), level: level})
WITH fl, level, east, west, mau
UNWIND [1, 2, 3, 4] AS n
WITH fl, east, west, mau, toString(level * 100 + n) AS number, n
CREATE (fl)-[:HAS_ZONE]->(z:Zone {id: 'Z' + number})-[:HAS_ROOM]->
       (:GuestRoom:Room {id: 'R' + number, number: number, name: 'Room ' + number}),
       (fcu:FCU {id: 'Z' + number + '-FCU'})-[:SERVES]->(z), (mau)-[:SERVES]->(z)
FOREACH (riser IN CASE WHEN n <= 2 THEN [east] ELSE [west] END | CREATE (riser)-[:HAS_PART]->(fcu))
"""

FINDING = """
UNWIND $findings AS f
MATCH (z:Zone {id: f.zone}), (r:Rule {id: f.rule})
CREATE (x:Fault:Finding {id: f.id, status: f.status,
                         first_seen: datetime(f.first), last_seen: datetime(f.last)})
CREATE (x)-[:ON]->(z), (x)-[:DETECTED_BY]->(r)
"""

DAY = dt.datetime(2026, 9, 1, 12, tzinfo=dt.timezone(dt.timedelta(hours=3)))


@pytest.fixture
def hotel() -> Iterator[relate.Connection]:
    """The tiny hotel, its nodes labelled as a built store's are (``primary_label``, ``Addressable``)."""
    db = open_store(":memory:")
    db.execute(HOTEL).consume()
    stamp_labels(db)
    yield db
    db.close()


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return Catalog.load(QUERIES)


def _plant(
    db: relate.Connection, rule: str, rooms: list[str], *, day: int = 0, status: str = "resolved"
) -> None:
    """One finding of ``rule`` on each room, ``day`` days after 1 Sep, lasting two hours."""
    start = DAY + dt.timedelta(days=day)
    findings = [
        {
            "id": f"{rule}:Z{room}:{day}",
            "zone": f"Z{room}",
            "rule": rule,
            "status": status,
            "first": start.isoformat(),
            "last": (start + dt.timedelta(hours=2)).isoformat(),
        }
        for room in rooms
    ]
    db.execute(FINDING, {"findings": findings}).consume()


def _by_name(groups: list[FindingGroup]) -> dict[str, FindingGroup]:
    return {g.shared.name if g.shared else ",".join(f.room for f in g.rooms()): g for g in groups}


def _assert_partition(db: relate.Connection, groups: list[FindingGroup]) -> None:
    ids = [f.id for g in groups for f in g.findings]
    stored = db.execute("MATCH (f:Finding) RETURN f.id AS id ORDER BY id").fetchall()
    assert sorted(ids) == [r["id"] for r in stored], "every finding is in exactly one group"


def test_the_floors_most_of_whose_rooms_fail_explain_them(hotel: relate.Connection, catalog: Catalog) -> None:
    _plant(hotel, "test_setback", ["101", "102", "103", "104", "201", "202", "401"])
    groups = group_room_findings(hotel, catalog)
    _assert_partition(hotel, groups)
    named = _by_name(groups)
    assert set(named) == {"Level 1", "Room 201,Room 202,Room 401"}, "two of four rooms are not most"
    level = named["Level 1"].shared
    assert level is not None and (level.kind, level.alarmed, level.judged) == (Label.FLOOR, 4, 4)


def test_adjacent_floors_share_one_card_and_a_lone_room_its_own(
    hotel: relate.Connection, catalog: Catalog
) -> None:
    _plant(hotel, "test_setback", ["101", "102", "103", "104", "201", "202", "203", "204", "301"])
    named = _by_name(group_room_findings(hotel, catalog))
    assert set(named) == {"Levels 1\N{EN DASH}2", "Room 301"}
    levels = named["Levels 1\N{EN DASH}2"]
    assert levels.shared is not None and levels.shared.ids == ("L1", "L2")
    assert (len(levels.rooms()), levels.shared.judged, levels.floors) == (8, 8, ["L1", "L2"])


def test_a_whole_building_is_one_cause_for_a_control_rule(hotel: relate.Connection, catalog: Catalog) -> None:
    most = [str(level * 100 + n) for level in (1, 2, 3, 4, 5) for n in (1, 2, 3, 4)][:-2]
    _plant(hotel, "test_setback", most)
    (group,) = group_room_findings(hotel, catalog)
    assert group.shared is not None and (group.shared.kind, group.shared.name) == (Label.BUILDING, "Tower")


def test_humidity_may_be_the_fresh_air_or_the_riser_a_setback_may_not(
    hotel: relate.Connection, catalog: Catalog
) -> None:
    east = [str(level * 100 + n) for level in (1, 2, 3, 4, 5) for n in (1, 2)]
    _plant(hotel, "test_humidity", east)
    _plant(hotel, "test_setback", east)
    groups = group_room_findings(hotel, catalog)
    humid = next(g for g in groups if g.rule == "test_humidity")
    assert humid.shared is not None and (humid.shared.kind, humid.shared.name) == (
        Label.COLLECTION,
        "East riser",
    )
    setback = [g for g in groups if g.rule == "test_setback"]
    assert all(g.shared is None for g in setback), (
        "half of each floor explains nothing; a riser is not a control"
    )
    assert sum(len(g.findings) for g in setback) == 10


def test_a_quiet_week_starts_a_new_episode(hotel: relate.Connection, catalog: Catalog) -> None:
    _plant(hotel, "test_humidity", ["101"], day=0)
    _plant(hotel, "test_humidity", ["302"], day=6)
    _plant(hotel, "test_humidity", ["204"], day=14, status="open")
    groups = group_room_findings(hotel, catalog)
    assert [[f.room for f in g.findings] for g in groups] == [["Room 101", "Room 302"], ["Room 204"]]
    assert [g.is_open for g in groups] == [False, True]


def test_a_group_is_raised_for_its_last_finding_and_named_after_its_first(
    hotel: relate.Connection, catalog: Catalog
) -> None:
    _plant(hotel, "test_setback", ["101", "102", "103"], day=0)
    _plant(hotel, "test_setback", ["101", "104"], day=3, status="open")
    (group,) = group_room_findings(hotel, catalog)
    assert group.shared is not None and group.shared.name == "Level 1"
    assert group.first.id == "test_setback:Z101:0"
    assert group.lead.id == "test_setback:Z104:3" and group.is_open
    assert [f.room for f in group.rooms(open_only=True)] == ["Room 101", "Room 104"]
    assert len(group.rooms()) == 4, "a room with two findings counts once"
