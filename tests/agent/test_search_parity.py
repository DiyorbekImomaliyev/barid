"""Search parity: the committed fixture is what ``agent_search`` returns on each site's store today.

``scripts/search_parity.py`` makes the statement's parameters from fixed words with ``barid.agent.search``,
runs it on each site's store in the native engine and writes ``fixtures/search_parity.json``. The browser
makes its own parameters from the same words, runs the same statement in Relate WASM over its copy of the
site's bundle and checks the same file (``web/src/lib/search.test.ts``), so the two sites meet in one
committed expectation.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "search_parity.py"
FIXTURE = Path(__file__).parent / "fixtures" / "search_parity.json"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("search_parity", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def committed() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text("utf-8"))


def test_the_fixture_is_what_the_stores_return_today(committed: dict[str, Any]) -> None:
    script = _script()
    if not all(store.exists() for _, store in script.SITES.values()):
        pytest.skip("campus or hotel store not built")
    assert script.expectation() == committed, "run scripts/search_parity.py"


def test_the_fixture_covers_both_sites_with_hits_misses_kinds_and_ties(committed: dict[str, Any]) -> None:
    assert set(committed["sites"]) == {"qa-doh-campus", "qa-doh-hotel"}
    for site in committed["sites"].values():
        queries = site["queries"]
        assert site["entries"] > 100
        assert len(queries) > 15
        assert any(not q["rows"] for q in queries), "a query that matches nothing"
        assert any(q.get("kinds") for q in queries), "a query filtered by kind"
        assert any(r["words_rank"] is None for q in queries for r in q["rows"]), "a hit by vector alone"
        assert all(len(q["rows"]) <= committed["limit"] for q in queries)
    tied = [q for q in committed["sites"]["qa-doh-hotel"]["queries"] if q["text"] == "room 1108"]
    assert len({r["words_score"] for r in tied[0]["rows"][1:]}) == 1, "hits whose words score the same"
    assert {b["sign"] for b in committed["buckets"]} == {1.0, -1.0}
