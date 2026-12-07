"""A field notebook per building: an Obsidian vault written by Relate's Markdown codec, and back.

``barid notebook SITE --out DIR`` writes one vault per building of a store, ``DIR/<building id>/``:
a note for the building, each floor, zone and room, each cooling unit (ETS, AHU, VAV, FCU, MAU),
each open finding, the rule that raised it, and the card and decision about it. The front matter's
wiki-links are the graph's own relationships, so a technician follows them in Obsidian the way the
queries do: unit -> what it serves -> rooms; finding -> unit -> rule; card -> finding. A root note,
``Start.md``, ranks the open findings and says how to add a note.

**Relate writes every note.** Barid projects the building into a scratch folder store, one node per
note, labelled with the store's primary label (the note's folder) and carrying an allow-list of
properties, and converts it with ``relate clone --to-snapshot-format markdown``. The codec writes
each note's front matter, links and body, and each folder's ``index.md``. It never creates a note
at the vault root, so ``Start.md`` is seeded with its key alone and filled through a writable open.

**The key rule (Relate 1.4).** A vault files a note under its label's key, ``name``. Every note's
``name`` is its node's id, with the characters a file name cannot hold (the ``:`` of a finding's id)
replaced by ``_``, and ``id`` keeps the exact id for the way back. No note has a ``title`` and the
vault has no ``ontology.yaml``: in 1.4 a ``title`` can be filed in place of a declared key, after
which the vault no longer opens. Display names go in Obsidian's ``aliases``.

**Nothing personal.** Only the labels above are projected, each through an allow-list of fields, so
no stay, booking, event or guest field of the hotel reaches a vault.

**The way back.** ``barid notebook-import VAULT --into STORE`` opens the vault read-only through the
same codec and turns each technician's note into a ``Feedback`` of kind ``note`` (the node the app's
note command writes, which memory shows on the unit's cards) ABOUT the unit, zone or building it
links. Two forms are read: a note in a ``FieldNote/`` folder that links what it is about under
``ABOUT`` (see :data:`FIELD_NOTE_FORM`), and a ``## field_notes`` section added to the end of a
unit's, zone's or the building's own note. A note's identity is its file and its words, so importing
it again changes nothing, and an edited note supersedes its previous version (closed as
``superseded`` and linked by ``SUPERSEDES``). The store written is the one named, never a committed
bundle under ``stores/``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any
from zoneinfo import ZoneInfo

import relate
import typer
from rich.console import Console

from barid.agent.audit import append
from barid.catalog import Catalog
from barid.paths import bundle_path, repo_root
from barid.schema import Label, Rel
from barid.store import relate_cli, transaction

__all__ = [
    "BODY_PROPERTIES",
    "FIELDS",
    "FIELD_NOTE",
    "FIELD_NOTE_FORM",
    "LINKS",
    "FieldNote",
    "ImportReport",
    "NotebookError",
    "Refused",
    "VaultNotes",
    "VaultReport",
    "export_store",
    "import_command",
    "import_field_notes",
    "note_name",
    "notebook_command",
    "read_building",
    "read_field_notes",
]

FIELDS: Mapping[str, tuple[str, ...]] = {
    "Building": ("code", "use_type", "floor_area_m2", "net_area_m2", "year_built", "keys", "stars"),
    "Floor": ("level",),
    "Zone": ("area_m2", "setpoint_c", "unoccupied_setpoint_c"),
    "Room": ("use", "capacity", "area_m2"),
    "GuestRoom": ("number", "room_type", "capacity", "area_m2", "has_balcony"),
    "ETS": ("contracted_tr", "design_supply_c", "design_delta_t_c"),
    "AHU": ("cooling_capacity_kw", "design_flow_m3_s", "outdoor_air", "schedule"),
    "VAV": (),
    "FCU": ("cooling_capacity_kw", "schedule"),
    "MAU": ("serves_role", "cooling_capacity_kw", "design_flow_m3_s", "supply_air_c"),
    "Fault": (
        "code", "status", "severity", "severity_level", "diagnosis", "first_seen", "last_seen", "days",
        "episodes", "magnitude", "peak", "unit", "unscheduled_cooling_kwh", "fan_coil_avoidable_kwh",
    ),
    "DataGap": ("status", "reason"),
    "Rule": ("code", "diagnosis", "equipment_class", "phrase", "safety_floor", "source"),
    "InboxItem": (
        "state", "rank", "severity_level", "place", "work_order", "value_kwh", "value_period", "opened_at",
    ),
    "Decision": ("kind", "role", "at", "reason_code", "work_order"),
}  # fmt: skip
"""Every label a vault holds, and the store properties its notes carry: an allow-list. A store's
``name`` or ``title`` becomes the note's ``aliases``; nothing else is copied."""

UNITS = ("ETS", "AHU", "VAV", "FCU", "MAU")
PLACES = ("Building", "Floor", "Zone", "Room", "GuestRoom")
FINDINGS = ("Fault", "DataGap")
LINKS = (
    Rel.HAS_FLOOR, Rel.HAS_ZONE, Rel.HAS_ROOM, Rel.SERVES_BUILDING, Rel.CHW_SUPPLIES, Rel.FEEDS,
    Rel.SERVES, Rel.ON, Rel.SYMPTOM_IN, Rel.DETECTED_BY, Rel.RAISED_FOR, Rel.COVERS, Rel.DECIDES,
)  # fmt: skip
"""The relationships a vault keeps, between two of its notes."""

BODY_PROPERTIES = ("body", "field_notes")
"""``--markdown-body-properties``: ``body`` is the text under the front matter, and a
``## field_notes`` section a technician adds to a note is read back as ``field_notes``."""
FIELD_NOTE = "FieldNote"
"""The folder (and so the vault label) of a technician's notes."""
START = "Start"
REVIEW_AFTER = dt.timedelta(days=30)
"""When a field note asks "still true?" unless it says otherwise (a note in force must)."""
SCOPES: Mapping[str, str] = {
    "Building": "building", "Zone": "zone",
    "ETS": "unit", "AHU": "unit", "VAV": "unit", "FCU": "unit", "MAU": "unit",
}  # fmt: skip
"""What a field note may be about, and its scope (``queries/checks/feedback_scope``)."""
ROLE = re.compile(r"[a-z]+(-[a-z]+)*")
"""A role, as the command contract states it: lowercase words, never a person's name."""
DEFAULT_ROLE = "technician"
LIST_CAP = 12
"""Links listed in a note's text before it says how many more there are."""
OBSIDIAN_APP = {"newLinkFormat": "absolute", "alwaysUpdateLinks": True}
"""``.obsidian/app.json``: new links in the ``[[Folder/note]]`` form the codec reads."""

_UNSAFE = re.compile(r'[\\/:*?"<>|#^\[\]]')

FIELD_NOTE_FORM = """---
ABOUT:
  - "[[{label}/{name}]]"
at: {at}
role: technician
---

What you saw and what you did, in your own words."""
"""A field note as a technician writes it (``at``, ``role`` and ``review_at`` are optional)."""


class NotebookError(RuntimeError):
    """A vault or a store that the notebook will not read or write; nothing was written."""


def note_name(node_id: str) -> str:
    """The note's key and file name: the id, with what a file name or a wiki-link cannot hold as ``_``."""
    return _UNSAFE.sub("_", node_id)


# --------------------------------------------------------------------------- reading a building


_ZONE = f"(b)-[:{Rel.HAS_FLOOR}]->(:{Label.FLOOR})-[:{Rel.HAS_ZONE}]->"
_SUBGRAPH = f"""
MATCH (b:{Label.BUILDING} {{id: $building}})
CALL (b) {{
  RETURN b AS n
  UNION
  MATCH (b)-[:{Rel.HAS_FLOOR}]->(n:{Label.FLOOR}) RETURN n
  UNION
  MATCH {_ZONE}(n:{Label.ZONE}) RETURN n
  UNION
  MATCH {_ZONE}(:{Label.ZONE})-[:{Rel.HAS_ROOM}]->(n:{Label.ROOM}) RETURN n
  UNION
  MATCH (b)<-[:{Rel.SERVES_BUILDING}]-(n:{Label.ETS}) RETURN n
  UNION
  MATCH (b)<-[:{Rel.SERVES_BUILDING}]-(:{Label.ETS})-[:{Rel.CHW_SUPPLIES}]->(n) RETURN n
  UNION
  MATCH {_ZONE}(:{Label.ZONE})<-[:{Rel.SERVES}]-(n) RETURN n
  UNION
  MATCH {_ZONE}(:{Label.ZONE})<-[:{Rel.SERVES}]-(:{Label.VAV})<-[:{Rel.FEEDS}]-(n:{Label.AHU}) RETURN n
}}
WITH DISTINCT n
WHERE n.primary_label IN $labels
RETURN n.primary_label AS label, n.id AS id, properties(n) AS props
ORDER BY label, id
"""
"""The building, its floors, zones and rooms, and every cooling unit that serves it. Each branch starts
from the bound building, so every hop is an expansion from a node already found."""
_FINDINGS = f"""
MATCH (f:{Label.FINDING})-[:{Rel.ON}]->(x:{Label.ADDRESSABLE})
WHERE x.id IN $ids AND f.status = 'open'
RETURN DISTINCT f.primary_label AS label, f.id AS id, properties(f) AS props
ORDER BY label, id
"""
_RULES = f"""
MATCH (f:{Label.FINDING})-[:{Rel.DETECTED_BY}]->(r:{Label.RULE})
WHERE f.id IN $ids
RETURN DISTINCT r.primary_label AS label, r.id AS id, properties(r) AS props
ORDER BY id
"""
_CARDS = f"""
MATCH (c:{Label.INBOX_ITEM})-[:{Rel.RAISED_FOR}|{Rel.COVERS}]->(f:{Label.FINDING})
WHERE f.id IN $ids
RETURN DISTINCT c.primary_label AS label, c.id AS id, properties(c) AS props
ORDER BY id
"""
_DECISIONS = f"""
MATCH (d:{Label.DECISION})-[:{Rel.DECIDES}]->(c:{Label.INBOX_ITEM})
WHERE c.id IN $ids
RETURN DISTINCT d.primary_label AS label, d.id AS id, properties(d) AS props
ORDER BY id
"""
_LINKS = f"""
MATCH (a:{Label.ADDRESSABLE})-[r]->(b:{Label.ADDRESSABLE})
WHERE a.id IN $ids AND b.id IN $ids AND type(r) IN $types
RETURN DISTINCT type(r) AS type, a.id AS src, b.id AS dst
ORDER BY type, src, dst
"""
_SITE = f"""
MATCH (b:{Label.BUILDING} {{id: $building}})-[:{Rel.LOCATED_AT}]->(s:{Label.SITE})
RETURN s.id AS site, s.tz AS tz, coalesce(s.simulated, false) AS simulated
LIMIT 1
"""
_BUNDLE = f"MATCH (b:{Label.BUNDLE}) RETURN b.id AS store, b.schema_version AS schema_version LIMIT 1"


@dataclass(frozen=True, slots=True)
class Node:
    """One note to write: the node's primary label, id and every store property (filtered on output)."""

    label: str
    id: str
    props: Mapping[str, Any]

    @property
    def caption(self) -> str | None:
        """The store's display name for it, if any."""
        value = self.props.get("title") or self.props.get("name")
        return str(value) if value else None


@dataclass
class Building:
    """One building's subgraph, read from a store: the notes of its vault and the links between them."""

    id: str
    store: str
    site: str | None = None
    tz: str = "UTC"
    simulated: bool = False
    schema_version: str | None = None
    nodes: dict[str, Node] = field(default_factory=dict[str, Node])
    links: list[tuple[str, str, str]] = field(default_factory=list[tuple[str, str, str]])
    """(type, source id, target id)."""
    _out: dict[tuple[str, str], list[str]] = field(default_factory=dict[tuple[str, str], list[str]])
    _in: dict[tuple[str, str], list[str]] = field(default_factory=dict[tuple[str, str], list[str]])

    def link(self, rows: Iterable[tuple[str, str, str]]) -> None:
        for rel, src, dst in rows:
            self.links.append((rel, src, dst))
            self._out.setdefault((src, rel), []).append(dst)
            self._in.setdefault((dst, rel), []).append(src)

    def outgoing(self, node_id: str, rel: str) -> list[Node]:
        return [self.nodes[d] for d in self._out.get((node_id, rel), [])]

    def incoming(self, node_id: str, rel: str) -> list[Node]:
        return [self.nodes[s] for s in self._in.get((node_id, rel), [])]

    def of(self, *labels: str) -> list[Node]:
        return [n for n in self.nodes.values() if n.label in labels]


def _rows(db: relate.Connection, statement: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute(statement, params).fetchall()]


def read_building(db: relate.Connection, building: str, *, store: str) -> Building:
    """The building's vault as a subgraph of ``db`` (a read-only connection)."""
    out = Building(building, store)
    for row in _rows(db, _SITE, building=building):
        out.site, out.tz, out.simulated = row["site"], row["tz"] or "UTC", bool(row["simulated"])
    for row in _rows(db, _BUNDLE):
        out.schema_version = row["schema_version"]

    def add(rows: Iterable[Mapping[str, Any]]) -> list[str]:
        ids = []
        for row in rows:
            out.nodes[row["id"]] = Node(row["label"], row["id"], row["props"])
            ids.append(row["id"])
        return ids

    places = add(_rows(db, _SUBGRAPH, building=building, labels=[*PLACES, *UNITS]))
    if building not in out.nodes:
        msg = f"the store holds no building {building!r}"
        raise NotebookError(msg)
    found = add(r for r in _rows(db, _FINDINGS, ids=places) if r["label"] in FIELDS)
    add(_rows(db, _RULES, ids=found))
    cards = add(_rows(db, _CARDS, ids=found))
    add(_rows(db, _DECISIONS, ids=cards))
    links = _rows(db, _LINKS, ids=sorted(out.nodes), types=[str(t) for t in LINKS])
    out.link((r["type"], r["src"], r["dst"]) for r in links)
    return out


# --------------------------------------------------------------------------- the notes' properties


def _plain(value: Any) -> Any:
    """A value the codec writes as plain YAML: times as ISO text (an Obsidian date), the rest as is."""
    if isinstance(value, relate.Temporal):
        return re.sub(r"\[[^\]]+\]$", "", value.text)
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, list):
        return [_plain(v) for v in value]  # pyright: ignore[reportUnknownVariableType]
    return value


def _floor_of(b: Building, node: Node) -> str | None:
    zones = [node] if node.label == "Zone" else b.incoming(node.id, Rel.HAS_ROOM)
    if node.label in UNITS:
        zones = b.outgoing(node.id, Rel.SERVES)
    floors = sorted({f.id for z in zones for f in b.incoming(z.id, Rel.HAS_ZONE)})
    return floors[0] if len(floors) == 1 else None


def _open_findings(b: Building, node: Node) -> int | None:
    """Open findings on the node (on its zone, for a room); None where the count means nothing."""
    if node.label in ("Room", "GuestRoom"):
        return sum(len(b.incoming(z.id, Rel.ON)) for z in b.incoming(node.id, Rel.HAS_ROOM))
    if node.label in (*UNITS, "Zone"):
        return len(b.incoming(node.id, Rel.ON))
    if node.label == "Building":
        return len(b.of(*FINDINGS))
    return None


def note_properties(b: Building, node: Node) -> dict[str, Any]:
    """The note's front matter: its key and id, filters a technician can use, and the allow-list."""
    props: dict[str, Any] = {"id": node.id, "name": note_name(node.id), "building": b.id}
    floor = _floor_of(b, node) if node.label in ("Zone", "Room", "GuestRoom", *UNITS) else None
    if floor:
        props["floor"] = floor
    findings = _open_findings(b, node)
    if findings is not None:
        props["open_findings"] = findings
    if node.caption:
        props["aliases"] = [node.caption]
    if node.label == "Building" and b.simulated:
        props["simulated"] = True
    for key in FIELDS[node.label]:
        if node.props.get(key) is not None:
            props[key] = _plain(node.props[key])
    props["body"] = note_body(b, node)
    # Relate 1.4 writes an empty text property to the front matter, and a body section of the same
    # name added later then makes the note unreadable ("arrives twice"): write none.
    return {key: value for key, value in props.items() if value != ""}


# --------------------------------------------------------------------------- the notes' text


def _link(node: Node, *, caption: bool = True) -> str:
    text = f"[[{node.label}/{note_name(node.id)}]]"
    return f"{text} ({node.caption})" if caption and node.caption and node.caption != node.id else text


def _links(nodes: Sequence[Node], *, caption: bool = False) -> str:
    shown = ", ".join(_link(n, caption=caption) for n in nodes[:LIST_CAP])
    more = len(nodes) - LIST_CAP
    return shown + (f" and {more} more" if more > 0 else "") if nodes else "none"


def _number(value: Any, unit: str) -> str:
    return f"{value:,.1f} {unit}".replace(".0 ", " ") if isinstance(value, int | float) else ""


def _findings_lines(b: Building, nodes: Sequence[Node]) -> list[str]:
    ranked = sorted(nodes, key=lambda f: (-float(f.props.get("severity") or 0), f.id))
    lines = []
    for f in ranked:
        on = b.outgoing(f.id, Rel.ON)
        where = f" on {_link(on[0], caption=False)}" if on else ""
        since = _plain(f.props.get("first_seen")) or ""
        level = f.props.get("severity_level") or f.props.get("status") or ""
        lines.append(f"- {_link(f, caption=False)} {f.caption or ''}{where} · {level} · since {since[:10]}")
    return lines


def _serves_lines(b: Building, unit: Node) -> list[str]:
    zones = b.outgoing(unit.id, Rel.SERVES)
    for vav in b.outgoing(unit.id, Rel.FEEDS):
        zones += b.outgoing(vav.id, Rel.SERVES)
    return [f"- {_link(z)}: {_links(b.outgoing(z.id, Rel.HAS_ROOM), caption=True)}" for z in zones[:LIST_CAP]]


def _unit_body(b: Building, node: Node) -> list[str]:
    named = node.caption and node.caption != node.id
    lines = [f"{node.caption}." if named else f"{node.label} {node.id}.", ""]
    sources = b.incoming(node.id, Rel.CHW_SUPPLIES) + b.incoming(node.id, Rel.FEEDS)
    if sources:
        lines.append(f"- Cooled from {_links(sources)}")
    if node.label == "ETS":
        units = b.outgoing(node.id, Rel.CHW_SUPPLIES)
        kinds = ", ".join(f"{n} {k}" for k, n in sorted(Counter(u.label for u in units).items()))
        lines.append(f"- Serves {_links(b.outgoing(node.id, Rel.SERVES_BUILDING))}")
        lines.append(f"- Supplies {kinds}: {_links([u for u in units if u.label != 'FCU'])}")
    feeds = b.outgoing(node.id, Rel.FEEDS)
    if feeds:
        lines.append(f"- Feeds {_links(feeds)}")
    serves = _serves_lines(b, node)
    if serves:
        lines += ["", "Zones it cools, and their rooms:", *serves]
    return lines


def _zone_body(b: Building, node: Node) -> list[str]:
    units = b.incoming(node.id, Rel.SERVES)
    chain = [*units, *(a for u in units for a in b.incoming(u.id, Rel.FEEDS))]
    lines = [
        f"- Cooled by {_links(chain)}",
        f"- Rooms: {_links(b.outgoing(node.id, Rel.HAS_ROOM), caption=True)}",
    ]
    setpoint = _number(node.props.get("setpoint_c"), "°C")
    standby = _number(node.props.get("unoccupied_setpoint_c"), "°C")
    if setpoint:
        lines.append(f"- Set point {setpoint} occupied" + (f", {standby} unoccupied" if standby else ""))
    return lines


def _room_body(b: Building, node: Node) -> list[str]:
    zones = b.incoming(node.id, Rel.HAS_ROOM)
    units = [u for z in zones for u in b.incoming(z.id, Rel.SERVES)]
    return [f"- In {_links(zones)}", f"- Cooled by {_links(units)}"]


def _repairs(rule: Node, place: str | None = None) -> list[str]:
    """The rule's repairs, numbered, with ``{place}`` filled in (or "the zone" / "the unit")."""
    where = place or ("the zone" if rule.props.get("equipment_class") == "Zone" else "the unit")
    return [
        f"{i}. {str(r).replace('{place}', where)}" for i, r in enumerate(rule.props.get("repairs") or [], 1)
    ]


def _finding_body(b: Building, node: Node) -> list[str]:
    on = b.outgoing(node.id, Rel.ON)
    rules = b.outgoing(node.id, Rel.DETECTED_BY)
    lines = [str(node.props.get("note") or node.caption or ""), "", f"- On {_links(on)}"]
    lines.append(f"- Detected by {_links(rules, caption=True)}")
    felt = b.outgoing(node.id, Rel.SYMPTOM_IN)
    if felt:
        lines.append(f"- Felt in {_links(felt)}")
    cards = b.incoming(node.id, Rel.RAISED_FOR) + b.incoming(node.id, Rel.COVERS)
    if cards:
        lines.append(f"- Card: {_links(cards)}")
    if rules and rules[0].props.get("repairs"):
        place = (on[0].caption or on[0].id) if on else None
        lines += ["", "What to check, most likely first:", *_repairs(rules[0], place)]
    return lines


def _rule_body(b: Building, node: Node) -> list[str]:
    lines = [f"Raised when {node.props.get('symptom') or node.caption or node.id}."]
    causes = node.props.get("causes") or []
    if causes:
        lines += ["", "Likely causes:", *(f"- {c}" for c in causes)]
    if node.props.get("repairs"):
        lines += ["", "Repairs, most likely first:", *_repairs(node)]
    lines += ["", f"Open in this building: {_links(b.incoming(node.id, Rel.DETECTED_BY))}"]
    return lines


def _card_body(b: Building, node: Node) -> list[str]:
    p = node.props
    lines = [str(p.get("recommended_action") or node.caption or "")]
    if isinstance(p.get("value_kwh"), int | float):
        lines += ["", f"About {_number(p['value_kwh'], 'kWh')} {p.get('value_period') or ''}".rstrip() + "."]
    if p.get("effect_text"):
        lines += ["", str(p["effect_text"])]
    found = b.outgoing(node.id, Rel.RAISED_FOR) + b.outgoing(node.id, Rel.COVERS)
    lines += ["", f"- Findings: {_links(found)}"]
    decisions = b.incoming(node.id, Rel.DECIDES)
    if decisions:
        lines.append(f"- Decisions: {_links(decisions)}")
    return lines


def _decision_body(b: Building, node: Node) -> list[str]:
    p = node.props
    lines = [f"{p.get('kind')} by the {p.get('role')} at {_plain(p.get('at'))}."]
    if p.get("reason"):
        lines.append(f"Reason: {p['reason']}")
    return [*lines, "", f"- Card: {_links(b.outgoing(node.id, Rel.DECIDES))}"]


def _building_body(b: Building, node: Node) -> list[str]:
    units = Counter(u.label for u in b.of(*UNITS))
    area = _number(node.props.get("floor_area_m2"), "m²")
    use = str(node.props.get("use_type") or "").replace("_", " ")
    lines = [" · ".join(x for x in (node.caption, use, area, "simulated data" if b.simulated else "") if x)]
    lines += [
        "",
        f"- Floors: {_links(b.outgoing(node.id, Rel.HAS_FLOOR), caption=True)}",
        f"- Chilled water from {_links(b.incoming(node.id, Rel.SERVES_BUILDING))}",
        "- Cooling units: " + ", ".join(f"{n} {k}" for k, n in sorted(units.items())),
        f"- Open findings: {len(b.of(*FINDINGS))} ([[{START}]] ranks them)",
    ]
    return lines


def _floor_body(b: Building, node: Node) -> list[str]:
    zones = b.outgoing(node.id, Rel.HAS_ZONE)
    rooms = [f"- {_link(z)}: {_links(b.outgoing(z.id, Rel.HAS_ROOM))}" for z in zones[: 3 * LIST_CAP]]
    more = len(zones) - 3 * LIST_CAP
    return ["Zones and their rooms:", *rooms, *([f"- and {more} more zones"] if more > 0 else [])]


_BODIES = {
    "Building": _building_body, "Floor": _floor_body, "Zone": _zone_body, "Room": _room_body,
    "GuestRoom": _room_body, "Fault": _finding_body, "DataGap": _finding_body, "Rule": _rule_body,
    "InboxItem": _card_body, "Decision": _decision_body,
    **dict.fromkeys(UNITS, _unit_body),
}  # fmt: skip


def note_body(b: Building, node: Node) -> str:
    """The note's text: what it is and where it sits, with links a technician follows."""
    lines = _BODIES[node.label](b, node)
    open_on = b.incoming(node.id, Rel.ON) if node.label in (*UNITS, "Zone") else []
    if open_on:
        lines += ["", "Open findings:", *_findings_lines(b, open_on)]
    return "\n".join(lines).strip()


def start_body(b: Building) -> str:
    """The root note: what the vault is, the open findings ranked, where to go, and how to add a note."""
    building = b.nodes[b.id]
    findings = b.of(*FINDINGS)
    shown = _findings_lines(b, findings)
    if len(shown) > 2 * LIST_CAP:
        shown = [*shown[: 2 * LIST_CAP], f"- and {len(shown) - 2 * LIST_CAP} more: [[Fault/index]]"]
    units = b.of(*UNITS)
    example = next((u for u in units if u.label == "AHU"), units[0] if units else building)
    now = dt.datetime.now(ZoneInfo(b.tz)).replace(second=0, microsecond=0).isoformat(timespec="minutes")
    cards = b.of("InboxItem")
    source = f"`{b.store}`" + (f" (schema {b.schema_version})" if b.schema_version else "")
    lines = [
        f"# {building.caption or b.id} ({b.id})",
        "",
        f"Field notebook of the building's cooling, exported from {source} and written by Relate's Markdown "
        "codec. Every link in a note's properties is a relationship in the graph."
        + (" Simulated data." if b.simulated else ""),
        "",
        f"## Open findings ({len(findings)}), most severe first",
        "",
        *(shown or ["None open."]),
        "",
        "## Where to go",
        "",
        f"- The building: {_link(building, caption=False)}; its floors: {_links(b.of('Floor'))}",
        "- Cooling units: "
        + ", ".join(f"{n} {k} ([[{k}/index]])" for k, n in sorted(Counter(u.label for u in units).items())),
        f"- Cards waiting for a decision: {_links(cards)}",
        "",
        "## Add a field note",
        "",
        f"Make a note in a folder named `{FIELD_NOTE}` and link what it is about (a unit, a zone or the "
        "building) under `ABOUT`. `at` is when you saw it, `role` is your role, never your name; both are "
        "optional, and so is `review_at`, the day Barid asks whether it is still true (30 days on):",
        "",
        "```markdown",
        FIELD_NOTE_FORM.format(label=example.label, name=note_name(example.id), at=now),
        "```",
        "",
        "Or add a `## field_notes` section at the end of a unit's, zone's or the building's note. Then: "
        "`barid notebook-import <this folder> --into <a copy of the store>`.",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- writing a vault


@dataclass(frozen=True)
class VaultReport:
    """One written vault."""

    building: str
    path: Path
    notes: Counter[str]
    """Notes per folder (label)."""
    links: int
    open_findings: int


_STAGE_NODES = "UNWIND $rows AS r CREATE (n:`{label}`) SET n = r"
_STAGE_LINKS = (
    "UNWIND $rows AS r MATCH (a:`{src}` {{id: r.src}}), (b:`{dst}` {{id: r.dst}}) CREATE (a)-[:`{rel}`]->(b)"
)
_START = (
    f"MATCH (s:Vault {{name: '{START}'}}) "
    "SET s.building = $building, s.site = $site, s.tz = $tz, s.store = $store, s.simulated = $simulated, "
    "s.open_findings = $open_findings, s.body = $body"
)


def _stage(b: Building, folder: Path) -> None:
    """The vault's graph in a scratch folder store: one node per note, one relationship per link.

    Labels and relationship types are written into the statements, as Cypher cannot take them as
    parameters; every one comes from :data:`FIELDS` and :data:`LINKS`, never from the store's data.
    """
    by_label: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for node in sorted(b.nodes.values(), key=lambda n: (n.label, n.id)):
        by_label[node.label].append(note_properties(b, node))
    names = Counter((label, row["name"]) for label, rows in by_label.items() for row in rows)
    clashes = sorted(f"{label}/{name}" for (label, name), n in names.items() if n > 1)
    if clashes:
        msg = f"two ids share a note name: {', '.join(clashes)}"
        raise NotebookError(msg)
    grouped: dict[tuple[str, str, str], list[dict[str, str]]] = defaultdict(list)
    for rel, src, dst in b.links:
        grouped[rel, b.nodes[src].label, b.nodes[dst].label].append({"src": src, "dst": dst})
    db = relate.connect(str(folder))
    try:
        with transaction(db):
            for label, rows in by_label.items():
                db.execute(f"CREATE INDEX notebook_{label.lower()}_id FOR (n:`{label}`) ON (n.id)").consume()
                db.execute(_STAGE_NODES.format(label=label), {"rows": rows}).consume()
            for (rel, src, dst), rows in sorted(grouped.items()):
                db.execute(_STAGE_LINKS.format(rel=rel, src=src, dst=dst), {"rows": rows}).consume()
    finally:
        db.close()


def _convert(stage: Path, vault: Path) -> None:
    """``relate clone`` into a new Markdown vault: the codec writes every note."""
    done = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [
            relate_cli(), "--no-agent-mode", "clone", "--to-snapshot-format", "markdown",
            "--markdown-body-properties", ",".join(BODY_PROPERTIES), str(stage), str(vault),
        ],
        capture_output=True, text=True, check=False, env={**os.environ, "DO_NOT_TRACK": "1"},
    )  # fmt: skip
    if done.returncode != 0:
        msg = f"relate clone to markdown failed: {done.stderr.strip() or done.stdout.strip()}"
        raise NotebookError(msg)


def write_vault(b: Building, vault: Path) -> VaultReport:
    """Write the building's vault at ``vault`` (which must not exist)."""
    if vault.exists():
        msg = f"{vault} exists; pass --replace to write it again (its field notes would be lost)"
        raise NotebookError(msg)
    vault.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="barid-notebook-") as scratch:
        stage = Path(scratch) / "stage"
        _stage(b, stage)
        _convert(stage, vault)
    # The codec writes into a root note only once it exists: seed Start.md with its key, then fill it.
    (vault / f"{START}.md").write_text(f"---\nname: {START}\n---\n", encoding="utf-8")
    db = relate.connect(str(vault))
    try:
        db.execute(
            _START,
            {
                "building": b.id, "site": b.site, "tz": b.tz, "store": b.store, "simulated": b.simulated,
                "open_findings": len(b.of(*FINDINGS)), "body": start_body(b),
            },
        ).consume()  # fmt: skip
    finally:
        db.close()
    obsidian = vault / ".obsidian"
    obsidian.mkdir()
    (obsidian / "app.json").write_text(json.dumps(OBSIDIAN_APP, indent=2) + "\n", encoding="utf-8")
    return VaultReport(
        b.id, vault, Counter(n.label for n in b.nodes.values()), len(b.links), len(b.of(*FINDINGS))
    )


def resolve_store(site: str) -> Path:
    """A store id (``qa-doh-campus``) as its committed bundle, or a store path as given."""
    path = Path(site)
    if path.exists():
        return path
    bundle = bundle_path(repo_root(), site)
    if bundle.exists():
        return bundle
    msg = f"no store {site!r}: give a store id with a bundle under stores/, or a store path"
    raise NotebookError(msg)


def export_store(
    store: Path, out: Path, *, buildings: Sequence[str] = (), replace: bool = False
) -> list[VaultReport]:
    """Write a vault per building of ``store`` (opened read-only) under ``out``."""
    db = relate.connect(str(store), read_only=True)
    try:
        ids = list(buildings) or [
            r["id"] for r in _rows(db, f"MATCH (b:{Label.BUILDING}) RETURN b.id AS id ORDER BY id")
        ]
        read = [read_building(db, building, store=store.name) for building in ids]
    finally:
        db.close()
    reports = []
    for b in read:
        vault = out / note_name(b.id)
        if replace and vault.exists():
            if not ((vault / ".relate").is_dir() and (vault / f"{START}.md").is_file()):
                msg = f"{vault} is not a notebook vault; --replace only writes over one"
                raise NotebookError(msg)
            shutil.rmtree(vault)
        reports.append(write_vault(b, vault))
    return reports


# --------------------------------------------------------------------------- the way back


@dataclass(frozen=True, slots=True)
class FieldNote:
    """A technician's note, read from a vault and checked, ready to land as a ``Feedback``."""

    building: str
    source: str
    """Where it was written: ``FieldNote/<file>``, or ``<Label>/<note>#field_notes``."""
    about: str
    about_label: str
    text: str
    role: str
    valid_from: dt.datetime
    review_at: dt.date
    stated: str
    """What the note itself stated about its time and review day, part of its identity."""

    @property
    def scope(self) -> str:
        return SCOPES[self.about_label]

    @property
    def id(self) -> str:
        """``F-NB-<digest>`` of where it was written and what it says: the same note is the same node."""
        key = "\x1f".join((self.building, self.source, self.about, self.text, self.role, self.stated))
        return "F-NB-" + hashlib.sha256(key.encode()).hexdigest()[:16]

    @property
    def source_command(self) -> str:
        return f"notebook:{self.building}/{self.source}"

    def row(self) -> dict[str, Any]:
        return {
            "id": self.id, "about": self.about, "text": self.text, "role": self.role, "scope": self.scope,
            "valid_from": self.valid_from.isoformat(), "review_at": self.review_at.isoformat(),
            "source": self.source_command,
        }  # fmt: skip


@dataclass(frozen=True, slots=True)
class Refused:
    source: str
    reason: str


@dataclass
class VaultNotes:
    """What a vault holds for the store: its building, the notes that pass, and those refused."""

    building: str
    notes: list[FieldNote] = field(default_factory=list[FieldNote])
    refused: list[Refused] = field(default_factory=list[Refused])


_VAULT_START = f"MATCH (s:Vault {{name: '{START}'}}) RETURN s.building AS building, s.tz AS tz LIMIT 1"
_VAULT_KEYS = "MATCH (n) WHERE n.id IS NOT NULL RETURN labels(n)[0] AS label, n.name AS name, n.id AS id"
"""Every exported note's folder, name and id. A vault node has exactly one label, its folder."""
_VAULT_FIELD_NOTES = f"""
MATCH (n:{FIELD_NOTE})
RETURN n.name AS name, properties(n) AS props,
       COLLECT {{ MATCH (n)-[:ABOUT]->(t) RETURN [labels(t)[0], t.name] AS target ORDER BY target }} AS about
ORDER BY name
"""
_VAULT_SECTIONS = f"""
MATCH (n) WHERE n.field_notes IS NOT NULL AND n.id IS NOT NULL AND NOT n:{FIELD_NOTE}
RETURN labels(n)[0] AS label, n.name AS name, n.id AS id, n.field_notes AS text
ORDER BY label, name
"""
_WIKILINK = re.compile(r"^\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]$")


def _instant(value: Any, tz: ZoneInfo) -> dt.datetime | None:
    if isinstance(value, dt.datetime):
        moment = value
    elif isinstance(value, dt.date):
        moment = dt.datetime.combine(value, dt.time())
    else:
        try:
            moment = dt.datetime.fromisoformat(str(value).strip())
        except ValueError:
            return None
    return moment if moment.tzinfo else moment.replace(tzinfo=tz)


def _day(value: Any) -> dt.date | None:
    if isinstance(value, dt.date):
        return value if not isinstance(value, dt.datetime) else value.date()
    try:
        return dt.date.fromisoformat(str(value).strip())
    except ValueError:
        return None


@dataclass(frozen=True)
class _Vault:
    path: Path
    building: str
    tz: ZoneInfo
    keys: Mapping[tuple[str, str], str]
    """(folder, note name) -> id, for every exported note."""

    def resolve(self, target: Sequence[str] | str) -> tuple[str, str] | None:
        """A link target as (label, id): a resolved ``[label, name]`` pair or a ``[[Folder/note]]`` string."""
        if isinstance(target, str):
            match = _WIKILINK.match(target.strip())
            if not match:
                return None
            folder, _, name = match.group(1).strip().removesuffix(".md").rpartition("/")
            found = [(lab, i) for (lab, n), i in self.keys.items() if n == name and folder in ("", lab)]
            return found[0] if len(found) == 1 else None
        label, name = target
        node_id = self.keys.get((label, name))
        return (label, node_id) if node_id else None


def _field_note(vault: _Vault, name: str, props: Mapping[str, Any], about: list[Any]) -> FieldNote | Refused:
    source = f"{FIELD_NOTE}/{name}"
    targets = [vault.resolve(t) for t in about] or (
        [vault.resolve(props["ABOUT"])] if isinstance(props.get("ABOUT"), str) else []
    )
    if len(targets) != 1 or targets[0] is None:
        return Refused(source, 'link exactly one exported note under ABOUT, as - "[[AHU/<id>]]"')
    return _checked(vault, source, targets[0], props.get("body"), props)


def _checked(
    vault: _Vault, source: str, target: tuple[str, str], text: Any, props: Mapping[str, Any]
) -> FieldNote | Refused:
    label, about = target
    if label not in SCOPES:
        return Refused(source, f"is about {label} {about}; link a unit, a zone or the building instead")
    words = str(text or "").strip()
    if not words:
        return Refused(source, "has no text")
    role = str(props.get("role") or DEFAULT_ROLE).strip()
    if not ROLE.fullmatch(role):
        return Refused(
            source, f"role {role!r} is not a role (lowercase words joined by '-'), and never a name"
        )
    stated_at = props.get("at")
    at = _instant(stated_at, vault.tz) if stated_at is not None else None
    if stated_at is not None and at is None:
        return Refused(source, "at is not a date or a date and time (2026-12-07T09:30+03:00)")
    if at is None:
        saved = vault.path / f"{source.partition('#')[0]}.md"
        at = dt.datetime.fromtimestamp(saved.stat().st_mtime, vault.tz).replace(microsecond=0)
    stated_review = props.get("review_at")
    review = _day(stated_review) if stated_review is not None else (at + REVIEW_AFTER).date()
    if review is None or review <= at.date():
        return Refused(source, "review_at is not a day (YYYY-MM-DD) after the note's own day")
    stated = f"{stated_at or ''}|{stated_review or ''}"
    return FieldNote(vault.building, source, about, label, words, role, at, review, stated)


def read_field_notes(vault: Path) -> VaultNotes:
    """Every technician's note in ``vault``, read through Relate's Markdown codec without writing it."""
    if not (vault / ".relate").is_dir():
        msg = f"{vault} is not a Relate Markdown vault (no .relate folder); export one with `barid notebook`"
        raise NotebookError(msg)
    db = relate.connect(str(vault), read_only=True)
    try:
        start = _rows(db, _VAULT_START)
        if not start or not start[0]["building"]:
            msg = f"{vault} has no {START} note naming its building; export it with `barid notebook`"
            raise NotebookError(msg)
        keys = {(r["label"], r["name"]): r["id"] for r in _rows(db, _VAULT_KEYS)}
        v = _Vault(vault, str(start[0]["building"]), ZoneInfo(start[0]["tz"] or "UTC"), keys)
        found = [_field_note(v, r["name"], r["props"], r["about"]) for r in _rows(db, _VAULT_FIELD_NOTES)]
        found += [
            _checked(v, f"{r['label']}/{r['name']}#field_notes", (r["label"], r["id"]), r["text"], {})
            for r in _rows(db, _VAULT_SECTIONS)
        ]
    finally:
        db.close()
    out = VaultNotes(v.building)
    for item in found:
        (out.notes if isinstance(item, FieldNote) else out.refused).append(item)  # pyright: ignore[reportArgumentType]
    return out


_WRITE = f"""
UNWIND $notes AS n
MATCH (x:{Label.ADDRESSABLE} {{id: n.about}})
MERGE (fb:{Label.FEEDBACK} {{id: n.id}})
  ON CREATE SET fb:{Label.ADDRESSABLE}, fb.primary_label = '{Label.FEEDBACK}', fb.kind = 'note',
                fb.text = n.text, fb.by_role = n.role, fb.scope = n.scope, fb.source_command = n.source,
                fb.valid_from = datetime(n.valid_from), fb.recorded_at = datetime($recorded_at),
                fb.review_at = date(n.review_at)
MERGE (fb)-[:{Rel.ABOUT}]->(x)
"""
"""A field note as a person's note: kind ``note`` never suppresses a card; memory shows it on the cards
of what it is about."""
_SUPERSEDE = f"""
UNWIND $notes AS n
MATCH (fb:{Label.FEEDBACK} {{id: n.id}})
MATCH (old:{Label.FEEDBACK} {{source_command: n.source}})
WHERE old.id <> fb.id AND old.closed_at IS NULL AND old.by_role = fb.by_role
  AND old.recorded_at <= fb.recorded_at
SET old.closed_at = fb.recorded_at, old.closed_reason = 'superseded', old.closed_by = fb.id
MERGE (fb)-[:{Rel.SUPERSEDES}]->(old)
RETURN fb.id AS note, old.id AS superseded
ORDER BY note, superseded
"""
"""An edited note closes its earlier version from the same file, written by the same role."""
_KNOWN = f"MATCH (x:{Label.ADDRESSABLE}) WHERE x.id IN $ids RETURN x.id AS id"


@dataclass
class ImportReport:
    building: str
    store: Path
    new: list[FieldNote] = field(default_factory=list[FieldNote])
    unchanged: list[FieldNote] = field(default_factory=list[FieldNote])
    superseded: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    """(new note id, the earlier version it closed)."""
    refused: list[Refused] = field(default_factory=list[Refused])


def _refuse_committed(store: Path) -> None:
    stores = (repo_root() / "stores").resolve()
    target = store.resolve()
    if target.is_relative_to(stores) and not target.is_relative_to(stores / "work"):
        msg = f"{store} is a committed store and is never written; import into a copy of it"
        raise NotebookError(msg)


def import_field_notes(found: VaultNotes, store: Path, *, recorded_at: dt.datetime) -> ImportReport:
    """Write ``found``'s notes into ``store`` in one transaction (a copy, never a committed bundle)."""
    _refuse_committed(store)
    if not store.exists():
        msg = f"{store} does not exist; copy a store first (cp stores/<id>.rl <copy>.rl)"
        raise NotebookError(msg)
    report = ImportReport(found.building, store, refused=list(found.refused))
    db = relate.connect(str(store))
    try:
        if not _rows(db, f"MATCH (b:{Label.BUILDING} {{id: $id}}) RETURN b.id AS id", id=found.building):
            msg = f"{store} holds no building {found.building}; import the vault into that building's store"
            raise NotebookError(msg)
        wanted = [n.about for n in found.notes] + [n.id for n in found.notes]
        known = {r["id"] for r in _rows(db, _KNOWN, ids=wanted)}
        notes = []
        for note in found.notes:
            if note.about not in known:
                report.refused.append(
                    Refused(note.source, f"is about {note.about}, which the store does not hold")
                )
            else:
                (report.unchanged if note.id in known else report.new).append(note)
                notes.append(note.row())
        catalog = Catalog.load(repo_root() / "queries")
        with transaction(db):
            db.execute(_WRITE, {"notes": notes, "recorded_at": recorded_at.isoformat()}).consume()
            closed = _rows(db, _SUPERSEDE, notes=notes)
            # Each note is recorded in the ledger as the app's notes are: the event links the note FROM
            # it and closes the version it supersedes, so a note's provenance is one hop from it. A
            # note imported again is the same event, and the ledger returns it unchanged.
            for row in notes:
                append(db, catalog, "feedback_added", row["id"], at=recorded_at, payload=row)
        report.superseded = [(r["note"], r["superseded"]) for r in closed]
    finally:
        db.close()
    return report


# --------------------------------------------------------------------------- commands

console = Console()


def notebook_command(
    site: Annotated[str, typer.Argument(help="A store id (qa-doh-campus, qa-doh-hotel) or a store path.")],
    out: Annotated[Path, typer.Option("--out", help="Folder to write one vault per building into.")],
    building: Annotated[
        list[str] | None, typer.Option("--building", help="Only this building's vault (repeatable).")
    ] = None,
    replace: Annotated[
        bool, typer.Option(help="Write over an existing vault; the field notes in it are lost.")
    ] = False,
) -> None:
    """Write a field notebook per building: an Obsidian vault, by Relate's Markdown codec."""
    try:
        store = resolve_store(site)
        reports = export_store(store, out, buildings=building or (), replace=replace)
    except (NotebookError, relate.Error) as err:
        console.print(f"[red]notebook:[/] {err}")
        raise typer.Exit(1) from None
    for r in reports:
        counts = ", ".join(f"{label} {n}" for label, n in sorted(r.notes.items()))
        console.print(
            f"[green]{r.building}[/] {r.path}: {sum(r.notes.values())} notes ({counts}), {r.links} links, "
            f"{r.open_findings} open findings"
        )
    console.print("Open a folder as a vault in Obsidian and start at Start.md.")


def import_command(
    vault: Annotated[Path, typer.Argument(help="A vault written by `barid notebook`.")],
    into: Annotated[
        Path, typer.Option("--into", help="The store to write: a copy, never a committed bundle.")
    ],
    at: Annotated[str | None, typer.Option(help="When the notes are recorded (default: now).")] = None,
) -> None:
    """Read technicians' notes back from a field notebook into a store, as notes on what they are about."""
    try:
        found = read_field_notes(vault)
        recorded = _instant(at, ZoneInfo("UTC")) if at else dt.datetime.now(dt.UTC).replace(microsecond=0)
        if recorded is None:
            console.print(f"[red]notebook-import:[/] --at {at!r} is not a date and time")
            raise typer.Exit(2)
        report = import_field_notes(found, into, recorded_at=recorded)
    except (NotebookError, relate.Error) as err:
        console.print(f"[red]notebook-import:[/] {err}")
        raise typer.Exit(1) from None
    console.print(
        f"[green]{report.building}[/] into {report.store}: {len(report.new)} new, {len(report.unchanged)} "
        f"unchanged, {len(report.superseded)} superseding an earlier version, {len(report.refused)} refused"
    )
    for note in report.new:
        console.print(
            f"  {note.id}  {note.source} -> {note.about_label} {note.about} ({note.scope}), "
            f"by the {note.role}, from {note.valid_from.isoformat()}, review {note.review_at.isoformat()}"
        )
    for new, old in report.superseded:
        console.print(f"  {new} supersedes {old}")
    for refused in report.refused:
        console.print(f"  [yellow]refused[/] {refused.source}: {refused.reason}")
