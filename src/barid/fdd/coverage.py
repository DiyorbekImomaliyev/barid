"""How much of real Brick models the mapper understands, and what Barid's rules could use.

Every model is parsed, mapped, written into an in-memory Barid store under the graph type,
and queried with the store checks from ``queries/checks``. The report counts, per source,
how many entities resolve to a known Brick or REC class (and in which releases), how many
land on a specific Barid label, how many Brick relationships become typed hops, how many
points carry a time-series id, and how many AHUs and zones expose each *point role* the
fault rules bind (supply-air temperature, its setpoint, cooling-valve command, ...).

Point roles rather than whole-rule bindings: every rule also needs context a Brick model
does not carry (site time zone and weekend, timetables, zone setpoints), which Barid adds
when it builds a store. Roles measure what the topology itself supplies.

Mortar declares no licence, so its models are reported only in aggregate: no names, ids,
class lists or per-model rows leave the machine. BTS and LBNL (both CC BY 4.0) are
reported per site.
"""

from __future__ import annotations

import statistics
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import relate

from barid.catalog import Catalog
from barid.fdd.roles import evaluability_markdown, rule_evaluability
from barid.schema import Label, Rel
from barid.store import open_store
from barid.twin.brick import BrickModel, build_graph, map_model, parse
from barid.twin.brick_classes import load_hierarchy

__all__ = ["AHU_ROLES", "SOURCES", "Source", "coverage", "coverage_markdown", "model_report"]

_GENERIC = frozenset({Label.ENTITY, Label.EQUIPMENT, Label.LOCATION, Label.COLLECTION})
_TYPED_HOPS = frozenset(Rel) - {Rel.HAS_PART, Rel.LOCATED_IN, Rel.SUPPLIES}

AHU_ROLES: dict[str, tuple[tuple[str, ...], tuple[str, ...] | None]] = {
    "supply_air_temp": (("Supply_Air_Temperature_Sensor", "Discharge_Air_Temperature_Sensor"), None),
    "supply_air_temp_setpoint": (
        ("Supply_Air_Temperature_Setpoint", "Discharge_Air_Temperature_Setpoint"),
        None,
    ),
    "cooling_valve_command": (
        ("Valve_Position_Command", "Valve_Command"),
        ("", "Chilled_Water_Coil", "Cooling_Coil"),
    ),
    "supply_fan_status": (
        ("Fan_On_Off_Status", "Fan_Status", "On_Off_Status", "Run_Status"),
        ("", "Supply_Fan"),
    ),
    "mixed_air_temp": (("Mixed_Air_Temperature_Sensor",), None),
    "outside_air_temp": (("Outside_Air_Temperature_Sensor",), None),
    "return_air_temp": (("Return_Air_Temperature_Sensor",), None),
    "outside_damper_command": (("Damper_Position_Command",), ("", "Outside_Damper")),
}
"""Point roles of the AHU rules: the Brick classes and part classes the bindings were written
for. The extensions Brick's semantics justify beyond them are :mod:`barid.fdd.roles`, which the
rule-evaluability section reports."""

_CORE = ("supply_air_temp", "supply_air_temp_setpoint", "cooling_valve_command", "supply_fan_status")
"""The four roles the most-used AHU rules all require."""

_ZONE_TEMPS = ("Zone_Air_Temperature_Sensor", "Air_Temperature_Sensor")

_AHU_POINTS = f"""
MATCH (a:{Label.AHU})
RETURN a.id AS ahu, COLLECT {{
  MATCH (p:{Label.POINT})-[:{Rel.POINT_OF}]->(a)
  RETURN p {{.brick_class, part: coalesce(p.part_class, '')}}
}} AS points
LIMIT 100000
"""

_ZONE_TEMP_OWNERS = f"""
MATCH (p:{Label.POINT})-[:{Rel.POINT_OF}]->(owner)
WHERE p.brick_class IN $classes
RETURN labels(owner)[0] AS owner, count(*) AS points
LIMIT 100
"""


@dataclass(frozen=True)
class Source:
    """A family of Brick models and how its results may be published."""

    key: str
    title: str
    licence: str
    per_model: bool
    """Whether per-model rows may be published (false for unlicensed data)."""
    models: Callable[[Path], list[tuple[str, Callable[[], str]]]]


def _mortar(raw: Path) -> list[tuple[str, Callable[[], str]]]:
    graphs = sorted((raw / "D002_mortar" / "graphs").glob("*.ttl"))
    return [(p.stem, p.read_text) for p in graphs]


def _bts(raw: Path) -> list[tuple[str, Callable[[], str]]]:
    sites = sorted((raw / "D003_bts").glob("Site_*.ttl"))
    return [(p.stem, p.read_text) for p in sites]


def _lbnl(raw: Path) -> list[tuple[str, Callable[[], str]]]:
    archive = raw / "D004_lbnl_fdd" / "sdahu" / "LBNL_FDD_Data_Sets_SDAHU_ttl.zip"
    if not archive.is_file():
        return []

    def read() -> str:
        with zipfile.ZipFile(archive) as zf:
            member = next(n for n in zf.namelist() if n.endswith(".ttl"))
            return zf.read(member).decode("utf-8")

    return [("SDAHU", read)]


SOURCES: tuple[Source, ...] = (
    Source("mortar", "Mortar (45 buildings, Brick 1.5)", "none declared: aggregates only", False, _mortar),
    Source("bts", "BTS sites A-C (Brick 1.2.1)", "CC BY 4.0", True, _bts),
    Source("lbnl", "LBNL SDAHU (Brick 1.2)", "CC BY 4.0", True, _lbnl),
)


def _has_role(points: list[dict[str, str]], classes: tuple[str, ...], parts: tuple[str, ...] | None) -> bool:
    return any(p["brick_class"] in classes and (parts is None or p["part"] in parts) for p in points)


def _roles(db: relate.Connection) -> dict[str, int]:
    """How many AHUs expose each rule role, plus where zone temperatures are attached."""
    found: Counter[str] = Counter()
    for row in db.execute(_AHU_POINTS).fetchall():
        points: list[dict[str, str]] = row["points"]
        found["ahus"] += 1
        held = {role for role, (classes, parts) in AHU_ROLES.items() if _has_role(points, classes, parts)}
        found.update(held)
        found["core_roles"] += all(role in held for role in _CORE)
    for row in db.execute(_ZONE_TEMP_OWNERS, {"classes": list(_ZONE_TEMPS)}).fetchall():
        found[f"zone_temp_on:{row['owner']}"] += int(row["points"])
    return dict(found)


def model_report(name: str, text: str, catalog: Catalog) -> dict[str, Any]:
    """Map one model, load it under the graph type, and count checks and point roles."""
    model: BrickModel = map_model(parse(text), name, hierarchy=load_hierarchy())
    db = open_store(":memory:")
    try:
        build_graph(db, model)
        checks = {q.id: len(db.execute(q.statement).fetchall()) for q in catalog.of_kind("checks")}
        roles = _roles(db)
        rules = rule_evaluability(db)
        imported = True
    except Exception as err:  # a model the graph type refuses is a finding, not a crash
        checks, roles, rules, imported = {}, {}, {}, False
        model.counts[f"import_error:{type(err).__name__}"] += 1
    finally:
        db.close()
    counts = model.counts
    labels = {k.removeprefix("label:"): v for k, v in counts.items() if k.startswith("label:")}
    rels = {k.removeprefix("rel:"): v for k, v in counts.items() if k.startswith("rel:")}
    entities = counts["entities"]
    unknown = sum(model.unknown_classes.values())
    return {
        "model": name,
        "imported": imported,
        "entities": entities,
        "known_class": entities - unknown,
        "case_resolved": counts["case_resolved"],
        "unknown_class": unknown,
        "in_release": dict(model.versions_known),
        "labels": labels,
        "specific_label": sum(v for k, v in labels.items() if Label(k) not in _GENERIC),
        "relationships": rels,
        "typed_hops": sum(v for k, v in rels.items() if Rel(k) in _TYPED_HOPS),
        "dangling_relationships": counts["dangling_relationships"],
        "unmapped_predicates": sum(model.unmapped_predicates.values()),
        "points": labels.get(str(Label.POINT), 0),
        "points_with_stream": counts["points_with_stream"],
        "points_with_unit": counts["points_with_unit"],
        "points_lifted_from_parts": counts["points_lifted"],
        "checks": checks,
        "roles": roles,
        "rules": rules,
        "unknown_classes": dict(model.unknown_classes.most_common(10)),
    }


def _pct(part: float, whole: float) -> float:
    return round(100.0 * part / whole, 1) if whole else 0.0


def _sum(rows: Iterable[dict[str, Any]], key: str) -> Counter[str]:
    total: Counter[str] = Counter()
    for row in rows:
        total.update(row[key])
    return total


def _aggregate(source: Source, rows: list[dict[str, Any]]) -> dict[str, Any]:
    def total(key: str) -> int:
        return sum(int(r[key]) for r in rows)

    entities, points, known = total("entities"), total("points"), total("known_class")
    rels = _sum(rows, "relationships")
    roles = _sum(rows, "roles")
    summary: dict[str, Any] = {
        "title": source.title,
        "licence": source.licence,
        "models": len(rows),
        "imported": sum(1 for r in rows if r["imported"]),
        "entities": entities,
        "entities_per_model_median": statistics.median(r["entities"] for r in rows),
        "known_class_pct": _pct(known, entities),
        "case_resolved": total("case_resolved"),
        "unknown_class": total("unknown_class"),
        "in_release_pct": {v: _pct(n, known) for v, n in sorted(_sum(rows, "in_release").items())},
        "labels": dict(sorted(_sum(rows, "labels").items())),
        "specific_label_pct": _pct(total("specific_label"), entities),
        "relationships": dict(sorted(rels.items())),
        "typed_hop_pct": _pct(total("typed_hops"), sum(rels.values())),
        "dangling_relationships": total("dangling_relationships"),
        "unmapped_predicates": total("unmapped_predicates"),
        "points": points,
        "points_with_stream_pct": _pct(total("points_with_stream"), points),
        "points_with_unit_pct": _pct(total("points_with_unit"), points),
        "points_lifted_from_parts": total("points_lifted_from_parts"),
        "ahus": roles["ahus"],
        "ahu_roles_pct": {role: _pct(roles[role], roles["ahus"]) for role in [*AHU_ROLES, "core_roles"]},
        "models_with_core_ahu": sum(1 for r in rows if r["roles"].get("core_roles", 0) > 0),
        "rule_evaluability": dict(sorted(_sum(rows, "rules").items())),
        "zone_temperature_points_on": {
            k.removeprefix("zone_temp_on:"): v
            for k, v in sorted(roles.items())
            if k.startswith("zone_temp_on:")
        },
        "checks": {
            check: {"models_failing": sum(1 for r in rows if r["checks"].get(check, 0) > 0), "rows": n}
            for check, n in sorted(_sum(rows, "checks").items())
        },
    }
    if source.per_model:
        keep = ("model", "imported", "entities", "known_class", "specific_label", "points", "unknown_classes")
        summary["per_model"] = [{k: r[k] for k in keep} for r in rows]
    return summary


def coverage(raw_root: Path, queries_root: Path, sources: Iterable[Source] = SOURCES) -> dict[str, Any]:
    """The coverage payload for every source present under ``raw_root``."""
    catalog = Catalog.load(queries_root)
    hierarchy = load_hierarchy()
    out: dict[str, Any] = {
        "brick_releases": list(hierarchy.releases),
        "classes_in_table": len(hierarchy.parents),
        "sources": {},
    }
    for source in sources:
        models = source.models(raw_root)
        if models:
            rows = [model_report(name, read(), catalog) for name, read in models]
            out["sources"][source.key] = _aggregate(source, rows)
    return out


def _table(keys: list[str], rows: list[tuple[str, list[object]]]) -> list[str]:
    lines = ["| | " + " | ".join(keys) + " |", "|---|" + "---|" * len(keys)]
    lines += [f"| {title} | " + " | ".join(str(c) for c in cells) + " |" for title, cells in rows]
    return lines


def coverage_markdown(payload: dict[str, Any]) -> str:
    """A readable summary of :func:`coverage`."""
    sources: dict[str, dict[str, Any]] = payload["sources"]
    keys = list(sources)

    def each(cell: Callable[[dict[str, Any]], object]) -> list[object]:
        return [cell(sources[k]) for k in keys]

    mapping: list[tuple[str, list[object]]] = [
        ("models imported under the graph type", each(lambda s: f"{s['imported']}/{s['models']}")),
        ("entities", each(lambda s: s["entities"])),
        ("known Brick/REC class", each(lambda s: f"{s['known_class_pct']} %")),
        ("classes resolved by case", each(lambda s: s["case_resolved"])),
        ("specific Barid label", each(lambda s: f"{s['specific_label_pct']} %")),
        ("relationships as typed hops", each(lambda s: f"{s['typed_hop_pct']} %")),
        ("dangling relationships", each(lambda s: s["dangling_relationships"])),
        ("points", each(lambda s: s["points"])),
        ("points with a time-series id", each(lambda s: f"{s['points_with_stream_pct']} %")),
        ("points with a unit", each(lambda s: f"{s['points_with_unit_pct']} %")),
        ("points lifted from equipment parts", each(lambda s: s["points_lifted_from_parts"])),
    ]
    mapping += [
        (f"known classes defined in Brick {r}", each(lambda s, r=r: f"{s['in_release_pct'].get(r, 0.0)} %"))
        for r in payload["brick_releases"]
    ]
    roles: list[tuple[str, list[object]]] = [("AHUs", each(lambda s: s["ahus"]))]
    roles += [
        (role.replace("_", " "), each(lambda s, role=role: f"{s['ahu_roles_pct'][role]} %"))
        for role in [*AHU_ROLES, "core_roles"]
    ]
    roles.append(("models with an AHU holding the core roles", each(lambda s: s["models_with_core_ahu"])))
    owners = sorted({o for s in sources.values() for o in s["zone_temperature_points_on"]})
    roles += [
        (f"zone temperature points on {o}", each(lambda s, o=o: s["zone_temperature_points_on"].get(o, 0)))
        for o in owners
    ]
    checks = sorted({c for s in sources.values() for c in s["checks"]})
    check_rows: list[tuple[str, list[object]]] = [
        (
            check,
            each(
                lambda s, c=check: "{models_failing} / {rows}".format(
                    **s["checks"].get(c, {"models_failing": 0, "rows": 0})
                )
            ),
        )
        for check in checks
    ]
    return "\n".join(
        [
            "# Brick coverage",
            "",
            f"Class table: {payload['classes_in_table']} Brick and REC classes from releases "
            f"{', '.join(payload['brick_releases'])}. Mortar declares no licence, so it is reported in "
            "aggregate only; BTS and LBNL are CC BY 4.0.",
            "",
            "## Mapping",
            "",
            *_table(keys, mapping),
            "",
            "## AHU point roles the fault rules bind",
            "",
            "Share of AHUs exposing each role. The core roles (supply-air temperature, its setpoint, "
            "cooling-valve command, supply-fan status) are what most AHU rules need together. Rules "
            "also need context the models do not carry (time zone, weekend, timetables, setpoints), "
            "which Barid adds when it builds a store.",
            "",
            *_table(keys, roles),
            "",
            *evaluability_markdown({k: s["rule_evaluability"] for k, s in sources.items()}),
            "## Store checks (models failing / rows)",
            "",
            *_table(keys, check_rows),
            "",
        ]
    )
