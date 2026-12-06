#!/usr/bin/env python3
"""brick-import: load a Brick building model into a Relate store, as a Relate extension.

``relate run brick-import MODEL -d STORE`` spawns this file. The Relate host owns the
store and is the MCP server; this process is the client, so it can only reach the store
through the host's tools, all of it in one transaction (``commit: whole-import``): a model
that fails half-way leaves the store as it was.

MODEL is a ``barid-brick-graph/1`` document, a Brick model already mapped onto Barid's
labels and relationship types by ``barid twin brick-export`` (rdflib does that work, and
an extension cannot install packages). A Turtle file is read directly when the Barid
package is importable, that is when ``relate`` runs inside the project's environment
(``uv run relate run ...``); the mapping is then the same code ``brick-export`` runs.
The JSON path needs only the standard library, so any python3 from 3.9 on can run it.

Labels and relationship types are written into the Cypher text, because Cypher cannot
take them as parameters, so both are checked against the set Barid's mapper emits before
anything reaches the store. Every relationship must join two nodes of the document with
the labels it names; ids and properties travel as parameters only.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

# The MCP revision this package speaks — the manifest's `protocol` and the
# handshake's `protocolVersion`. A host that answers another revision fails
# the handshake instead of downgrading.
PROTOCOL_VERSION = "2025-06-18"
NAME = "brick-import"
VERSION = "0.1.0"


def read_envelope() -> dict[str, Any]:
    """The host's request envelope: the manifest's resolved flag values, one
    JSON line on stdin, written before the session starts."""
    line = sys.stdin.readline()
    if not line:
        raise SystemExit("mcp: the host wrote no request envelope")
    return json.loads(line)


class Client:
    """The minimal MCP client: one JSON-RPC line per message, ids echoed.

    The host is the MCP server — it alone owns the store — so every call
    below is a `tools/call` on its five-tool table. The handshake publishes
    the mount's caps and the store's capacity; both stay on the client after
    `start()` so a walk can size its work against them.
    """

    def __init__(self) -> None:
        self._next_id = 0
        self.caps: dict[str, Any] = {}
        self.capacity: dict[str, Any] = {}

    def _send(self, message: dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
        sys.stdout.flush()

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        while True:
            line = sys.stdin.readline()
            if not line:
                raise SystemExit(f"mcp: the host closed the session before answering {method}")
            message = json.loads(line)
            if message.get("id") != request_id:
                continue  # a notification, or an answer nobody asked for
            if "error" in message:
                raise SystemExit(f"mcp: {method} refused: {json.dumps(message['error'])}")
            return message.get("result", {})

    def start(self) -> dict[str, Any]:
        """Read the envelope, run the initialize handshake, confirm it."""
        envelope = read_envelope()
        result = self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": NAME, "version": VERSION},
            },
        )
        answered = result.get("protocolVersion")
        if answered != PROTOCOL_VERSION:
            raise SystemExit(f"mcp: the host speaks {answered!r}, not {PROTOCOL_VERSION!r}")
        self.caps = result.get("caps", {})
        self.capacity = result.get("capacity", {})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return envelope

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """One `tools/call`; returns the tool's JSON result."""
        result = self.request("tools/call", {"name": tool, "arguments": arguments})
        for block in result.get("content", []):
            if block.get("type") == "text":
                return json.loads(block["text"])
        raise SystemExit(f"mcp: '{tool}' answered no text content")


# --------------------------------------------------------------------------
# Everything above is the glue `relate extension init brick-import --lang py`
# generates (the Transport contract). Below: the Barid import.
# --------------------------------------------------------------------------

FORMAT = "barid-brick-graph/1"

LABELS = frozenset(
    {
        "Site", "Building", "Floor", "Zone", "Room", "Location",
        "CoolingPlant", "ETS", "Chiller", "ThermalStorage", "AHU", "VAV", "FCU", "Equipment",
        "Point", "Meter", "Collection", "Entity",
    }
)  # fmt: skip
"""Every label ``barid.twin.brick`` maps a Brick or REC class to."""

RELATIONSHIPS = frozenset(
    {
        "LOCATED_AT", "HAS_FLOOR", "HAS_ZONE", "HAS_ROOM", "HAS_PART", "LOCATED_IN",
        "CHW_SUPPLIES", "FEEDS", "SERVES", "SUPPLIES", "POINT_OF", "METERS",
    }
)  # fmt: skip
"""Every relationship type ``barid.twin.brick`` maps a Brick predicate to."""

TURTLE_SUFFIXES = frozenset({".ttl", ".turtle"})

Row = dict[str, Any]
Statement = dict[str, Any]


class RefusedError(Exception):
    """The document is not one this extension will write; nothing has reached the store."""


def load(path: Path, building: str) -> dict[str, Any]:
    """The interchange document for ``path``: read as JSON, or mapped from Turtle."""
    if path.suffix.lower() in TURTLE_SUFFIXES:
        return _from_turtle(path, building or path.stem)
    raw = path.read_bytes()
    try:
        doc = json.loads(raw)
    except ValueError as err:
        raise RefusedError(f"{path} is neither Turtle nor JSON: {err}") from None
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise RefusedError(f"{path} is not a {FORMAT} document (write one with `barid twin brick-export`)")
    if building and building != doc.get("building"):
        raise RefusedError(
            f"{path} was mapped for building {doc.get('building')!r} and its ids carry that prefix; "
            f"export it again with --building {building}"
        )
    return doc


def _from_turtle(path: Path, building: str) -> dict[str, Any]:
    try:
        from barid.twin.brick import map_model, parse, to_interchange  # noqa: PLC0415
    except ImportError:
        raise RefusedError(
            "reading Turtle needs the Barid package: run relate inside the project's environment "
            "(`uv run relate run brick-import ...`), or convert the model first with "
            "`barid twin brick-export MODEL --building ID --out MODEL.json`"
        ) from None
    text = path.read_text(encoding="utf-8")
    return to_interchange(map_model(parse(text), building), source=path.name, text=text)


def plan(doc: dict[str, Any]) -> tuple[dict[str, list[Row]], dict[tuple[str, str, str], list[Row]]]:
    """Nodes per label and relationships per (type, source label, target label), validated."""
    try:
        return _plan(doc)
    except (KeyError, TypeError, AttributeError) as err:
        raise RefusedError(f"malformed {FORMAT} document: {type(err).__name__} {err}") from None


def _plan(doc: dict[str, Any]) -> tuple[dict[str, list[Row]], dict[tuple[str, str, str], list[Row]]]:
    nodes: dict[str, list[Row]] = {}
    label_of: dict[str, str] = {}
    for node in doc["nodes"]:
        label, node_id, props = node["label"], node["id"], node.get("props", {})
        if label not in LABELS:
            raise RefusedError(
                f"node {node_id!r} has label {label!r}, which Barid's Brick mapping never writes"
            )
        if node_id in label_of:
            raise RefusedError(f"node id {node_id!r} appears twice")
        nested = [k for k, v in props.items() if isinstance(v, dict)]
        if nested:
            raise RefusedError(
                f"node {node_id!r} has map-valued properties {nested}, which a graph cannot store"
            )
        label_of[node_id] = label
        nodes.setdefault(label, []).append({"id": node_id, "props": props})
    rels: dict[tuple[str, str, str], list[Row]] = {}
    for rel in doc["relationships"]:
        kind, src, dst = rel["type"], rel["src"], rel["dst"]
        if kind not in RELATIONSHIPS:
            raise RefusedError(f"relationship type {kind!r} is not one Barid's Brick mapping writes")
        for end, label in ((src, rel["src_label"]), (dst, rel["dst_label"])):
            if label_of.get(end) != label:
                raise RefusedError(
                    f"{kind} {src!r} -> {dst!r}: {end!r} is not a {label} node of this document"
                )
        rels.setdefault((kind, rel["src_label"], rel["dst_label"]), []).append({"src": src, "dst": dst})
    return nodes, rels


def statements(
    building: str, nodes: dict[str, list[Row]], rels: dict[tuple[str, str, str], list[Row]], rows_per: int
) -> list[Statement]:
    """Per-label MERGEs, then per-hop MATCH/MERGEs, each at most ``rows_per`` rows long.

    Each node is labelled as Barid schema 2.0.0 asks: ``Addressable`` (an id unique across
    labels) and its ``primary_label``, unless the store already gave it one.
    """
    out: list[Statement] = []
    for label in sorted(nodes):
        text = (
            f"UNWIND $rows AS r MERGE (n:`{label}` {{id: r.id}}) SET n += r.props, n.building = $building, "
            "n:Addressable, n.primary_label = coalesce(n.primary_label, $label)"
        )
        out += [
            {"statement": text, "parameters": {"rows": chunk, "building": building, "label": label}}
            for chunk in _chunks(nodes[label], rows_per)
        ]
    for kind, src, dst in sorted(rels):
        text = (
            f"UNWIND $rows AS r MATCH (a:`{src}` {{id: r.src}}), (b:`{dst}` {{id: r.dst}}) "
            f"MERGE (a)-[:`{kind}`]->(b)"
        )
        out += [
            {"statement": text, "parameters": {"rows": c}} for c in _chunks(rels[kind, src, dst], rows_per)
        ]
    return out


def _chunks(rows: list[Row], size: int) -> Iterator[list[Row]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def calls(items: list[Statement], max_statements: int, max_bytes: int) -> Iterator[list[Statement]]:
    """Group statements into ``batch_cypher`` calls that stay inside the host's caps."""
    call: list[Statement] = []
    size = 0
    for item in items:
        weight = len(json.dumps(item, separators=(",", ":")))
        if call and (len(call) >= max_statements or size + weight > max_bytes):
            yield call
            call, size = [], 0
        call.append(item)
        size += weight
    if call:
        yield call


def _indexed_labels(client: Client) -> set[str]:
    """Labels whose ``id`` the store already indexes (a Barid store keys every label's id)."""
    found = client.call("read_cypher", {"statement": "SHOW INDEXES"})
    return {
        row["labelsOrTypes"][0]
        for row in found.get("rows", [])
        if row.get("entityType") == "NODE" and row.get("properties") == ["id"] and row.get("labelsOrTypes")
    }


def _counter(results: list[dict[str, Any]], key: str) -> int:
    return sum(int(r.get(key, 0)) for r in results)


def walk(client: Client, envelope: dict[str, Any]) -> None:
    """Validate the model, index what the store does not, write it, and report the counts."""
    if not envelope.get("file"):
        raise SystemExit(f"{NAME}: pass the model file: relate run {NAME} MODEL -d STORE")
    path = Path(envelope["file"])  # the child inherits the user's working directory
    try:
        doc = load(path, envelope.get("building", ""))
        nodes, rels = plan(doc)
    except (RefusedError, OSError) as err:
        raise SystemExit(f"{NAME}: {err}") from None
    building = str(doc["building"])

    indexed = _indexed_labels(client)
    for label in sorted(set(nodes) - indexed):
        name = f"brick_import_{label.lower()}_id"
        client.call(
            "update_schema", {"statement": f"CREATE INDEX {name} IF NOT EXISTS FOR (n:`{label}`) ON (n.id)"}
        )

    caps = client.caps
    work = statements(building, nodes, rels, int(caps.get("maxRowsPerStatement", 1000)))
    results: list[dict[str, Any]] = []
    for call in calls(
        work, int(caps.get("maxStatements", 4096)), int(caps.get("maxRequestBytes", 1 << 24)) // 2
    ):
        results += client.call("batch_cypher", {"statements": call}).get("results", [])

    source = doc.get("source", {})
    digest = source.get("sha256") or hashlib.sha256(path.read_bytes()).hexdigest()
    n_nodes = sum(len(v) for v in nodes.values())
    n_rels = sum(len(v) for v in rels.values())
    client.call(
        "report_output",
        {
            "text": (
                f"{NAME}: {building} from {source.get('file', path.name)} (sha256 {digest[:12]}): "
                f"{n_nodes} nodes under {len(nodes)} labels ({_counter(results, 'nodes_created')} new), "
                f"{n_rels} relationships ({_counter(results, 'relationships_created')} new)"
            ),
            "starters": [
                "MATCH (n:Addressable) WHERE n.building IS NOT NULL RETURN n.building AS building, "
                "n.primary_label AS label, count(*) AS n ORDER BY building, n DESC LIMIT 50",
                "MATCH (a:AHU)-[:FEEDS]->(v:VAV) OPTIONAL MATCH (v)-[:SERVES]->(z:Zone) "
                "RETURN a.id AS ahu, count(DISTINCT v) AS vavs, count(DISTINCT z) AS zones "
                "ORDER BY vavs DESC LIMIT 10",
                "MATCH (p:Point)-[:POINT_OF]->(e) RETURN e.primary_label AS on, p.brick_class AS class, "
                "count(*) AS n ORDER BY n DESC LIMIT 20",
            ],
        },
    )


def main() -> None:
    client = Client()
    walk(client, client.start())


if __name__ == "__main__":
    main()
