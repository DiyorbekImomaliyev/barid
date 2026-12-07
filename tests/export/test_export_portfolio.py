"""The portfolio's browser bundle: the committed portfolio store, exported for the same loader as a site's.

The export code is the site bundles' own (``barid.export.bundle``); these tests hold what a portfolio
changes (its own graph type, only the portfolio queries, no commands, the site stores it adds up),
that it is the whole store, and that the committed bundle is that export.
"""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Any

import pytest
import relate

from barid.catalog import Catalog
from barid.export.bundle import ExportOptions, export_store
from barid.export.sample import Sample
from barid.schema import split_statements
from barid.stores.portfolio import SITE_STORES

REPO = Path(__file__).resolve().parents[2]
STORE = REPO / "stores" / "qa-doh-portfolio.rl"
DATA = REPO / "web" / "public" / "data"
BUNDLE = DATA / "qa-doh-portfolio"
QUERIES = REPO / "queries"


def _json(path: Path) -> Any:
    return json.loads(path.read_text("utf-8"))


def _rows(statement: str) -> list[dict[str, Any]]:
    db = relate.connect(str(STORE), read_only=True)
    try:
        return [dict(row) for row in db.execute(statement).fetchall()]
    finally:
        db.close()


@pytest.fixture(scope="module")
def exported(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not STORE.exists():
        pytest.skip("portfolio store not built")
    out = tmp_path_factory.mktemp("data") / BUNDLE.name
    export_store(STORE, out, ExportOptions(queries=QUERIES, audit_pack=True))
    return out


def test_the_committed_bundle_holds_the_export_s_files(exported: Path) -> None:
    assert sorted(p.name for p in exported.iterdir()) == sorted(p.name for p in BUNDLE.iterdir())


@pytest.mark.parametrize("name", sorted(p.name for p in BUNDLE.iterdir()) if BUNDLE.is_dir() else [])
def test_the_committed_bundle_is_the_export(exported: Path, name: str) -> None:
    assert (exported / name).read_bytes() == (BUNDLE / name).read_bytes(), (
        f"{name} is stale: run `make web-data` after a store or catalogue change"
    )


def test_it_is_the_whole_store(exported: Path) -> None:
    manifest = _json(exported / "manifest.json")
    counts = _rows(
        "MATCH (n) WITH count(n) AS nodes OPTIONAL MATCH ()-[r]->() RETURN nodes, count(r) AS rels"
    )[0]
    assert (manifest["counts"]["nodes"], manifest["counts"]["relationships"]) == (
        counts["nodes"],
        counts["rels"],
    )
    assert manifest["subset"]["core"]["exported"] == counts["nodes"] <= manifest["subset"]["core"]["budget"]
    assert manifest["simulated"] is True


def test_it_carries_the_portfolio_graph_type_and_only_the_portfolio_queries(exported: Path) -> None:
    manifest = _json(exported / "manifest.json")
    graph_type = resources.files("barid.schema").joinpath("portfolio_graph_type.cypher").read_text("utf-8")
    assert manifest["schema"] == split_statements(graph_type)
    shipped = [q["id"] for q in _json(exported / "catalog.json")["queries"]]
    portfolio = sorted(
        q.id for q in Catalog.load(QUERIES).of_kind("catalog") if q.id.startswith("portfolio_")
    )
    assert shipped == portfolio
    assert len(portfolio) == 5


def test_nothing_writes_to_it(exported: Path) -> None:
    manifest = _json(exported / "manifest.json")
    assert "commands" not in manifest["files"]
    assert not (exported / "commands.json").exists()


def test_it_names_the_site_stores_it_adds_up_with_their_fingerprints(exported: Path) -> None:
    manifest = _json(exported / "manifest.json")
    stores = _rows(
        "MATCH (s:Site)-[:DETAILED_IN]->(st:SiteStore) "
        "RETURN st.id AS store, s.id AS site, st.fingerprint AS fingerprint ORDER BY store"
    )
    assert [(b["store"], b["site"], b["fingerprint"]) for b in manifest["built_from"]] == [
        (s["store"], s["site"], s["fingerprint"]) for s in stores
    ]
    assert [b["store"] for b in manifest["built_from"]] == sorted(SITE_STORES)
    assert all(b["fingerprint"].startswith("sha256:") for b in manifest["built_from"])
    assert manifest["title"] == "QA-DOH Portfolio"


def test_the_index_lists_it_beside_the_sites_as_a_portfolio(exported: Path) -> None:
    for index in (exported.parent / "index.json", DATA / "index.json"):
        entries = {d["id"]: d for d in _json(index)["datasets"]}
        assert entries["qa-doh-portfolio"]["portfolio"] is True
        assert all("portfolio" not in d for i, d in entries.items() if i != "qa-doh-portfolio")


def test_a_site_store_still_exports_its_own_schema_queries_and_commands(sample: Sample, out: Path) -> None:
    manifest = export_store(sample.path, out, ExportOptions(queries=QUERIES))
    assert "built_from" not in manifest
    assert "commands" in manifest["files"]
    assert any(q["id"].startswith("agent_") for q in _json(out / "catalog.json")["queries"])
    assert "portfolio" not in _json(out.parent / "index.json")["datasets"][0]
