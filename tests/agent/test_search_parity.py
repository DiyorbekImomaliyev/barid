"""Search parity: the committed fixture is what Python's hybrid search returns on each site today.

``scripts/search_parity.py`` runs ``barid.agent.search`` over each site store's ``agent_search_corpus``
rows and writes ``fixtures/search_parity.json``. The browser ranks the same rows from its own copy of the
bundle with its port and checks the same file (``web/src/lib/search.test.ts``), so the two rankings meet in
one committed expectation.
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


def test_the_fixture_is_what_python_ranks_today(committed: dict[str, Any]) -> None:
    script = _script()
    if not all(store.exists() for _, store in script.SITES.values()):
        pytest.skip("campus or hotel store not built")
    assert script.expectation() == committed, "run scripts/search_parity.py"


def test_the_fixture_covers_both_sites_with_hits_and_misses(committed: dict[str, Any]) -> None:
    assert set(committed["sites"]) == {"qa-doh-campus", "qa-doh-hotel"}
    for site in committed["sites"].values():
        queries = site["queries"]
        assert site["corpus"]["rows"] > 100
        assert len(queries) > 15
        assert any(not q["hits"] for q in queries), "a query that matches nothing"
        assert any(q.get("kinds") for q in queries), "a query filtered by kind"
        assert all(len(q["hits"]) <= committed["limit"] for q in queries)
    assert {b["sign"] for b in committed["buckets"]} == {1.0, -1.0}
