"""Group findings by cause, so that one inbox card stands for one cause.

A hotel's guest-room findings (:func:`group_room_findings`) group by rule, episode and what the
rooms share; a campus's carded findings (:func:`group_by_cause`) group by place, diagnosis and
episode, and zones by the air unit that serves them.

A guest-room rule judges each room on its own, so one fault upstream (a setting pushed to a
floor, a fresh-air unit that stops drying the air) shows as dozens of room findings. A night
manager acts on causes, not rooms, so the findings are grouped in three steps:

1. **By rule.** Each rule names one kind of fault.
2. **By episode.** Findings of the rule whose spans come within ``case_gap_hours`` of each
   other (a week, the gap that joins one unit's episodes into one fault case) belong to one
   episode; a quieter week starts another.
3. **By what the rooms share.** ``fdd_shared_cause`` walks from each room to what holds or
   serves it (floor, building, fresh-air unit, chilled-water riser) and counts, for each, how
   many of the rooms it holds that the rule judges show the fault. A thing *explains* its rooms
   when at least two of them show it and they are a strict majority of its judged rooms. Which
   kinds may explain a rule follows from what the rule diagnoses (:data:`SHARED_KINDS`). The
   widest kind that explains any rooms goes first; its rooms form one group per thing (per run
   of adjacent floors), and the rest are asked again. Rooms nothing explains form one group per
   episode of their own, about the rooms themselves.

A campus rule judges a zone or a unit, and one cause can trip two rules on the same place over
the same weeks (a zone cooled while no class is booked is also too cold). Its findings group in
three steps too:

1. **By diagnosis.** Rules that point to the same diagnosis can be symptoms of one cause; rules
   that point to different ones are not merged.
2. **By episode**, as above.
3. **By the unit that serves the zones.** ``fdd_shared_cause`` also walks from a zone to the air
   unit that feeds its terminal box; a unit *explains* its zones by the same majority as above,
   counted over the zones any of the episode's rules judges, and its zones' findings become one
   group about the unit (:data:`UPSTREAM_KINDS`). Every other finding groups with the findings
   on its own place in the same episode: the symptoms of one cause on one place.

Every finding ends in exactly one group. No threshold here is fitted to the planted faults:
the episode gap is the fault engine's own and the majority is a majority.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import relate

from barid.catalog import Catalog, CatalogError
from barid.fdd.config import FddConfig
from barid.fdd.spec import Diagnosis
from barid.schema import Label
from barid.store import run

__all__ = [
    "CONTROL_KINDS",
    "MAX_FINDINGS",
    "SHARED_KINDS",
    "UPSTREAM_KINDS",
    "CauseGroup",
    "FindingGroup",
    "RoomFinding",
    "Shared",
    "Symptom",
    "episodes",
    "group_by_cause",
    "group_room_findings",
]

CONTROL_KINDS: tuple[str, ...] = (Label.BUILDING, Label.FLOOR)
"""A control setting (a setback, an interlock) is set for the whole hotel or floor by floor."""

SHARED_KINDS: Mapping[str, tuple[str, ...]] = {
    Diagnosis.SETBACK: CONTROL_KINDS,
    Diagnosis.INTERLOCK: CONTROL_KINDS,
    Diagnosis.HUMIDITY: (Label.MAU, Label.COLLECTION, Label.FLOOR),
    Diagnosis.COMFORT: (Label.MAU, Label.COLLECTION, Label.FLOOR),
}
"""What may explain a rule's rooms, widest first, by the rule's diagnosis.

Air and chilled water reach a room through its fresh-air unit and its riser, so a humidity or
comfort fault may be theirs; a fresh-air unit cannot hold a set point down or keep a fan coil
open with the door open, so a control fault is the building's or its floors'. A diagnosis not
listed takes :data:`CONTROL_KINDS`.
"""

UPSTREAM_KINDS: tuple[str, ...] = (Label.AHU,)
"""What may explain a campus's zone findings: the air unit that feeds the zones' terminal boxes.

A zone's air comes from one unit, so when most of the zones it serves show the same fault in
the same weeks, the unit (its schedule, its supply air) is the likely cause, not each zone.
"""

MAX_FINDINGS = 5_000
"""More guest-room findings than this to group at once means a detector misfired; grouping stops."""

_EN_DASH = "\N{EN DASH}"


class _Spanned(Protocol):
    """A finding as :func:`episodes` needs it: an id and the span it was seen over."""

    @property
    def id(self) -> str: ...
    @property
    def first_seen(self) -> dt.datetime: ...
    @property
    def last_seen(self) -> dt.datetime: ...


@dataclass(frozen=True, slots=True)
class RoomFinding:
    """One finding on a guest room, as ``fdd_room_findings`` returns it."""

    id: str
    rule: str
    diagnosis: str | None
    status: str
    first_seen: dt.datetime
    last_seen: dt.datetime
    zone: str
    room: str
    floor: str
    level: int


@dataclass(frozen=True, slots=True)
class Shared:
    """What a group's rooms share that explains them: one thing, or a run of adjacent floors."""

    kind: str
    ids: tuple[str, ...]
    name: str
    alarmed: int
    """Rooms of the group it holds when it was chosen."""
    judged: int
    """Rooms it holds that the rule judges."""


@dataclass(frozen=True, slots=True)
class FindingGroup:
    """Findings of one rule in one episode with one cause: what one inbox card stands for."""

    rule: str
    findings: tuple[RoomFinding, ...]
    """Ordered by when each began, then by id."""
    shared: Shared | None = None
    """None when the rooms share nothing that explains them."""

    @property
    def first(self) -> RoomFinding:
        """The finding that opened the group; it stays first while the episode grows."""
        return self.findings[0]

    @property
    def lead(self) -> RoomFinding:
        """The finding seen last: open whenever the group is."""
        return max(self.findings, key=lambda f: (f.last_seen, f.first_seen, f.id))

    @property
    def is_open(self) -> bool:
        return any(f.status == "open" for f in self.findings)

    def rooms(self, *, open_only: bool = False) -> list[RoomFinding]:
        """One finding per room (its latest), by floor and zone."""
        latest: dict[str, RoomFinding] = {}
        for f in self.findings:
            if open_only and f.status != "open":
                continue
            if f.zone not in latest or f.last_seen > latest[f.zone].last_seen:
                latest[f.zone] = f
        return sorted(latest.values(), key=lambda f: (f.level, f.zone))

    @property
    def floors(self) -> list[str]:
        """The floors of its rooms, lowest first."""
        return list(dict.fromkeys(f.floor for f in self.rooms()))


def _instant(text: object) -> dt.datetime:
    """A Relate zoned date-time as text (``...+03:00[Asia/Qatar]``) as an aware datetime."""
    return dt.datetime.fromisoformat(str(text).split("[", 1)[0])


def _finding(row: Mapping[str, Any]) -> RoomFinding:
    return RoomFinding(
        id=str(row["id"]),
        rule=str(row["rule"]),
        diagnosis=None if row["diagnosis"] is None else str(row["diagnosis"]),
        status=str(row["status"]),
        first_seen=_instant(row["first_seen"]),
        last_seen=_instant(row["last_seen"]),
        zone=str(row["zone"]),
        room=str(row["room"]),
        floor=str(row["floor"]),
        level=int(row["level"]),
    )


def episodes[T: _Spanned](findings: Iterable[T], gap: dt.timedelta) -> list[tuple[T, ...]]:
    """Findings split where none of them was seen for longer than ``gap``, each part in order."""
    parts: list[list[T]] = []
    end: dt.datetime | None = None
    for f in sorted(findings, key=lambda f: (f.first_seen, f.id)):
        if end is None or f.first_seen - end > gap:
            parts.append([])
            end = f.last_seen
        parts[-1].append(f)
        end = max(end, f.last_seen)
    return [tuple(part) for part in parts]


@dataclass(frozen=True, slots=True)
class _Thing:
    id: str
    kind: str
    name: str | None
    level: int | None
    alarmed: int
    judged: int
    zones: frozenset[str]

    @property
    def explains(self) -> bool:
        return self.alarmed >= 2 and 2 * self.alarmed > self.judged


def _thing(row: Mapping[str, Any]) -> _Thing:
    return _Thing(
        id=str(row["id"]),
        kind=str(row["kind"]),
        name=None if row["name"] is None else str(row["name"]),
        level=None if row["level"] is None else int(row["level"]),
        alarmed=int(row["alarmed"]),
        judged=int(row["judged"]),
        zones=frozenset(str(z) for z in row["zones"]),
    )


def _clusters(things: Sequence[_Thing]) -> list[list[_Thing]]:
    """Floors in runs of adjacent levels; any other thing on its own."""
    if not things or things[0].kind != Label.FLOOR:
        return [[t] for t in sorted(things, key=lambda t: t.id)]
    runs: list[list[_Thing]] = []
    for floor in sorted(things, key=lambda t: (t.level or 0, t.id)):
        if runs and floor.level is not None and runs[-1][-1].level == floor.level - 1:
            runs[-1].append(floor)
        else:
            runs.append([floor])
    return runs


def _shared(cluster: Sequence[_Thing]) -> Shared:
    head = cluster[0]
    if head.kind == Label.FLOOR:
        levels = [t.level for t in cluster]
        name = f"Level {levels[0]}" if len(levels) == 1 else f"Levels {levels[0]}{_EN_DASH}{levels[-1]}"
    else:
        name = head.name or head.id
    return Shared(
        kind=head.kind,
        ids=tuple(t.id for t in cluster),
        name=name,
        alarmed=sum(t.alarmed for t in cluster),
        judged=sum(t.judged for t in cluster),
    )


def _explain(
    db: relate.Connection,
    catalog: Catalog,
    episode: Sequence[RoomFinding],
    *,
    kinds: Sequence[str],
    scope: list[str] | None,
    gap: dt.timedelta,
) -> list[FindingGroup]:
    """One episode's groups: the rooms each explaining thing holds, then the rest by episode."""
    rule = episode[0].rule
    query = catalog.get("fdd_shared_cause")
    groups: list[FindingGroup] = []
    rest = list(episode)
    while len({f.zone for f in rest}) > 1:
        rows = run(db, query, {"findings": [f.id for f in rest], "scope": scope, "limit": 1000})
        things = [t for t in map(_thing, rows) if t.kind in kinds and t.explains]
        if not things:
            break
        widest = min(kinds.index(t.kind) for t in things)
        for cluster in _clusters([t for t in things if kinds.index(t.kind) == widest]):
            zones = frozenset().union(*(t.zones for t in cluster))
            taken = tuple(f for f in rest if f.zone in zones)
            if taken:
                groups.append(FindingGroup(rule, taken, _shared(cluster)))
                rest = [f for f in rest if f.zone not in zones]
    groups += [FindingGroup(rule, part) for part in episodes(rest, gap)]
    return groups


def _judged(db: relate.Connection, catalog: Catalog, rule: str) -> list[str] | None:
    """The zones a rule judges, from its binding query; None (every guest room) without one."""
    try:
        binding = catalog.get(rule)
    except CatalogError:
        return None
    rows = db.execute(binding.statement, {"equipment": None}).fetchall()
    return sorted(str(r["equipment"]) for r in rows)


def group_room_findings(
    db: relate.Connection, catalog: Catalog, *, gap: dt.timedelta | None = None
) -> list[FindingGroup]:
    """Every finding on a guest room, in groups by rule, episode and shared cause.

    Groups come by rule, then in the order their episodes began.
    """
    gap = gap if gap is not None else dt.timedelta(hours=FddConfig().case_gap_hours)
    rows = run(db, catalog.get("fdd_room_findings"), {"card": None, "limit": MAX_FINDINGS + 1})
    if len(rows) > MAX_FINDINGS:
        msg = f"more than {MAX_FINDINGS} guest-room findings to group; check the detectors first"
        raise RuntimeError(msg)
    by_rule: dict[str, list[RoomFinding]] = {}
    for f in map(_finding, rows):
        by_rule.setdefault(f.rule, []).append(f)
    groups: list[FindingGroup] = []
    for rule, findings in sorted(by_rule.items()):
        kinds = SHARED_KINDS.get(findings[0].diagnosis or "", CONTROL_KINDS)
        scope = _judged(db, catalog, rule)
        for episode in episodes(findings, gap):
            groups += sorted(
                _explain(db, catalog, episode, kinds=kinds, scope=scope, gap=gap),
                key=lambda g: (g.first.first_seen, g.first.id),
            )
    return groups


# --- A campus: one group per place and episode, or per unit that serves the zones ---------------


@dataclass(frozen=True, slots=True)
class Symptom:
    """A carded finding on a campus, as :func:`group_by_cause` groups it."""

    id: str
    rule: str
    diagnosis: str | None
    status: str
    safety_floor: bool
    first_seen: dt.datetime
    last_seen: dt.datetime
    on: str
    """The zone or unit the finding is on."""
    zone: bool
    """``on`` is a zone, which the air unit serving it may explain."""


@dataclass(frozen=True, slots=True)
class CauseGroup:
    """Findings that are symptoms of one cause: on one place, or on the zones one unit serves."""

    findings: tuple[Symptom, ...]
    """Ordered by when each began, then by id."""
    unit: Shared | None = None
    """The air unit that explains the zones; None when the group is about one place."""

    @property
    def first(self) -> Symptom:
        """The finding that opened the group; it stays first while the episode grows."""
        return self.findings[0]

    @property
    def lead(self) -> Symptom:
        """The finding the card is raised for: open whenever the group is, a safety floor first.

        While the group is open an open safety-floor finding leads, so a note may lower the card
        but never hide the symptom that guards comfort; an ended group's lead is the finding seen last.
        """
        return max(
            self.findings,
            key=lambda f: (
                f.status == "open",
                f.status == "open" and f.safety_floor,
                f.last_seen,
                f.first_seen,
                f.id,
            ),
        )

    @property
    def is_open(self) -> bool:
        return any(f.status == "open" for f in self.findings)

    @property
    def places(self) -> list[str]:
        """The places of its findings, in the order they first showed a symptom."""
        return list(dict.fromkeys(f.on for f in self.findings))


def group_by_cause(
    db: relate.Connection,
    catalog: Catalog,
    symptoms: Iterable[Symptom],
    *,
    gap: dt.timedelta | None = None,
) -> list[CauseGroup]:
    """Carded findings grouped by diagnosis and episode, then by unit or place; in the order they began."""
    gap = gap if gap is not None else dt.timedelta(hours=FddConfig().case_gap_hours)
    by_diagnosis: dict[str, list[Symptom]] = {}
    for symptom in symptoms:
        by_diagnosis.setdefault(symptom.diagnosis or symptom.rule, []).append(symptom)
    scopes: dict[str, list[str] | None] = {}
    groups: list[CauseGroup] = []
    for _, found in sorted(by_diagnosis.items()):
        for episode in episodes(found, gap):
            by_unit, rest = _by_unit(db, catalog, episode, scopes)
            groups += by_unit
            by_place: dict[str, list[Symptom]] = {}
            for f in rest:
                by_place.setdefault(f.on, []).append(f)
            groups += [CauseGroup(part) for place in by_place.values() for part in episodes(place, gap)]
    return sorted(groups, key=lambda g: (g.first.first_seen, g.first.id))


def _by_unit(
    db: relate.Connection,
    catalog: Catalog,
    episode: Sequence[Symptom],
    scopes: dict[str, list[str] | None],
) -> tuple[list[CauseGroup], list[Symptom]]:
    """One group per unit that explains the episode's zones, and the findings no unit explains.

    A unit's judged zones are those any of the episode's zone rules judges (``scopes`` caches
    each rule's); a rule without a binding to say which leaves the zones to their places.
    """
    zones = [f for f in episode if f.zone]
    if len({f.on for f in zones}) < 2:
        return [], list(episode)
    for rule in dict.fromkeys(f.rule for f in zones):
        if rule not in scopes:
            scopes[rule] = _judged(db, catalog, rule)
    judged = [scopes[rule] for rule in dict.fromkeys(f.rule for f in zones)]
    if any(scope is None for scope in judged):
        return [], list(episode)
    scope = sorted({zone for found in judged for zone in found or ()})
    params = {"findings": [f.id for f in zones], "scope": scope, "limit": 1000}
    units = [t for t in map(_thing, run(db, catalog.get("fdd_shared_cause"), params)) if t.explains]
    groups: list[CauseGroup] = []
    rest = list(episode)
    for unit in sorted((t for t in units if t.kind in UPSTREAM_KINDS), key=lambda t: t.id):
        taken = tuple(f for f in rest if f.zone and f.on in unit.zones)
        if taken:
            groups.append(CauseGroup(taken, _shared([unit])))
            rest = [f for f in rest if f not in taken]
    return groups, rest
