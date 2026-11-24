"""The brick-import Relate extension: validation, batching, and an import through the real host."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from _brick_model import MODEL

from barid.catalog import Catalog
from barid.schema import Label, Rel
from barid.store import open_store
from barid.twin.brick import build_graph, map_model, parse, to_interchange

REPO = Path(__file__).resolve().parents[2]
PACKAGE = REPO / "extensions" / "brick-import"


def _extension() -> ModuleType:
    spec = importlib.util.spec_from_file_location("brick_import", PACKAGE / "brick_import.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ext = _extension()


@pytest.fixture
def doc() -> dict[str, Any]:
    return to_interchange(map_model(parse(MODEL), "B1"), source="b1.ttl", text=MODEL)


def test_allowlists_cover_what_the_mapper_writes(doc: dict[str, Any]) -> None:
    assert ext.LABELS.issubset(str(label) for label in Label)
    assert ext.RELATIONSHIPS.issubset(str(rel) for rel in Rel)
    assert {n["label"] for n in doc["nodes"]} <= ext.LABELS
    assert {r["type"] for r in doc["relationships"]} <= ext.RELATIONSHIPS


def test_plan_groups_nodes_and_hops(doc: dict[str, Any]) -> None:
    nodes, rels = ext.plan(doc)
    assert sum(len(v) for v in nodes.values()) == len(doc["nodes"])
    assert rels["FEEDS", "AHU", "VAV"] == [{"src": "B1:ahu1", "dst": "B1:vav1"}]


Doc = dict[str, Any]

BREAKAGES: dict[str, tuple[Callable[[Doc], object], str]] = {
    "label outside the allowlist": (
        lambda d: d["nodes"][0].update(label="Secret`) DETACH DELETE (x"),
        "never writes",
    ),
    "duplicate id": (lambda d: d["nodes"].append(dict(d["nodes"][0])), "appears twice"),
    "map property": (lambda d: d["nodes"][0]["props"].update(nested={"a": 1}), "map-valued"),
    "unknown relationship type": (lambda d: d["relationships"][0].update(type="OWNS"), "is not one"),
    "dangling endpoint": (lambda d: d["relationships"][0].update(dst="B1:nowhere"), "is not a"),
    "wrong endpoint label": (lambda d: d["relationships"][0].update(src_label="Zone"), "is not a Zone node"),
    "missing section": (lambda d: d.pop("relationships"), "malformed"),
}


@pytest.mark.parametrize("case", sorted(BREAKAGES))
def test_plan_refuses_what_it_cannot_write_safely(doc: Doc, case: str) -> None:
    change, message = BREAKAGES[case]
    change(doc)
    with pytest.raises(ext.RefusedError, match=message):
        ext.plan(doc)


def test_load_checks_the_format_and_the_building(doc: dict[str, Any], tmp_path: Path) -> None:
    good = tmp_path / "b1.json"
    good.write_text(json.dumps(doc))
    assert ext.load(good, "")["building"] == "B1"
    assert ext.load(good, "B1")["building"] == "B1"
    with pytest.raises(ext.RefusedError, match="export it again"):
        ext.load(good, "B2")
    other = tmp_path / "other.json"
    other.write_text('{"format": "something-else"}')
    with pytest.raises(ext.RefusedError, match="is not a barid-brick-graph/1"):
        ext.load(other, "")
    garbage = tmp_path / "garbage.json"
    garbage.write_text("@prefix brick: <x> .")
    with pytest.raises(ext.RefusedError, match="neither Turtle nor JSON"):
        ext.load(garbage, "")
    turtle = tmp_path / "b1.ttl"
    turtle.write_text(MODEL)
    assert ext.load(turtle, "")["building"] == "b1"  # the file stem when no --building


def test_statements_and_calls_stay_inside_the_caps(doc: dict[str, Any]) -> None:
    nodes, rels = ext.plan(doc)
    items = ext.statements("B1", nodes, rels, 1)
    assert all(len(item["parameters"]["rows"]) == 1 for item in items)
    assert len(items) == len(doc["nodes"]) + len(doc["relationships"])
    assert "MERGE (n:`AHU` {id: r.id})" in items[0]["statement"]
    grouped = list(ext.calls(items, 3, 10**9))
    assert [len(c) for c in grouped][:-1] == [3] * (len(grouped) - 1)
    assert sum(len(c) for c in ext.calls(items, 10**6, 1)) == len(items)  # one per call, never dropped


class FakeHost:
    """Answers the host's tools the way Relate 1.2 does, and records every call."""

    def __init__(self, indexed: list[str]) -> None:
        self.caps = {"maxRowsPerStatement": 2, "maxStatements": 4, "maxRequestBytes": 1 << 20}
        self.indexed = indexed
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((tool, arguments))
        if tool == "read_cypher":
            rows = [
                {"entityType": "NODE", "labelsOrTypes": [label], "properties": ["id"]}
                for label in self.indexed
            ]
            return {
                "rows": [*rows, {"entityType": "RELATIONSHIP", "labelsOrTypes": None, "properties": None}]
            }
        if tool == "batch_cypher":
            return {
                "results": [{"nodes_created": 1, "relationships_created": 0} for _ in arguments["statements"]]
            }
        return {}


def test_walk_indexes_only_unkeyed_labels_and_reports(doc: dict[str, Any], tmp_path: Path) -> None:
    source = tmp_path / "b1.json"
    source.write_text(json.dumps(doc))
    host = FakeHost(indexed=[str(label) for label in Label if label != Label.ENTITY])
    ext.walk(host, {"file": str(source), "building": ""})
    tools = Counter(tool for tool, _ in host.calls)
    assert [a["statement"] for t, a in host.calls if t == "update_schema"] == [
        "CREATE INDEX brick_import_entity_id IF NOT EXISTS FOR (n:`Entity`) ON (n.id)"
    ]
    assert tools["batch_cypher"] > 1 and tools["report_output"] == 1
    report = host.calls[-1][1]["text"]
    assert report.startswith("brick-import: B1 from b1.ttl") and "relationships (0 new)" in report


def test_walk_exits_with_the_reason(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="pass the model file"):
        ext.walk(FakeHost([]), {"building": ""})
    with pytest.raises(SystemExit, match=r"brick-import: .*No such file"):
        ext.walk(FakeHost([]), {"file": str(tmp_path / "missing.json"), "building": ""})


def _relate(*args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["relate", "--no-agent-mode", *args], capture_output=True, text=True, env=env, check=False
    )


def _shape(db_path: Path) -> tuple[Counter[str], Counter[str]]:
    db = open_store(db_path, read_only=True)
    nodes = Counter(
        {r["label"]: r["n"] for r in db.execute("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n")}
    )
    rels = Counter(
        {r["type"]: r["n"] for r in db.execute("MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n")}
    )
    db.close()
    return nodes, rels


@pytest.mark.cli
@pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")
def test_import_through_the_relate_host(doc: dict[str, Any], tmp_path: Path) -> None:
    env = {
        **os.environ,
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "DO_NOT_TRACK": "1",
        "RELATE_AGENT_MODE": "0",
    }
    checked = _relate("extension", "check", str(PACKAGE), env=env)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    installed = _relate("extension", "install", "brick-import", "--from", str(PACKAGE), env=env)
    assert installed.returncode == 0, installed.stdout + installed.stderr

    source = tmp_path / "b1.json"
    source.write_text(json.dumps(doc))
    store = tmp_path / "store"
    open_store(store).close()  # a Barid store: the graph type keys every id and checks each hop
    for attempt in ("first", "again"):
        run = _relate("run", "brick-import", str(source), "-d", str(store), env=env)
        assert run.returncode == 0, run.stdout + run.stderr
        assert ("(0 new)" in run.stdout) == (attempt == "again")  # MERGE: a rerun changes nothing

    expected = open_store(tmp_path / "direct")
    written = build_graph(expected, map_model(parse(MODEL), "B1"))
    expected.close()
    nodes, rels = _shape(store)
    assert nodes == _shape(tmp_path / "direct")[0] and rels == _shape(tmp_path / "direct")[1]
    assert nodes["AHU"] == written["AHU"] and rels["POINT_OF"] == written["POINT_OF"]
    db = open_store(store, read_only=True)
    checks = Catalog.load(REPO / "queries").of_kind("checks")
    assert {q.id: len(db.execute(q.statement).fetchall()) for q in checks} == dict.fromkeys(
        (q.id for q in checks), 0
    )
    db.close()

    turtle = tmp_path / "b1.ttl"
    turtle.write_text(MODEL)
    run = _relate("run", "brick-import", str(turtle), "--building", "B1", "-d", str(store), env=env)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "(0 new)" in run.stdout  # the Turtle maps to exactly the exported document

    refused = _relate("run", "brick-import", str(source), "--building", "B2", "-d", str(store), env=env)
    assert refused.returncode == 1 and "export it again" in refused.stdout + refused.stderr
