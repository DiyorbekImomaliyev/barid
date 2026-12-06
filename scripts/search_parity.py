"""Write the search parity fixture: what ``agent_search`` returns for fixed words on each site's store.

Search runs in Relate: ``agent_search`` reads the full-text and vector indexes over the search
entries and fuses their ranks in one statement. What runs outside it is turning the words a person
types into the statement's parameters, its words and their hash-384 vector, in Python
(``barid.agent.search``) and in the browser (``web/src/lib/search.ts``). This file records, per
site, how many entries the store holds (so a stale bundle fails loudly rather than as a ranking
difference) and, for every labelled query of ``tests/agent/search_labelled.yaml`` and a few edge
cases, the words and the vector Python makes and the rows the native engine returns; and the
hashed buckets of some word features. The browser makes its own parameters from the same text, runs
the same statement in Relate WASM over its copy of the site's bundle, and must match all of it
(``web/src/lib/search.test.ts``); ``tests/agent/test_search_parity.py`` checks the file against a
fresh run.

Usage: uv run python scripts/search_parity.py [--check]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

from barid.agent.search import _bucket as bucket  # pyright: ignore[reportPrivateUsage]
from barid.agent.search import params, search
from barid.catalog import Catalog
from barid.store import open_store

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "agent" / "fixtures" / "search_parity.json"
LABELLED = REPO / "tests" / "agent" / "search_labelled.yaml"
SITES = {
    "qa-doh-campus": ("campus", REPO / "stores" / "qa-doh-campus.rl"),
    "qa-doh-hotel": ("hotel", REPO / "stores" / "qa-doh-hotel.rl"),
}
LIMIT = 10

EDGE_CASES: list[dict[str, Any]] = [
    {"text": "the"},
    {"text": "zzzz qqqq"},
    {"text": "-- !"},
    {"text": "AHU-2"},
    {"text": "Ground floor", "kinds": ["room"]},
    {"text": "too cold", "kinds": ["card", "finding"]},
    {"text": "rule chilled-water ΔT (valve)"},
    {"text": "1108", "kinds": ["room", "equipment"]},
    {"text": 'AND "OR" (NOT'},
    {"text": "room 1108"},
]
"""Words beside the labelled ones: a stop word, letters that match only by word pieces, no words at all, an id
fragment, kind filters, punctuation and a Greek letter, the full-text operators, and words that hundreds of
entries share with equal scores."""

FEATURES = ["w:chiller", "t: ch", "t:er ", "w:δt", "w:z1108", "t:08 ", "w:ballroom", "w:"]


def _sparse(vector: list[float]) -> list[list[float]]:
    return [[i, x] for i, x in enumerate(vector) if x]


def expectation() -> dict[str, Any]:
    labelled: dict[str, list[dict[str, Any]]] = yaml.safe_load(LABELLED.read_text("utf-8"))
    catalog = Catalog.load(REPO / "queries")
    sites: dict[str, Any] = {}
    for site, (key, store) in SITES.items():
        cases: list[dict[str, Any]] = [{"text": str(item["text"])} for item in labelled[key]] + EDGE_CASES
        db = open_store(store, read_only=True)
        try:
            entries = int(db.execute("MATCH (e:SearchEntry) RETURN count(e) AS n").fetchall()[0]["n"])
            queries = []
            for case in cases:
                p = params(case["text"], case.get("kinds"), LIMIT)
                rows = search(db, catalog, case["text"], case.get("kinds"), LIMIT)
                queries.append({**case, "words": p["text"], "vector": _sparse(p["vector"]), "rows": rows})
        finally:
            db.close()
        sites[site] = {"entries": entries, "queries": queries}
    return {
        "limit": LIMIT,
        "buckets": [{"feature": f, "index": bucket(f)[0], "sign": bucket(f)[1]} for f in FEATURES],
        "sites": sites,
    }


def _pretty(value: Any, depth: int = 0) -> str:
    """JSON with one line per object or list that holds no other, and per list of pairs (a sparse vector)."""
    nested = isinstance(value, dict | list) and any(
        isinstance(v, dict | list) and v for v in (value.values() if isinstance(value, dict) else value)
    )
    if not nested or (isinstance(value, list) and all(isinstance(v, list) for v in value)):
        return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))
    pad, inner = " " * depth, " " * (depth + 1)
    if isinstance(value, dict):
        items = [
            f"{inner}{json.dumps(k, ensure_ascii=False)}: {_pretty(v, depth + 1)}" for k, v in value.items()
        ]
        return "{\n" + ",\n".join(items) + f"\n{pad}}}"
    return "[\n" + ",\n".join(f"{inner}{_pretty(v, depth + 1)}" for v in value) + f"\n{pad}]"


def _text(value: dict[str, Any]) -> str:
    return _pretty(value) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Write the search parity fixture.")
    parser.add_argument("--check", action="store_true", help="fail if the committed fixture is out of date")
    args = parser.parse_args()
    text = _text(expectation())
    if args.check:
        if FIXTURE.read_text("utf-8") != text:
            print(
                f"{FIXTURE.relative_to(REPO)} is out of date: run scripts/search_parity.py", file=sys.stderr
            )
            return 1
        return 0
    FIXTURE.write_text(text, "utf-8")
    print(f"wrote {FIXTURE.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
