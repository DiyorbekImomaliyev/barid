"""The schema contract: it applies, it is idempotent, and the graph type rejects bad writes."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate

from barid.schema import (
    DAY_PROFILE_DIM,
    PRIMARY_LABELS,
    SCHEMA_VERSION,
    UMBRELLA_LABELS,
    Label,
    Rel,
    apply_schema,
    primary_label,
    split_statements,
    stamp_labels,
)
from barid.store import open_store

REPO = Path(__file__).resolve().parents[1]
SCHEMA_DIR = REPO / "src" / "barid" / "schema"
_AT = "datetime('2026-12-01T02:07:00[Asia/Qatar]')"


@pytest.fixture
def db() -> relate.Connection:
    return open_store(":memory:")


def test_apply_is_idempotent(db: relate.Connection) -> None:
    assert apply_schema(db) > 0  # second application on top of open_store's first


def test_schema_version() -> None:
    assert SCHEMA_VERSION == "2.1.0"


def test_every_index_in_the_script_exists(db: relate.Connection) -> None:
    script = (SCHEMA_DIR / "schema.cypher").read_text(encoding="utf-8")
    named = set(re.findall(r"CREATE (?:VECTOR |FULLTEXT )?INDEX (\w+) IF NOT EXISTS", script))
    present = {row["name"] for row in db.execute("SHOW INDEXES").fetchall()}
    assert named <= present
    assert {
        "stream_health",
        "feedback_valid_from",
        "feedback_valid_to",
        "feedback_text",
        "feedback_review_at",
        "search_entry_embedding",
        "search_entry_text",
        "inbox_state",
        "ledger_seq",
        "room_stay_arrive",
        "anomaly_day",
        "fed_round_round",
        "model_version_kind",
    } <= named


def _operators(plan: dict[str, Any]) -> Iterator[str]:
    node = plan.get("root", plan)
    yield str(node["operator"])
    for child in node.get("children") or ():
        yield from _operators(child)


def test_an_id_lookup_is_one_seek_on_the_addressable_key(db: relate.Connection) -> None:
    db.execute("UNWIND range(1, 500) AS i CREATE (:Zone {id: 'Z' + toString(i)})").consume()
    stamp_labels(db)
    cursor = db.execute("PROFILE MATCH (n:Addressable {id: $id}) RETURN n.id AS id", {"id": "Z42"})
    assert cursor.fetchall() == [{"id": "Z42"}]
    plan = cursor.consume().plan
    assert plan is not None
    operators = list(_operators(plan))
    assert any("IndexSeek" in op for op in operators) and not any("Scan" in op for op in operators)


def test_two_label_nodes_meet_declared_endpoints(db: relate.Connection) -> None:
    db.execute(
        f"CREATE (:Zone {{id: 'Z'}})-[:{Rel.HAS_ROOM}]->(:GuestRoom:Room {{id: 'R101', number: '101'}}), "
        f"(f:Fault:Finding {{id: 'F1', status: 'open'}})"
        f"-[:{Rel.DETECTED_BY}]->(:Rule {{id: 'H7', title: 't'}}), "
        f"(:InboxItem {{id: 'C-F1', state: 'new', opened_at: {_AT}, text_source: 'model', rank: 1}})"
        f"-[:{Rel.RAISED_FOR}]->(f)"
    ).consume()
    row = db.execute(
        "MATCH (:InboxItem)-[:RAISED_FOR]->(f:Finding)-[:DETECTED_BY]->(r) RETURN r.id AS r"
    ).single()
    assert row is not None and row["r"] == "H7"


_FEEDBACK = (
    f"id: 'FB', kind: 'note', text: 't', valid_from: {_AT}, recorded_at: {_AT}, by_role: 'operator', "
    "scope: 'zone', source_command: 'cmd'"
)
_FEEDBACK_WITHOUT_SCOPE = _FEEDBACK.replace(", scope: 'zone'", "")
_BASE: dict[str, str] = {
    "Feedback": _FEEDBACK,
    "Rule": "id: 'R', title: 't'",
    "InboxItem": f"id: 'C', state: 'new', opened_at: {_AT}, text_source: 'model', rank: 1",
    "Decision": f"id: 'D', kind: 'dismiss', role: 'operator', at: {_AT}, command_id: 'cmd'",
    "Intervention": "id: 'I', action: 'a', status: 'proposed'",
}


@pytest.mark.parametrize(
    ("label", "prop", "good", "bad"),
    [
        ("Feedback", "scope", "'unit'", "1"),
        ("Feedback", "by_role", "'engineer'", "true"),
        ("Feedback", "source_command", "'cmd-2'", "2"),
        ("Feedback", "review_at", "date('2026-12-08')", "'2026-12-08'"),
        ("Feedback", "closed_reason", "'retracted'", "0"),
        ("Feedback", "closed_by", "'cmd-3'", "3"),
        ("Rule", "safety_floor", "true", "'yes'"),
        ("InboxItem", "rank", "2", "'2'"),
        ("InboxItem", "rank_lowered_by", "'FB-1'", "1"),
        ("InboxItem", "conflict", "false", "'no'"),
        ("InboxItem", "review_due", "true", "1"),
        ("InboxItem", "effect_text", "'Approval resets one schedule.'", "1"),
        # The card as queries/commands/card_upsert writes it
        ("InboxItem", "title", "'AHU-1 runs out of hours'", "1"),
        ("InboxItem", "severity_level", "'high'", "3.0"),
        ("InboxItem", "zones", "['Z-1', 'Z-2']", "[1, 2]"),
        ("InboxItem", "simulated", "true", "'yes'"),
        ("InboxItem", "value_kwh", "120.5", "'120.5'"),
        ("InboxItem", "value_day_types", "['closed', 'saturday']", "'closed'"),
        ("Decision", "reason_code", "'expected_use'", "3"),
        # "Edit then approve" (declared, optional, unused until it ships)
        ("Intervention", "param_grid", "[24.0, 25.0, 26.0]", "['warm']"),
        ("Intervention", "preview_kwh_grid", "[1.5, 2.5]", "[1, 2]"),
        ("Intervention", "preview_worst_zone_c_grid", "[24.1]", "24.1"),
        ("Intervention", "param_min", "24.0", "'24'"),
        ("Decision", "param_value", "25.0", "'25'"),
    ],
)
def test_track_4_properties_are_declared(
    db: relate.Connection, label: str, prop: str, good: str, bad: str
) -> None:
    db.execute(f"CREATE (:{label} {{{_BASE[label]}}})").consume()
    db.execute(f"MATCH (n:{label}) SET n.{prop} = {good}").consume()
    with pytest.raises(relate.Error):
        db.execute(f"MATCH (n:{label}) SET n.{prop} = {bad}").consume()


def test_edit_then_approve_fields_are_unused() -> None:
    fields = re.compile(
        r"\b(param_name|param_min|param_max|param_grid|preview_kwh_grid|preview_worst_zone_c_grid|param_value)\b"
    )
    users = [
        path.relative_to(REPO).as_posix()
        for root in (REPO / "src", REPO / "queries")
        for path in root.rglob("*")
        if path.suffix in {".py", ".cypher"}
        and SCHEMA_DIR not in path.parents
        and fields.search(path.read_text(encoding="utf-8"))
    ]
    assert users == []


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
        pytest.param("CREATE (:GuestRoom:Room {id: 'R101'})", id="guest-room-without-number"),
        pytest.param(
            f"CREATE (:InboxItem {{id: 'C', state: 'new', opened_at: {_AT}, text_source: 'model', rank: 1}})"
            "-[:RAISED_FOR]->(:Fault {id: 'F', status: 'open'})",
            id="card-for-a-fault-without-finding",
        ),
        pytest.param(
            "CREATE (:InboxItem {id: 'C', state: 'new', opened_at: localdatetime('2026-12-01T02:07:00'), "
            "text_source: 'model', rank: 1})",
            id="card-opened-at-a-local-time",
        ),
        pytest.param(f"CREATE (:Feedback {{{_FEEDBACK_WITHOUT_SCOPE}}})", id="feedback-without-scope"),
        pytest.param(
            "CREATE (:RoomStay {id: 'RS', status: 'rented', arrive: '2026-12-01', "
            "depart: date('2026-12-02')})",
            id="stay-arrive-not-a-date",
        ),
        pytest.param(
            "CREATE (:Zone:Addressable {id: 'X'}), (:AHU:Addressable {id: 'X'})", id="addressable-id-twice"
        ),
        pytest.param(
            "CREATE (:Outcome {id: 'O', saved_kwh: 1.0})-[:MEASURED_ON]->(:Zone {id: 'Z'})",
            id="outcome-measured-on-a-zone",
        ),
        pytest.param(
            f"CREATE (:LedgerEvent {{id: 'E-S-0', seq: 0, kind: 'k', subject: 's', at: {_AT}, "
            "payload_json: '{}', prev_hash: ''})",
            id="ledger-event-without-hash",
        ),
        pytest.param(
            f"CREATE (:Decision {{id: 'D', kind: 'approve', role: 'engineer', at: {_AT}}})",
            id="decision-without-command",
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


# --- primary_label and Addressable ------------------------------------------------------------------


def test_primary_labels_cover_the_vocabulary_most_specific_first() -> None:
    assert set(PRIMARY_LABELS) == set(Label) - UMBRELLA_LABELS
    assert PRIMARY_LABELS.index(Label.GUEST_ROOM) < PRIMARY_LABELS.index(Label.ROOM)


@pytest.mark.parametrize(
    ("labels", "expected"),
    [
        (("Room", "GuestRoom", "Addressable"), "GuestRoom"),
        (("Finding", "Fault"), "Fault"),
        (("Addressable", "DataGap", "Finding"), "DataGap"),
        (("Federation",), "Federation"),
        (("Vendor",), "Vendor"),
        (("Vendor", "Addressable"), "Vendor"),
        (("Vendor", "Other"), None),
        (("Addressable",), None),
    ],
)
def test_primary_label_is_the_most_specific(labels: tuple[str, ...], expected: str | None) -> None:
    assert primary_label(labels) == expected


def test_stamp_labels_gives_every_node_its_labelling_once(db: relate.Connection) -> None:
    db.execute(
        "CREATE (:Zone {id: 'Z'}), (:GuestRoom:Room {id: 'R101', number: '101'}), "
        "(:Fault:Finding {id: 'F1', status: 'open'}), (:Vendor {id: 'V1'}), (:Vendor:Other), "
        "(:AHU {id: 'A1', primary_label: 'AHU'}), "
        "(:Bundle {id: 'store', title: 't', licence: 'l', sources: [], schema_version: '2.0.0'}), "
        "(:SearchEntry {id: 'SE-Z', kind: 'zone', title: 'Z', text: 'z', "
        "embedding: vector([1.0] + [i IN range(2, 384) | 0.0], 384, FLOAT32)})"
    ).consume()
    assert stamp_labels(db) > 0
    assert stamp_labels(db) == 0
    rows = db.execute(
        "MATCH (n) RETURN n.id AS id, n.primary_label AS primary, n:Addressable AS addressable ORDER BY id"
    ).fetchall()
    assert [(r["id"], r["primary"], r["addressable"]) for r in rows] == [
        ("A1", "AHU", True),
        ("F1", "Fault", True),
        ("R101", "GuestRoom", True),
        ("SE-Z", "SearchEntry", False),
        ("V1", "Vendor", True),
        ("Z", "Zone", True),
        ("store", "Bundle", False),
        (None, None, False),
    ]


def test_stamp_labels_refuses_an_id_two_nodes_share(db: relate.Connection) -> None:
    db.execute("CREATE (:Zone {id: 'X'}), (:AHU {id: 'X'})").consume()
    with pytest.raises(relate.Error):
        stamp_labels(db)
