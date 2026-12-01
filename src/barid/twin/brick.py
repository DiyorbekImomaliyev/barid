"""Map a Brick (1.2 to 1.5, with REC) model onto Barid's graph type.

Barid's graph type is Brick-aligned but stricter than Brick: Relate allows one endpoint pair
per declared relationship type, so ``brick:feeds`` cannot become one relationship type. The
mapper therefore reads each Brick relationship together with the Barid labels of its two
ends and picks the hop it denotes:

==================================  ===============================  =======================
Brick                               endpoints (Barid labels)         Barid relationship
==================================  ===============================  =======================
``feeds`` / ``isFedBy``             AHU -> VAV                       ``FEEDS``
                                    Chiller, plant -> AHU, FCU       ``CHW_SUPPLIES``
                                    equipment -> Zone, Room          ``SERVES``
                                    anything else                    ``SUPPLIES``
``hasPart`` / ``isPartOf``          Site -> Building                 ``LOCATED_AT`` (reversed)
                                    Building -> Floor                ``HAS_FLOOR``
                                    Floor -> Zone                    ``HAS_ZONE``
                                    Zone -> Room                     ``HAS_ROOM``
                                    anything else                    ``HAS_PART``
``hasLocation`` / ``isLocationOf``  Building -> Site                 ``LOCATED_AT``
                                    anything else                    ``LOCATED_IN``
``hasPoint`` / ``isPointOf``        Point -> owner                   ``POINT_OF``
``meters`` / ``isMeteredBy``        Meter -> metered entity          ``METERS``
==================================  ===============================  =======================

A point of an equipment *part* (a fan or coil inside an AHU) is attached to the host
equipment with ``part`` and ``part_class`` set, which is the shape the fault rules read.
Nothing is executed or fetched while parsing: ``owl:imports`` is ignored and the class
hierarchy comes from the committed table in :mod:`barid.twin.brick_classes`.
"""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

import rdflib
import relate
from rdflib import RDF, RDFS, Literal, URIRef
from rdflib.term import Node

from barid.schema import Label, Rel, stamp_labels
from barid.store import merge_nodes, merge_relationships
from barid.twin.brick_classes import BRICK_NS, REF_NS, Hierarchy, compact, load_hierarchy

__all__ = [
    "INTERCHANGE_FORMAT",
    "BrickModel",
    "Entity",
    "Link",
    "build_graph",
    "label_for",
    "map_model",
    "parse",
    "to_interchange",
]

SENAPS_STREAM = URIRef("http://senaps.io/schema/1.0/senaps#stream_id")
"""BTS names each point's time series with this property rather than a Brick reference."""

_B = rdflib.Namespace(BRICK_NS)
_REF = rdflib.Namespace(REF_NS)
_QUDT_UNIT = "http://qudt.org/vocab/unit/"
_FT2_TO_M2 = 0.09290304

# Most specific first: the first rule whose Brick classes the entity descends from wins.
_LABEL_RULES: tuple[tuple[Label, tuple[str, ...]], ...] = (
    (Label.POINT, ("Point",)),
    (Label.METER, ("Meter",)),
    (Label.AHU, ("Air_Handling_Unit", "AHU")),
    (Label.VAV, ("VAV", "Variable_Air_Volume_Box")),
    (Label.FCU, ("FCU", "Fan_Coil_Unit")),
    (Label.CHILLER, ("Chiller",)),
    (Label.COOLING_PLANT, ("Chiller_Plant",)),
    (Label.THERMAL_STORAGE, ("Thermal_Energy_Storage_Tank", "Chilled_Water_Thermal_Energy_Storage_Tank")),
    (Label.EQUIPMENT, ("Equipment", "rec:Asset")),
    (Label.SITE, ("Site", "rec:Site")),
    (Label.BUILDING, ("Building", "rec:Building")),
    (Label.FLOOR, ("Floor", "Storey", "rec:Level")),
    (Label.ZONE, ("HVAC_Zone",)),
    (Label.ROOM, ("Room", "rec:Room")),
    (Label.LOCATION, ("Location", "rec:Space", "rec:Architecture")),
    (Label.COLLECTION, ("Collection", "rec:Collection")),
)

_HOSTS = frozenset({Label.AHU, Label.VAV, Label.FCU, Label.CHILLER, Label.COOLING_PLANT})
"""Equipment whose parts' points are lifted onto it."""
_CHW_SOURCES = frozenset({Label.CHILLER, Label.COOLING_PLANT, Label.ETS, Label.THERMAL_STORAGE})
_TERMINALS = frozenset({Label.AHU, Label.FCU})
_SPACES = frozenset({Label.ZONE, Label.ROOM, Label.LOCATION})

_METER_KINDS: tuple[tuple[str, str, str], ...] = (
    ("Electrical_Meter", "electricity", "kWh"),
    ("Chilled_Water_Meter", "chilledwater", "kWh_th"),
    ("Thermal_Power_Meter", "chilledwater", "kWh_th"),
    ("Hot_Water_Meter", "hotwater", "kWh_th"),
    ("Steam_Meter", "steam", "kWh_th"),
    ("Gas_Meter", "gas", "m3"),
    ("Water_Meter", "water", "m3"),
)

# Each Brick relationship, its inverse, and which kind of hop it is.
_PREDICATES: dict[URIRef, tuple[str, bool]] = {
    _B.feeds: ("feeds", False),
    _B.isFedBy: ("feeds", True),
    _B.hasPart: ("part", False),
    _B.isPartOf: ("part", True),
    _B.hasLocation: ("location", False),
    _B.isLocationOf: ("location", True),
    _B.hasPoint: ("point", True),
    _B.isPointOf: ("point", False),
    _B.meters: ("meters", False),
    _B.isMeteredBy: ("meters", True),
}


@dataclass(frozen=True)
class Entity:
    """One node to write: its Barid label and every property."""

    id: str
    label: Label
    props: dict[str, Any]


@dataclass(frozen=True)
class Link:
    """One relationship to write, with both endpoint labels (Relate matches on them)."""

    rel: Rel
    src: str
    src_label: Label
    dst: str
    dst_label: Label


@dataclass
class BrickModel:
    """A mapped model plus the counts the coverage report aggregates."""

    building: str
    entities: list[Entity] = field(default_factory=list[Entity])
    links: list[Link] = field(default_factory=list[Link])
    counts: Counter[str] = field(default_factory=Counter[str])
    unknown_classes: Counter[str] = field(default_factory=Counter[str])
    unmapped_predicates: Counter[str] = field(default_factory=Counter[str])
    versions_known: Counter[str] = field(default_factory=Counter[str])


def label_for(brick_class: str | None, hierarchy: Hierarchy) -> Label:
    """The Barid label of an entity whose most specific Brick or REC class is ``brick_class``."""
    if brick_class is None or not hierarchy.known(brick_class):
        return Label.ENTITY
    for label, classes in _LABEL_RULES:
        if hierarchy.is_a(brick_class, *classes):
            return label
    return Label.ENTITY


def parse(text: str, *, base: str = "https://barid.dev/model/") -> rdflib.Graph:
    """Parse Turtle without following ``owl:imports`` (rdflib never fetches them)."""
    graph = rdflib.Graph()
    graph.parse(data=text, format="turtle", publicID=base)
    return graph


def _local(node: Node) -> str:
    text = str(node)
    for sep in ("#", "/", ":"):
        if sep in text:
            text = text.rsplit(sep, 1)[1] or text
    return text


def _literal(graph: rdflib.Graph, subject: Node, *path: URIRef) -> str | None:
    """Follow ``path`` from ``subject`` and return the first literal reached."""
    frontier: list[Node] = [subject]
    for predicate in path:
        frontier = [o for s in frontier for o in graph.objects(s, predicate)]
    found = sorted(str(o) for o in frontier if isinstance(o, Literal))
    return found[0] if found else None


def _stream_id(graph: rdflib.Graph, node: Node) -> str | None:
    return (
        _literal(graph, node, _REF.hasExternalReference, _REF.hasTimeseriesId)
        or _literal(graph, node, _B.timeseries, _B.hasTimeseriesId)
        or _literal(graph, node, SENAPS_STREAM)
    )


def _unit(graph: rdflib.Graph, node: Node) -> str | None:
    for unit in graph.objects(node, _B.hasUnit):
        if isinstance(unit, URIRef) and str(unit).startswith(_QUDT_UNIT):
            return str(unit).removeprefix(_QUDT_UNIT)
        named = _literal(graph, unit, _B.value)
        if named is not None:
            return named
    return None


def _area_m2(graph: rdflib.Graph, node: Node) -> float | None:
    for area in graph.objects(node, _B.area):
        value = _literal(graph, area, _B.value)
        if value is None:
            continue
        try:
            number = float(value)
        except ValueError:
            continue
        unit = _unit(graph, area) or "M2"
        return round(number * _FT2_TO_M2, 2) if unit.upper() in {"FT2", "FT_2"} else number
    return None


def _meter(brick_class: str, hierarchy: Hierarchy, unit: str | None) -> dict[str, str]:
    for ancestor, kind, default_unit in _METER_KINDS:
        if hierarchy.is_a(brick_class, ancestor):
            return {"kind": kind, "unit": unit or default_unit}
    return {"kind": "other", "unit": unit or "unknown"}


class _Ids:
    """Stable, readable ids: ``<building>:<local name>``, disambiguated only on collision."""

    def __init__(self, building: str) -> None:
        self.building = building
        self._by_node: dict[Node, str] = {}
        self._taken: set[str] = set()

    def __call__(self, node: Node) -> str:
        if node not in self._by_node:
            candidate = f"{self.building}:{_local(node)}"
            if candidate in self._taken:
                candidate += "~" + hashlib.sha1(str(node).encode(), usedforsecurity=False).hexdigest()[:8]
            self._taken.add(candidate)
            self._by_node[node] = candidate
        return self._by_node[node]


def _typed_nodes(graph: rdflib.Graph) -> Iterator[tuple[URIRef, list[str], list[str]]]:
    """Every named subject with its Brick/REC classes and any other (foreign) classes."""
    types: dict[URIRef, set[Node]] = defaultdict(set)
    for subject, klass in graph.subject_objects(RDF.type):
        if isinstance(subject, URIRef):
            types[subject].add(klass)
    for subject in sorted(types, key=str):
        names = [compact(str(k)) for k in types[subject]]
        brick = sorted(n for n in names if n is not None)
        foreign = sorted(str(k) for k, n in zip(types[subject], names, strict=True) if n is None)
        yield subject, brick, foreign


def _feeds(src: Label, dst: Label) -> Rel:
    if src == Label.AHU and dst == Label.VAV:
        return Rel.FEEDS
    if src in _CHW_SOURCES and dst in _TERMINALS:
        return Rel.CHW_SUPPLIES
    if dst in _SPACES and src not in _SPACES:
        return Rel.SERVES
    return Rel.SUPPLIES


def _part(whole: Label, part: Label) -> tuple[Rel, bool]:
    """The hop for ``whole hasPart part``, and whether it points from the part to the whole."""
    hops = {
        (Label.SITE, Label.BUILDING): (Rel.LOCATED_AT, True),
        (Label.BUILDING, Label.FLOOR): (Rel.HAS_FLOOR, False),
        (Label.FLOOR, Label.ZONE): (Rel.HAS_ZONE, False),
        (Label.ZONE, Label.ROOM): (Rel.HAS_ROOM, False),
    }
    return hops.get((whole, part), (Rel.HAS_PART, False))


def _location(thing: Label, place: Label) -> Rel:
    return Rel.LOCATED_AT if (thing, place) == (Label.BUILDING, Label.SITE) else Rel.LOCATED_IN


@dataclass
class _Nodes:
    labels: dict[Node, Label] = field(default_factory=dict[Node, Label])
    classes: dict[Node, str] = field(default_factory=dict[Node, str])
    props: dict[Node, dict[str, Any]] = field(default_factory=dict[Node, dict[str, Any]])


def _entity_row(
    graph: rdflib.Graph, node: Node, klass: str | None, label: Label, tree: Hierarchy
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "name": _literal(graph, node, RDFS.label) or _local(node),
        "brick_class": klass or "",
    }
    if label == Label.POINT:
        row |= {
            "stream_id": _stream_id(graph, node),
            "unit": _unit(graph, node),
            "part": None,
            "part_class": "",
        }
    elif label == Label.METER:
        row |= _meter(klass or "", tree, _unit(graph, node))
    area = _area_m2(graph, node)
    if area is not None and label in {Label.ROOM, Label.BUILDING}:
        row["area_m2" if label == Label.ROOM else "floor_area_m2"] = area
    return row


def _classify(graph: rdflib.Graph, tree: Hierarchy, model: BrickModel) -> _Nodes:
    """Label every typed subject and collect its properties, counting what was understood."""
    nodes = _Nodes()
    for node, asserted, foreign in _typed_nodes(graph):
        brick = [tree.resolve(n) or n for n in asserted]
        model.counts["case_resolved"] += sum(n not in asserted for n in brick)
        klass = tree.most_specific(brick)
        label = label_for(klass, tree)
        model.counts["entities"] += 1
        model.counts[f"label:{label}"] += 1
        if klass is None:
            model.unknown_classes.update(foreign or ["(untyped)"])
        elif not tree.known(klass):
            model.unknown_classes[klass] += 1
        else:
            model.versions_known.update(tree.versions[klass])
        row = _entity_row(graph, node, klass, label, tree)
        if label == Label.POINT:
            model.counts["points_with_stream"] += row["stream_id"] is not None
            model.counts["points_with_unit"] += row["unit"] is not None
        nodes.labels[node], nodes.classes[node], nodes.props[node] = label, klass or "", row
    return nodes


def _hop(kind: str, src: Label, dst: Label) -> tuple[Rel, bool]:
    """The Barid relationship for a normalised Brick edge, and whether it runs dst -> src."""
    if kind == "feeds":
        return _feeds(src, dst), False
    if kind == "part":
        return _part(src, dst)
    if kind == "location":
        return _location(src, dst), False
    return Rel.METERS, False


def map_model(graph: rdflib.Graph, building: str, *, hierarchy: Hierarchy | None = None) -> BrickModel:
    """Map every typed entity and Brick relationship of ``graph``; ids are ``<building>:<name>``."""
    tree = hierarchy or load_hierarchy()
    ids = _Ids(building)
    model = BrickModel(building)
    nodes = _classify(graph, tree, model)
    labels = nodes.labels
    edges = _edges(graph, labels, model)
    hosts = _hosts(edges, labels)
    links: set[Link] = set()
    for kind, src, dst in edges:
        if kind == "point":
            owner = hosts.get(dst, dst)
            if dst in hosts:
                nodes.props[src] |= {"part": ids(dst), "part_class": nodes.classes[dst]}
                model.counts["points_lifted"] += 1
            links.add(Link(Rel.POINT_OF, ids(src), labels[src], ids(owner), labels[owner]))
            continue
        rel, reverse = _hop(kind, labels[src], labels[dst])
        a, b = (dst, src) if reverse else (src, dst)
        links.add(Link(rel, ids(a), labels[a], ids(b), labels[b]))
    model.entities = [Entity(ids(n), labels[n], nodes.props[n]) for n in labels]
    model.links = sorted(links, key=lambda k: (k.rel, k.src, k.dst))
    model.counts.update(f"rel:{k.rel}" for k in model.links)
    return model


def _edges(graph: rdflib.Graph, labels: dict[Node, Label], model: BrickModel) -> list[tuple[str, Node, Node]]:
    """Every Brick relationship between typed entities, normalised to its forward direction.

    ``point`` edges run point -> owner; the rest run as their forward Brick predicate reads.
    """
    found: set[tuple[str, Node, Node]] = set()
    for subject, predicate, obj in graph:
        if not isinstance(predicate, URIRef) or not str(predicate).startswith(BRICK_NS):
            continue
        hop = _PREDICATES.get(predicate)
        if hop is None:
            if isinstance(obj, URIRef) and obj in labels and subject in labels:
                model.unmapped_predicates[_local(predicate)] += 1
            continue
        if subject not in labels or obj not in labels:
            model.counts["dangling_relationships"] += 1
            continue
        kind, inverse = hop
        src, dst = (obj, subject) if inverse else (subject, obj)
        if kind == "point" and labels[src] != Label.POINT:
            model.counts["dangling_relationships"] += 1
            continue
        found.add((kind, src, dst))
    return sorted(found, key=lambda e: (e[0], str(e[1]), str(e[2])))


def _hosts(edges: Iterable[tuple[str, Node, Node]], labels: dict[Node, Label]) -> dict[Node, Node]:
    """Equipment parts whose points belong on their host (an AHU's fans and coils)."""
    parent: dict[Node, Node] = {}
    for kind, whole, part in edges:
        if kind == "part" and labels[part] == Label.EQUIPMENT:
            parent.setdefault(part, whole)
    hosts: dict[Node, Node] = {}
    for part, whole in parent.items():
        seen: set[Node] = set()
        current = whole
        while labels[current] not in _HOSTS and current in parent and current not in seen:
            seen.add(current)
            current = parent[current]
        if labels[current] in _HOSTS:
            hosts[part] = current
    return hosts


def build_graph(db: relate.Connection, model: BrickModel) -> dict[str, int]:
    """Write a mapped model into a Barid store, labelled for schema 2.0.0 (``stamp_labels``).

    Returns nodes and relationships written per type.
    """
    by_label: dict[Label, list[dict[str, Any]]] = defaultdict(list)
    for entity in model.entities:
        row = {k: v for k, v in entity.props.items() if v is not None}
        by_label[entity.label].append({"id": entity.id, "building": model.building, **row})
    written: Counter[str] = Counter()
    for label, rows in sorted(by_label.items()):
        written[str(label)] = merge_nodes(db, label, rows)
    groups: dict[tuple[Rel, Label, Label], list[dict[str, object]]] = defaultdict(list)
    for link in model.links:
        groups[link.rel, link.src_label, link.dst_label].append({"src": link.src, "dst": link.dst})
    for (rel, src, dst), rows in sorted(groups.items()):
        written[str(rel)] += merge_relationships(db, rel, src, dst, rows)
    stamp_labels(db)
    return dict(written)


INTERCHANGE_FORMAT = "barid-brick-graph/1"
"""Version tag of the JSON the ``brick-import`` Relate extension reads."""


def to_interchange(model: BrickModel, *, source: str, text: str) -> dict[str, Any]:
    """The mapped model as plain JSON, for loaders that cannot run rdflib (the extension).

    The extension is standard-library Python spawned by the Relate host, so the Turtle is
    mapped here and only labelled nodes and typed relationships cross over. The source's
    SHA-256 travels with it so a store records exactly which model it was built from.
    """
    return {
        "format": INTERCHANGE_FORMAT,
        "building": model.building,
        "source": {"file": source, "sha256": hashlib.sha256(text.encode()).hexdigest()},
        "nodes": [
            {"label": str(e.label), "id": e.id, "props": {k: v for k, v in e.props.items() if v is not None}}
            for e in model.entities
        ],
        "relationships": [
            {
                "type": str(k.rel),
                "src": k.src,
                "src_label": str(k.src_label),
                "dst": k.dst,
                "dst_label": str(k.dst_label),
            }
            for k in model.links
        ],
    }
