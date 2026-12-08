"""Write the scaling table: five catalogue queries on 1, 10 and 100 hotel towers in one store.

Each tower is a full copy of the committed hotel twin's graph (``stores/qa-doh-hotel.rl``: its
floors, rooms, fan coils, risers and plant, its findings, cards, search entries, day profiles
and stays) under its own ids, loaded into one ``:memory:`` store that enforces Barid's graph
type; the first tower keeps the committed ids. Each tower then takes the hotel's sample
property-management feed (``extensions/hotel-import/samples``) through the ``hotel-import``
extension's own code, run in this process against the same store (the extension speaks to its
host through ``read_cypher`` and ``batch_cypher``; here those calls run on the connection), so
the stays of every tower arrive the way a hotel's nightly feed would.

At 1, 10 and 100 towers the script records the store's nodes and relationships, the time the
towers and their feeds took to load, and for each query its db hits under ``PROFILE`` and the
median of nine timed runs after two warm-ups. The parameters are the plan table's own
(``scripts/query_plans.py``, the hotel's cases), read from the store at each size, so a walk
starts from the same kind of node every time. Db hits are deterministic for a store and a
statement; milliseconds depend on the machine and on what else runs on it.

Writes ``reports/relate/scaling.json`` and ``reports/relate/scaling.md``.

Usage: uv run python scripts/scaling.py [--towers 1 10 100]
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import platform
import sys
import time
from collections import defaultdict
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import relate

sys.path.insert(0, str(Path(__file__).resolve().parent))
import query_plans as plans

from barid.catalog import Catalog
from barid.store import open_store, transaction

REPO = Path(__file__).resolve().parents[1]
HOTEL = REPO / "stores" / "qa-doh-hotel.rl"
EXTENSION = REPO / "extensions" / "hotel-import"
JSON_OUT = REPO / "reports" / "relate" / "scaling.json"
MD_OUT = REPO / "reports" / "relate" / "scaling.md"
QUERIES = ("agent_affected", "web_today_path", "agent_search", "fdd_blast_radius", "agent_campus_overview")
"""Three walks anchored on one node (a unit's reach, a card's path from the plant, a search placed by
walking), one that starts from every open finding on a zone, and one that summarises the whole site."""
TOWERS = (1, 10, 100)
BATCH = 5000
VECTORS = {"embedding": 384, "shape": 24}
"""The vector properties of the hotel's graph and their dimensions."""


# --- Reading the hotel once ---------------------------------------------------------------------


def _wire(value: Any) -> tuple[str, Any]:
    """A property value as a parameter, with how Cypher turns it back: ``plain``, ``datetime``,
    ``vector`` or ``point``."""
    if isinstance(value, relate.Vector):
        return "vector", [float(x) for x in value.values]
    if isinstance(value, relate.Temporal):
        return "datetime", value.text
    if isinstance(value, dt.datetime):
        return "datetime", value.isoformat()
    if isinstance(value, relate.Point):
        return "point", {"srid": value.srid, "x": value.x, "y": value.y}
    return "plain", value


class Element:
    """One node or relationship of the hotel: its plain properties and the ones Cypher must rebuild."""

    __slots__ = ("plain", "special")

    def __init__(self, props: Mapping[str, Any]) -> None:
        self.plain: dict[str, Any] = {}
        self.special: dict[str, tuple[str, Any]] = {}
        for name, value in props.items():
            kind, wired = _wire(value)
            if kind == "plain":
                self.plain[name] = wired
            else:
                self.special[name] = (kind, wired)


def read_hotel() -> tuple[list[tuple[tuple[str, ...], str, Element]], list[tuple[str, str, str, Element]]]:
    """The hotel's nodes (labels, id, properties) and relationships (type, start id, end id, properties)."""
    db = relate.connect(str(HOTEL), read_only=True)
    try:
        nodes = [
            (tuple(r["labels"]), str(r["id"]), Element(r["props"]))
            for r in db.execute(
                "MATCH (n) RETURN labels(n) AS labels, n.id AS id, properties(n) AS props"
            ).fetchall()
        ]
        rels = [
            (str(r["type"]), str(r["s"]), str(r["t"]), Element(r["props"]))
            for r in db.execute(
                "MATCH (a)-[x]->(b) RETURN type(x) AS type, a.id AS s, b.id AS t, properties(x) AS props"
            ).fetchall()
        ]
    finally:
        db.close()
    return nodes, rels


# --- Writing towers -----------------------------------------------------------------------------


def _rebuild(var: str, specials: Mapping[str, str]) -> str:
    """The SET items that rebuild a group's special properties from ``r.s``."""
    items = []
    for name, kind in sorted(specials.items()):
        source = f"r.s.`{name}`"
        if kind == "vector":
            items.append(f"{var}.`{name}` = vector({source}, {VECTORS[name]}, FLOAT32)")
        elif kind == "datetime":
            items.append(f"{var}.`{name}` = datetime({source})")
        else:
            items.append(f"{var}.`{name}` = point({source})")
    return ("SET " + ", ".join(items)) if items else ""


def _batches(rows: list[dict[str, Any]]) -> Iterator[list[dict[str, Any]]]:
    for i in range(0, len(rows), BATCH):
        yield rows[i : i + BATCH]


def _renamer(prefix: str, ids: frozenset[str]):
    def rename(value: Any) -> Any:
        if not prefix:
            return value
        if isinstance(value, str) and value in ids:
            return prefix + value
        if isinstance(value, list) and value and all(isinstance(x, str) and x in ids for x in value):
            return [prefix + x for x in value]
        return value

    return rename


def add_tower(
    db: relate.Connection,
    k: int,
    nodes: list[tuple[tuple[str, ...], str, Element]],
    rels: list[tuple[str, str, str, Element]],
    keyed: Mapping[str, str],
) -> str:
    """Write tower ``k`` (ids prefixed ``T<k>-`` after the first); returns its building's id."""
    prefix = f"T{k:03d}-" if k else ""
    rename = _renamer(prefix, frozenset(keyed))
    groups: dict[tuple[tuple[str, ...], tuple[tuple[str, str], ...]], list[dict[str, Any]]]
    groups = defaultdict(list)
    for labels, _, e in nodes:
        kinds = tuple(sorted((name, kind) for name, (kind, _) in e.special.items()))
        plain = {name: rename(v) for name, v in e.plain.items()}
        groups[(labels, kinds)].append({"p": plain, "s": {name: w for name, (_, w) in e.special.items()}})
    with transaction(db):
        for (labels, kinds), rows in groups.items():
            label = ":".join(f"`{x}`" for x in labels)
            statement = f"UNWIND $rows AS r CREATE (n:{label}) SET n = r.p {_rebuild('n', dict(kinds))}"
            for chunk in _batches(rows):
                db.execute(statement, {"rows": chunk}).consume()
    edges: dict[tuple[str, str, str, tuple[tuple[str, str], ...]], list[dict[str, Any]]] = defaultdict(list)
    for kind, s, t, e in rels:
        specials = tuple(sorted((name, k2) for name, (k2, _) in e.special.items()))
        edges[(kind, keyed[s], keyed[t], specials)].append(
            {"a": prefix + s, "b": prefix + t, "p": e.plain, "s": {n: w for n, (_, w) in e.special.items()}}
        )
    with transaction(db):
        for (kind, start, end, specials), rows in edges.items():
            statement = (
                f"UNWIND $rows AS r MATCH (a:`{start}` {{id: r.a}}) MATCH (b:`{end}` {{id: r.b}}) "
                f"CREATE (a)-[x:`{kind}`]->(b) SET x = r.p {_rebuild('x', dict(specials))}"
            )
            for chunk in _batches(rows):
                db.execute(statement, {"rows": chunk}).consume()
    [building] = [i for labels, i, _ in nodes if "Building" in labels]
    return prefix + building


# --- The hotel's PMS feed, through hotel-import ---------------------------------------------------


def _extension() -> ModuleType:
    spec = importlib.util.spec_from_file_location("hotel_import", EXTENSION / "hotel_import.py")
    if spec is None or spec.loader is None:
        raise ImportError(f"no hotel-import extension in {EXTENSION}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look their module up while it loads
    spec.loader.exec_module(module)
    return module


def _json(value: Any) -> Any:
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, relate.Temporal):
        return value.text
    return value


class InProcessHost:
    """The two host tools hotel-import calls, answered on a connection: what ``relate run`` does over
    MCP, in this process."""

    caps: Mapping[str, Any] = {"maxRowsPerStatement": 1000, "maxStatements": 4096, "maxRequestBytes": 1 << 24}

    def __init__(self, db: relate.Connection) -> None:
        self.db = db

    def call(self, tool: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        if tool == "read_cypher":
            rows = self.db.execute(arguments["statement"], dict(arguments.get("parameters") or {}))
            return {"rows": [{k: _json(v) for k, v in dict(row).items()} for row in rows.fetchall()]}
        if tool == "batch_cypher":
            with transaction(self.db):
                for item in arguments["statements"]:
                    self.db.execute(item["statement"], dict(item.get("parameters") or {})).consume()
            return {}
        raise ValueError(f"hotel-import called {tool}, which this host does not answer")


def import_feed(db: relate.Connection, building: str, extension: ModuleType) -> int:
    """Load the sample PMS feeds into one tower; returns the stays its report counts as written."""
    envelope = {
        "file": str(EXTENSION / "samples" / "rooms.csv"),
        "events": str(EXTENSION / "samples" / "events.csv"),
        "building": building,
    }
    report = extension.run(InProcessHost(db), envelope)
    return len(report.stays.upsert)


# --- Measuring --------------------------------------------------------------------------------------


def _count(db: relate.Connection, statement: str) -> int:
    return int(db.execute(statement).fetchall()[0]["n"])


def measure(db: relate.Connection, catalog: Catalog) -> dict[str, Any]:
    out = {}
    for qid in QUERIES:
        query = catalog.get(qid)
        params = plans.params_for(db, qid, plans.HOTEL)
        try:
            m, _ = plans.profile(db, query, params)
        except relate.DataError as exc:  # a value over Relate's memory safety limit at this size
            out[qid] = {
                "db_hits": None,
                "rows": None,
                "ms": None,
                "refused": " ".join(str(exc).split())[:120],
            }
            continue
        out[qid] = {"db_hits": m.db_hits, "rows": m.rows, "ms": m.ms}
    return out


def run(towers: tuple[int, ...], budget_min: float) -> dict[str, Any]:
    """Grow one store tower by tower and measure it at each size in ``towers``; a size whose loading
    would take longer than ``budget_min`` minutes at the rate measured so far is left out and said."""
    catalog = Catalog.load(REPO / "queries")
    nodes, rels = read_hotel()
    keyed = {i: ("Addressable" if "Addressable" in labels else labels[0]) for labels, i, _ in nodes}
    extension = _extension()
    db = open_store(":memory:")
    sizes: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    built, load_s, import_s, stays = 0, 0.0, 0.0, 0
    try:
        for target in sorted(towers):
            if built:
                minutes = (load_s + import_s) / built * (target - built) / 60
                if minutes > budget_min:
                    skipped.append({"towers": target, "projected_load_min": round(minutes)})
                    continue
            while built < target:
                started = time.perf_counter()
                building = add_tower(db, built, nodes, rels, keyed)
                load_s += time.perf_counter() - started
                started = time.perf_counter()
                stays += import_feed(db, building, extension)
                import_s += time.perf_counter() - started
                built += 1
            sizes.append(
                {
                    "towers": built,
                    "nodes": _count(db, "MATCH (n) RETURN count(n) AS n"),
                    "relationships": _count(db, "MATCH ()-[x]->() RETURN count(x) AS n"),
                    "load_s": round(load_s, 1),
                    "import_s": round(import_s, 1),
                    "stays_imported": stays,
                    "queries": measure(db, catalog),
                }
            )
            print(json.dumps(sizes[-1]), flush=True)
    finally:
        db.close()
    return {
        "store": "qa-doh-hotel",
        "tower": {"nodes": len(nodes), "relationships": len(rels)},
        "queries": list(QUERIES),
        "sizes": sizes,
        "not_run": skipped,
        "machine": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
    }


# --- The report ---------------------------------------------------------------------------------


def _growth(first: float | None, last: float | None) -> str:
    if first is None or last is None:
        return "-"
    return "flat" if first == last else f"x{last / first:,.1f}" if first else "from 0"


def _hits(entry: Mapping[str, Any]) -> str:
    """A query's db hits at one size, or why Relate refused it there (no timings: they vary)."""
    return "over the 256 MB value limit" if entry["db_hits"] is None else f"{entry['db_hits']:,}"


def markdown(doc: Mapping[str, Any]) -> str:
    sizes = doc["sizes"]
    first, last = sizes[0], sizes[-1]
    lines = [
        "# Scaling: one hotel tower to a hundred in one store",
        "",
        "Written by `scripts/scaling.py`. Each tower is a full copy of the hotel twin's graph "
        f"({doc['tower']['nodes']:,} nodes and {doc['tower']['relationships']:,} relationships) "
        "under its own ids, in one `:memory:` store that enforces Barid's graph type; each then takes the "
        "hotel's sample property-management feed through the `hotel-import` extension's own code. "
        "Every query runs with the plan table's parameters (`scripts/query_plans.py`) and is profiled "
        "with `PROFILE`; its time is the median of nine runs after two warm-ups. The data are simulated; "
        "db hits are exact for a store and a statement, milliseconds depend on the machine and on what "
        f"else runs on it ({doc['machine']}).",
        "",
        "## The store",
        "",
        "| Towers | Nodes | Relationships | Load (s) | Feeds through hotel-import (s) |",
        "|---:|---:|---:|---:|---:|",
    ]
    for s in sizes:
        counts = f"| {s['towers']} | {s['nodes']:,} | {s['relationships']:,} "
        lines.append(counts + f"| {s['load_s']:,.1f} | {s['import_s']:,.1f} |")
    lines += [
        "",
        "## Five queries",
        "",
        "| Query | "
        + " | ".join(f"{s['towers']} tower{'s' if s['towers'] > 1 else ''}: db hits" for s in sizes)
        + f" | Db hits, {first['towers']} to {last['towers']} |",
        "|---|" + "---:|" * len(sizes) + "---:|",
    ]
    for qid in doc["queries"]:
        cells = [_hits(s["queries"][qid]) for s in sizes]
        growth = _growth(first["queries"][qid]["db_hits"], last["queries"][qid]["db_hits"])
        lines.append(f"| `{qid}` | " + " | ".join(cells) + f" | {growth} |")
    lines += [
        "",
        "Relate 1.4 counts no db hits for a `SHORTEST` expansion or a `SEARCH`, so for `agent_search` the "
        "count bounds only the lookups around its index searches; its time includes them.",
        "",
    ]
    for skip in doc.get("not_run") or []:
        lines += [
            f"Not run: {skip['towers']} towers, whose loading would take about {skip['projected_load_min']} "
            "minutes at the rate measured here (`--budget-min` sets the limit).",
            "",
        ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--towers", type=int, nargs="+", default=list(TOWERS))
    parser.add_argument("--budget-min", type=float, default=15.0, help="most minutes of loading per size")
    args = parser.parse_args()
    doc = run(tuple(args.towers), args.budget_min)
    JSON_OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    MD_OUT.write_text(markdown(doc), encoding="utf-8")
    print(f"wrote {JSON_OUT.relative_to(REPO)} and {MD_OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
