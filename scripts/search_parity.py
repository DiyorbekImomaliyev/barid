"""Write the search parity fixture: what Barid's hybrid search returns for fixed words on each site.

Python ranks the rows of the catalogue query ``agent_search_corpus`` with ``barid.agent.search``:
BM25 over the words, cosine over a hash-384 vector of words and word pieces, fused by reciprocal
rank. The browser ranks the same rows, read from its own copy of the site's bundle, with its port
(``web/src/lib/search.ts``) and must return the same hits in the same order with the same ranks
(``web/src/lib/search.test.ts``). This file records, per site, the digest of the corpus rows (so a
stale bundle fails loudly rather than as a ranking difference), the hits of every labelled query of
``tests/agent/search_labelled.yaml`` and of a few edge cases, and the hashed buckets of some word
features; ``tests/agent/test_search_parity.py`` checks it against a fresh run.

Usage: uv run python scripts/search_parity.py [--check]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

from barid.agent.digest import rows_digest
from barid.agent.search import Document, Index, sparse
from barid.agent.search import _bucket as bucket  # pyright: ignore[reportPrivateUsage]
from barid.catalog import Catalog
from barid.store import open_store

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "agent" / "fixtures" / "search_parity.json"
LABELLED = REPO / "tests" / "agent" / "search_labelled.yaml"
CORPUS = "agent_search_corpus"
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
]
"""Words beside the labelled ones: a stop word, letters that match only by word pieces, no words at all, an id
fragment, kind filters, punctuation and a Greek letter."""

FEATURES = ["w:chiller", "t: ch", "t:er ", "w:δt", "w:z1108", "t:08 ", "w:ballroom", "w:"]
SPARSE_TEXTS = [
    "Library air unit 2 LIB-AHU-2 air handling unit air handler AHU",
    "Room 1108 HTL-R1108 guest room hotel room",
]


def corpus(store: Path) -> tuple[list[dict[str, Any]], str]:
    """The corpus rows of a store, and their digest as the browser computes it over the same rows."""
    query = Catalog.load(REPO / "queries").get(CORPUS)
    db = open_store(store, read_only=True)
    try:
        result = db.execute(query.statement, {})
        columns = [str(c) for c in result.columns]
        rows = [dict(r) for r in result.fetchall()]
    finally:
        db.close()
    return rows, rows_digest(columns, rows)


def hits(index: Index, text: str, kinds: list[str] | None) -> list[dict[str, Any]]:
    return [
        {"id": h.id, "kind": h.kind, "rrf": h.rrf, "words_rank": h.words_rank, "vector_rank": h.vector_rank}
        for h in index.search(text, kinds, LIMIT)
    ]


def expectation() -> dict[str, Any]:
    labelled: dict[str, list[dict[str, Any]]] = yaml.safe_load(LABELLED.read_text("utf-8"))
    sites: dict[str, Any] = {}
    for site, (key, store) in SITES.items():
        rows, rows_hash = corpus(store)
        index = Index([Document.of(r) for r in rows])
        cases: list[dict[str, Any]] = [{"text": str(item["text"])} for item in labelled[key]] + EDGE_CASES
        sites[site] = {
            "corpus": {"rows": len(rows), "digest": rows_hash},
            "queries": [{**case, "hits": hits(index, case["text"], case.get("kinds"))} for case in cases],
        }
    return {
        "limit": LIMIT,
        "buckets": [{"feature": f, "index": bucket(f)[0], "sign": bucket(f)[1]} for f in FEATURES],
        "sparse": [{"text": t, "vector": sorted([i, v] for i, v in sparse(t).items())} for t in SPARSE_TEXTS],
        "sites": sites,
    }


def _pretty(value: Any, depth: int = 0) -> str:
    """JSON with one line per object or list that holds no other, so a hit or a bucket reads as one line."""
    nested = isinstance(value, dict | list) and any(
        isinstance(v, dict | list) and v for v in (value.values() if isinstance(value, dict) else value)
    )
    if not nested:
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
