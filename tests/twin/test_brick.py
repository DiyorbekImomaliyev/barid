"""Brick models map onto Barid's graph type: classes, endpoint-aware hops, points and checks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from _brick_model import MODEL
from typer.testing import CliRunner

from barid.catalog import Catalog
from barid.schema import Label, Rel
from barid.store import open_store
from barid.twin import cli
from barid.twin.brick import (
    INTERCHANGE_FORMAT,
    BrickModel,
    build_graph,
    label_for,
    map_model,
    parse,
    to_interchange,
)
from barid.twin.brick_classes import build_table, compact, hierarchy_from_table, load_hierarchy

REPO = Path(__file__).resolve().parents[2]
CHECKS = Catalog.load(REPO / "queries").of_kind("checks")


def test_compact_names() -> None:
    assert compact("https://brickschema.org/schema/Brick#AHU") == "AHU"
    assert compact("https://w3id.org/rec#Classroom") == "rec:Classroom"
    assert compact("http://example.org/x#Y") is None


def test_committed_table_spans_three_releases() -> None:
    tree = load_hierarchy()
    assert tree.releases == ("1.2.1", "1.4.4", "1.5.0")
    assert tree.versions["Chiller_Plant"] == ("1.5.0",)
    assert tree.is_a("RTU", "AHU") and tree.is_a("rec:Classroom", "rec:Room")
    assert tree.resolve("Speed_status") == "Speed_Status" and tree.resolve("Nope") is None
    assert tree.most_specific(["Equipment", "AHU"]) == "AHU"
    assert tree.most_specific(["Vendor_Thing"]) == "Vendor_Thing" and tree.most_specific([]) is None
    assert tree.depth("Vendor_Thing") == 0


def test_table_is_built_from_ontology_files(tmp_path: Path) -> None:
    ontology = tmp_path / "brick.ttl"
    ontology.write_text(
        """
        @prefix brick: <https://brickschema.org/schema/Brick#> .
        @prefix rec: <https://w3id.org/rec#> .
        @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
        brick:Equipment a owl:Class .
        brick:Fan a owl:Class ; rdfs:subClassOf brick:Equipment, [ a owl:Restriction ] .
        rec:OldFan a rdfs:Class ; brick:isReplacedBy brick:Fan .
        """
    )
    table = build_table({"9.9": ontology})
    assert table["classes"]["Fan"] == {"parents": ["Equipment"], "versions": ["9.9"]}
    assert table["classes"]["rec:OldFan"]["replaced_by"] == "Fan"
    assert hierarchy_from_table(table).is_a("rec:OldFan", "Equipment")


@pytest.mark.parametrize(
    ("brick_class", "label"),
    [
        ("Supply_Air_Temperature_Sensor", Label.POINT),
        ("Building_Electrical_Meter", Label.METER),
        ("RTU", Label.AHU),
        ("VAV", Label.VAV),
        ("Fan_Coil_Unit", Label.FCU),
        ("Chiller", Label.CHILLER),
        ("Chiller_Plant", Label.COOLING_PLANT),
        ("Chilled_Water_Thermal_Energy_Storage_Tank", Label.THERMAL_STORAGE),
        ("Supply_Fan", Label.EQUIPMENT),
        ("Site", Label.SITE),
        ("Building", Label.BUILDING),
        ("Floor", Label.FLOOR),
        ("HVAC_Zone", Label.ZONE),
        ("rec:Classroom", Label.ROOM),
        ("Space", Label.LOCATION),
        ("Chilled_Water_System", Label.COLLECTION),
        ("Vendor_Thing", Label.ENTITY),
        (None, Label.ENTITY),
    ],
)
def test_labels(brick_class: str | None, label: Label) -> None:
    assert label_for(brick_class, load_hierarchy()) == label


@pytest.fixture(scope="module")
def model() -> BrickModel:
    return map_model(parse(MODEL), "B1")


def test_relationships_take_the_hop_their_endpoints_denote(model: BrickModel) -> None:
    hops = {(k.rel, k.src.removeprefix("B1:"), k.dst.removeprefix("B1:")) for k in model.links}
    assert {
        (Rel.LOCATED_AT, "bldg", "site"),
        (Rel.HAS_FLOOR, "bldg", "f1"),
        (Rel.HAS_ZONE, "f1", "z1"),
        (Rel.HAS_ROOM, "z1", "r1"),
        (Rel.CHW_SUPPLIES, "ch1", "ahu1"),
        (Rel.SUPPLIES, "ch1", "pump"),
        (Rel.SUPPLIES, "pump", "ahu1"),
        (Rel.FEEDS, "ahu1", "vav1"),
        (Rel.SERVES, "vav1", "z1"),
        (Rel.HAS_PART, "ahu1", "sf"),
        (Rel.HAS_PART, "ahu1", "mystery"),
        (Rel.METERS, "m1", "bldg"),
        (Rel.POINT_OF, "sat", "ahu1"),
        (Rel.POINT_OF, "fan", "ahu1"),
        (Rel.POINT_OF, "odd", "ahu1"),
        (Rel.POINT_OF, "zt", "z1"),
    } == hops
    assert model.counts["dangling_relationships"] == 1 and model.counts["case_resolved"] == 1
    assert model.unmapped_predicates == {"regulates": 1}
    assert model.unknown_classes == {"https://example.org/vendor#Gizmo": 1}


def test_points_carry_streams_units_and_their_part(model: BrickModel) -> None:
    props = {e.id.removeprefix("B1:"): e.props for e in model.entities}
    assert props["sat"]["stream_id"] == "ts-sat"
    assert props["sat"]["unit"] == "DEG_C" and props["sat"]["part_class"] == ""
    assert props["fan"]["stream_id"] == "ts-fan" and props["fan"]["part_class"] == "Supply_Fan"
    assert props["fan"]["part"] == "B1:sf" and props["zt"]["stream_id"] == "ts-zt"
    assert props["odd"]["brick_class"] == "Speed_Status"
    assert (props["m1"]["kind"], props["m1"]["unit"]) == ("electricity", "KiloW-HR")
    assert props["r1"]["area_m2"] == 50.0 and props["bldg"]["floor_area_m2"] == 929.03
    assert props["bldg"]["name"] == "Building One" and props["r1"]["brick_class"] == "rec:Classroom"


def test_a_well_formed_model_passes_every_store_check(model: BrickModel) -> None:
    db = open_store(":memory:")
    written = build_graph(db, model)
    assert written["AHU"] == 1 and written["POINT_OF"] == 4
    failing = {q.id: len(db.execute(q.statement).fetchall()) for q in CHECKS}
    db.close()
    assert failing == dict.fromkeys(failing, 0)


def test_interchange_document(model: BrickModel) -> None:
    doc = to_interchange(model, source="b1.ttl", text=MODEL)
    assert doc["format"] == INTERCHANGE_FORMAT and doc["building"] == "B1"
    assert len(doc["nodes"]) == len(model.entities)
    assert all(None not in n["props"].values() for n in doc["nodes"])
    feeds = {"type": "FEEDS", "src": "B1:ahu1", "src_label": "AHU", "dst": "B1:vav1", "dst_label": "VAV"}
    assert feeds in doc["relationships"]
    json.dumps(doc)


def test_export_command(tmp_path: Path) -> None:
    source = tmp_path / "b1.ttl"
    source.write_text(MODEL)
    out = tmp_path / "b1.json"
    result = CliRunner().invoke(cli.app, ["brick-export", str(source), "--building", "B1", "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert json.loads(out.read_text())["source"]["file"] == "b1.ttl"


def test_brick_commands_need_the_downloads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "repo_root", lambda: tmp_path)
    runner = CliRunner()
    assert runner.invoke(cli.app, ["brick-classes"]).exit_code == 1
    (tmp_path / "queries").mkdir()
    assert runner.invoke(cli.app, ["brick-coverage"]).exit_code == 1
