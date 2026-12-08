"""Write a browser bundle for one store: graph JSONL, manifest, catalogue and chart series.

Layout of ``<out>/`` (one folder per store, named by its id)::

    manifest.json   what the bundle holds, where it came from, how to load it
    nodes.jsonl     {"id", "labels", "props"} per line
    rels.jsonl      {"s", "t", "type", "props"} per line
    catalog.json    queries/catalog entries that EXPLAIN classifies as pure reads
    commands.json   the queries/commands statements a person's command runs, and the ledger append
    series.json     daily meter totals and the site calendar, annual building energy and the M&V series
    savings.json    each measured fix's daily baseline and meter (kWh of electricity), from its report
    hourly.json     the last days of the few hourly streams the explorer shows at the app time, when
                    the store's Parquet streams are beside it (``timeseries/<store id>/``)
    rooms.json      a hotel's guest rooms: each room's air temperature and humidity, hour by hour,
                    for the last few days, in the shape of hourly.json
    sessions.json   the recorded answers whose judgments the store carries, replayed without a
                    model (``barid.export.sessions``)
    live-run.json   a recorded run of the live twin on the scene the store's twin publishes, for the
                    Live screen when no live store is served (``barid.export.live``); it names its
                    site, and the manifest's ``live_run`` says which file and site, or that the
                    site has none and why
    <id>.audit.tar  the site's audit pack, a static download (``barid.agent.pack``), when the store
                    holds a ledger and the export asks for it; the manifest's ``audit_pack`` names
                    it with its SHA-256 and the store's content fingerprint

A portfolio store, which adds site stores up per building, exports in the same layout with its
own graph type and queries and no ``commands.json`` (``barid.export.portfolio``).

The parent folder also gets ``index.json``, which lists every bundle beside it so the
explorer can offer a store switcher. Output is deterministic (sorted, no timestamps) so a
re-export of an unchanged store produces no diff.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from importlib import resources
from pathlib import Path
from typing import Any

import relate

from barid import __version__
from barid.agent.pack import PackError, build_pack, pack_name
from barid.agent.settings import SESSIONS
from barid.catalog import Catalog, Query
from barid.export.first_view import FILENAME as FIRST_VIEW
from barid.export.first_view import first_view_json
from barid.export.graph import Budget, select_graph
from barid.export.hourly import HOURLY_DAYS, ROOM_DAYS, hourly_readings, room_readings
from barid.export.live import FILENAME as LIVE_RUN
from barid.export.live import live_entry, live_recording, scene_for
from barid.export.portfolio import portfolio_bundle
from barid.export.proofs import FILENAME as PROOFS
from barid.export.proofs import proofs_json
from barid.export.provenance import LicenceFrom, attribution_lines, read_bundle, source_entries
from barid.export.savings import savings_series
from barid.export.series import (
    ANNUAL_DAYS,
    MvPoint,
    annual_building_energy,
    campus_calendar,
    daily_meter_totals,
    read_mv_series,
)
from barid.export.sessions import FILENAME as SESSIONS_FILE
from barid.export.sessions import sessions_json
from barid.export.whatif import FILENAME as PREVIEWS
from barid.export.whatif import previews_json
from barid.export.wire import ExportError, JsonValue
from barid.live.workspace import WorkspaceError
from barid.mv.impact import MeterKind, impact
from barid.schema import SCHEMA_VERSION, Label, split_statements
from barid.store import count_rows, open_store

__all__ = ["FORMAT", "LEDGER_APPEND", "ExportOptions", "export_connection", "export_store"]

FORMAT = "barid-browser-bundle/1"
"""Bumped when the bundle layout changes in a way the explorer must know about."""

LEDGER_APPEND = "ledger_append"
CARD_MEMORY = "card_memory"
"""The statement that appends a command's ledger event; exported beside the command statements."""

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
    annual_days: int = ANNUAL_DAYS
    queries: Path | None = None
    """Root of the query catalogue; only its ``catalog`` kind is exported."""
    mv_series: Path | None = None
    timeseries: Path | None = None
    """The store's hourly Parquet streams; ``export_store`` finds them beside the store when unset."""
    hourly_days: int = HOURLY_DAYS
    room_days: int = ROOM_DAYS
    simulated: bool | None = None
    """``None`` reads the ``simulated`` flag from the store's Site or Building nodes."""
    title: str | None = None
    source: str | None = None
    licence: str | None = None
    """Licence for a store without a Bundle node; a store's Bundle node states its own."""
    sample: bool = False
    """Marks a development bundle, listed after real stores in the index."""
    sessions: Path | None = SESSIONS
    """The recorded sessions the bundle may ship (the packaged ones by default); ``None`` ships none."""
    update_index: bool = True
    audit_pack: bool = False
    """Write the site's audit pack beside the bundle (``export_store`` only: it reads the store file)."""
    live_run: bool = True
    """Write the recorded run of the live twin (``live-run.json``) when the store is a live scene's twin
    (``export_store`` only: it replays the scene on the stores beside it; :mod:`barid.export.live`)."""


def _schema_statements() -> list[str]:
    package = resources.files("barid.schema")
    return [s for name in _SCHEMA_FILES for s in split_statements(package.joinpath(name).read_text("utf-8"))]


def _entry(query: Query) -> dict[str, JsonValue]:
    """A query as the browser reads it: its text, its parameters and what it says about itself."""
    return {
        "id": query.id,
        "title": query.title,
        "description": query.description,
        "params": dict(query.params),
        "statement": query.statement,
        "fingerprint": query.fingerprint,
        "meta": json.loads(json.dumps(query.meta, default=str)),
    }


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
        entries.append(_entry(query))
    return entries, skipped


def _commands(root: Path | None) -> list[dict[str, JsonValue]]:
    """The write statements a person's command may run in the browser's own copy of the graph.

    Only the statements that apply a command (their ``commands`` names its kinds), the ledger append
    and memory's verdict (``card_memory``, which a note's command is followed by) go out; the
    agent's and M&V's writes (``card_upsert``, ``card_verify``) stay behind.
    """
    if root is None or not root.exists():
        return []
    return [
        _entry(query)
        for query in sorted(Catalog.load(root).of_kind("commands"), key=lambda q: q.id)
        if query.meta.get("commands") or query.id in (LEDGER_APPEND, CARD_MEMORY)
    ]


def _store_facts(db: relate.Connection) -> dict[str, Any]:
    rows = [dict(row) for row in db.execute(_STORE_FLAGS).fetchall()]
    site = rows[0] if rows else {}
    return {
        "name": site.get("name"),
        "simulated": any(row["simulated"] is True for row in rows),
        "source": site.get("source"),
        "licence": site.get("licence"),
    }


def _provenance(
    db: relate.Connection, facts: Mapping[str, Any], options: ExportOptions, store: str
) -> dict[str, Any]:
    """Source, licence, the sources the Bundle node names and the attribution lines they require."""
    bundle = read_bundle(db)
    licence_from: LicenceFrom | None
    if bundle is not None:
        if options.licence and options.licence != bundle.licence:
            msg = (
                f"the store's Bundle node states the licence {bundle.licence!r}; "
                f"--licence {options.licence!r} contradicts it"
            )
            raise ExportError(msg)
        licence, licence_from = bundle.licence, "bundle"
    elif options.licence:
        licence, licence_from = options.licence, "export option"
    elif facts["licence"]:
        licence, licence_from = facts["licence"], "site"
    else:
        licence, licence_from = "unspecified", None
    cited = bundle.sources if bundle else ()
    return {
        "source": options.source or facts["source"] or (bundle.title if bundle else None) or store,
        "licence": licence,
        "licence_from": licence_from,
        "store": store,
        "sources": source_entries(cited),
        "attributions": attribution_lines(cited),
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


def _first_view(
    dataset_id: str,
    options: ExportOptions,
    *,
    nodes: bytes,
    rels: bytes,
    types: Mapping[str, Any],
    catalog: Sequence[Mapping[str, Any]],
    digest: str,
) -> dict[str, tuple[str, bytes]]:
    """The bundle's first-view answers (:mod:`barid.export.first_view`), when its site lists runs."""
    answers = first_view_json(
        dataset_id,
        queries=options.queries,
        nodes=nodes,
        rels=rels,
        schema=_schema_statements(),
        types=types,
        catalog=catalog,
        digest=f"sha256:{digest}",
    )
    return {} if answers is None else {"first_view": (FIRST_VIEW, answers)}


def export_connection(
    db: relate.Connection,
    out: Path,
    *,
    dataset_id: str,
    source_name: str,
    options: ExportOptions,
    mv: Sequence[MvPoint] = (),
    audit_pack: Mapping[str, Any] | None = None,
    live_run: bytes | None = None,
) -> dict[str, Any]:
    """Export from an open connection (only read) and return the manifest that was written.

    ``audit_pack`` is what the manifest says about the audit pack written beside the bundle;
    ``live_run`` is the recorded run of the live twin to write beside it. A portfolio store exports
    its own schema and queries and names its sites' stores (:mod:`barid.export.portfolio`).
    """
    selection = select_graph(db, options.budget)
    facts = _store_facts(db)
    provenance = _provenance(db, facts, options, source_name)
    catalog, skipped = _catalog(db, options.queries)
    portfolio = portfolio_bundle(db)
    if portfolio is not None:
        catalog = [query for query in catalog if portfolio.answers(str(query["id"]))]
    calendar = campus_calendar(db, options.series_days)
    series = {
        "meters": daily_meter_totals(db, options.series_days),
        "calendar": calendar,
        "annual": annual_building_energy(db, options.annual_days),
        "mv": [point.to_json() for point in mv],
    }

    out.mkdir(parents=True, exist_ok=True)
    nodes, rels = _jsonl(selection.nodes), _jsonl(selection.relationships)
    files = {
        "nodes": ("nodes.jsonl", nodes),
        "relationships": ("rels.jsonl", rels),
        "catalog": ("catalog.json", (_dump({"queries": catalog}) + "\n").encode()),
        "commands": ("commands.json", (_dump({"commands": _commands(options.queries)}) + "\n").encode()),
        "series": ("series.json", (_dump(series) + "\n").encode()),
        "proofs": (PROOFS, proofs_json()),
        "sessions": (SESSIONS_FILE, sessions_json(db, options.sessions)),
    }
    if (savings := savings_series(db)) is not None:
        files["savings"] = ("savings.json", (_dump(savings) + "\n").encode())
    if (previews := previews_json(db)) is not None:
        files["previews"] = (PREVIEWS, previews)
    if live_run is not None:
        files["live"] = (LIVE_RUN, live_run)
    if portfolio is not None:
        del files["commands"]
    if options.timeseries is not None and calendar:
        last_day = dt.date.fromisoformat(str(calendar[-1][0]))
        hourly = hourly_readings(db, options.timeseries, last_day, options.hourly_days)
        files["hourly"] = ("hourly.json", (_dump(hourly) + "\n").encode())
        if (rooms := room_readings(db, options.timeseries, last_day, options.room_days)) is not None:
            files["rooms"] = ("rooms.json", (_dump(rooms) + "\n").encode())
    digest = hashlib.sha256(nodes + b"\0" + rels).hexdigest()
    if portfolio is None:
        types = selection.types.to_manifest()
        files |= _first_view(
            dataset_id, options, nodes=nodes, rels=rels, types=types, catalog=catalog, digest=digest
        )
    for name, data in files.values():
        (out / name).write_bytes(data)

    manifest: dict[str, Any] = {
        "format": FORMAT,
        "id": dataset_id,
        "title": options.title or (portfolio and portfolio.title) or facts["name"] or dataset_id,
        "simulated": facts["simulated"] if options.simulated is None else options.simulated,
        "sample": options.sample,
        "provenance": provenance,
        # The conversion chain from cooling energy to electricity, CO2 and money, in the words every measured
        # saving carries: a site with no saving measured yet states the same factors and sources.
        "impact_assumptions": impact(0.0, MeterKind.CHILLED_WATER).assumptions,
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
        "schema": list(portfolio.schema) if portfolio is not None else _schema_statements(),
        "catalog_skipped": skipped,
        "files": {key: name for key, (name, _) in files.items()},
        "digest": f"sha256:{digest}",
    }
    if audit_pack is not None:
        manifest["audit_pack"] = dict(audit_pack)
    # A site says which live run it holds, or that it has none; a portfolio names its sites' stores.
    manifest |= (
        {"live_run": live_entry(live_run)}
        if portfolio is None
        else {"built_from": list(portfolio.built_from)}
    )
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
                **({"portfolio": True} if portfolio is not None else {}),
            },
        )
    return manifest


def export_store(store: Path, out: Path, options: ExportOptions | None = None) -> dict[str, Any]:
    """Export a ``.rl`` bundle or folder store, opened read-only, to the folder ``out``."""
    if not store.exists():
        msg = f"{store}: no such store"
        raise ExportError(msg)
    opts = options or ExportOptions()
    beside = store.parent / "timeseries" / store.name.removesuffix(".rl")
    if opts.timeseries is None and beside.is_dir():
        opts = replace(opts, timeseries=beside)
    mv = read_mv_series(opts.mv_series) if opts.mv_series else []
    pack = _audit_pack(store, out) if opts.audit_pack else None
    live_run = _live_run(store, opts) if opts.live_run else None
    db = open_store(store, read_only=True)
    try:
        return export_connection(
            db,
            out,
            dataset_id=out.name,
            source_name=store.name,
            options=opts,
            mv=mv,
            audit_pack=pack,
            live_run=live_run,
        )
    finally:
        db.close()


def _live_run(store: Path, options: ExportOptions) -> bytes | None:
    """The live twin's recorded run, when the store is a live scene's twin and the catalogue is exported."""
    scene = scene_for(store.name.removesuffix(".rl"))
    if scene is None or options.queries is None:
        return None
    try:
        return live_recording(scene, store.parent, options.queries)
    except WorkspaceError as exc:
        msg = f"the live twin's recorded run could not be made from {store.parent}: {exc}"
        raise ExportError(msg) from exc


_LEDGER = f"MATCH (e:`{Label.LEDGER_EVENT}`) RETURN count(e) AS n"


def _audit_pack(store: Path, out: Path) -> dict[str, Any] | None:
    """Write the site's audit pack into the bundle folder, when the store holds a ledger to audit."""
    if count_rows(store, _LEDGER) == 0:
        return None
    try:
        return build_pack(store, out / pack_name(out.name), store_id=out.name).summary()
    except PackError as exc:
        msg = f"the audit pack of {store.name} could not be written: {exc}"
        raise ExportError(msg) from exc
