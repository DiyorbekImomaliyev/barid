"""``first-view.json``: the answers a bundle's screens draw before the visitor's copy has opened.

Each route of the explorer makes a few catalogue runs before its screen is ready; the browser tests
record them in ``queries/first-view.json`` (``web/e2e/first-view.spec.ts``), by site. For a bundle
whose site is listed, the export answers each run on the bundle's own graph, as the browser's copy
holds it: the graph is loaded into a scratch store with the browser loader's statements
(``web/src/relate/loader.ts``: the graph without its search entries, then the entries) and each run
goes through the Relate CLI, whose result envelope is the WASM build's. So an answer is the rows
the copy returns, and its digest the one the browser computes (:func:`barid.agent.digest.rows_digest`).
The browser shows them while the copy opens, then runs each again on the copy and compares::

    {"format": 1, "bundle": "sha256:…", "answers": [{"query": …, "params": {…}, "columns": […],
     "rows": […], "digest": "sha256:…"}, …]}

``bundle`` is the manifest's digest of the graph the answers were computed on; answers are sorted by
query and canonical parameters, so the file is the same byte for byte wherever it is written.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from barid.agent.digest import rows_digest
from barid.export.wire import ExportError
from barid.schema import Label
from barid.store import relate_cli

__all__ = ["FILENAME", "FORMAT", "LIST", "first_view_json", "load_steps"]

FILENAME = "first-view.json"
FORMAT = 1
LIST = "first-view.json"
"""The runs to answer, by site, in the root of the query catalogue."""

_STAGING = "_BaridLoad"
_BATCH = 2500
_CONSTRUCTORS = (
    ("dates", "date"),
    ("datetimes", "datetime"),
    ("local_datetimes", "localdatetime"),
    ("times", "time"),
    ("local_times", "localtime"),
    ("durations", "duration"),
)
_TEMPORAL_GROUPS = tuple(c for c in _CONSTRUCTORS if c[0] != "durations")


def _quote(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def _typed_keys(types: Mapping[str, Any]) -> set[str]:
    keys = set(types["vectors"])
    for group, _ in _CONSTRUCTORS:
        keys.update(types[group])
    keys.update(types["points"], types.get("mixed_temporals", []), types["floats"])
    return keys


def _typed_set(variable: str, types: Mapping[str, Any]) -> str:
    """The loader's ``SET`` that rebuilds typed properties from ``row.tp`` (``typedSet`` in ``loader.ts``)."""
    parts: list[str] = []
    for key, dim in types["vectors"].items():
        value = f"row.tp.{_quote(key)}"
        parts.append(
            f"{variable}.{_quote(key)} = CASE WHEN {value} IS NULL THEN NULL "
            f"ELSE vector({value}.values, {int(dim)}, FLOAT32) END"
        )
    for group, fn in _CONSTRUCTORS:
        parts.extend(f"{variable}.{_quote(key)} = {fn}(row.tp.{_quote(key)})" for key in types[group])
    for key in types.get("mixed_temporals", []):
        value = f"row.tp.{_quote(key)}"
        cases = " ".join(f"WHEN '{group}' THEN {fn}({value}.text)" for group, fn in _TEMPORAL_GROUPS)
        parts.append(f"{variable}.{_quote(key)} = CASE {value}.kind {cases} END")
    for key in types["points"]:
        value = f"row.tp.{_quote(key)}"
        parts.append(
            f"{variable}.{_quote(key)} = CASE WHEN {value} IS NULL THEN NULL ELSE point({value}) END"
        )
    parts.extend(f"{variable}.{_quote(key)} = toFloat(row.tp.{_quote(key)})" for key in types["floats"])
    return "SET " + ", ".join(parts) if parts else ""


def _split(props: Mapping[str, Any], typed: set[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    plain = {k: v for k, v in props.items() if k not in typed}
    return plain, {k: v for k, v in props.items() if k in typed}


def load_steps(
    nodes: Sequence[Mapping[str, Any]],
    rels: Sequence[Mapping[str, Any]],
    types: Mapping[str, Any],
    *,
    ends: str = _STAGING,
) -> Iterator[tuple[str, dict[str, Any] | None]]:
    """The statements that load a bundle's nodes and relationships, as ``loadSteps`` in ``loader.ts``
    makes them: ``ends`` is the label a relationship's end node is found under when it was loaded before."""
    typed = _typed_keys(types)
    yield f"CREATE INDEX baridLoadId IF NOT EXISTS FOR (n:{_STAGING}) ON (n.id)", None
    create_nodes = (
        f"UNWIND $rows AS row\nCREATE (x:{_STAGING}:$(row.labels))\n"
        f"SET x = row.props\n{_typed_set('x', types)}"
    )
    for i in range(0, len(nodes), _BATCH):
        rows = []
        for node in nodes[i : i + _BATCH]:
            plain, tp = _split(node["props"], typed)
            rows.append({"labels": node["labels"], "props": plain, "tp": tp})
        yield create_nodes, {"rows": rows}
    create_rels = (
        f"UNWIND $rows AS row\nMATCH (a:{_STAGING} {{id: row.s}}), (b:{ends} {{id: row.t}})\n"
        f"CREATE (a)-[r:$(row.type)]->(b)\nSET r = row.props\n{_typed_set('r', types)}"
    )
    for i in range(0, len(rels), _BATCH):
        rows = []
        for rel in rels[i : i + _BATCH]:
            plain, tp = _split(rel.get("props", {}), typed)
            rows.append({"s": rel["s"], "t": rel["t"], "type": rel["type"], "props": plain, "tp": tp})
        yield create_rels, {"rows": rows}
    yield f"MATCH (x:{_STAGING}) REMOVE x:{_STAGING}", None
    yield "DROP INDEX baridLoadId IF EXISTS", None


def _js_json(value: Any) -> str:
    """JSON as JavaScript's ``JSON.stringify`` writes it for the loader: a whole float as an integer."""

    def plain(v: Any) -> Any:
        if isinstance(v, float) and v.is_integer() and abs(v) < 1e21:
            return int(v)
        if isinstance(v, list):
            return [plain(x) for x in v]
        if isinstance(v, dict):
            return {k: plain(x) for k, x in v.items()}
        return v

    return json.dumps(plain(value), ensure_ascii=False, separators=(",", ":"))


def _cli(store: Path, statement: str, params: Mapping[str, Any] | None, *, read_only: bool) -> dict[str, Any]:
    """One statement through the Relate CLI; its result envelope, as the WASM build returns it."""
    with tempfile.TemporaryDirectory(prefix="barid-first-view-params-") as folder:
        args = [relate_cli(), "query", "-d", str(store), "--no-agent-mode", "--mode", "envelope"]
        args += ["--timeout", "120s"]
        if read_only:
            args.append("--read-only")
        for name, value in (params or {}).items():
            path = Path(folder) / f"{name}.json"
            path.write_text(_js_json(value), "utf-8")
            args += ["--fetch-params", f"{name}={path}"]
        args += ["-c", statement]
        done = subprocess.run(args, capture_output=True, text=True, check=False)  # noqa: S603 - fixed argv
    if done.returncode != 0:
        msg = f"the Relate CLI failed on a first-view statement: {done.stderr.strip()[:300]}"
        raise ExportError(msg)
    envelope = json.loads(done.stdout)
    if envelope.get("error"):
        msg = f"a first-view statement failed: {envelope['error']}"
        raise ExportError(msg)
    return envelope


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def first_view_json(
    dataset_id: str,
    *,
    queries: Path | None,
    nodes: bytes,
    rels: bytes,
    schema: Sequence[str],
    types: Mapping[str, Any],
    catalog: Sequence[Mapping[str, Any]],
    digest: str,
) -> bytes | None:
    """The bundle's ``first-view.json``, or None when no run is listed for ``dataset_id``."""
    listed = queries / LIST if queries is not None else None
    if listed is None or not listed.is_file():
        return None
    runs = json.loads(listed.read_text("utf-8"))["sites"].get(dataset_id)
    if not runs:
        return None
    statements = {str(q["id"]): str(q["statement"]) for q in catalog}
    graph_nodes = [json.loads(line) for line in nodes.splitlines() if line.strip()]
    graph_rels = [json.loads(line) for line in rels.splitlines() if line.strip()]
    # As the browser's copy holds the graph: the search entries and their DESCRIBES links load after the rest.
    later = {n["id"] for n in graph_nodes if Label.SEARCH_ENTRY in n["labels"]}
    with tempfile.TemporaryDirectory(prefix="barid-first-view-") as folder:
        store = Path(folder) / "copy"
        for statement in schema:
            _cli(store, statement, None, read_only=False)
        first_nodes = [n for n in graph_nodes if n["id"] not in later]
        first_rels = [r for r in graph_rels if r["s"] not in later]
        later_nodes = [n for n in graph_nodes if n["id"] in later]
        later_rels = [r for r in graph_rels if r["s"] in later]
        steps = [
            *load_steps(first_nodes, first_rels, types),
            *load_steps(later_nodes, later_rels, types, ends=Label.ADDRESSABLE),
        ]
        for statement, params in steps:
            _cli(store, statement, params, read_only=False)
        answers = []
        for run in sorted(runs, key=lambda r: (r["query"], _canonical(r["params"]))):
            statement = statements.get(run["query"])
            if statement is None:
                msg = f"first view: {run['query']} is not in {dataset_id}'s catalogue"
                raise ExportError(msg)
            envelope = _cli(store, statement, run["params"], read_only=True)
            columns, rows = list(envelope["columns"]), list(envelope["rows"])
            answers.append(
                {
                    "query": run["query"],
                    "params": run["params"],
                    "columns": columns,
                    "rows": rows,
                    "digest": rows_digest(columns, rows),
                }
            )
    return (_canonical({"format": FORMAT, "bundle": digest, "answers": answers}) + "\n").encode()
