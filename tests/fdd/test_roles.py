"""The role table and the binding queries agree, and unevaluable rules say what they lack."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import relate

from barid.fdd.binding import QUERIES, bind, rule_queries
from barid.fdd.roles import (
    AHU_ROLES,
    PART_ROLES,
    SIGNAL_RULES,
    evaluability_markdown,
    evaluable_ahus,
    not_evaluable,
    rule_evaluability,
    unbound_reasons,
)
from barid.fdd.rules import REGISTRY, RuleSpec
from barid.schema import Label, Rel
from barid.store import merge_nodes, merge_relationships, open_store
from barid.twin.brick_coverage import Source, coverage, coverage_markdown

AHU_RULES = [r for r in REGISTRY if r.equipment is Label.AHU]


@dataclass(frozen=True, slots=True)
class Variant:
    brick_class: str
    part: str
    air_path: bool = False


def _accepted(rule: RuleSpec, role: str) -> Iterator[Variant]:
    spec = AHU_ROLES[role]
    parts = spec.parts or ("",)
    yield from (Variant(c, p) for c in spec.classes for p in parts)
    if spec.parts:
        mapped = [part for part, to in PART_ROLES.items() if to in spec.parts]
        yield from (Variant(c, p) for c in spec.classes for p in mapped)
        if "Supply_Fan" in spec.parts:
            yield Variant(spec.classes[0], "Fan", air_path=True)
    if rule.id in SIGNAL_RULES:
        yield from (Variant(c, p) for c in spec.signal_classes for p in parts)


def _refused(rule: RuleSpec, role: str) -> Iterator[Variant]:
    spec = AHU_ROLES[role]
    if rule.id not in SIGNAL_RULES:
        yield from (Variant(c, "") for c in spec.signal_classes)
    if spec.parts and "Supply_Fan" in spec.parts:
        yield Variant(spec.classes[0], "Fan")
        yield Variant(spec.classes[0], "Return_Fan")


def _base(role: str) -> Variant:
    spec = AHU_ROLES[role]
    return Variant(spec.classes[0], (spec.parts or ("",))[0])


@dataclass
class Graph:
    db: relate.Connection
    expected: dict[str, dict[str, tuple[str, str] | None]]
    """Per rule, per AHU built for it: the role and stream it must bind, or None if it must not bind."""


def _add_ahu(db: relate.Connection, ahu: str, points: dict[str, Variant]) -> dict[str, str]:
    merge_nodes(db, Label.AHU, [{"id": ahu}])
    merge_nodes(db, Label.VAV, [{"id": f"{ahu}-V"}])
    merge_nodes(db, Label.ZONE, [{"id": f"{ahu}-Z"}])
    merge_relationships(db, Rel.FEEDS, Label.AHU, Label.VAV, [{"src": ahu, "dst": f"{ahu}-V"}])
    merge_relationships(db, Rel.SERVES, Label.VAV, Label.ZONE, [{"src": f"{ahu}-V", "dst": f"{ahu}-Z"}])
    merge_relationships(db, Rel.HAS_ZONE, Label.FLOOR, Label.ZONE, [{"src": "F", "dst": f"{ahu}-Z"}])
    streams: dict[str, str] = {}
    rows: list[dict[str, object]] = []
    for role, v in points.items():
        stream = f"{ahu}:{role}"
        part_id = f"{ahu}-{v.part}" if v.part else None
        rows.append(
            {"id": stream, "stream_id": stream, "brick_class": v.brick_class, "part_class": v.part or None}
            | ({"part": part_id} if part_id else {})
        )
        if part_id:
            merge_nodes(db, Label.EQUIPMENT, [{"id": part_id, "brick_class": v.part}])
            merge_relationships(db, Rel.HAS_PART, Label.AHU, Label.EQUIPMENT, [{"src": ahu, "dst": part_id}])
            if v.air_path:
                merge_relationships(
                    db, Rel.SUPPLIES, Label.EQUIPMENT, Label.VAV, [{"src": part_id, "dst": f"{ahu}-V"}]
                )
        streams[role] = stream
    merge_nodes(db, Label.POINT, rows)
    merge_relationships(
        db, Rel.POINT_OF, Label.POINT, Label.AHU, [{"src": r["id"], "dst": ahu} for r in rows]
    )
    return streams


@pytest.fixture(scope="module")
def graph() -> Graph:
    db = open_store(":memory:")
    merge_nodes(db, Label.SITE, [{"id": "S", "tz": "Asia/Qatar", "weekend_dows": [5, 6]}])
    merge_nodes(db, Label.BUILDING, [{"id": "B"}])
    merge_nodes(db, Label.FLOOR, [{"id": "F"}])
    merge_relationships(db, Rel.LOCATED_AT, Label.BUILDING, Label.SITE, [{"src": "B", "dst": "S"}])
    merge_relationships(db, Rel.HAS_FLOOR, Label.BUILDING, Label.FLOOR, [{"src": "B", "dst": "F"}])
    db.execute(
        "CREATE (e:Event {id: 'R', kind: 'ramadan', start: datetime('2026-02-18T00:00:00+03:00'), "
        "end: datetime('2026-03-20T00:00:00+03:00')}) "
        "WITH e MATCH (s:Site {id: 'S'}) CREATE (e)-[:AFFECTS]->(s)"
    ).consume()
    expected: dict[str, dict[str, tuple[str, str] | None]] = {r.id: {} for r in AHU_RULES}
    for rule in AHU_RULES:
        for role in rule.required:
            cases = [(v, True) for v in _accepted(rule, role)] + [(v, False) for v in _refused(rule, role)]
            for i, (variant, binds) in enumerate(cases):
                ahu = f"{rule.id}|{role}|{i}"
                points = {r: _base(r) for r in rule.required} | {role: variant}
                streams = _add_ahu(db, ahu, points)
                expected[rule.id][ahu] = (role, streams[role]) if binds else None
    return Graph(db, expected)


@pytest.mark.parametrize("rule", AHU_RULES, ids=lambda r: r.id)
def test_binding_queries_accept_exactly_the_role_table(graph: Graph, rule: RuleSpec) -> None:
    built = graph.expected[rule.id]
    bound = {b.equipment_id: b for b in bind(graph.db, [rule], rule_queries()) if b.equipment_id in built}
    for ahu, want in built.items():
        if want is None:
            assert ahu not in bound, f"{ahu} must not bind"
        else:
            role, stream = want
            assert ahu in bound, f"{ahu} must bind"
            assert bound[ahu].roles[role] == stream
    evaluable = evaluable_ahus(graph.db)[rule.id] & set(built)
    assert evaluable == set(bound), "the role table and the binding query disagree"


def test_evaluability_counts_extensions_and_names_what_is_missing() -> None:
    db = open_store(":memory:")
    bts_like = {
        "fan": Variant("Fan_Status", "Supply_Fan"),
        "sat": Variant("Supply_Air_Temperature_Sensor", ""),
        "sat_sp": Variant("Supply_Air_Temperature_Setpoint", ""),
        "ccv_cmd": Variant("Cooling_Command", ""),
        "ccv_pos": Variant("Valve_Position_Sensor", "Chilled_Water_Valve"),
    }
    _add_ahu(db, "BTS-like", bts_like)
    _add_ahu(db, "LBNL-like", {"fan": Variant("Fan_On_Off_Status", "Fan"), "sat": bts_like["sat"]})
    counts = rule_evaluability(db)
    assert counts["ahus"] == 2
    assert counts["ahu_sat_high_cooling_saturated:before"] == 0
    assert counts["ahu_sat_high_cooling_saturated:after"] == 1
    assert counts["ahu_sat_high_cooling_saturated:via:Cooling_Command as the cooling signal"] == 1
    assert counts["ahu_cooling_valve_not_tracking:missing:ccv_cmd"] == 2
    assert counts["ahu_cooling_on_weekend:missing:fan"] == 1
    reasons = unbound_reasons(db, ["ahu_cooling_valve_not_tracking", "ahu_cooling_on_weekend"])
    assert reasons["ahu_cooling_valve_not_tracking"] == "not evaluable: no valve command point on 2 of 2 AHUs"
    assert reasons["ahu_cooling_on_weekend"] == "not evaluable: no supply-fan status point on 1 of 2 AHUs"
    text = "\n".join(evaluability_markdown({"bts": counts}))
    assert "| `ahu_sat_high_cooling_saturated` | 0 → 1 |" in text
    assert "not evaluable: no valve command point (2)" in text
    (saturated,) = [r for r in AHU_RULES if r.id == "ahu_sat_high_cooling_saturated"]
    assert not_evaluable(saturated, "ccv_cmd") == "not evaluable: no valve command or cooling command point"


_TWO_FANS = """
@prefix brick: <https://brickschema.org/schema/Brick#> .
@prefix ex: <urn:barid-test#> .
ex:AHU1 a brick:AHU ; brick:hasPart ex:Fan1, ex:Fan2 ; brick:feeds ex:VAV1 ;
    brick:hasPoint ex:SAT, ex:SATSP, ex:CC .
ex:Fan1 a brick:Fan ; brick:hasPoint ex:F1 {path} .
ex:Fan2 a brick:Fan ; brick:hasPoint ex:F2 .
ex:VAV1 a brick:VAV .
ex:SAT a brick:Supply_Air_Temperature_Sensor .
ex:SATSP a brick:Supply_Air_Temperature_Setpoint .
ex:CC a brick:Cooling_Command .
ex:F1 a brick:Fan_Status .
ex:F2 a brick:Fan_Status .
"""


@pytest.mark.parametrize(("path", "after"), [("; brick:feeds ex:VAV1", "0 → 1"), ("", "0")])
def test_coverage_reports_rule_evaluability(tmp_path: Path, path: str, after: str) -> None:
    """Two plain fans: only the one whose air path reaches the VAV is the supply fan."""
    source = Source(
        "demo", "Demo", "test", True, lambda _raw: [("DEMO", lambda: _TWO_FANS.format(path=path))]
    )
    payload = coverage(tmp_path, QUERIES, [source])
    counts = payload["sources"]["demo"]["rule_evaluability"]
    assert counts["ahus"] == 1
    text = coverage_markdown(payload)
    assert "## Rule evaluability" in text
    assert f"| `ahu_sat_high_cooling_saturated` | {after} |" in text
    if not path:
        assert "not evaluable: no supply-fan status point (1)" in text
