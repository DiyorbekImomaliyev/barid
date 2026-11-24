"""Write a browser bundle for one store: graph JSONL, manifest, catalogue and chart series.

Layout of ``<out>/`` (one folder per store, named by its id)::

    manifest.json   what the bundle holds, where it came from, how to load it
    nodes.jsonl     {"id", "labels", "props"} per line
    rels.jsonl      {"s", "t", "type", "props"} per line
    catalog.json    queries/catalog entries that EXPLAIN classifies as pure reads
    series.json     daily meter totals and the M&V series

The parent folder also gets ``index.json``, which lists every bundle beside it so the
explorer can offer a store switcher. Output is deterministic (sorted, no timestamps) so a
re-export of an unchanged store produces no diff.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import relate

from barid import __version__
from barid.catalog import Catalog
from barid.export.graph import Budget, select_graph
from barid.export.series import MvPoint, daily_meter_totals, read_mv_series
from barid.export.wire import ExportError, JsonValue
from barid.schema import SCHEMA_VERSION, Label, split_statements
from barid.store import open_store

__all__ = ["FORMAT", "ExportOptions", "export_connection", "export_store"]

FORMAT = "barid-browser-bundle/1"
"""Bumped when the bundle layout changes in a way the explorer must know about."""

# Graph type first (it owns the keys), then indexes: the order apply_schema uses.
_SCHEMA_FILES = ("graph_type.cypher", "schema.cypher")

_STORE_FLAGS = (
    f"MATCH (n) WHERE n:`{Label.SITE}` OR n:`{Label.BUILDING}` "
    "RETURN n.name AS name, n.simulated AS simulated, coalesce(n.source, n.provenance) AS source, "
    "n.licence AS licence, "
    f"n:`{Label.SITE}` AS is_site ORDER BY is_site DESC, n.id LIMIT 100"
)


@dataclass(frozen=True, slots=True)
class ExportOptions:
    """Everything about an export except the store and the destination."""

    budget: Budget = field(default_factory=Budget)
    series_days: int = 365
    queries: Path | None = None
    """Root of the query catalogue; only its ``catalog`` kind is exported."""
    mv_series: Path | None = None
    simulated: bool | None = None
    """``None`` reads the ``simulated`` flag from the store's Site or Building nodes."""
    title: str | None = None
    source: str | None = None
    licence: str | None = None
    sample: bool = False
    """Marks a development bundle, listed after real stores in the index."""
    update_index: bool = True


def _schema_statements() -> list[str]:
    package = resources.files("barid.schema")
    return [s for name in _SCHEMA_FILES for s in split_statements(package.joinpath(name).read_text("utf-8"))]


def _catalog(db: relate.Connection, root: Path | None) -> tuple[list[dict[str, JsonValue]], dict[str, str]]:
    """Catalogue entries safe for the browser, plus the ids left out and why."""
    if root is None or not root.exists():
        return [], {}
    entries: list[dict[str, JsonValue]] = []
    skipped: dict[str, str] = {}
    for query in sorted(Catalog.load(root).of_kind("catalog"), key=lambda q: q.id):
        try:
            kind = db.execute("EXPLAIN " + query.statement).consume().query_type
        except relate.Error as err:
            skipped[query.id] = f"does not plan against this store: {err}"
            continue
        if kind != "r":
            skipped[query.id] = f"not a pure read (EXPLAIN query type {kind!r})"
            continue
        entries.append(
            {
                "id": query.id,
                "title": query.title,
                "description": query.description,
                "params": dict(query.params),
                "statement": query.statement,
                "fingerprint": query.fingerprint,
                "meta": json.loads(json.dumps(query.meta, default=str)),
            }
        )
    return entries, skipped


_BUNDLE_LICENCE = f"MATCH (b:`{Label.BUNDLE}`) RETURN b.licence AS licence ORDER BY b.id LIMIT 1"


def _store_facts(db: relate.Connection) -> dict[str, Any]:
    rows = [dict(row) for row in db.execute(_STORE_FLAGS).fetchall()]
    site = rows[0] if rows else {}
    stamped = db.execute(_BUNDLE_LICENCE).fetchall()
    return {
        "name": site.get("name"),
        "simulated": any(row["simulated"] is True for row in rows),
        "source": site.get("source"),
        # The registry stamps the licence on the Bundle node; a Site's own licence is the fallback.
        "licence": (stamped[0]["licence"] if stamped else None) or site.get("licence"),
    }


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _jsonl(rows: Iterable[Mapping[str, Any]]) -> bytes:
    return "".join(_dump(row) + "\n" for row in rows).encode()


def _update_index(folder: Path, entry: dict[str, JsonValue]) -> None:
    path = folder / "index.json"
    existing: list[dict[str, JsonValue]] = []
    if path.exists():
        existing = [d for d in json.loads(path.read_text("utf-8"))["datasets"] if d["id"] != entry["id"]]
    datasets = sorted([*existing, entry], key=lambda d: (bool(d.get("sample")), str(d["id"])))
    path.write_text(json.dumps({"datasets": datasets}, indent=2, ensure_ascii=False) + "\n", "utf-8")


def export_connection(
    db: relate.Connection,
    out: Path,
    *,
    dataset_id: str,
    source_name: str,
    options: ExportOptions,
    mv: Sequence[MvPoint] = (),
) -> dict[str, Any]:
    """Export from an open connection (only read) and return the manifest that was written."""
    selection = select_graph(db, options.budget)
    facts = _store_facts(db)
    catalog, skipped = _catalog(db, options.queries)
    series = {
        "meters": daily_meter_totals(db, options.series_days),
        "mv": [point.to_json() for point in mv],
    }

    out.mkdir(parents=True, exist_ok=True)
    nodes, rels = _jsonl(selection.nodes), _jsonl(selection.relationships)
    files = {
        "nodes": ("nodes.jsonl", nodes),
        "relationships": ("rels.jsonl", rels),
        "catalog": ("catalog.json", (_dump({"queries": catalog}) + "\n").encode()),
        "series": ("series.json", (_dump(series) + "\n").encode()),
    }
    for name, data in files.values():
        (out / name).write_bytes(data)

    digest = hashlib.sha256(nodes + b"\0" + rels).hexdigest()
    manifest: dict[str, Any] = {
        "format": FORMAT,
        "id": dataset_id,
        "title": options.title or facts["name"] or dataset_id,
        "simulated": facts["simulated"] if options.simulated is None else options.simulated,
        "sample": options.sample,
        "provenance": {
            "source": options.source or facts["source"] or source_name,
            "licence": options.licence or facts["licence"] or "unspecified",
            "store": source_name,
        },
        "versions": {"barid": __version__, "schema": SCHEMA_VERSION, "relate": relate.__version__},
        "counts": {
            "nodes": len(selection.nodes),
            "relationships": len(selection.relationships),
            "labels": selection.label_counts(),
            "types": selection.type_counts(),
        },
        "store_counts": {"labels": selection.store_labels, "types": selection.store_types},
        "subset": selection.tiers,
        "types": selection.types.to_manifest(),
        "schema": _schema_statements(),
        "catalog_skipped": skipped,
        "files": {key: name for key, (name, _) in files.items()},
        "digest": f"sha256:{digest}",
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", "utf-8")

    if options.update_index:
        _update_index(
            out.parent,
            {
                "id": dataset_id,
                "title": manifest["title"],
                "simulated": manifest["simulated"],
                "sample": options.sample,
                "nodes": manifest["counts"]["nodes"],
                "relationships": manifest["counts"]["relationships"],
                "digest": manifest["digest"],
            },
        )
    return manifest


def export_store(store: Path, out: Path, options: ExportOptions | None = None) -> dict[str, Any]:
    """Export a ``.rl`` bundle or folder store, opened read-only, to the folder ``out``."""
    if not store.exists():
        msg = f"{store}: no such store"
        raise ExportError(msg)
    opts = options or ExportOptions()
    mv = read_mv_series(opts.mv_series) if opts.mv_series else []
    db = open_store(store, read_only=True)
    try:
        return export_connection(db, out, dataset_id=out.name, source_name=store.name, options=opts, mv=mv)
    finally:
        db.close()
