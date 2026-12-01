"""Write rule results into the graph: ``Rule`` nodes, ``Fault`` cases and their links.

Each fault case becomes a ``Fault`` node linked ``ON`` its equipment, ``DETECTED_BY`` its
rule, and ``SYMPTOM_IN`` every zone downstream of the equipment (found by a bounded walk
along the distribution hops). Writes are idempotent: a re-run first removes the faults that
the same rules previously wrote on the same equipment, then writes the new cases with
deterministic ids, all in one transaction.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence

import pandas as pd
import relate

from barid.fdd.config import FddConfig
from barid.fdd.engine import FaultRecord, RunResult
from barid.fdd.rules import RuleSpec
from barid.schema import Label, Rel
from barid.store import transaction

__all__ = ["downstream_zones", "fault_note", "iso_datetime", "write_run"]

EQUIPMENT: tuple[Label, ...] = (
    Label.COOLING_PLANT,
    Label.CHILLER,
    Label.ETS,
    Label.AHU,
    Label.VAV,
    Label.FCU,
    Label.MAU,
    Label.ZONE,
)
"""Labels a fault can be ON."""

DOWNSTREAM: tuple[Rel, ...] = (
    Rel.SUPPLIES_ETS,
    Rel.SERVES_BUILDING,
    Rel.CHW_SUPPLIES,
    Rel.FEEDS,
    Rel.SERVES,
    Rel.HAS_FLOOR,
    Rel.HAS_ZONE,
)
"""Hops that carry chilled water or air towards a zone (plant to zone is at most 5 hops)."""

MAX_HOPS = 6

_IS_EQUIPMENT = " OR ".join(f"eq:`{label}`" for label in EQUIPMENT)
_HOPS = "|".join(f"`{rel}`" for rel in DOWNSTREAM)

_DOWNSTREAM_ZONES = f"""
UNWIND $ids AS id
MATCH (eq) WHERE eq.id = id AND ({_IS_EQUIPMENT})
OPTIONAL MATCH (eq) (()-[:{_HOPS}]->()){{0,{MAX_HOPS}}} (z:`{Label.ZONE}`)
RETURN id, collect(DISTINCT z.id) AS zones
"""

_UPSERT_RULES = f"UNWIND $rules AS r MERGE (x:`{Label.RULE}` {{id: r.id}}) SET x += r"

_DELETE_PREVIOUS = f"""
MATCH (x:`{Label.FAULT}`)-[:`{Rel.DETECTED_BY}`]->(r:`{Label.RULE}`)
WHERE r.id IN $rules AND coalesce(x.scenario, '') = $scenario
  AND EXISTS {{ MATCH (x)-[:`{Rel.ON}`]->(eq) WHERE eq.id IN $equipment }}
DETACH DELETE x
"""

_MERGE_FAULTS = f"""
UNWIND $faults AS f
MATCH (r:`{Label.RULE}` {{id: f.rule_id}})
MATCH (eq:$(f.label) {{id: f.equipment_id}})
MERGE (x:`{Label.FAULT}` {{id: f.id}})
SET x:`{Label.FINDING}`,
    x += f.props,
    x.first_seen = datetime(f.first_seen),
    x.last_seen = datetime(f.last_seen),
    x.detected_at = datetime(f.detected_at),
    x.resolved_at = CASE WHEN f.resolved_at IS NULL THEN null ELSE datetime(f.resolved_at) END
MERGE (x)-[:`{Rel.DETECTED_BY}`]->(r)
MERGE (x)-[:`{Rel.ON}`]->(eq)
WITH x, f
UNWIND f.zones AS zone_id
MATCH (z:`{Label.ZONE}` {{id: zone_id}})
MERGE (x)-[:`{Rel.SYMPTOM_IN}`]->(z)
"""


def iso_datetime(stamp: pd.Timestamp) -> str:
    """ISO 8601 text Relate's ``datetime()`` accepts, keeping a named zone such as Asia/Qatar."""
    text = stamp.isoformat()
    zone = getattr(stamp.tzinfo, "key", None)
    return f"{text}[{zone}]" if isinstance(zone, str) and "/" in zone else text


def downstream_zones(db: relate.Connection, equipment_ids: Iterable[str]) -> dict[str, list[str]]:
    """Zones reachable downstream of each piece of equipment (a zone reaches itself)."""
    ids = sorted(set(equipment_ids))
    if not ids:
        return {}
    rows = db.execute(_DOWNSTREAM_ZONES, {"ids": ids}).fetchall()
    return {str(row["id"]): sorted(str(z) for z in row["zones"]) for row in rows}


def fault_note(record: FaultRecord, zones: Sequence[str]) -> str:
    """The human-readable account of a fault, indexed for full-text search."""
    case, rule = record.case, record.rule
    hours = case.active_minutes / 60.0
    where = ", ".join(zones) if zones else "none mapped"
    context = f"{record.context} " if record.context else ""
    cost = record.estimate
    estimated = (
        f"Estimated {cost.kwh:,.0f} kWh_th of chilled water (range {cost.low_kwh:,.0f} to "
        f"{cost.high_kwh:,.0f}): a {cost.method}. "
        if cost is not None
        else ""
    )
    return (
        f"{rule.code} {rule.title} on {record.equipment_id}: {rule.symptom}. "
        f"Beyond the threshold by {case.magnitude:.2f} {rule.unit} on average (peak {case.peak:.2f}) "
        f"for {hours:.1f} h over {len(case.episodes)} episode(s), "
        f"{case.first_seen:%Y-%m-%d %H:%M} to {case.last_seen:%Y-%m-%d %H:%M}. {context}{estimated}"
        f"Likely causes: {'; '.join(rule.causes)}. Zones showing symptoms: {where}. "
        f"Diagnosis: {rule.diagnosis.replace('_', ' ')}."
    )


def _rule_row(rule: RuleSpec, thresholds: str) -> dict[str, object]:
    return {
        "id": rule.id,
        "code": rule.code,
        "title": rule.title,
        "diagnosis": str(rule.diagnosis),
        "source": rule.source,
        "equipment_class": str(rule.equipment),
        "unit": rule.unit,
        "symptom": rule.symptom,
        "causes": list(rule.causes),
        "required_roles": list(rule.required),
        "optional_roles": list(rule.optional),
        "thresholds": thresholds,
        "safety_floor": rule.safety_floor,
    }


def _estimate_props(record: FaultRecord) -> dict[str, object]:
    cost = record.estimate
    if cost is None:
        return {}
    return {
        "estimate_kwh": cost.kwh,
        "estimate_low_kwh": cost.low_kwh,
        "estimate_high_kwh": cost.high_kwh,
        "estimate_meter": cost.meter,
        "estimate_method": cost.method,
    }


def _fault_row(record: FaultRecord, zones: Sequence[str]) -> dict[str, object]:
    case = record.case
    return {
        "id": record.id,
        "rule_id": record.rule.id,
        "label": str(record.rule.equipment),
        "equipment_id": record.equipment_id,
        "first_seen": iso_datetime(case.first_seen),
        "last_seen": iso_datetime(case.last_seen),
        "detected_at": iso_datetime(case.detected_at),
        "resolved_at": iso_datetime(record.resolved_at) if record.resolved_at is not None else None,
        "zones": list(zones),
        "props": {
            "rule_id": record.rule.id,
            "code": record.rule.code,
            "title": record.rule.title,
            "diagnosis": str(record.rule.diagnosis),
            "severity": record.severity,
            "severity_level": record.severity_level,
            "status": record.status,
            "active_minutes": round(case.active_minutes, 1),
            "episodes": len(case.episodes),
            "days": case.days,
            "magnitude": round(case.magnitude, 4),
            "peak": round(case.peak, 4),
            "unit": record.rule.unit,
            "scenario": record.scenario,
            "note": fault_note(record, zones),
            **_estimate_props(record),
        },
    }


def write_run(
    db: relate.Connection,
    result: RunResult,
    records: Sequence[FaultRecord],
    config: FddConfig,
    *,
    scenario: str | None = None,
) -> Mapping[str, int]:
    """Upsert the evaluated rules, replace their earlier faults, and write ``records``."""
    evaluated = [d.binding for d in result.detections]
    rules = {b.rule.id: b.rule for b in evaluated} | {r.rule.id: r.rule for r in records}
    thresholds = json.dumps(config.model_dump(mode="json"), sort_keys=True)
    zones = downstream_zones(db, [r.equipment_id for r in records])
    rows = [_fault_row(r, zones.get(r.equipment_id, [])) for r in records]
    with transaction(db):
        db.execute(_UPSERT_RULES, {"rules": [_rule_row(r, thresholds) for r in rules.values()]}).consume()
        db.execute(
            _DELETE_PREVIOUS,
            {
                "rules": sorted(rules),
                "equipment": sorted({b.equipment_id for b in evaluated} | {r.equipment_id for r in records}),
                "scenario": scenario or "",
            },
        ).consume()
        if rows:
            db.execute(_MERGE_FAULTS, {"faults": rows}).consume()
    return {"rules": len(rules), "faults": len(rows)}
