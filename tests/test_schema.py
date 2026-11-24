"""The schema contract: it applies, it is idempotent, and the graph type rejects bad writes."""

from __future__ import annotations

from pathlib import Path

import pytest
import relate

from barid.schema import DAY_PROFILE_DIM, Label, Rel, apply_schema, split_statements
from barid.store import open_store


@pytest.fixture
def db() -> relate.Connection:
    return open_store(":memory:")


def test_apply_is_idempotent(db: relate.Connection) -> None:
    assert apply_schema(db) > 0  # second application on top of open_store's first


def test_split_statements_drops_comments() -> None:
    script = "// header\nCREATE (a);\n  // note\nMATCH (n) RETURN n;\n"
    assert split_statements(script) == ["CREATE (a)", "MATCH (n) RETURN n"]


_DAY_TYPES = ("closed", "saturday", "ramadan", "term", "break")
_SCHEDULE = (
    "{id: 'S', name: 'office', building: 'B', "
    + f"precedence: {list(_DAY_TYPES)}, "
    + ", ".join(f"{d}_start_min: [], {d}_end_min: []" for d in _DAY_TYPES)
    + "}"
)


def test_operating_schedule_is_accepted(db: relate.Connection) -> None:
    db.execute(
        f"CREATE (:Building {{id: 'B'}})-[:HAS_OPERATING_SCHEDULE]->(:OperatingSchedule {_SCHEDULE})"
    ).consume()
    db.execute("MATCH (s:OperatingSchedule) SET s.term_start_min = [360], s.term_end_min = [1230]").consume()
    db.execute(
        "CREATE (:Intervention {id: 'I', action: 'a', status: 'approved', start: date('2025-01-12')})"
    ).consume()
    row = db.execute(
        "MATCH (:Building)-[:HAS_OPERATING_SCHEDULE]->(s:OperatingSchedule) RETURN s.term_start_min[0] AS m"
    ).single()
    assert row["m"] == 360


def test_valid_topology_is_accepted(db: relate.Connection) -> None:
    db.execute(
        f"CREATE (:{Label.AHU} {{id: 'AHU-1'}})-[:{Rel.FEEDS}]->(:{Label.VAV} {{id: 'VAV-1'}})"
    ).consume()
    assert db.execute("MATCH (:AHU)-[:FEEDS]->(v:VAV) RETURN count(v) AS n").single()["n"] == 1


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("CREATE (:Zone {id: 'Z'})-[:FEEDS]->(:VAV {id: 'V'})", id="wrong-endpoint"),
        pytest.param("CREATE (:Meter {id: 'M', kind: 'chilledwater'})", id="missing-unit"),
        pytest.param(
            "CREATE (:DayProfile {id: 'D', day: date('2026-07-01'), shape: vector([1.0, 2.0], 2, FLOAT32)})",
            id="wrong-vector-dim",
        ),
        pytest.param(
            "CREATE (:Intervention {id: 'I', action: 'a', status: 'approved', start: '2025-01-12'})",
            id="intervention-start-not-a-date",
        ),
        pytest.param(
            f"CREATE (:OperatingSchedule {_SCHEDULE[:-1]}, term_start_min: ['six']}})",
            id="schedule-minutes-not-integers",
        ),
        pytest.param(
            "CREATE (:OperatingSchedule {id: 'S', name: 'office', building: 'B'})", id="schedule-incomplete"
        ),
        pytest.param(
            f"CREATE (:Zone {{id: 'Z'}})-[:HAS_OPERATING_SCHEDULE]->(:OperatingSchedule {_SCHEDULE})",
            id="schedule-owned-by-zone",
        ),
    ],
)
def test_graph_type_rejects_invalid_writes(db: relate.Connection, statement: str) -> None:
    with pytest.raises(relate.Error):
        db.execute(statement).consume()


@pytest.mark.parametrize(
    ("label", "props"),
    [
        ("Building", ""),
        ("Point", ""),
        ("Course", ""),
        ("QueryRun", ", query_id: 'q'"),
        ("Client", ""),
        ("OperatingSchedule", ", " + _SCHEDULE[1:-1].split(", ", 1)[1]),
        ("Equipment", ""),
        ("Location", ""),
        ("Collection", ""),
        ("Entity", ""),
    ],
)
def test_unique_ids_are_enforced_after_reapply(db: relate.Connection, label: str, props: str) -> None:
    # Regression: ALTER CURRENT GRAPH TYPE SET replaces standalone constraints, so keys
    # must live in the graph type and survive re-application on every open.
    apply_schema(db)
    db.execute(f"CREATE (:{label} {{id: 'X'{props}}})").consume()
    with pytest.raises(relate.Error):
        db.execute(f"CREATE (:{label} {{id: 'X'{props}}})").consume()


def test_schedule_requires_time_window(db: relate.Connection) -> None:
    db.execute("CREATE (:Course {id: 'C1'}), (:Room {id: 'R1'})").consume()
    with pytest.raises(relate.Error):
        db.execute(
            "MATCH (c:Course {id: 'C1'}), (r:Room {id: 'R1'}) CREATE (c)-[:SCHEDULED_IN {dow: 1}]->(r)"
        ).consume()


def test_schema_and_indexes_persist_across_reopen(tmp_path: Path) -> None:
    path = tmp_path / "store"
    open_store(path).close()
    db = open_store(path)
    names = {row["name"] for row in db.execute("SHOW INDEXES").fetchall()}
    assert {"day_profile_shape", "fault_text"} <= names
    db.execute("CREATE (:Building {id: 'B1'})").consume()
    with pytest.raises(relate.Error):
        db.execute("CREATE (:Building {id: 'B1'})").consume()


def test_day_profile_vector_search(db: relate.Connection) -> None:
    shape = [float(h) for h in range(DAY_PROFILE_DIM)]
    db.execute(
        "CREATE (:Meter {id: 'M', kind: 'chilledwater', unit: 'kWh'})-[:HAS_DAY]->"
        "(:DayProfile {id: 'D1', day: date('2026-07-01'), kwh: 1.0, building: 'B1', season: 'summer',"
        " dow: 3, shape: vector($shape, 24, FLOAT32)})",
        {"shape": shape},
    ).consume()
    rows = db.execute(
        "MATCH (d:DayProfile) SEARCH d IN (VECTOR INDEX day_profile_shape FOR $q "
        "WHERE d.building = 'B1' LIMIT 5) SCORE AS score RETURN d.id AS id, score",
        {"q": shape},
    ).fetchall()
    assert rows[0]["id"] == "D1"
    assert rows[0]["score"] == pytest.approx(1.0)
