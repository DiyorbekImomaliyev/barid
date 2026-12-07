"""The fdd_* catalogue queries on faults written by the rules into the fixture campus."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import relate

from barid.catalog import Catalog
from barid.fdd.config import FddConfig
from barid.fdd.engine import fault_records, run_rules
from barid.fdd.rules import rules_for
from barid.fdd.series import FrameSource
from barid.fdd.writer import write_run
from barid.schema import stamp_labels
from barid.store import open_store

Frame = Callable[..., pd.DataFrame]
CATALOG = Catalog.load(Path(__file__).resolve().parents[2] / "queries")
AHU_FAULT = "ahu_sat_high_cooling_saturated"

LEDGER = """
MATCH (f:Fault {rule_id: $rule}), (a:AHU {id: 'A1'}), (s:Site {id: 'S'})
CREATE (:Judgment {id: 'J1', model: 'test', claim: 'coil fouled', status: 'proposed'})-[:ABOUT]->(f),
       (:Intervention {id: 'I1', action: 'clean the coil', status: 'proposed'})-[:APPLIED_TO]->(a),
       (:Event {id: 'EV-CLOSED', kind: 'holiday', name: 'Closure',
                start: date('2026-01-05'), end: date('2026-01-06')})-[:AFFECTS]->(s)
"""


@pytest.fixture
def faulty(campus: relate.Connection, frame_factory: Frame) -> relate.Connection:
    """The fixture campus with an open capacity fault on A1 and an open cold-zone fault on Z1,
    labelled as a built store is (``primary_label``, ``Addressable``)."""
    frame = frame_factory()
    late = frame.index >= frame.index[0] + pd.Timedelta(hours=1)
    frame.loc[late, "ccv_cmd"] = 1.0
    frame.loc[late, "sat"] = frame["sat_sp"] + 3.5
    frame["z1_temp"] = 20.0
    config = FddConfig()
    result = run_rules(campus, FrameSource(frame), config, rules=rules_for([AHU_FAULT, "zone_too_cold"]))
    write_run(campus, result, fault_records(result, config), config)
    campus.execute(LEDGER, {"rule": AHU_FAULT}).consume()
    stamp_labels(campus)
    return campus


def _run(db: relate.Connection, query: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute(CATALOG.get(query).statement, params).fetchall()]


def test_open_faults(faulty: relate.Connection) -> None:
    rows = _run(faulty, "fdd_open_faults", building=None, min_severity=None, limit=10)
    by_rule = {r["fault"].split(":")[0]: r for r in rows}
    assert set(by_rule) == {AHU_FAULT, "zone_too_cold"}
    ahu = by_rule[AHU_FAULT]
    assert (ahu["equipment"], ahu["equipment_label"], ahu["buildings"]) == ("A1", "AHU", ["B"])
    assert (ahu["zones"], sorted(ahu["rooms"]), ahu["courses"], ahu["judgments"]) == (
        ["Z1", "Z2"],
        ["R1", "R2"],
        1,
        1,
    )
    assert [r["severity"] for r in rows] == sorted((r["severity"] for r in rows), reverse=True)
    assert _run(faulty, "fdd_open_faults", building="elsewhere", min_severity=None, limit=10) == []
    assert _run(faulty, "fdd_open_faults", building="B", min_severity=1.1, limit=10) == []


def test_blast_radius_ranks_upstream_units(faulty: relate.Connection) -> None:
    rows = _run(faulty, "fdd_blast_radius", building="B", rules=None, limit=10)
    ranked = [(r["candidate"], r["symptomatic_zones"], r["served_zones"], r["own_faults"]) for r in rows]
    assert ranked == [("V1", 1, 1, []), ("A1", 1, 2, [AHU_FAULT]), ("E1", 1, 2, [])]
    assert {(r["total_symptomatic"], r["scope_zones"]) for r in rows} == {(1, 2)}
    assert [(r["lift"], r["evidence"]) for r in rows] == [(2.0, "single"), (1.0, "single"), (1.0, "single")]
    assert (
        _run(faulty, "fdd_blast_radius", building=None, rules=["zone_overcooled_unscheduled"], limit=5) == []
    )


TREE = """
CREATE (p:CoolingPlant {id: 'P'}), (e:ETS {id: 'E'}), (a:AHU {id: 'A'}), (b:AHU {id: 'B'})
CREATE (p)-[:SUPPLIES_ETS]->(e), (e)-[:CHW_SUPPLIES]->(a), (e)-[:CHW_SUPPLIES]->(b)
WITH a, b
UNWIND range(1, 6) AS i
CREATE (v:VAV {id: 'V' + i})-[:SERVES]->(z:Zone {id: 'Z' + i})
WITH a, b, i, v, z
CALL (a, b, i, v) { WITH a, b, i, v WHERE i <= 2 CREATE (a)-[:FEEDS]->(v) }
CALL (a, b, i, v) { WITH a, b, i, v WHERE i > 2 CREATE (b)-[:FEEDS]->(v) }
CALL (i, z) {
  WITH i, z WHERE i IN [1, 2, 4]
  CREATE (:Fault:Finding {id: 'cold:Z' + i, status: 'open'})-[:ON]->(z)
}
"""
"""A plant and its ETS above two air units: A feeds two zones, B four. Zones 1, 2 and 4 are cold, half
of the six: A is above two cold zones of its two, the trunk above three of six, B above one of four."""


def test_blast_radius_ranks_a_shared_suspect_over_the_trunk() -> None:
    db = open_store(":memory:")
    db.execute(TREE).consume()
    stamp_labels(db)
    rows = _run(db, "fdd_blast_radius", building=None, rules=None, limit=10)
    assert [(r["candidate"], r["evidence"], r["lift"]) for r in rows] == [
        ("A", "shared", 2.0),
        ("V1", "single", 2.0),
        ("V2", "single", 2.0),
        ("V4", "single", 2.0),
        ("B", "single", 0.5),
        ("E", "chance", 1.0),
        ("P", "chance", 1.0),
    ]
    trunk = rows[-1]
    assert (trunk["symptomatic_zones"], trunk["expected_zones"], trunk["total_symptomatic"]) == (3, 3.0, 3)
    db.close()


def test_fault_search_places_hits_in_the_topology(faulty: relate.Connection) -> None:
    rows = _run(faulty, "fdd_fault_search", text="cooling capacity", building=None, status=None, limit=5)
    hit = next(r for r in rows if r["equipment"] == "A1")
    assert (hit["upstream"], hit["buildings"], hit["zones"]) == (["E1"], ["B"], ["Z1", "Z2"])
    assert hit["open_on_same_equipment"] == 0
    assert hit["score"] > 0
    assert _run(faulty, "fdd_fault_search", text="supply", building="B", status="resolved", limit=5) == []


def test_fault_context_gathers_the_evidence(faulty: relate.Connection) -> None:
    (fault,) = [
        r["fault"]
        for r in _run(faulty, "fdd_fault_search", text="APAR*", building=None, status="open", limit=5)
    ]
    (row,) = _run(faulty, "fdd_fault_context", fault=fault)
    assert row["rule"]["id"] == AHU_FAULT and "eps_t" in row["rule"]["thresholds"]
    assert {p["stream_id"] for p in row["points"]} >= {"sat", "fan", "ccv_cmd"}
    assert next(p for p in row["points"] if p["stream_id"] == "sat_bad")["quality"] == "unreliable"
    assert row["upstream"] == ["E1"]
    assert [z["id"] for z in row["zones"]] == ["Z1", "Z2"]
    assert {r["id"]: r["courses"] for r in row["rooms"]} == {"R1": 1, "R2": 0}
    assert [e["id"] for e in row["events"]] == ["EV-CLOSED"], "Ramadan and National Day do not overlap"
    assert [j["id"] for j in row["judgments"]] == ["J1"]
    assert [i["id"] for i in row["interventions"]] == ["I1"]
    assert row["other_faults"] == []
    assert _run(faulty, "fdd_fault_context", fault="nope") == []
