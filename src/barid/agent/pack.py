"""The audit pack: a site's decisions and their proof, in one file anyone can check without Barid.

``barid audit pack qa-doh-campus`` writes ``qa-doh-campus.audit.tar``, a plain tar archive of one
folder::

    qa-doh-campus.audit/
      README.txt    what the pack holds and how to check it with stock tools
      pack.json     the manifest: the store and its content fingerprint, the chain's length and
                    head, the versions, the rules, what is shared, and every file's SHA-256
      SHA256SUMS    the SHA-256 of every other file (``shasum -a 256 -c SHA256SUMS``)
      graph/        a Relate store in the open json codec: the decision subgraph

The subgraph is copied from the store in a fixed order into a fresh store, which
``relate clone --to-snapshot-format json`` converts, so the same store gives the same files;
the archive fixes every member's owner, mode and time (the chain head's), so it gives the same
bytes too. The browser bundle ships it as a static download (``barid export``).

What the graph holds is an allow-list, label by label and field by field (:data:`FIELDS`): the
hash chain, the agent's judgments with the query runs they rest on (each run with its rows'
digest), the cards, the decisions and notes on them, the work orders with their frozen M&V
plans and measured outcomes, the rules, the findings those records are about, the store's
provenance node and the site. Places, equipment and meters a record points at come as
references (:data:`REFERENCE_LABELS`): their id, kind and name only. Nothing else leaves the
store: no time series, no room stays or guests, and no field a later change adds to a shared
label until it is listed here.

:func:`verify_pack` checks a pack on its own: the archive's shape, every file against
``SHA256SUMS`` and ``pack.json``, the graph against its fingerprint, the chain from its genesis
to the published head, each judgment's claim against its ledger digest, and, given the store,
the store's fingerprint.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import relate

from barid.agent.audit import events, verify
from barid.agent.digest import digest
from barid.agent.fingerprint import Fingerprint, fingerprint, fingerprint_store
from barid.agent.settings import QUERIES
from barid.catalog import Catalog
from barid.schema import Label, Rel
from barid.store import relate_cli, transaction

__all__ = [
    "FIELDS",
    "FORMAT",
    "REFERENCE_FIELDS",
    "REFERENCE_LABELS",
    "RELATIONSHIPS",
    "SUFFIX",
    "Check",
    "Pack",
    "PackError",
    "build_pack",
    "pack_name",
    "verify_pack",
]

FORMAT = "barid-audit-pack/1"
SUFFIX = ".audit.tar"
GRAPH = "graph"
SUMS = "SHA256SUMS"
MANIFEST = "pack.json"
README = "README.txt"

_FINDING_FIELDS = (
    "id",
    "primary_label",
    "rule_id",
    "code",
    "title",
    "status",
    "severity",
    "severity_level",
    "first_seen",
    "last_seen",
    "detected_at",
    "resolved_at",
    "days",
    "episodes",
    "active_minutes",
    "magnitude",
    "peak",
    "unit",
    "diagnosis",
    "note",
    "day",
    "expected_kwh",
    "residual_kwh",
    "band_lo",
    "band_hi",
    "cusum",
    "confidence",
    "simulated",
)

FIELDS: Mapping[str, tuple[str, ...]] = {
    Label.BUNDLE: (
        "id",
        "primary_label",
        "title",
        "licence",
        "sources",
        "schema_version",
        "barid_version",
        "relate_version",
        "ledger_head",
    ),
    Label.SITE: (
        "id",
        "primary_label",
        "name",
        "simulated",
        "provenance",
        "scenario",
        "scenario_version",
        "tz",
    ),
    Label.LEDGER_EVENT: (
        "id",
        "primary_label",
        "seq",
        "kind",
        "subject",
        "at",
        "payload_json",
        "prev_hash",
        "hash",
    ),
    Label.JUDGMENT: (
        "id",
        "primary_label",
        "session",
        "question",
        "claim",
        "confidence",
        "backed",
        "status",
        "model",
        "prompt_hash",
        "as_of",
        "created_at",
        "severity",
        "severity_level",
        "estimate_id",
        "estimated_kwh",
        "estimated_kwh_low",
        "estimated_kwh_high",
        "saving_status",
        "saving_note",
        "simulated",
        "approved_by",
        "approved_at",
        "outcome",
        "outcome_verdict",
        "grade_basis",
        "measured_kwh",
        "measured_unit",
        "graded_at",
    ),
    Label.QUERY_RUN: (
        "id",
        "primary_label",
        "session",
        "query_id",
        "params_json",
        "row_count",
        "rows_hash",
        "at",
    ),
    Label.INBOX_ITEM: (
        "id",
        "primary_label",
        "site",
        "building",
        "place",
        "zone",
        "zones",
        "floors",
        "rooms",
        "room_names",
        "rooms_open",
        "shared",
        "meter",
        "title",
        "summary",
        "recommended_action",
        "effect_text",
        "text_source",
        "severity_level",
        "rank",
        "state",
        "opened_at",
        "updated_at",
        "unit",
        "metered",
        "simulated",
        "value_kwh",
        "value_low",
        "value_high",
        "value_basis",
        "value_period",
        "value_day_types",
        "value_what",
        "value_note",
        "value_source",
        "value_query",
        "value_qar",
        "value_tco2",
        "work_order",
        "work_order_shown",
        "suppressed_by",
        "rank_lowered_by",
        "conflict",
        "review_due",
        "note_ids",
    ),
    Label.DECISION: (
        "id",
        "primary_label",
        "kind",
        "role",
        "at",
        "command_id",
        "reason",
        "reason_code",
        "work_order",
    ),
    Label.FEEDBACK: (
        "id",
        "primary_label",
        "kind",
        "text",
        "scope",
        "by_role",
        "source_command",
        "rule_ids",
        "valid_from",
        "valid_to",
        "recorded_at",
        "review_at",
        "closed_at",
        "closed_reason",
        "closed_by",
    ),
    Label.INTERVENTION: (
        "id",
        "primary_label",
        "title",
        "kind",
        "action",
        "building",
        "fixes",
        "status",
        "start",
        "proposed_by",
        "approved_by",
        "approved_at",
        "applied_on",
        "estimate_id",
        "estimated_kwh",
        "saving_status",
        "acts_on",
        "mds_kwh",
        "measure",
        "simulated",
        "plan_frozen_at",
        "mv_*",
        "param_*",
    ),
    Label.OUTCOME: (
        "id",
        "primary_label",
        "method",
        "meter",
        "meter_kind",
        "unit",
        "baseline_start",
        "baseline_end",
        "reporting_start",
        "reporting_end",
        "n_baseline",
        "n_reporting",
        "n_params",
        "selected_baseline",
        "baseline_kwh",
        "actual_kwh",
        "saved_kwh",
        "saved_pct",
        "confidence",
        "ci_low",
        "ci_high",
        "cv_rmse",
        "nmbe",
        "r2",
        "rho",
        "fsu",
        "fsu_68",
        "meets_g14_fsu",
        "baseline_meets_g14",
        "verdict",
        "verdict_reason",
        "saved_kwh_elec",
        "saved_qar",
        "saved_tco2",
        "tariff_qar_per_kwh",
        "grid_kgco2_per_kwh",
        "plant_kw_per_tr",
        "impact_assumptions",
        "true_saved_kwh",
        "true_in_interval",
        "simulated",
    ),
    Label.RULE: (
        "id",
        "primary_label",
        "code",
        "title",
        "source",
        "symptom",
        "diagnosis",
        "phrase",
        "equipment_class",
        "unit",
        "safety_floor",
        "thresholds",
        "required_roles",
        "optional_roles",
        "causes",
        "repairs",
    ),
    Label.FAULT: _FINDING_FIELDS,
    Label.ANOMALY: _FINDING_FIELDS,
    Label.DATA_GAP: _FINDING_FIELDS,
}
"""The fields the pack shares, by primary label. ``mv_*`` is every field of the frozen M&V plan and
``param_*`` every parameter of a work order; any other field is shared only once it is listed."""

_RECORDS = (
    Label.SITE,
    Label.LEDGER_EVENT,
    Label.JUDGMENT,
    Label.QUERY_RUN,
    Label.INBOX_ITEM,
    Label.DECISION,
    Label.FEEDBACK,
    Label.INTERVENTION,
    Label.OUTCOME,
    Label.RULE,
)
"""Labels shared whole (every node, with the fields above); findings come when a record points at them."""
_FINDINGS = (Label.FAULT, Label.ANOMALY, Label.DATA_GAP)

REFERENCE_LABELS: tuple[str, ...] = (
    Label.BUILDING,
    Label.FLOOR,
    Label.ZONE,
    Label.ROOM,
    Label.GUEST_ROOM,
    Label.COOLING_PLANT,
    Label.ETS,
    Label.CHILLER,
    Label.THERMAL_STORAGE,
    Label.AHU,
    Label.VAV,
    Label.FCU,
    Label.MAU,
    Label.METER,
    Label.POINT,
    Label.OPERATING_SCHEDULE,
)
"""Places, equipment, meters and schedules: shared as a reference when a record or finding points at one."""
REFERENCE_FIELDS = ("id", "primary_label", "name")

RELATIONSHIPS: frozenset[str] = frozenset(
    {
        Rel.ABOUT,
        Rel.EVIDENCED_BY,
        Rel.RECOMMENDS,
        Rel.APPLIED_TO,
        Rel.VERIFIED_BY,
        Rel.MEASURED_ON,
        Rel.BOUNDED_BY,
        Rel.RAISED_FOR,
        Rel.COVERS,
        Rel.EXPLAINED_BY,
        Rel.DECIDES,
        Rel.AUTHORISES,
        Rel.SUPERSEDES,
        Rel.SILENCES,
        Rel.PREV,
        Rel.RECORDS,
        Rel.DETECTED_BY,
        Rel.ON,
        Rel.ON_METER,
        Rel.SYMPTOM_IN,
    }
)
"""Relationships between two shared nodes, copied without properties."""

_MAX = 100_000
_NODES = """
MATCH (n:Addressable)
WHERE n.primary_label IN $labels
RETURN labels(n) AS labels, properties(n) AS props
ORDER BY n.id
LIMIT $limit
"""
_BUNDLE = (
    f"MATCH (b:{Label.BUNDLE}) RETURN labels(b) AS labels, properties(b) AS props ORDER BY b.id LIMIT 10"
)
_NEIGHBOURS = """
UNWIND $ids AS id
MATCH (:Addressable {id: id})-[r]-(x:Addressable)
WHERE type(r) IN $types AND x.primary_label IN $labels
RETURN DISTINCT labels(x) AS labels, properties(x) AS props
LIMIT $limit
"""
_LINKS = """
UNWIND $ids AS id
MATCH (a:Addressable {id: id})-[r]->(b:Addressable)
WHERE type(r) IN $types
RETURN a.id AS a, type(r) AS type, b.id AS b
LIMIT $limit
"""
_TEMPORAL = frozenset({"date", "datetime", "localdatetime", "time", "localtime"})
"""Kinds of :class:`relate.Temporal`, each set back from its text by the Cypher function of that name."""
_KEY = re.compile(r"[a-z][a-z0-9_]*")


class PackError(RuntimeError):
    """A pack could not be made, or a file is not an audit pack."""


@dataclass(frozen=True, slots=True)
class Pack:
    """A written pack: where it is, its size and digest, and what it states."""

    path: Path
    bytes: int
    sha256: str
    manifest: Mapping[str, Any]

    def summary(self) -> dict[str, Any]:
        """What the browser bundle's manifest says about the pack it ships (``audit_pack``)."""
        ledger = self.manifest["ledger"]
        return {
            "file": self.path.name,
            "format": FORMAT,
            "bytes": self.bytes,
            "sha256": self.sha256,
            "store_fingerprint": self.manifest["store"]["fingerprint"],
            "graph_fingerprint": self.manifest["graph"]["fingerprint"],
            "events": ledger["events"],
            "head": ledger["head"]["hash"] if ledger["head"] else None,
        }


@dataclass(frozen=True, slots=True)
class _Node:
    label: str
    labels: tuple[str, ...]
    props: dict[str, Any]

    @property
    def id(self) -> str:
        return str(self.props["id"])


def pack_name(store_id: str) -> str:
    return f"{store_id}{SUFFIX}"


# --- Reading the store ------------------------------------------------------------------------------


def _shared(label: str, props: Mapping[str, Any], fields: Sequence[str]) -> dict[str, Any]:
    """The allow-listed fields of a node: exact names, and ``prefix_*`` for a family of them."""
    prefixes = tuple(f[:-1] for f in fields if f.endswith("*"))
    kept = {k: v for k, v in props.items() if k in fields or (prefixes and k.startswith(prefixes))}
    if "id" not in kept:
        msg = f"a {label} node has no id; the pack shares only nodes with an id"
        raise PackError(msg)
    return kept


def _node(row: Mapping[str, Any], *, reference: bool = False) -> _Node:
    props = dict(row["props"])
    label = str(props.get("primary_label") or Label.BUNDLE)
    fields = REFERENCE_FIELDS if reference else FIELDS[label]
    return _Node(label, tuple(sorted(str(x) for x in row["labels"])), _shared(label, props, fields))


def _select(db: relate.Connection) -> tuple[list[_Node], list[tuple[str, str, str]]]:
    """The shared nodes, in (primary label, id) order, and the links between them."""
    types = sorted(RELATIONSHIPS)

    def neighbours(of: Iterable[_Node], labels: Sequence[str], *, reference: bool = False) -> list[_Node]:
        params = {"ids": [n.id for n in of], "types": types, "labels": list(labels), "limit": _MAX}
        return [_node(r, reference=reference) for r in db.execute(_NEIGHBOURS, params).fetchall()]

    records = [_node(r) for r in db.execute(_NODES, {"labels": list(_RECORDS), "limit": _MAX}).fetchall()]
    records += [_node(r) for r in db.execute(_BUNDLE).fetchall()]
    # A rule is linked to every finding it ever raised; only the findings a record is about are shared.
    findings = neighbours((n for n in records if n.label != Label.RULE), _FINDINGS)
    references = neighbours([*records, *findings], REFERENCE_LABELS, reference=True)
    unique = {n.id: n for n in [*records, *findings, *references]}
    nodes = sorted(unique.values(), key=lambda n: (n.label, n.id))
    kept = set(unique)
    rows = db.execute(_LINKS, {"ids": sorted(kept), "types": types, "limit": _MAX * 10}).fetchall()
    links = sorted({(str(r["type"]), str(r["a"]), str(r["b"])) for r in rows if str(r["b"]) in kept})
    return nodes, links


# --- Writing the pack -------------------------------------------------------------------------------


def _runs(nodes: Iterable[_Node]) -> Iterator[list[_Node]]:
    """Consecutive nodes with the same labels, so each run is one CREATE in the fixed order."""
    run: list[_Node] = []
    for node in nodes:
        if run and run[-1].labels != node.labels:
            yield run
            run = []
        run.append(node)
    if run:
        yield run


def _write_graph(target: Path, nodes: Sequence[_Node], links: Sequence[tuple[str, str, str]]) -> Fingerprint:
    """Copy the shared subgraph into a fresh store at ``target``; returns its fingerprint."""
    db = relate.connect(str(target))
    try:
        with transaction(db):
            for run in _runs(nodes):
                labels = ":".join(f"`{label}`" for label in run[0].labels)
                plain = [
                    {k: v for k, v in n.props.items() if not isinstance(v, relate.Temporal)} for n in run
                ]
                db.execute(f"UNWIND $rows AS row CREATE (n:{labels}) SET n = row", {"rows": plain}).consume()
                _stamp_temporals(db, run)
            for rel_type in sorted({t for t, _, _ in links}):
                rows = [{"a": a, "b": b} for t, a, b in links if t == rel_type]
                db.execute(
                    f"UNWIND $rows AS row MATCH (a:{Label.ADDRESSABLE} {{id: row.a}}), "
                    f"(b:{Label.ADDRESSABLE} {{id: row.b}}) CREATE (a)-[:`{rel_type}`]->(b)",
                    {"rows": rows},
                ).consume()
        return fingerprint(db)
    finally:
        db.close()


def _stamp_temporals(db: relate.Connection, run: Sequence[_Node]) -> None:
    """Set the values a parameter cannot carry (a time in a named zone, nanoseconds) from their text."""
    label = run[0].labels[0]
    texts: dict[tuple[str, str], list[dict[str, str]]] = {}
    for node in run:
        for key, value in sorted(node.props.items()):
            if isinstance(value, relate.Temporal):
                texts.setdefault((key, str(value.kind)), []).append({"id": node.id, "text": str(value.text)})
    for (key, kind), rows in sorted(texts.items()):
        if not _KEY.fullmatch(key) or kind not in _TEMPORAL:
            msg = f"cannot copy {label}.{key}, a {kind} value"
            raise PackError(msg)
        db.execute(
            f"UNWIND $rows AS row MATCH (n:`{label}` {{id: row.id}}) SET n.`{key}` = {kind}(row.text)",
            {"rows": rows},
        ).consume()


def _clone_json(source: Path, target: Path) -> None:
    """``relate clone --to-snapshot-format json``: the open codec a reader needs no Barid for."""
    target.parent.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [relate_cli(), "clone", "--to-snapshot-format", "json", str(source), str(target)],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "DO_NOT_TRACK": "1"},
    )
    if done.returncode != 0:
        msg = f"relate clone to the json codec failed: {(done.stderr or done.stdout).strip()}"
        raise PackError(msg)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _files(folder: Path) -> list[Path]:
    return sorted(
        (p for p in folder.rglob("*") if p.is_file()), key=lambda p: p.relative_to(folder).as_posix()
    )


def _archive(folder: Path, out: Path, mtime: int) -> None:
    """A tar of ``folder`` whose bytes depend only on its files: fixed order, owner, mode and time."""
    members = sorted([folder, *folder.rglob("*")], key=lambda p: p.relative_to(folder.parent).as_posix())
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for path in members:
            info = tarfile.TarInfo(path.relative_to(folder.parent).as_posix())
            info.mtime, info.uid, info.gid, info.uname, info.gname = mtime, 0, 0, "", ""
            if path.is_dir():
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(info)
            else:
                data = path.read_bytes()
                info.size, info.mode = len(data), 0o644
                tar.addfile(info, io.BytesIO(data))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(buffer.getvalue())


def _rules(nodes: Sequence[_Node]) -> dict[str, dict[str, str]]:
    """Each shared rule's code, and the digest of its statement in the catalogue that made the pack."""
    catalogue = {q.id: q for q in Catalog.load(QUERIES).of_kind("rules")} if QUERIES.is_dir() else {}
    found: dict[str, dict[str, str]] = {}
    for node in nodes:
        if node.label != Label.RULE:
            continue
        entry = {"code": str(node.props.get("code", ""))}
        if node.id in catalogue:
            entry["statement"] = "sha256:" + catalogue[node.id].fingerprint
        found[node.id] = entry
    return found


def _manifest(
    store_id: str,
    store: Fingerprint,
    graph: Fingerprint,
    nodes: Sequence[_Node],
    chain: Sequence[Any],
) -> dict[str, Any]:
    bundle = next((n.props for n in nodes if n.label == Label.BUNDLE), {})
    site = next((n.props for n in nodes if n.label == Label.SITE), {})
    head = chain[-1] if chain else None
    return {
        "format": FORMAT,
        "store": {
            "id": store_id,
            "fingerprint": store.digest,
            "nodes": store.nodes,
            "relationships": store.relationships,
            "title": bundle.get("title"),
            "licence": bundle.get("licence"),
            "versions": {
                "barid": bundle.get("barid_version"),
                "relate": bundle.get("relate_version"),
                "schema": bundle.get("schema_version"),
            },
        },
        "site": {"id": site.get("id"), "name": site.get("name"), "simulated": bool(site.get("simulated"))},
        "ledger": {
            "events": len(chain),
            "genesis": chain[0].hash if chain else None,
            "head": {"id": head.id, "seq": head.seq, "hash": head.hash, "at": head.at} if head else None,
            "published_head": bundle.get("ledger_head"),
        },
        "graph": {
            "path": GRAPH,
            "codec": "json",
            "fingerprint": graph.digest,
            "nodes": graph.nodes,
            "relationships": graph.relationships,
            "labels": {k: p.count for k, p in sorted(graph.labels.items())},
            "types": {k: p.count for k, p in sorted(graph.types.items())},
        },
        "rules": _rules(nodes),
        "shared": {
            "fields": {label: list(fields) for label, fields in sorted(FIELDS.items())},
            "references": {"labels": list(REFERENCE_LABELS), "fields": list(REFERENCE_FIELDS)},
            "relationships": sorted(RELATIONSHIPS),
        },
        "made_with": {"relate": relate.__version__, "fingerprint": "barid-fingerprint/1"},
    }


def build_pack(store: Path, out: Path, *, store_id: str | None = None) -> Pack:
    """Write the audit pack of ``store`` (a ``.rl`` bundle or folder store, only read) to ``out``."""
    if not store.exists():
        msg = f"no store at {store}"
        raise PackError(msg)
    db = relate.connect(str(store), read_only=True)
    try:
        nodes, links = _select(db)
        whole = fingerprint(db)
    finally:
        db.close()
    bundle = next((n for n in nodes if n.label == Label.BUNDLE), None)
    store_id = store_id or (bundle.id if bundle else store.name.removesuffix(".rl"))
    top = f"{store_id}.audit"
    with tempfile.TemporaryDirectory(prefix="barid-pack-") as scratch:
        work, folder = Path(scratch) / "work", Path(scratch) / top
        graph = _write_graph(work, nodes, links)
        _clone_json(work, folder / GRAPH)
        copy = relate.connect(str(work), read_only=True)
        try:
            chain = events(copy)
        finally:
            copy.close()
        manifest = _manifest(store_id, whole, graph, nodes, chain)
        (folder / README).write_text(_readme(manifest, top), encoding="utf-8")
        files = {
            p.relative_to(folder).as_posix(): "sha256:" + _sha256(p.read_bytes()) for p in _files(folder)
        }
        manifest["files"] = files
        (folder / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", "utf-8")
        sums = "".join(
            f"{_sha256(p.read_bytes())}  {p.relative_to(folder).as_posix()}\n" for p in _files(folder)
        )
        (folder / SUMS).write_text(sums, encoding="utf-8")
        _archive(folder, out, _mtime(chain))
    data = out.read_bytes()
    return Pack(out, len(data), "sha256:" + _sha256(data), manifest)


def _mtime(chain: Sequence[Any]) -> int:
    """The archive's member time: the chain head's, so a pack is dated by what it records."""
    if not chain:
        return 0
    return int(dt.datetime.fromisoformat(str(chain[-1].at).replace("Z", "+00:00")).timestamp())


EVENTS_QUERY = (
    "MATCH (e:LedgerEvent) RETURN e.id AS id, e.seq AS seq, e.kind AS kind, e.subject AS subject, "
    "toString(e.at) AS at, e.payload_json AS payload_json, e.prev_hash AS prev_hash, e.hash AS hash "
    "ORDER BY seq LIMIT 100000"
)
"""The chain as :func:`barid.agent.audit.verify` reads it, for the stock-tool check."""


def stock_check(top: str) -> list[str]:
    """Six shell lines that check a pack with the Relate CLI, jq and shasum alone, run beside ``top``.

    They check every file against ``SHA256SUMS``, recompute each event's hash from its canonical
    JSON (``jq -cS`` writes the text :func:`barid.agent.digest.canonical` does), check that each
    event names the hash of the one before and the genesis the zero hash, and that the store's
    published head is an event of the chain. Each line fails (non-zero) when its check does.
    """
    return [
        f"cd {top} && shasum -a 256 -c SHA256SUMS",
        f'relate --no-agent-mode --load graph --jsonl -c "{EVENTS_QUERY}" > events.jsonl',
        "jq -cS 'del(.hash)' events.jsonl | while IFS= read -r e; do printf %s \"$e\" | shasum -a 256"
        " | sed 's/ .*//;s/^/sha256:/'; done > hashes.txt",
        'jq -r .hash events.jsonl | diff - hashes.txt && echo "every event hashes to its stored hash"',
        'jq -se \'[.[0].prev_hash == "sha256:" + "0" * 64]'
        " + [range(1; length) as $i | .[$i].prev_hash == .[$i - 1].hash] | all' events.jsonl",
        'jq -r .hash events.jsonl | grep -qxF "$(jq -r .ledger.published_head pack.json)"'
        ' && echo "the published head is an event of the chain"',
    ]


def _readme(manifest: Mapping[str, Any], top: str) -> str:
    store, site, ledger = manifest["store"], manifest["site"], manifest["ledger"]
    head = ledger["head"]
    simulated = (
        "The site is fictional and its readings are simulated, not measured.\n" if site["simulated"] else ""
    )
    lines = "\n".join(f"  {line}" for line in [f"tar -xf {top}.tar", *stock_check(top)])
    return f"""{site["name"] or store["id"]}: audit pack ({FORMAT})

The decision record of the Barid store {store["id"]}: its hash-chained ledger of {ledger["events"]}
events, the agent's judgments and the query runs they rest on, the cards, the decisions and
notes on them, the work orders with their frozen M&V plans and measured outcomes, the rules,
and the findings these are about. Places and equipment they point at are named by id only.
{simulated}
  graph/       a Relate store in the open json codec; graph/graph.json is plain JSON
  pack.json    the store's content fingerprint, the chain head, the versions, every file's SHA-256
  SHA256SUMS   the SHA-256 of every other file

Store fingerprint  {store["fingerprint"]}
Chain head         {f"{head['id']} {head['hash']}" if head else "none"}

Check it with the Relate CLI (1.4), jq and shasum (sha256sum works the same way), one line
after another; a line whose check fails exits non-zero and prints no confirmation:

{lines}

Or with Barid, which also checks the judgments' claims and, given the store, its fingerprint:

  barid audit verify --pack {top}.tar
"""


# --- Verifying a pack -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Check:
    """One check :func:`verify_pack` made: its name, whether it passed, and what it found."""

    name: str
    ok: bool
    detail: str


def _extract(path: Path, into: Path) -> Path:
    """Unpack a pack's one folder safely (plain files only, nothing outside it); returns the folder."""
    try:
        with tarfile.open(path) as tar:
            members = tar.getmembers()
            tops = {PurePosixPath(m.name).parts[0] for m in members if m.name}
            if len(tops) != 1 or not all(m.isfile() or m.isdir() for m in members):
                msg = "an audit pack is one folder of plain files"
                raise PackError(msg)
            tar.extractall(into, filter="data")
    except (OSError, tarfile.TarError) as exc:
        msg = f"{path.name} is not a readable tar archive: {exc}"
        raise PackError(msg) from exc
    return into / tops.pop()


def verify_pack(path: Path, *, store: Path | None = None) -> list[Check]:
    """Check a pack on its own, and against ``store`` when given; returns the checks made.

    They run in order and stop at the first that fails, since each reads what the one before
    vouched for: the archive, the files, the graph's fingerprint, the chain, the claims, the store.
    """
    checks: list[Check] = []
    with tempfile.TemporaryDirectory(prefix="barid-verify-") as scratch:
        try:
            folder = _extract(path, Path(scratch))
            manifest = _read_manifest(folder)
        except PackError as exc:
            return [Check("archive", False, str(exc))]
        checks.append(Check("archive", True, f"one folder, {folder.name}/, with {MANIFEST} ({FORMAT})"))
        checks.append(_check_files(folder, manifest))
        if not checks[-1].ok:
            return checks
        db = relate.connect(str(folder / GRAPH), read_only=True)
        try:
            for check in (_check_graph, _check_chain):
                checks.append(check(db, manifest))
                if not checks[-1].ok:
                    return checks
            checks.append(_check_claims(db))
        finally:
            db.close()
        if checks[-1].ok and store is not None:
            checks.append(_check_store(store, manifest))
    return checks


def _read_manifest(folder: Path) -> dict[str, Any]:
    try:
        data: Any = json.loads((folder / MANIFEST).read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"no readable {MANIFEST}: {exc}"
        raise PackError(msg) from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT:  # pyright: ignore[reportUnknownMemberType]
        msg = f"{MANIFEST} is not a {FORMAT} manifest"
        raise PackError(msg)
    return dict(data)  # pyright: ignore[reportUnknownArgumentType]


def _check_files(folder: Path, manifest: Mapping[str, Any]) -> Check:
    """Every file is in SHA256SUMS with its digest, and pack.json lists the same files, itself aside."""
    sums_file = folder / SUMS
    sums: dict[str, str] = {}
    for line in sums_file.read_text("utf-8").splitlines() if sums_file.is_file() else []:
        digest_hex, _, name = line.partition("  ")
        sums[name] = digest_hex
    present = {p.relative_to(folder).as_posix(): _sha256(p.read_bytes()) for p in _files(folder)}
    present.pop(SUMS, None)
    if present != sums:
        bad = sorted(set(present) ^ set(sums)) or sorted(n for n in present if present[n] != sums[n])
        return Check("files", False, f"{SUMS} does not match these files: {', '.join(bad[:5])}")
    listed = {str(k): str(v).removeprefix("sha256:") for k, v in dict(manifest.get("files") or {}).items()}
    if listed != {k: v for k, v in sums.items() if k != MANIFEST}:
        return Check("files", False, f"{MANIFEST} lists other files or digests than {SUMS}")
    return Check("files", True, f"{len(sums)} files match {SUMS} and {MANIFEST}")


def _check_graph(db: relate.Connection, manifest: Mapping[str, Any]) -> Check:
    found, stated = fingerprint(db), str(manifest["graph"]["fingerprint"])
    detail = f"{found.nodes} nodes, {found.relationships} relationships, fingerprint {found.digest}"
    return Check(
        "graph",
        found.digest == stated,
        detail if found.digest == stated else f"{detail}; {MANIFEST} states {stated}",
    )


def _check_chain(db: relate.Connection, manifest: Mapping[str, Any]) -> Check:
    """The chain verifies from its genesis, and its length, head and published head are as stated."""
    verdict = verify(db)
    if not verdict.ok:
        return Check("chain", False, f"first bad event {verdict.first_bad}: {verdict.problem}")
    ledger, head = manifest["ledger"], verdict.head
    stated = ledger["head"]["hash"] if ledger["head"] else None
    if verdict.events != ledger["events"] or (head.hash if head else None) != stated:
        return Check(
            "chain", False, f"the graph holds {verdict.events} events; {MANIFEST} states another chain"
        )
    if verdict.published != ledger["published_head"]:
        return Check("chain", False, f"the graph's published head is not the one {MANIFEST} states")
    if head is None:
        return Check("chain", True, "no events")
    where = "is the head" if verdict.published == head.hash else "is an earlier event"
    return Check(
        "chain",
        True,
        f"{verdict.events} events, genesis to {head.id} {head.hash}; the published head {where}",
    )


_CLAIMS = f"""
MATCH (e:{Label.LEDGER_EVENT} {{kind: 'judgment_written'}})
OPTIONAL MATCH (e)-[:{Rel.RECORDS}]->(j:{Label.JUDGMENT})
RETURN e.id AS event, e.subject AS subject, e.payload_json AS payload, j.id AS judgment, j.claim AS claim
ORDER BY e.seq
LIMIT {_MAX}
"""
_STRAY = f"""
MATCH (e:{Label.LEDGER_EVENT})-[:{Rel.RECORDS}]->(x)
WHERE x.id <> e.subject
RETURN e.id AS event
LIMIT 1
"""


def _check_claims(db: relate.Connection) -> Check:
    """Each judgment the chain records still has the claim whose digest the chain holds."""
    rows = db.execute(_CLAIMS).fetchall()
    for row in rows:
        recorded = json.loads(str(row["payload"])).get("claim")
        if row["judgment"] != row["subject"] or recorded != digest(str(row["claim"])):
            return Check(
                "claims", False, f"judgment {row['subject']} does not have the claim {row['event']} recorded"
            )
    stray = db.execute(_STRAY).fetchall()
    if stray:
        return Check("claims", False, f"{stray[0]['event']} points at another node than its subject")
    return Check("claims", True, f"{len(rows)} judgments have the claims their events recorded")


def _check_store(store: Path, manifest: Mapping[str, Any]) -> Check:
    found, stated = fingerprint_store(store).digest, str(manifest["store"]["fingerprint"])
    if found == stated:
        return Check("store", True, f"{store.name} has the fingerprint the pack states, {stated}")
    return Check("store", False, f"{store.name} has fingerprint {found}; the pack states {stated}")
