"""Run three catalogue queries through the stock `relate` CLI on a committed store, read-only.

    uv run python scripts/judge_queries.py [STORE]      (default: stores/qa-doh-campus.rl)

A judge's first look at the graph: one query that walks a path through the topology, one that
searches the vector index, one that searches the full-text index. The queries are not named
here as a rule: the catalogue is read at run time, a query is chosen by what its statement
does, and its parameters come from the examples and ranges its header declares. The first
candidate of each kind that returns rows is shown. Exits 1 when a kind has no query that
returns rows, so a catalogue change that breaks a judge's first look fails the judge path.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from barid.catalog import Catalog, Param, Query
from barid.store import relate_cli

ROOT = Path(__file__).resolve().parent.parent
TIMEOUT = "30s"
MAX_TRIES = 4
SEARCH_WORD = "cooling"
"""What a full-text search parameter without a declared example looks for."""

# What each kind of query does, as a test on its statement, and the entries tried first.
KINDS: dict[str, tuple[re.Pattern[str], tuple[str, ...]]] = {
    "path": (
        re.compile(r"\[[^\]]*\*[^\]]*\]|\)\{\d*,\d*\}|shortestPath", re.IGNORECASE),
        ("fdd_blast_radius",),
    ),
    "vector": (re.compile(r"VECTOR\s+INDEX", re.IGNORECASE), ("agent_similar_days",)),
    "full-text": (re.compile(r"FULLTEXT\s+INDEX", re.IGNORECASE), ("fdd_fault_search",)),
}


def example_of(param: Param) -> Any:
    """A value for one parameter: its declared example, else what its description quotes, else a default."""
    if param.example is not None:
        return param.example
    if param.nullable:
        return None
    if param.values:
        return [param.values[0]] if param.type == "strings" else param.values[0]
    if param.type in ("int", "number"):
        low, high = param.range or (1.0, 5.0)
        value = min(max(low, 5.0), high)
        return int(value) if param.type == "int" else value
    quoted = re.search(r"e\.g\.\s*['\"]([^'\"]+)['\"]", param.description) or re.search(
        r"\"([^\"]+)\"", param.description
    )
    if param.type == "string" and quoted:
        return quoted.group(1)
    if param.type == "string" and param.name in ("text", "query"):
        return SEARCH_WORD
    msg = f"no example for parameter {param.name!r}"
    raise LookupError(msg)


def arguments(query: Query) -> list[str]:
    """``--param name=value`` pairs for every parameter the statement reads."""
    out: list[str] = []
    for name in query.params:
        param = query.types.get(name)
        if param is None:
            msg = f"parameter {name!r} of {query.id} is not typed"
            raise LookupError(msg)
        out += ["--param", f"{name}={json.dumps(example_of(param))}"]
    return out


def candidates(catalog: Catalog, kind: str) -> list[Query]:
    """Queries of this kind from the agent's and the explorer's entries, preferred ones first."""
    pattern, preferred = KINDS[kind]
    matching = [q for q in catalog if pattern.search(q.statement) and q.kind != "checks"]
    matching.sort(key=lambda q: (q.id not in preferred, q.id))
    return matching


def run(store: Path, query: Query) -> tuple[int, float]:
    """Run one query on the store with the stock CLI; return its row count and seconds."""
    started = time.perf_counter()
    done = subprocess.run(  # noqa: S603 - fixed argument list, a path and catalogue text
        [
            relate_cli(),
            "--no-agent-mode",
            "query",
            "--database",
            str(store),
            "--read-only",
            "--mode",
            "json",
            "--max-rows",
            "0",
            "--timeout",
            TIMEOUT,
            *arguments(query),
        ],
        input=query.statement,
        capture_output=True,
        text=True,
        check=False,
    )
    elapsed = time.perf_counter() - started
    if done.returncode:
        msg = f"relate exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}"
        raise RuntimeError(msg)
    return len(json.loads(done.stdout)["data"]), elapsed


def main(argv: list[str]) -> int:
    store = Path(argv[0]) if argv else ROOT / "stores" / "qa-doh-campus.rl"
    catalog = Catalog.load(ROOT / "queries")
    status = 0
    for kind in KINDS:
        shown = False
        for query in candidates(catalog, kind)[:MAX_TRIES]:
            try:
                rows, seconds = run(store, query)
            except (LookupError, RuntimeError, ValueError) as exc:
                print(f"  skipped {query.id}: {exc}", file=sys.stderr)
                continue
            if not rows:
                print(f"  skipped {query.id}: no rows with its example parameters", file=sys.stderr)
            else:
                print(f"  {kind:<10} {query.id:<28} {rows:>4} rows  {seconds * 1000:>5.0f} ms  {query.title}")
                shown = True
                break
        if not shown:
            print(f"  {kind:<10} no catalogue query of this kind returned rows", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
