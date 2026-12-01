"""The store invariants added for twin bundles: each one fires on the defect it names."""

from __future__ import annotations

from pathlib import Path

import pytest
import relate

from barid.catalog import Catalog
from barid.schema import stamp_labels
from barid.store import open_store

REPO = Path(__file__).resolve().parents[2]
CHECKS = {c.id: c for c in Catalog.load(REPO / "queries").of_kind("checks")}

HEALTHY = """
CREATE (site:Site {id: 'S'}), (b:Building {id: 'B', use_type: 'office'}), (f:Floor {id: 'F'}),
       (z:Zone {id: 'Z'}),
       (r:Room {id: 'R'}), (ets:ETS {id: 'E'}), (ahu:AHU {id: 'A'}), (vav:VAV {id: 'V'}),
       (p:Point {id: 'A.SAT', stream_id: 'A.SAT'}), (m:Meter {id: 'M', kind: 'chilledwater', unit: 'kWh_th'})
CREATE (b)-[:LOCATED_AT]->(site), (b)-[:HAS_FLOOR]->(f), (f)-[:HAS_ZONE]->(z), (z)-[:HAS_ROOM]->(r),
       (ets)-[:SERVES_BUILDING]->(b), (ets)-[:CHW_SUPPLIES]->(ahu), (ahu)-[:FEEDS]->(vav),
       (vav)-[:SERVES]->(z), (p)-[:POINT_OF]->(ahu), (m)-[:METERS]->(b)
"""


@pytest.fixture
def db() -> relate.Connection:
    conn = open_store(":memory:")
    conn.execute(HEALTHY).consume()
    conn.execute(
        "CREATE (d:DayProfile {id: 'M:2024-01-01', day: date('2024-01-01'), "
        "shape: vector([x IN range(1, 24) | 1.0 / 24], 24, FLOAT32)})"
    ).consume()
    stamp_labels(conn)
    return conn


def _rows(db: relate.Connection, check: str) -> list[relate.Record]:
    return db.execute(CHECKS[check].statement).fetchall()


def test_healthy_store_passes_every_check(db: relate.Connection) -> None:
    assert {cid: len(_rows(db, cid)) for cid in CHECKS} == dict.fromkeys(CHECKS, 0)


def test_unattached_meter(db: relate.Connection) -> None:
    db.execute("CREATE (:Meter {id: 'M-loose', kind: 'electricity', unit: 'kWh'})").consume()
    assert _rows(db, "check_meter_unattached") == [{"meter": "M-loose"}]


def test_room_outside_every_zone(db: relate.Connection) -> None:
    db.execute("CREATE (:Room {id: 'R-loose'})").consume()
    assert _rows(db, "check_room_without_zone") == [{"room": "R-loose"}]


def test_rooms_are_not_judged_where_no_zone_has_rooms() -> None:
    conn = open_store(":memory:")
    conn.execute("CREATE (:Zone {id: 'Z'}), (:Room {id: 'R'})").consume()
    assert _rows(conn, "check_room_without_zone") == []


def test_point_without_stream_or_owner(db: relate.Connection) -> None:
    db.execute(
        "CREATE (:Point {id: 'P-orphan', stream_id: 'P-orphan'}), (:Point {id: 'P-nostream'})"
    ).consume()
    db.execute("MATCH (p:Point {id: 'P-nostream'}), (a:AHU {id: 'A'}) CREATE (p)-[:POINT_OF]->(a)").consume()
    rows = sorted(_rows(db, "check_point_without_stream"), key=lambda r: str(r["point"]))
    assert rows == [
        {"point": "P-nostream", "no_stream": True, "orphan": False},
        {"point": "P-orphan", "no_stream": False, "orphan": True},
    ]


def test_building_without_cooling_source(db: relate.Connection) -> None:
    db.execute("CREATE (:Building {id: 'B-dark'})").consume()
    assert _rows(db, "check_building_without_cooling_source") == [{"building": "B-dark"}]


def test_building_cooled_by_its_own_chiller_passes(db: relate.Connection) -> None:
    db.execute(
        "CREATE (b:Building {id: 'B2'})-[:HAS_FLOOR]->(:Floor {id: 'F2'})-[:HAS_ZONE]->(z:Zone {id: 'Z2'}), "
        "(c:Chiller {id: 'C2'})-[:CHW_SUPPLIES]->(fcu:FCU {id: 'FCU2'})-[:SERVES]->(z)"
    ).consume()
    assert _rows(db, "check_building_without_cooling_source") == []


def test_day_profile_of_the_wrong_length() -> None:
    conn = open_store(":memory:", schema=False)  # the graph type would refuse these writes
    conn.execute(
        "CREATE (:DayProfile {id: 'short', shape: vector([1.0, 2.0, 3.0], 3, FLOAT32)}), "
        "(:DayProfile {id: 'none'})"
    ).consume()
    rows = sorted(str(r["day_profile"]) for r in _rows(conn, "check_day_profile_dimension"))
    assert rows == ["none", "short"]
