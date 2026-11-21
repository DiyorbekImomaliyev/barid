"""The query catalogue: parsing, validation and statement matching."""

from __future__ import annotations

from pathlib import Path

import pytest

from barid.catalog import Catalog, CatalogError, normalise

REPO = Path(__file__).resolve().parents[1]

GOOD = """// ---
// id: zones_of_ahu
// title: Zones served by an AHU
// description: Every zone downstream of one air handler.
// params:
//   ahu: AHU id
// ---
MATCH (:AHU {id: $ahu})-[:FEEDS]->(:VAV)-[:SERVES]->(z:Zone)
RETURN z.id AS zone
LIMIT 100
"""


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_header_and_statement(tmp_path: Path) -> None:
    _write(tmp_path, "catalog/zones_of_ahu.cypher", GOOD)
    query = Catalog.load(tmp_path).get("zones_of_ahu")
    assert query.kind == "catalog"
    assert query.params == {"ahu": "AHU id"}
    assert query.statement.startswith("MATCH")


def test_match_statement_ignores_whitespace(tmp_path: Path) -> None:
    _write(tmp_path, "catalog/q.cypher", GOOD)
    catalog = Catalog.load(tmp_path)
    reformatted = (
        "  MATCH (:AHU {id: $ahu})-[:FEEDS]->(:VAV)-[:SERVES]->(z:Zone)\n\nRETURN z.id AS zone LIMIT 100;"
    )
    assert catalog.match_statement(reformatted) is not None
    assert catalog.match_statement("MATCH (n) RETURN n LIMIT 1") is None


def test_missing_header_is_rejected(tmp_path: Path) -> None:
    _write(tmp_path, "catalog/bad.cypher", "MATCH (n) RETURN n")
    with pytest.raises(CatalogError, match="header"):
        Catalog.load(tmp_path)


def test_duplicate_ids_are_rejected(tmp_path: Path) -> None:
    _write(tmp_path, "catalog/a.cypher", GOOD)
    _write(tmp_path, "rules/b.cypher", GOOD)
    with pytest.raises(CatalogError, match="duplicate"):
        Catalog.load(tmp_path)


def test_normalise() -> None:
    assert normalise("  MATCH (n)\n\tRETURN n ; ") == "MATCH (n) RETURN n"


def test_repository_catalogue_is_valid() -> None:
    """Every committed query file parses and has a unique id."""
    root = REPO / "queries"
    if not root.exists():
        pytest.skip("no queries committed yet")
    Catalog.load(root)
