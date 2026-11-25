"""Point roles: which Brick points each AHU rule accepts, and where a rule cannot run.

A rule binds roles, not point names, so whether it is portable to a building is the question
of which roles that building's Brick model resolves. This table states, per AHU role, the
Brick classes and equipment parts the binding queries in ``queries/rules`` accept, plus the
few extensions Brick's own semantics justify beyond the classes the rules were written for:

* A ``Discharge_Fan`` part is a ``Supply_Fan``: it is its subclass in Brick.
* A plain ``Fan`` part is the supply fan when its own air path (``brick:feeds``) reaches a
  terminal unit or a zone, which a return or exhaust fan's does not. Two plain fans with no
  air path stay unresolved.
* A valve command or position on a ``Chilled_Water_Valve`` or ``Cooling_Valve`` part belongs
  to the cooling coil, because Brick lets a model give the coil's valve a part of its own.
  Heating valves work the same way.
* ``Cooling_Command`` is the cooling control signal APAR's rules read (u_cc). Brick defines
  it as "controls the amount of cooling to be delivered (typically as a proportion of total
  cooling output)". The rules that use that signal accept it when no valve command exists.
  The two valve-feedback rules do not, because they compare a valve's command with that
  valve's position.

Nothing else is stretched. A static-pressure or airflow sensor is not a fan status, and a
zone temperature on a VAV is not a zone. Where a rule cannot run, :func:`rule_evaluability`
says which role is missing, as "not evaluable: no <point> point". The binding queries
implement this table, and ``tests/fdd/test_roles.py`` runs every AHU query against it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import relate

from barid.fdd.rules import REGISTRY, RuleSpec
from barid.schema import Label, Rel

__all__ = [
    "AHU_ROLES",
    "PART_ROLES",
    "SIGNAL_RULES",
    "PointRole",
    "evaluability_markdown",
    "evaluable_ahus",
    "not_evaluable",
    "rule_evaluability",
    "unbound_reasons",
]


@dataclass(frozen=True, slots=True)
class PointRole:
    point: str
    """What the point is, as a reason reads it ("no <point> point")."""
    classes: tuple[str, ...]
    parts: tuple[str, ...] | None = None
    """Part roles the point may sit on (``""`` is the equipment itself); None means anywhere."""
    signal_classes: tuple[str, ...] = ()
    """Classes accepted, after ``classes``, by the rules that read the role as a control signal."""


_FAN_STATUS = ("Fan_On_Off_Status", "Fan_Status", "On_Off_Status", "Run_Status")
_VALVE_COMMAND = ("Valve_Position_Command", "Valve_Command")
_COOLING_COIL = ("", "Chilled_Water_Coil", "Cooling_Coil")

AHU_ROLES: Mapping[str, PointRole] = {
    "sat": PointRole(
        "supply-air temperature", ("Supply_Air_Temperature_Sensor", "Discharge_Air_Temperature_Sensor")
    ),
    "sat_sp": PointRole(
        "supply-air temperature setpoint",
        ("Supply_Air_Temperature_Setpoint", "Discharge_Air_Temperature_Setpoint"),
    ),
    "mat": PointRole("mixed-air temperature", ("Mixed_Air_Temperature_Sensor",)),
    "rat": PointRole("return-air temperature", ("Return_Air_Temperature_Sensor",)),
    "oat": PointRole("outside-air temperature", ("Outside_Air_Temperature_Sensor",)),
    "ccv_cmd": PointRole("valve command", _VALVE_COMMAND, _COOLING_COIL, ("Cooling_Command",)),
    "ccv_pos": PointRole("valve position", ("Valve_Position_Sensor",), _COOLING_COIL),
    "hcv_cmd": PointRole("heating valve command", _VALVE_COMMAND, ("Hot_Water_Coil", "Heating_Coil")),
    "fan": PointRole("supply-fan status", _FAN_STATUS, ("", "Supply_Fan")),
    "occ": PointRole("occupancy status", ("Occupancy_Status",)),
    "oad_cmd": PointRole("outside-air damper command", ("Damper_Position_Command",), ("", "Outside_Damper")),
    "oad_pos": PointRole("outside-air damper position", ("Damper_Position_Sensor",), ("", "Outside_Damper")),
}
"""Every role an AHU rule binds, with the classes and parts its binding queries accept."""

PART_ROLES: Mapping[str, str] = {
    "Discharge_Fan": "Supply_Fan",
    "Chilled_Water_Valve": "Cooling_Coil",
    "Cooling_Valve": "Cooling_Coil",
    "Hot_Water_Valve": "Heating_Coil",
    "Heating_Valve": "Heating_Coil",
}
"""Part classes that Brick's semantics place in a role's part: a subclass, or the coil's own valve."""

SIGNAL_RULES = frozenset(
    {
        "ahu_sat_high_cooling_saturated",
        "ahu_sat_below_mat_valve_closed",
        "ahu_sat_above_mat_coil_off",
        "ahu_oa_fraction_off_minimum",
        "ahu_mat_not_oat_full_economizer",
        "ahu_mat_outside_oa_ra_range",
        "ahu_cooling_on_weekend",
        "ahu_cooling_ramadan_offhours",
    }
)
"""Rules that read ``ccv_cmd`` as the cooling control signal (APAR's u_cc), not as a valve's command."""

_AIR_PATH = f"""EXISTS {{
      MATCH (f:`{Label.EQUIPMENT}` {{id: p.part}}) (()-[:`{Rel.SUPPLIES}`|`{Rel.SERVES}`]->()){{1,3}} (t)
      WHERE t:`{Label.VAV}` OR t:`{Label.FCU}` OR t:`{Label.ZONE}` OR t:`{Label.ROOM}`
    }}"""

_AHU_POINTS = f"""
MATCH (a:`{Label.AHU}`)
RETURN a.id AS ahu, COLLECT {{
  MATCH (p:`{Label.POINT}`)-[:`{Rel.POINT_OF}`]->(a)
  RETURN p {{.brick_class, part: coalesce(p.part_class, ''),
             air_path: p.part_class = 'Fan' AND {_AIR_PATH}}}
}} AS points
ORDER BY ahu
LIMIT 100000
"""

Point = Mapping[str, Any]
_STRICT, _PARTS, _SIGNAL = "strict", "Brick part semantics", "Cooling_Command as the cooling signal"


def _part(point: Point, *, extended: bool) -> str:
    part = str(point["part"] or "")
    if not extended:
        return part
    if part == "Fan" and point.get("air_path"):
        return "Supply_Fan"
    return PART_ROLES.get(part, part)


def _matches(role: PointRole, classes: Sequence[str], points: Iterable[Point], *, extended: bool) -> bool:
    return any(
        p["brick_class"] in classes and (role.parts is None or _part(p, extended=extended) in role.parts)
        for p in points
    )


def _resolution(name: str, rule: RuleSpec, points: Sequence[Point]) -> str | None:
    """How a role resolves on one AHU for one rule: strictly, by an extension, or not at all."""
    role = AHU_ROLES[name]
    if _matches(role, role.classes, points, extended=False):
        return _STRICT
    if _matches(role, role.classes, points, extended=True):
        return _PARTS
    if rule.id in SIGNAL_RULES and _matches(role, role.signal_classes, points, extended=True):
        return _SIGNAL
    return None


def not_evaluable(rule: RuleSpec, missing: str) -> str:
    """The reason a rule cannot run, from the first role it lacks."""
    role = AHU_ROLES[missing]
    point = (
        f"{role.point} or cooling command" if rule.id in SIGNAL_RULES and role.signal_classes else role.point
    )
    return f"not evaluable: no {point} point"


def _ahu_rules() -> tuple[RuleSpec, ...]:
    return tuple(r for r in REGISTRY if r.equipment is Label.AHU)


def _ahu_points(db: relate.Connection) -> Iterator[tuple[str, list[Point]]]:
    for row in db.execute(_AHU_POINTS).fetchall():
        yield str(row["ahu"]), list(row["points"])


def _judge(points: Sequence[Point], rule: RuleSpec) -> dict[str, str | None]:
    """How each of a rule's required roles resolves on one AHU's points."""
    return {name: _resolution(name, rule, points) for name in rule.required}


def evaluable_ahus(db: relate.Connection) -> dict[str, set[str]]:
    """Per AHU rule, the AHUs on which every required role resolves (extensions included)."""
    out: dict[str, set[str]] = {rule.id: set() for rule in _ahu_rules()}
    for ahu, points in _ahu_points(db):
        for rule in _ahu_rules():
            if all(how is not None for how in _judge(points, rule).values()):
                out[rule.id].add(ahu)
    return out


def _unresolved_fans(points: Sequence[Point]) -> bool:
    """The AHU's fan statuses all sit on plain ``Fan`` parts whose air path says nothing."""
    fan = AHU_ROLES["fan"]
    on_parts = [p for p in points if p["brick_class"] in fan.classes]
    return bool(on_parts) and all(p["part"] == "Fan" and not p.get("air_path") for p in on_parts)


def _signal_only(points: Sequence[Point]) -> bool:
    """The AHU has a Cooling_Command but no cooling valve command."""
    role = AHU_ROLES["ccv_cmd"]
    return _matches(role, role.signal_classes, points, extended=True) and not _matches(
        role, role.classes, points, extended=True
    )


def rule_evaluability(db: relate.Connection) -> dict[str, int]:
    """Per AHU rule, on how many of the store's AHUs every required role resolves.

    Flat counts, so models can be summed: ``ahus``; ``<rule>:before`` (the classes the rules
    were written for) and ``<rule>:after`` (with the extensions above); ``<rule>:via:<how>``
    for AHUs an extension made evaluable; ``<rule>:missing:<role>``, AHUs that lack the role
    where the rule cannot run; ``fans_on_plain_parts`` and ``cooling_command_only``, the two
    gaps the extensions address only in part.
    """
    counts: Counter[str] = Counter()
    for _, points in _ahu_points(db):
        counts["ahus"] += 1
        counts["fans_on_plain_parts"] += _unresolved_fans(points)
        counts["cooling_command_only"] += _signal_only(points)
        for rule in _ahu_rules():
            found = _judge(points, rule)
            missing = [name for name, how in found.items() if how is None]
            counts[f"{rule.id}:before"] += all(how == _STRICT for how in found.values())
            counts.update(f"{rule.id}:missing:{name}" for name in missing)
            if missing:
                continue
            counts[f"{rule.id}:after"] += 1
            counts.update(
                f"{rule.id}:via:{how}"
                for how in sorted({h for h in found.values() if h is not None and h != _STRICT})
            )
    return dict(counts)


def unbound_reasons(db: relate.Connection, rule_ids: Iterable[str]) -> dict[str, str]:
    """Why each unbound AHU rule cannot run on this store: the role the most AHUs lack."""
    counts = rule_evaluability(db)
    reasons: dict[str, str] = {}
    for rule in _ahu_rules():
        if rule.id not in set(rule_ids):
            continue
        missing = Counter(
            {k.rsplit(":", 1)[1]: n for k, n in counts.items() if k.startswith(f"{rule.id}:missing:")}
        )
        if missing:
            role, ahus = missing.most_common(1)[0]
            reasons[rule.id] = f"{not_evaluable(rule, role)} on {ahus} of {counts.get('ahus', 0)} AHUs"
    return reasons


def _cell(counts: Mapping[str, int], rule: RuleSpec) -> str:
    before, after = counts.get(f"{rule.id}:before", 0), counts.get(f"{rule.id}:after", 0)
    return f"{before} → {after}" if before != after else str(after)


def _reasons(counts: Mapping[str, int], rule: RuleSpec) -> str:
    missing = Counter(
        {k.rsplit(":", 1)[1]: n for k, n in counts.items() if k.startswith(f"{rule.id}:missing:")}
    )
    parts = [f"{not_evaluable(rule, role)} ({n})" for role, n in missing.most_common(2)]
    via = [
        f"{k.rsplit(':', 1)[1]} ({n})" for k, n in sorted(counts.items()) if k.startswith(f"{rule.id}:via:")
    ]
    if via:
        parts.append("evaluable via " + ", ".join(via))
    return "; ".join(parts) or "-"


def _ahus(n: int) -> str:
    return f"{n} AHU" if n == 1 else f"{n} AHUs"


def _by_source(sources: Mapping[str, Mapping[str, int]], key: str) -> str:
    return ", ".join(f"{_ahus(counts.get(key, 0))} in {name}" for name, counts in sources.items())


def evaluability_markdown(sources: Mapping[str, Mapping[str, int]]) -> list[str]:
    """The "rule evaluability" section: per dataset and AHU rule, AHUs the rule can run on."""
    keys = list(sources)
    header = " | ".join(f"{k} ({_ahus(sources[k].get('ahus', 0))})" for k in keys)
    lines = [
        "## Rule evaluability",
        "",
        "AHUs on which every point role an AHU rule requires resolves, before → after the role "
        "extensions that Brick's semantics justify (`barid.fdd.roles`): a `Discharge_Fan` is a "
        "`Supply_Fan`; a plain `Fan` part is the supply fan when its air path reaches a terminal unit "
        "or zone; a valve on a `Chilled_Water_Valve` or `Cooling_Valve` part is the cooling coil's; "
        "and `Cooling_Command` is the cooling control signal for the rules that read one (not for the "
        "two valve-feedback rules, which compare a valve's command with its position). Counts come "
        "from points alone: a store adds the context a rule also needs (time zone, calendar, "
        "setpoints) and time-series ids where the model lacks them. The zone rules are not counted: "
        "they bind zones, and where a model puts zone temperatures on VAVs with no zone (the rows "
        "above), treating the VAV as its zone would invent an entity the model does not declare.",
        "",
        f"| Rule | {header} |",
        "|---|" + "---|" * len(keys),
    ]
    rules = _ahu_rules()
    lines += [f"| `{r.id}` | " + " | ".join(_cell(sources[k], r) for k in keys) + " |" for r in rules]
    lines += [
        "",
        f"Plain `Fan` parts with no air path hold the only fan statuses on "
        f"{_by_source(sources, 'fans_on_plain_parts')}: Brick cannot tell which of them supplies air. "
        f"A `Cooling_Command` but no valve command: {_by_source(sources, 'cooling_command_only')}.",
        "",
        "Why a rule cannot run (AHUs lacking each point, the two most common), and what made it evaluable:",
        "",
    ]
    for key in keys:
        lines += [f"**{key}**", "", "| Rule | Reason |", "|---|---|"]
        lines += [f"| `{r.id}` | {_reasons(sources[key], r)} |" for r in rules]
        lines.append("")
    return lines
