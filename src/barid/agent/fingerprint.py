"""A store's content fingerprint: one digest of what it holds, whatever its files look like.

``relate clone`` does not write the same bytes twice, and a ``.rl`` bundle, a folder store and
a json-codec clone of the same graph share no file at all, so a file hash cannot say whether
two stores hold the same graph. The fingerprint is computed from the graph instead:

* each node is the canonical JSON of its sorted labels and its properties;
* each relationship is the canonical JSON of its type, its properties and its two endpoints,
  each named by its ``id`` when that id belongs to one node only, else by the digest of the
  node's own line;
* nodes are grouped by label set and relationships by type; each group's lines are sorted
  and hashed, so a group's digest depends on neither page order nor internal node ids;
* the fingerprint is the digest of every group's count and digest
  (:func:`barid.agent.digest.digest`: the canonical JSON and SHA-256 of the ledger).

A value keeps its type: ``1`` and ``1.0`` differ, a float is written as Python's shortest
round-trip text (the same on every platform), and a date, time, duration, point or vector is
a one-key map naming its type (a property cannot hold a map, so this cannot clash with a
stored value). No property is left out: Barid's builders stamp no build time and read no
clock (``make reproduce`` builds the site stores again and compares), so equal inputs give
equal fingerprints. Indexes and constraints are not part of it; the ``Bundle`` node's
``schema_version`` is.

When two fingerprints differ, :meth:`Fingerprint.differences` names the groups, and
:func:`compare` lists the nodes and values themselves.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import relate

from barid.agent.digest import canonical, digest

__all__ = [
    "FORMAT",
    "Content",
    "Fingerprint",
    "Part",
    "compare",
    "encode",
    "fingerprint",
    "fingerprint_store",
    "read_content",
    "read_store",
]

FORMAT = "barid-fingerprint/1"
"""Named in every fingerprint's digest, so a change to the method changes every fingerprint."""

_NODES = "MATCH (n) RETURN id(n) AS n, labels(n) AS labels, properties(n) AS props"
_RELATIONSHIPS = "MATCH (a)-[r]->(b) RETURN id(a) AS a, id(b) AS b, type(r) AS type, properties(r) AS props"


@dataclass(frozen=True, slots=True)
class Part:
    """One group of a fingerprint: how many lines it has and the digest of their sorted text."""

    count: int
    digest: str


@dataclass(frozen=True, slots=True)
class Fingerprint:
    """A store's content digest, with the per-label and per-type digests it is made of."""

    digest: str
    nodes: int
    relationships: int
    labels: Mapping[str, Part]
    """Node groups by label set, the labels sorted and joined by ``:`` (``Addressable:Fault:Finding``)."""
    types: Mapping[str, Part]
    """Relationship groups by type."""

    def to_json(self) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "digest": self.digest,
            "nodes": self.nodes,
            "relationships": self.relationships,
            "labels": {k: {"count": p.count, "digest": p.digest} for k, p in sorted(self.labels.items())},
            "types": {k: {"count": p.count, "digest": p.digest} for k, p in sorted(self.types.items())},
        }

    def differences(self, other: Fingerprint) -> list[str]:
        """The groups whose content differs, with both counts (``label Addressable:Fault 149 -> 150``)."""
        found: list[str] = []
        for kind, mine, theirs in (("label", self.labels, other.labels), ("type", self.types, other.types)):
            for name in sorted(set(mine) | set(theirs)):
                a, b = mine.get(name), theirs.get(name)
                if a != b:
                    found.append(f"{kind} {name} {a.count if a else 0} -> {b.count if b else 0}")
        return found


_TYPED: tuple[tuple[type, Callable[[Any], tuple[str, Any]]], ...] = (
    # datetime before date: a datetime is a date too.
    (dt.datetime, lambda v: ("datetime" if v.tzinfo else "localdatetime", v.isoformat())),
    (dt.date, lambda v: ("date", v.isoformat())),
    (dt.time, lambda v: ("time" if v.tzinfo else "localtime", v.isoformat())),
    (relate.Temporal, lambda v: (str(v.kind), str(v.text))),
    (relate.Duration, lambda v: ("duration", [v.months, v.days, v.seconds, v.nanoseconds])),
    (relate.Point, lambda v: ("point", [v.srid, v.x, v.y, v.z])),
    (relate.Vector, lambda v: ("vector", [str(v.coordinate_type), [encode(x) for x in v.values]])),
    (bytes, lambda v: ("bytes", v.hex())),
    (uuid.UUID, lambda v: ("uuid", str(v))),
)
"""Values JSON has no type for, each written as ``{type: text}``."""


def encode(value: object) -> Any:
    """A property value as JSON that keeps its type; raises on a type this method does not know."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, list | tuple):
        return [encode(v) for v in value]  # pyright: ignore[reportUnknownVariableType]
    if isinstance(value, dict):
        return {str(k): encode(v) for k, v in value.items()}  # pyright: ignore[reportUnknownVariableType]
    for kind, write in _TYPED:
        if isinstance(value, kind):
            name, text = write(value)
            return {name: text}
    msg = f"no fingerprint encoding for a {type(value).__name__} value"
    raise TypeError(msg)


@dataclass(frozen=True, slots=True)
class Node:
    key: str
    """``{"id": ...}`` when the node's id is unique in its store, else ``{"node": <digest of line>}``."""
    group: str
    line: str


@dataclass(frozen=True, slots=True)
class Content:
    """A graph as the fingerprint reads it: every node and relationship as canonical JSON."""

    nodes: list[Node]
    relationships: list[tuple[str, str]]
    """Each relationship's type and its line."""

    def fingerprint(self) -> Fingerprint:
        labels = _groups((n.group, n.line) for n in self.nodes)
        types = _groups(self.relationships)
        total = digest(
            {
                "format": FORMAT,
                "labels": {k: [p.count, p.digest] for k, p in labels.items()},
                "types": {k: [p.count, p.digest] for k, p in types.items()},
            }
        )
        return Fingerprint(total, len(self.nodes), len(self.relationships), labels, types)


def _groups(rows: Iterable[tuple[str, str]]) -> dict[str, Part]:
    lines: dict[str, list[str]] = defaultdict(list)
    for group, line in rows:
        lines[group].append(line)
    return {
        group: Part(len(found), "sha256:" + hashlib.sha256("\n".join(sorted(found)).encode()).hexdigest())
        for group, found in lines.items()
    }


def read_content(db: relate.Connection) -> Content:
    """Read every node and relationship of ``db`` in the fingerprint's form. Only reads."""
    nodes: dict[int, tuple[str, str, Any]] = {}
    for row in db.execute(_NODES).fetchall():
        labels = sorted(str(label) for label in row["labels"])
        props = encode(dict(row["props"]))
        line = canonical({"labels": labels, "properties": props})
        nodes[int(row["n"])] = (":".join(labels), line, props.get("id"))
    ids = Counter(canonical(node_id) for _, _, node_id in nodes.values() if node_id is not None)
    keys = {
        n: {"id": node_id}
        if node_id is not None and ids[canonical(node_id)] == 1
        else {"node": hashlib.sha256(line.encode()).hexdigest()}
        for n, (_, line, node_id) in nodes.items()
    }
    relationships = [
        (
            str(row["type"]),
            canonical(
                {
                    "type": str(row["type"]),
                    "start": keys[int(row["a"])],
                    "end": keys[int(row["b"])],
                    "properties": encode(dict(row["props"])),
                }
            ),
        )
        for row in db.execute(_RELATIONSHIPS).fetchall()
    ]
    return Content(
        [Node(canonical(keys[n]), group, line) for n, (group, line, _) in nodes.items()], relationships
    )


def read_store(store: Path) -> Content:
    """:func:`read_content` of a ``.rl`` bundle or a folder store (any codec), opened read-only."""
    if not store.exists():
        msg = f"no store at {store}"
        raise FileNotFoundError(msg)
    db = relate.connect(str(store), read_only=True)
    try:
        return read_content(db)
    finally:
        db.close()


def fingerprint(db: relate.Connection) -> Fingerprint:
    """The fingerprint of everything ``db`` holds. Only reads."""
    return read_content(db).fingerprint()


def fingerprint_store(store: Path) -> Fingerprint:
    """The fingerprint of a ``.rl`` bundle or a folder store (any codec), opened read-only."""
    return read_store(store).fingerprint()


def compare(before: Content, after: Content, *, limit: int = 20) -> list[str]:
    """What differs between two graphs, node by node and value by value: at most ``limit`` lines.

    Nodes are matched by key (their id): a node in one graph only, and each changed label set or
    value, make a line; then each relationship in one graph only. ``make reproduce`` prints these
    when a rebuilt store's fingerprint is not the committed one.
    """
    found: list[str] = []
    old, new = _by_key(before.nodes), _by_key(after.nodes)
    for key in sorted(set(old) | set(new)):
        a, b = sorted(old.get(key, [])), sorted(new.get(key, []))
        if a == b:
            continue
        name = _name(key)
        if len(a) == 1 and len(b) == 1:
            found.extend(f"node {name}: {change}" for change in _changes(a[0], b[0]))
        elif not a or not b:
            found.append(f"node {name} only in the {'committed' if a else 'rebuilt'} store")
        else:
            found.append(f"node {name}: {len(a)} copies -> {len(b)}")
    mine, theirs = Counter(before.relationships), Counter(after.relationships)
    for rel in sorted(set(mine - theirs) | set(theirs - mine)):
        where = "committed" if mine[rel] > theirs[rel] else "rebuilt"
        found.append(f"relationship {rel[1]} only in the {where} store")
    return found[:limit]


def _by_key(nodes: Iterable[Node]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = defaultdict(list)
    for node in nodes:
        found[node.key].append(node.line)
    return found


def _name(key: str) -> str:
    parsed: dict[str, Any] = json.loads(key)
    name = parsed.get("id", parsed.get("node"))
    return name if isinstance(name, str) else canonical(name)


def _changes(before: str, after: str) -> list[str]:
    a, b = json.loads(before), json.loads(after)
    changes = [f"labels {a['labels']} -> {b['labels']}"] if a["labels"] != b["labels"] else []
    old, new = a["properties"], b["properties"]
    changes += [
        f"{prop} {_short(old.get(prop))} -> {_short(new.get(prop))}"
        for prop in sorted(set(old) | set(new))
        if canonical(old.get(prop)) != canonical(new.get(prop))  # 1 and 1.0 differ
    ]
    return changes


def _short(value: Any) -> str:
    text = "(absent)" if value is None else canonical(value)
    return text if len(text) <= 80 else text[:77] + "..."
