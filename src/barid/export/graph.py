"""Select the part of a building store that the browser explorer loads.

The WASM engine holds the whole graph in memory and loads it through Cypher, at roughly
3k entities in 0.7 s in Chrome (see the research notes on Relate WASM). A full building
store can be far larger, almost all of it DayProfile aggregates, so the export is tiered:

1. **Core**: topology, meters, rules, faults and the judgment ledger. Always exported in
   full, because every view depends on it.
2. **Search entries**: one per searchable core node (``barid.agent.search``), always exported
   in full and outside the budget, because search in the browser reads them and they add
   nothing to the twin. In id order, as the store wrote them, so Relate takes equal scores in
   the same order on both sites.
3. **RoomStays** (a hotel's): only the stays in the last few days of the PMS's record, the
   days the bundle's room readings cover. Older stays stay in the store.
4. **DayProfiles**: the most recent days of every meter, spread evenly across meters, up to
   ``profile_days`` each while the budget allows. Older days stay in the store. They come
   before points because the browser's day search (``agent_similar_days``) reads them.
5. **Points**: telemetry point metadata, shown in the inspector, to fill what is left of
   the budget.

Relationships follow their endpoints: one is exported when both of its nodes are.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypedDict

import relate

from barid.export.wire import ExportError, JsonValue, TypeMap, encode_props
from barid.schema import Label, Rel

__all__ = ["Budget", "GraphSelection", "NodeRow", "RelRow", "select_graph"]

_ROW_CAP = 2_000_000
"""Upper bound on rows read by any single export statement, so every query stays bounded."""

_NODE_COLUMNS = "n.id AS id, labels(n) AS labels, properties(n) AS props"

_COUNT_LABELS = "MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS n ORDER BY label LIMIT $limit"
_COUNT_TYPES = "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY type LIMIT $limit"
_CORE_NODES = (
    f"MATCH (n) WHERE NOT n:`{Label.DAY_PROFILE}` AND NOT n:`{Label.POINT}` AND NOT n:`{Label.ROOM_STAY}` "
    f"AND NOT n:`{Label.SEARCH_ENTRY}` RETURN {_NODE_COLUMNS} ORDER BY id LIMIT $limit"
)
_SEARCH_ENTRIES = f"MATCH (n:`{Label.SEARCH_ENTRY}`) RETURN {_NODE_COLUMNS} ORDER BY id LIMIT $limit"
# The stays that overlap the last ``days`` days up to the PMS's last arrival.
_RECENT_STAYS = (
    f"MATCH (s:`{Label.ROOM_STAY}`) WITH max(s.arrive) AS last "
    f"MATCH (n:`{Label.ROOM_STAY}`) WHERE n.depart > last - duration({{days: $days}}) "
    f"RETURN {_NODE_COLUMNS} ORDER BY id LIMIT $limit"
)
_POINTS = f"MATCH (n:`{Label.POINT}`) RETURN {_NODE_COLUMNS} ORDER BY id LIMIT $limit"
_METER_COUNT = f"MATCH (m:`{Label.METER}`) WHERE EXISTS {{ (m)-[:`{Rel.HAS_DAY}`]->() }} RETURN count(m) AS n"
_RECENT_PROFILES = (
    f"MATCH (m:`{Label.METER}`)-[:`{Rel.HAS_DAY}`]->(n:`{Label.DAY_PROFILE}`) "
    "WITH m, n ORDER BY n.day DESC "
    "WITH m, collect(n)[0..$days] AS recent UNWIND recent AS n "
    f"RETURN {_NODE_COLUMNS} ORDER BY id LIMIT $limit"
)
_RELATIONSHIPS = (
    "MATCH (a)-[r]->(b) "
    "RETURN a.id AS s, b.id AS t, type(r) AS type, properties(r) AS props "
    "ORDER BY type, s, t LIMIT $limit"
)


@dataclass(frozen=True, slots=True)
class Budget:
    """How much of the store to send to the browser."""

    max_nodes: int = 3_000
    """Target node count. Core nodes are always exported, even past this target; search entries are
    exported beside it."""
    profile_days: int = 30
    """At most this many recent DayProfiles per meter."""
    stay_days: int = 3
    """A hotel's RoomStays that overlap this many days up to the last arrival (as its room readings)."""


class NodeRow(TypedDict):
    """One line of ``nodes.jsonl``."""

    id: str
    labels: list[str]
    props: dict[str, JsonValue]


class RelRow(TypedDict):
    """One line of ``rels.jsonl``: endpoints by node id."""

    s: str
    t: str
    type: str
    props: dict[str, JsonValue]


@dataclass
class GraphSelection:
    """The exported subset, ready to be written as JSONL."""

    nodes: list[NodeRow]
    relationships: list[RelRow]
    types: TypeMap
    store_labels: dict[str, int]
    store_types: dict[str, int]
    tiers: dict[str, dict[str, int]] = field(default_factory=dict[str, dict[str, int]])

    def label_counts(self) -> dict[str, int]:
        return dict(sorted(Counter(label for node in self.nodes for label in node["labels"]).items()))

    def type_counts(self) -> dict[str, int]:
        return dict(sorted(Counter(rel["type"] for rel in self.relationships).items()))


def _rows(db: relate.Connection, statement: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(row) for row in db.execute(statement, {"limit": _ROW_CAP, **params}).fetchall()]


def _encode_nodes(rows: Iterable[dict[str, Any]], types: TypeMap) -> list[NodeRow]:
    nodes: list[NodeRow] = []
    for row in rows:
        labels = sorted(str(label) for label in row["labels"])
        where = f"{':'.join(labels) or 'unlabelled node'} {row['id']!r}"
        if not isinstance(row["id"], str):
            # The browser rebuilds relationships by matching endpoint ids, and every Barid
            # label is keyed on a STRING id (graph_type.cypher).
            msg = f"{where}: every exported node needs a string 'id' property"
            raise ExportError(msg)
        nodes.append({"id": row["id"], "labels": labels, "props": encode_props(row["props"], types, where)})
    return nodes


def _check_unique(nodes: Sequence[NodeRow]) -> None:
    """Relationships are rebuilt by matching endpoint ids, so ids must be unique across labels."""
    seen: dict[str, list[str]] = {}
    for node in nodes:
        if node["id"] in seen:
            msg = f"node id {node['id']!r} is used by both {seen[node['id']]} and {node['labels']}"
            raise ExportError(msg)
        seen[node["id"]] = node["labels"]


def select_graph(db: relate.Connection, budget: Budget) -> GraphSelection:
    """Read the tiered subset described in the module docstring. ``db`` is only read."""
    types = TypeMap()
    store_labels = {str(r["label"]): int(r["n"]) for r in _rows(db, _COUNT_LABELS)}
    store_types = {str(r["type"]): int(r["n"]) for r in _rows(db, _COUNT_TYPES)}

    core = _encode_nodes(_rows(db, _CORE_NODES), types)
    entries = _encode_nodes(_rows(db, _SEARCH_ENTRIES), types)
    has_stays = store_labels.get(Label.ROOM_STAY, 0) > 0
    stays = _encode_nodes(_rows(db, _RECENT_STAYS, days=budget.stay_days), types) if has_stays else []
    remaining = max(budget.max_nodes - len(core) - len(stays), 0)

    meters = int(db.execute(_METER_COUNT).fetchall()[0]["n"])
    days = min(budget.profile_days, remaining // meters) if meters else 0
    profiles = _encode_nodes(_rows(db, _RECENT_PROFILES, days=days), types) if days else []
    remaining = max(remaining - len(profiles), 0)
    points = _encode_nodes(_rows(db, _POINTS, limit=remaining), types) if remaining else []

    nodes = core + entries + stays + points + profiles
    _check_unique(nodes)
    exported = {node["id"] for node in nodes}
    relationships: list[RelRow] = []
    for row in _rows(db, _RELATIONSHIPS):
        if row["s"] in exported and row["t"] in exported:
            where = f"relationship {row['s']}-[:{row['type']}]->{row['t']}"
            props = encode_props(row["props"], types, where)
            relationships.append({"s": row["s"], "t": row["t"], "type": str(row["type"]), "props": props})

    types.seal()
    tiers = {
        "core": {"exported": len(core), "budget": budget.max_nodes},
        "search_entries": {"exported": len(entries), "total": store_labels.get(Label.SEARCH_ENTRY, 0)},
        "points": {"exported": len(points), "total": store_labels.get(Label.POINT, 0)},
        "day_profiles": {
            "exported": len(profiles),
            "total": store_labels.get(Label.DAY_PROFILE, 0),
            "days_per_meter": days,
        },
    }
    if has_stays:
        tiers["room_stays"] = {
            "exported": len(stays),
            "total": store_labels[Label.ROOM_STAY],
            "days": budget.stay_days,
        }
    return GraphSelection(nodes, relationships, types, store_labels, store_types, tiers)
