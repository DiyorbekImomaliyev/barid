"""The campus graph: topology, conventions other stages rely on, and every CI check passing."""

from __future__ import annotations

import datetime as dt
import shutil
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
import relate

from barid.catalog import Catalog
from barid.store import open_store
from barid.twin.campus import (
    _runs,  # pyright: ignore[reportPrivateUsage]
    campus_events,
    day_profile_rows,
    season,
    write_interventions,
)
from barid.twin.scenario import CampusScenario
from barid.twin.simulate import SimulationResult

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def db(campus_store: Path) -> Iterator[relate.Connection]:
    conn = open_store(campus_store, read_only=True)
    yield conn
    conn.close()


def _one(db: relate.Connection, statement: str) -> object:
    return db.execute(statement).fetchall()[0]["v"]


def test_every_check_passes(db: relate.Connection) -> None:
    for check in Catalog.load(REPO / "queries").of_kind("checks"):
        assert db.execute(check.statement).fetchall() == [], check.id


def test_site_is_marked_simulated(db: relate.Connection) -> None:
    row = db.execute(
        "MATCH (s:Site) RETURN s.simulated AS sim, s.provenance AS p, s.weekend_dows AS w"
    ).fetchall()[0]
    assert row["sim"] is True and "Not measured" in row["p"] and row["w"] == [5, 6]


def test_topology_reaches_every_zone_from_the_plant(db: relate.Connection) -> None:
    reached = _one(
        db,
        "MATCH (:CoolingPlant)-[:SUPPLIES_ETS]->(:ETS)-[:CHW_SUPPLIES]->(u) "
        "MATCH (u) (()-[:FEEDS|SERVES]->()){1,2} (z:Zone) RETURN count(DISTINCT z) AS v",
    )
    assert reached == _one(db, "MATCH (z:Zone) RETURN count(z) AS v") == 32


def test_points_follow_the_fdd_binding_conventions(db: relate.Connection) -> None:
    fan = db.execute(
        "MATCH (p:Point {id: 'ENG-AHU-1.FAN_STATUS'})-[:POINT_OF]->(a:AHU) "
        "RETURN p.brick_class AS c, p.part_class AS part, p.stream_id AS s"
    ).fetchall()
    assert fan == [{"c": "Fan_On_Off_Status", "part": "Supply_Fan", "s": "ENG-AHU-1.FAN_STATUS"}]
    zone = _one(db, "MATCH (z:Zone {id: 'LH-L1-Z3'}) RETURN z.setpoint_c AS v")
    assert zone == pytest.approx(23.5)
    ets = _one(db, "MATCH (e:ETS {id: 'ETS-ADM'}) RETURN e.design_delta_t_c AS v")
    assert ets == pytest.approx(8.0)


def test_planted_scenarios_are_not_in_the_graph(db: relate.Connection, campus: CampusScenario) -> None:
    for scenario in campus.scenarios:
        hits = db.execute(
            "MATCH (n) WHERE n.id = $id OR n.kind = $kind RETURN count(n) AS v",
            {"id": scenario.id, "kind": scenario.kind},
        ).fetchall()[0]["v"]
        assert hits == 0, scenario.id


def test_schedule_keeps_one_edge_per_meeting(db: relate.Connection, result: SimulationResult) -> None:
    meetings = sum(len(c.meetings) for c in result.courses)
    assert _one(db, "MATCH ()-[s:SCHEDULED_IN]->() RETURN count(s) AS v") == meetings


def test_ramadan_event_carries_working_hours(db: relate.Connection) -> None:
    rows = db.execute(
        "MATCH (e:Event {kind: 'ramadan'})-[:AFFECTS]->(:Site) "
        "RETURN e.first_day AS first, e.last_day AS last, e.work_start_min AS ws ORDER BY first"
    ).fetchall()
    assert [(r["first"], r["last"], r["ws"]) for r in rows] == [
        (dt.date(2024, 3, 11), dt.date(2024, 4, 9), 540),
        (dt.date(2025, 3, 1), dt.date(2025, 3, 29), 540),
        (dt.date(2026, 2, 18), dt.date(2026, 3, 19), 540),
    ]


def test_day_profiles_are_normalised(db: relate.Connection, result: SimulationResult) -> None:
    rows = day_profile_rows(result)
    assert len(rows) == 12 * 1035
    for row in rows[:50]:
        assert len(row["shape"]) == 24
        assert sum(row["shape"]) == pytest.approx(1.0, abs=1e-4)
    count = _one(db, "MATCH (:Meter)-[:HAS_DAY]->(d:DayProfile) RETURN count(d) AS v")
    assert count == len(rows)
    similar = db.execute(
        "MATCH (d:DayProfile {id: 'LH-M-CHW:2024-05-12'}) "
        "CALL db.index.vector.queryNodes('day_profile_shape', 3, d.shape) YIELD node RETURN node.id AS id"
    ).fetchall()
    assert len(similar) == 3


def test_events_cover_the_calendar(campus: CampusScenario) -> None:
    events = campus_events(campus)
    kinds = {e["props"]["kind"] for e in events}
    assert kinds == {"ramadan", "eid", "public_holiday", "outdoor_work_ban", "academic_term", "holiday"}
    ban = next(e for e in events if e["id"] == "EV-WORK-BAN-2024")
    assert (ban["first_day"], ban["last_day"]) == ("2024-06-01", "2024-09-15")
    assert ban["props"]["daily_start_min"] == 600 and ban["props"]["daily_end_min"] == 930
    assert all(e["start"] < e["end"] for e in events)


def test_runs_and_seasons() -> None:
    days = [dt.date(2024, 1, d) for d in (1, 2, 3, 7, 8)]
    assert list(_runs(days)) == [
        (dt.date(2024, 1, 1), dt.date(2024, 1, 3)),
        (dt.date(2024, 1, 7), dt.date(2024, 1, 8)),
    ]
    assert list(_runs([])) == []
    assert [season(dt.date(2024, m, 1)) for m in (1, 4, 7, 11)] == [
        "winter",
        "shoulder",
        "summer",
        "shoulder",
    ]


def test_idle_days_get_a_flat_shape(result: SimulationResult) -> None:
    rows = day_profile_rows(result)
    idle = [r for r in rows if r["props"]["idle"]]
    for row in idle:
        assert np.allclose(row["shape"], 1 / 24)


def test_every_unit_follows_its_building_schedule(db: relate.Connection) -> None:
    rows = db.execute(
        "MATCH (u) WHERE u:AHU OR u:FCU "
        "OPTIONAL MATCH (u)-[:FOLLOWS_SCHEDULE]->(s:OperatingSchedule)"
        "<-[:HAS_OPERATING_SCHEDULE]-(b:Building) "
        "RETURN u.id AS unit, u.schedule AS wanted, collect(s.name) AS names, collect(b.id) AS buildings"
    ).fetchall()
    assert rows and all(r["names"] == [r["wanted"]] and len(r["buildings"]) == 1 for r in rows)


def test_library_schedule_keeps_saturday_hours_in_ramadan(db: relate.Connection) -> None:
    (row,) = db.execute(
        "MATCH (:AHU {id: 'LIB-AHU-2'})-[:FOLLOWS_SCHEDULE]->(s:OperatingSchedule) RETURN s"
    ).fetchall()
    schedule = row["s"]
    assert schedule["name"] == "library" and schedule["building"] == "QA-DOH-LIB"
    assert (schedule["saturday_start_min"], schedule["saturday_end_min"]) == ([540], [1020])
    assert (schedule["ramadan_start_min"], schedule["ramadan_end_min"]) == ([540], [840])
    assert schedule["closed_start_min"] == []
    assert schedule["precedence"].index("saturday") < schedule["precedence"].index("ramadan")


def test_interventions_are_written_approved(campus: CampusScenario, tmp_path: Path) -> None:
    conn = open_store(tmp_path / "store")
    conn.execute(
        "CREATE (:Zone {id: 'LH-L1-Z3'}), (:Zone {id: 'LH-L1-Z4'}), (:Building {id: 'QA-DOH-LH'})"
    ).consume()
    assert write_interventions(conn, campus.until(dt.date(2025, 12, 31))) == {"Intervention": 1}
    (row,) = conn.execute(
        "MATCH (i:Intervention {id: 'I1'})-[:APPLIED_TO]->(z:Zone) "
        "RETURN i.status AS status, i.start AS start, i.fixes AS fixes, i.mv_meter AS meter, "
        "i.mv_baseline_start AS baseline, collect(z.id) AS zones"
    ).fetchall()
    conn.close()
    assert row["status"] == "approved" and row["fixes"] == "S1" and row["meter"] == "LH-M-CHW"
    assert row["start"] == dt.date(2025, 1, 12) and row["baseline"] == "2024-01-12"
    assert sorted(row["zones"]) == ["LH-L1-Z3", "LH-L1-Z4"]


@pytest.fixture
def applied(campus_store: Path, campus: CampusScenario, tmp_path: Path) -> Iterator[relate.Connection]:
    """A copy of the campus graph after the operator applied every intervention (twice)."""
    copy = tmp_path / "applied"
    if campus_store.is_dir():
        shutil.copytree(campus_store, copy)
    else:
        shutil.copy2(campus_store, copy)
    conn = open_store(copy)
    assert write_interventions(conn, campus) == {"Intervention": 2}
    assert write_interventions(conn, campus) == {"Intervention": 2}
    yield conn
    conn.close()


def test_schedule_change_versions_the_units_edges(applied: relate.Connection) -> None:
    rows = applied.execute(
        "MATCH (u:AHU)-[v:FOLLOWS_SCHEDULE]->(s:OperatingSchedule) WHERE u.id STARTS WITH 'LH-' "
        "RETURN u.id AS unit, s.id AS schedule, v.from AS first, v.until AS last ORDER BY unit, schedule"
    ).fetchall()
    old, new = "QA-DOH-LH:SCHEDULE:teaching", "QA-DOH-LH:SCHEDULE:teaching_break_setback"
    assert [(r["unit"], r["schedule"], r["first"], r["last"]) for r in rows] == [
        ("LH-AHU-1", old, None, dt.date(2026, 1, 3)),
        ("LH-AHU-1", new, dt.date(2026, 1, 4), None),
        ("LH-AHU-2", old, None, dt.date(2026, 1, 3)),
        ("LH-AHU-2", new, dt.date(2026, 1, 4), None),
    ]
    nodes = applied.execute(
        "MATCH (b:Building {id: 'QA-DOH-LH'})-[:HAS_OPERATING_SCHEDULE]->(s:OperatingSchedule) "
        "WHERE s.name STARTS WITH 'teaching' RETURN s.id AS id, s.effective_from AS first, "
        "s.effective_until AS last, s.break_start_min AS brk, s.break_setback_c AS setback "
        "ORDER BY id"
    ).fetchall()
    assert [(n["id"], n["first"], n["last"], n["brk"], n["setback"]) for n in nodes] == [
        (old, None, dt.date(2026, 1, 3), [420], None),
        (new, dt.date(2026, 1, 4), None, [420], 28.0),
    ]
    unversioned = _one(
        applied,
        "MATCH (u)-[v:FOLLOWS_SCHEDULE]->(s:OperatingSchedule) WHERE NOT s.building = 'QA-DOH-LH' "
        "AND (v.from IS NOT NULL OR v.until IS NOT NULL) RETURN count(v) AS v",
    )
    assert unversioned == 0


def test_schedule_change_is_applied_to_its_units_and_zones(
    applied: relate.Connection, campus: CampusScenario
) -> None:
    (row,) = applied.execute(
        "MATCH (i:Intervention {id: 'I2'}) "
        "RETURN i.kind AS kind, i.fixes AS fixes, i.param_schedule AS schedule, i.param_change AS change, "
        "i.start AS start, "
        "COLLECT { MATCH (i)-[:APPLIED_TO]->(a:AHU) RETURN a.id ORDER BY a.id } AS units, "
        "COLLECT { MATCH (i)-[:APPLIED_TO]->(z:Zone) RETURN z.id ORDER BY z.id } AS zones"
    ).fetchall()
    fix = campus.interventions[1]
    assert (row["kind"], row["fixes"], row["schedule"], row["change"]) == (
        "schedule_change",
        None,
        "teaching_break_setback",
        "setpoint",
    )
    assert row["start"] == dt.date(2026, 1, 4)
    assert row["units"] == ["LH-AHU-1", "LH-AHU-2"] and row["zones"] == sorted(fix.entities["zones"])


def test_every_check_passes_after_the_interventions(applied: relate.Connection) -> None:
    for check in Catalog.load(REPO / "queries").of_kind("checks"):
        assert applied.execute(check.statement).fetchall() == [], check.id
