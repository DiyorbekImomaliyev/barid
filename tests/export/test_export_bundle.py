"""Bundle export: files, manifest, budget, catalogue filtering, M&V and type round trip."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import relate

from barid.agent.search import write_entries
from barid.catalog import Catalog
from barid.export import Budget, ExportError, ExportOptions, export_connection, export_store
from barid.export.bundle import LEDGER_APPEND
from barid.export.sample import SAMPLE_ID, Sample
from barid.mv.impact import DEFAULT_FACTORS, MeterKind, impact
from barid.schema import SEARCH_DIM, Label, Rel
from barid.store import clone, merge_nodes, open_store

QUERIES = Path(__file__).resolve().parents[2] / "queries"
READ_QUERY = """// ---
// id: zones_per_ahu
// title: Zones per air handler
// description: How many zones each AHU serves.
// params:
//   limit: Maximum rows
// ---
MATCH (a:AHU)-[:FEEDS]->(:VAV)-[:SERVES]->(z:Zone)
RETURN a.id AS ahu, count(z) AS zones ORDER BY zones DESC LIMIT $limit
"""

WRITE_QUERY = """// ---
// id: tag_faults
// title: Tag faults
// description: Writes, so it must never reach the browser.
// ---
MATCH (f:Fault) SET f.tagged = true RETURN count(f) AS n LIMIT 1
"""


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def _export(sample: Sample, out: Path, options: ExportOptions | None = None) -> dict[str, Any]:
    db = open_store(sample.path, read_only=True)
    try:
        return export_connection(
            db,
            out,
            dataset_id=out.name,
            source_name="sample",
            options=options or ExportOptions(),
            mv=sample.mv,
        )
    finally:
        db.close()


def test_bundle_files_and_manifest(sample: Sample, out: Path) -> None:
    manifest = _export(sample, out)
    assert sorted(p.name for p in out.iterdir()) == [
        "catalog.json",
        "commands.json",
        "manifest.json",
        "nodes.jsonl",
        "proofs.json",
        "rels.jsonl",
        "series.json",
        "sessions.json",
    ]
    nodes, rels = _lines(out / "nodes.jsonl"), _lines(out / "rels.jsonl")
    assert manifest["counts"]["nodes"] == len(nodes)
    assert manifest["counts"]["relationships"] == len(rels)
    assert manifest["id"] == SAMPLE_ID
    assert manifest["title"] == "Barid sample campus"
    assert manifest["simulated"] is True
    provenance = manifest["provenance"]
    assert (provenance["licence"], provenance["licence_from"]) == ("Apache-2.0", "bundle")
    assert manifest["types"]["vectors"] == {"shape": 24}
    assert "day" in manifest["types"]["dates"]
    assert "loc" in manifest["types"]["points"]
    assert "floor_area_m2" in manifest["types"]["floats"]
    assert any(s.startswith("ALTER CURRENT GRAPH TYPE") for s in manifest["schema"])
    assert manifest["digest"].startswith("sha256:")
    ids = {node["id"] for node in nodes}
    assert all(rel["s"] in ids and rel["t"] in ids for rel in rels)


def test_the_manifest_words_the_conversion_chain_as_a_measured_saving_does(sample: Sample, out: Path) -> None:
    manifest = _export(sample, out)
    assert manifest["impact_assumptions"] == impact(1.0, MeterKind.CHILLED_WATER).assumptions
    for source in (DEFAULT_FACTORS.plant_source, DEFAULT_FACTORS.grid_source, DEFAULT_FACTORS.tariff_source):
        assert source in manifest["impact_assumptions"]


def test_export_is_deterministic(sample: Sample, tmp_path: Path) -> None:
    first, second = tmp_path / "a" / "sample", tmp_path / "b" / "sample"
    _export(sample, first)
    _export(sample, second)
    for name in (
        "manifest.json",
        "nodes.jsonl",
        "rels.jsonl",
        "series.json",
        "catalog.json",
        "commands.json",
        "proofs.json",
    ):
        assert (first / name).read_bytes() == (second / name).read_bytes(), name


def test_commands_carry_each_command_statement_and_the_ledger_append(sample: Sample, tmp_path: Path) -> None:
    """The browser's copy applies a command with the statement Python uses, read from the bundle."""
    out = tmp_path / "data" / "sample"
    manifest = _export(sample, out, ExportOptions(queries=QUERIES))
    assert manifest["files"]["commands"] == "commands.json"
    exported = json.loads((out / "commands.json").read_text("utf-8"))["commands"]
    source = {q.id: q for q in Catalog.load(QUERIES).of_kind("commands")}
    assert [c["id"] for c in exported] == sorted(c["id"] for c in exported)
    assert {"card_upsert", "card_verify"}.isdisjoint(c["id"] for c in exported), (
        "the agent's writes stay behind"
    )
    assert {LEDGER_APPEND, "card_memory"} <= {c["id"] for c in exported}
    for entry in exported:
        query = source[entry["id"]]
        assert (entry["statement"], entry["params"], entry["fingerprint"]) == (
            query.statement,
            dict(query.params),
            query.fingerprint,
        )
    kinds = sorted(k for c in exported for k in c["meta"].get("commands", []))
    schema = json.loads((QUERIES / "contract" / "command.schema.json").read_text("utf-8"))
    assert kinds == sorted(k for branch in schema["oneOf"] for k in branch["properties"]["kind"]["enum"])


def test_a_bundle_without_a_query_root_has_no_commands(sample: Sample, out: Path) -> None:
    _export(sample, out)
    assert json.loads((out / "commands.json").read_text("utf-8")) == {"commands": []}


def test_day_profiles_then_points_fill_the_budget_and_core_is_kept(sample: Sample, out: Path) -> None:
    manifest = _export(sample, out, ExportOptions(budget=Budget(max_nodes=200, profile_days=30)))
    subset = manifest["subset"]
    core, profiles = subset["core"]["exported"], subset["day_profiles"]["exported"]
    assert subset["day_profiles"]["days_per_meter"] == min(30, (200 - core) // 6)
    assert subset["points"]["exported"] == min(43, 200 - core - profiles)
    assert manifest["counts"]["nodes"] <= 200
    assert manifest["store_counts"]["labels"]["DayProfile"] == 720

    tiny = _export(sample, out, ExportOptions(budget=Budget(max_nodes=10)))
    assert tiny["subset"]["core"]["exported"] > 10
    assert tiny["subset"]["points"]["exported"] == 0
    assert tiny["subset"]["day_profiles"]["exported"] == 0


def test_search_entries_are_exported_in_full_beside_the_budget_in_id_order(
    sample: Sample, out: Path, tmp_path: Path
) -> None:
    budget = ExportOptions(budget=Budget(max_nodes=200, profile_days=30))
    plain = _export(sample, out, budget)["subset"]
    searchable = Sample(path=clone(sample.path, tmp_path / "searchable"), mv=sample.mv)
    db = open_store(searchable.path)
    try:
        written = write_entries(db)["SearchEntry"]
    finally:
        db.close()
    manifest = _export(searchable, out, budget)
    subset = manifest["subset"]
    assert written > 10
    assert subset["search_entries"] == {"exported": written, "total": written}
    assert plain.pop("search_entries") == {"exported": 0, "total": 0}
    assert {k: subset[k] for k in plain} == plain
    entries = [n["id"] for n in _lines(out / "nodes.jsonl") if Label.SEARCH_ENTRY in n["labels"]]
    assert len(entries) == written and entries == sorted(entries)
    assert manifest["types"]["vectors"] == {"embedding": SEARCH_DIM, "shape": 24}
    described = [r for r in _lines(out / "rels.jsonl") if r["type"] == Rel.DESCRIBES]
    assert len(described) == written


def test_recent_profiles_are_chosen(sample: Sample, out: Path) -> None:
    _export(sample, out, ExportOptions(budget=Budget(profile_days=3)))
    days = {n["props"]["day"] for n in _lines(out / "nodes.jsonl") if "DayProfile" in n["labels"]}
    assert days == {"2026-08-26", "2026-08-27", "2026-08-28"}


def test_series_hold_daily_totals_and_mv(sample: Sample, out: Path) -> None:
    _export(sample, out, ExportOptions(series_days=10))
    series = json.loads((out / "series.json").read_text("utf-8"))
    assert len(series["meters"]) == 6
    assert all(len(meter["days"]) == 10 for meter in series["meters"])
    electricity = next(m for m in series["meters"] if m["id"] == "SMP-B2-EM")
    assert electricity["targets"] == ["SMP-B2"]
    assert len(series["mv"]) == 120
    assert series["mv"][0]["lower"] < series["mv"][0]["baseline"] < series["mv"][0]["upper"]


def test_catalogue_keeps_reads_and_drops_writes(sample: Sample, out: Path, tmp_path: Path) -> None:
    queries = tmp_path / "queries"
    (queries / "catalog").mkdir(parents=True)
    (queries / "catalog" / "zones_per_ahu.cypher").write_text(READ_QUERY, "utf-8")
    (queries / "catalog" / "tag_faults.cypher").write_text(WRITE_QUERY, "utf-8")
    manifest = _export(sample, out, ExportOptions(queries=queries))
    catalog = json.loads((out / "catalog.json").read_text("utf-8"))["queries"]
    assert [q["id"] for q in catalog] == ["zones_per_ahu"]
    assert catalog[0]["params"] == {"limit": "Maximum rows"}
    assert "not a pure read" in manifest["catalog_skipped"]["tag_faults"]


def test_index_lists_real_stores_before_samples(sample: Sample, tmp_path: Path) -> None:
    data = tmp_path / "data"
    _export(sample, data / "sample", ExportOptions(sample=True))
    _export(sample, data / "campus", ExportOptions(title="Campus"))
    _export(sample, data / "campus", ExportOptions(title="Campus v2"))
    index = json.loads((data / "index.json").read_text("utf-8"))["datasets"]
    assert [(d["id"], d["title"]) for d in index] == [
        ("campus", "Campus v2"),
        ("sample", "Barid sample campus"),
    ]


def test_export_store_reads_a_folder_store_and_mv_file(sample: Sample, out: Path, tmp_path: Path) -> None:
    mv = tmp_path / "mv.csv"
    mv.write_text("day,baseline_kwh,actual_kwh\n2026-07-02,10,8\n2026-07-01,12,9\n2026-07-03,,7\n", "utf-8")
    manifest = export_store(sample.path, out, ExportOptions(mv_series=mv, simulated=False))
    assert manifest["simulated"] is False
    series = json.loads((out / "series.json").read_text("utf-8"))
    assert [p["day"] for p in series["mv"]] == ["2026-07-01", "2026-07-02"]
    assert series["mv"][0]["lower"] is None


def test_mv_file_must_have_the_required_columns(sample: Sample, out: Path, tmp_path: Path) -> None:
    bad = tmp_path / "mv.csv"
    bad.write_text("day,actual_kwh\n2026-07-01,1\n", "utf-8")
    with pytest.raises(ExportError, match="baseline_kwh"):
        export_store(sample.path, out, ExportOptions(mv_series=bad))
    with pytest.raises(ExportError, match="must be"):
        export_store(sample.path, out, ExportOptions(mv_series=tmp_path / "mv.xlsx"))


def test_missing_store_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ExportError, match="no such store"):
        export_store(tmp_path / "nope.rl", tmp_path / "out")


def test_ids_must_be_unique_strings(tmp_path: Path) -> None:
    db = open_store(":memory:")
    merge_nodes(db, Label.ZONE, [{"id": "X"}])
    merge_nodes(db, Label.ROOM, [{"id": "X"}])
    with pytest.raises(ExportError, match="used by both"):
        export_connection(db, tmp_path / "o", dataset_id="o", source_name="mem", options=ExportOptions())
    db = open_store(":memory:", schema=False)
    db.execute("CREATE (:Gadget {id: 7})").consume()
    with pytest.raises(ExportError, match="string 'id'"):
        export_connection(db, tmp_path / "o", dataset_id="o", source_name="mem", options=ExportOptions())


def test_site_provenance_text_is_the_source(tmp_path: Path) -> None:
    db = open_store(":memory:")
    merge_nodes(db, Label.SITE, [{"id": "S", "name": "Campus", "provenance": "Authored by Barid."}])
    manifest = export_connection(
        db, tmp_path / "o", dataset_id="o", source_name="mem", options=ExportOptions()
    )
    provenance = manifest["provenance"]
    assert provenance["source"] == "Authored by Barid."
    assert (provenance["licence"], provenance["licence_from"]) == ("unspecified", None)


def _typed_set(variable: str, types: dict[str, Any]) -> str:
    """The SET clause web/src/relate/loader.ts builds; kept in step with it."""
    parts = [
        f"{variable}.`{k}` = vector(row.tp.`{k}`.values, {dim}, FLOAT32)"
        for k, dim in types["vectors"].items()
    ]
    constructors = {
        "dates": "date",
        "datetimes": "datetime",
        "local_datetimes": "localdatetime",
        "times": "time",
        "local_times": "localtime",
        "durations": "duration",
    }
    for group, fn in constructors.items():
        parts += [f"{variable}.`{k}` = {fn}(row.tp.`{k}`)" for k in types[group]]
    temporal = [(g, fn) for g, fn in constructors.items() if g != "durations"]
    for k in types.get("mixed_temporals", []):
        cases = " ".join(f"WHEN '{g}' THEN {fn}(row.tp.`{k}`.text)" for g, fn in temporal)
        parts.append(f"{variable}.`{k}` = CASE row.tp.`{k}`.kind {cases} END")
    parts += [f"{variable}.`{k}` = point(row.tp.`{k}`)" for k in types["points"]]
    parts += [f"{variable}.`{k}` = toFloat(row.tp.`{k}`)" for k in types["floats"]]
    return "SET " + ", ".join(parts) if parts else ""


def test_bundle_round_trips_into_a_schema_enforcing_store(sample: Sample, out: Path) -> None:
    """Load the bundle the way the browser does, with the graph type applied first."""
    manifest = _export(sample, out)
    types = manifest["types"]
    typed = set(types["vectors"]) | {k for g, keys in types.items() if g != "vectors" for k in keys}
    db = relate.connect(":memory:")
    for statement in manifest["schema"]:
        db.execute(statement).consume()

    def split(row: dict[str, Any]) -> dict[str, Any]:
        props = row["props"]
        return {
            **row,
            "props": {k: v for k, v in props.items() if k not in typed},
            "tp": {k: v for k, v in props.items() if k in typed},
        }

    db.execute(
        f"UNWIND $rows AS row CREATE (x:_Load:$(row.labels)) SET x = row.props {_typed_set('x', types)}",
        {"rows": [split(n) for n in _lines(out / "nodes.jsonl")]},
    ).consume()
    db.execute(
        "UNWIND $rows AS row MATCH (a:_Load {id: row.s}), (b:_Load {id: row.t}) "
        f"CREATE (a)-[r:$(row.type)]->(b) SET r = row.props {_typed_set('r', types)}",
        {"rows": [split(r) for r in _lines(out / "rels.jsonl")]},
    ).consume()

    counts = db.execute(
        "MATCH (n) WITH count(n) AS n OPTIONAL MATCH ()-[r]->() RETURN n, count(r) AS r"
    ).single()
    assert (counts["n"], counts["r"]) == (manifest["counts"]["nodes"], manifest["counts"]["relationships"])
    kinds = db.execute(
        "MATCH (d:DayProfile) WITH d LIMIT 1 "
        "MATCH (f:Fault {id: 'SMP-F-001'}) MATCH (b:Building {id: 'SMP-B1'}) "
        "RETURN valueType(d.shape) AS shape, valueType(d.day) AS day, valueType(f.detected_at) AS at, "
        "valueType(b.loc) AS loc"
    ).single()
    assert kinds["shape"].startswith("VECTOR")
    assert kinds["day"].startswith("DATE")
    assert kinds["at"].startswith("ZONED DATETIME")
    assert kinds["loc"].startswith("POINT")
