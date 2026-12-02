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
from typing import cast

import pandas as pd
import relate

from barid.fdd.binding import rule_phrases
from barid.fdd.config import FddConfig
from barid.fdd.engine import FaultRecord, RunResult
from barid.fdd.gaps import GAP_RULE, Gap
from barid.fdd.rules import RuleSpec
from barid.schema import Label, Rel
from barid.store import transaction

__all__ = ["downstream_zones", "fault_note", "iso_datetime", "write_gaps", "write_run"]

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
  AND NOT ($keep_linked AND EXISTS {{ MATCH (x)<--() }})
DETACH DELETE x
"""
"""A fault is replaced by the run that finds it again. With ``keep_linked`` (the live twin, whose
store already has cards, judgments and notes) a fault anything points at is kept and updated in
place, so a card or a judgment never loses its finding."""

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


_DELETE_GAPS = f"""
MATCH (x:`{Label.DATA_GAP}`) WHERE x.rule_id = $rule AND x.stream_id IN $streams
DETACH DELETE x
"""

_MERGE_GAPS = f"""
UNWIND $gaps AS g
MERGE (x:`{Label.DATA_GAP}` {{id: g.id}})
SET x:`{Label.FINDING}`,
    x += g.props,
    x.first_seen = datetime(g.first_seen),
    x.last_seen = datetime(g.last_seen),
    x.detected_at = datetime(g.detected_at),
    x.resolved_at = CASE WHEN g.resolved_at IS NULL THEN null ELSE datetime(g.resolved_at) END
WITH x, g WHERE g.on IS NOT NULL
MATCH (t:$(g.on_label) {{id: g.on}})
MERGE (x)-[:`{Rel.ON}`]->(t)
"""


def _gap_row(gap: Gap, threshold_h: float) -> dict[str, object]:
    detected = cast(pd.Timestamp, gap.start + pd.Timedelta(hours=threshold_h))
    what = "meter" if gap.ref.kind == "meter" else "point"
    return {
        "id": gap.id,
        "on": gap.ref.on,
        "on_label": gap.ref.on_label,
        "first_seen": iso_datetime(gap.start),
        "last_seen": iso_datetime(gap.end),
        "detected_at": iso_datetime(detected),
        "resolved_at": None if gap.open else iso_datetime(gap.end),
        "props": {
            "rule_id": GAP_RULE,
            "code": "GAP-SILENT",
            "title": f"Stream silent for {threshold_h:g} hours or more",
            "status": "open" if gap.open else "resolved",
            "reason": "silent",
            "stream_id": gap.ref.stream,
            "silent_hours": gap.hours,
            "note": (
                f"The {what} {gap.ref.node} sent nothing for {gap.hours:g} h from {gap.start:%Y-%m-%d %H:%M}"
                + (", and is still silent." if gap.open else f" to {gap.end:%Y-%m-%d %H:%M}.")
                + " No rule can judge what it does not report."
            ),
        },
    }


def write_gaps(
    db: relate.Connection, gaps: Sequence[Gap], judged: Sequence[str], config: FddConfig
) -> Mapping[str, int]:
    """Replace the data gaps of the ``judged`` streams with ``gaps``; nothing is written (not even
    a rule node) for a store with no gap to report and none to clear."""
    rows = [_gap_row(g, config.stream.gap_hours) for g in gaps]
    with transaction(db):
        db.execute(_DELETE_GAPS, {"rule": GAP_RULE, "streams": sorted(set(judged))}).consume()
        if rows:
            db.execute(_MERGE_GAPS, {"gaps": rows}).consume()
    return {"gaps": len(rows)}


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


def _rule_row(rule: RuleSpec, thresholds: str, phrase: str | None) -> dict[str, object]:
    return {
        "id": rule.id,
        "code": rule.code,
        "title": rule.title,
        "phrase": phrase,
        "diagnosis": str(rule.diagnosis),
        "source": rule.source,
        "equipment_class": str(rule.equipment),
        "unit": rule.unit,
        "symptom": rule.symptom,
        "causes": list(rule.causes),
        "repairs": list(rule.repairs),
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


def _cooling_props(record: FaultRecord) -> dict[str, object]:
    cooling = record.cooling
    if cooling is None:
        return {}
    return {
        "unscheduled_cooling_kwh": cooling.kwh,
        "unscheduled_cooling_hours": cooling.hours,
        "unscheduled_cooling_meter": cooling.meter,
        "unscheduled_cooling_share": cooling.share,
    }


def _fan_coil_props(record: FaultRecord) -> dict[str, object]:
    cooling = record.fan_coil
    if cooling is None:
        return {}
    props: dict[str, object] = {
        "fan_coil_cooling_kwh": cooling.kwh,
        "fan_coil_hours": cooling.hours,
        "fan_coil": cooling.fan_coil,
        "fan_coil_capacity_kw": cooling.capacity_kw,
    }
    peers = cooling.peers
    if peers is not None:
        props |= {
            "fan_coil_avoidable_kwh": peers.kwh,
            "fan_coil_avoidable_low_kwh": peers.low_kwh,
            "fan_coil_avoidable_high_kwh": peers.high_kwh,
            "fan_coil_spells": peers.spells,
            "fan_coil_spells_compared": peers.compared,
            "fan_coil_peers": peers.peers,
            "fan_coil_peers_alike": peers.alike,
            "fan_coil_calibration": peers.calibration,
            "fan_coil_calibration_meter": peers.meter,
        }
    return props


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
            **_cooling_props(record),
            **_fan_coil_props(record),
        },
    }


def write_run(
    db: relate.Connection,
    result: RunResult,
    records: Sequence[FaultRecord],
    config: FddConfig,
    *,
    scenario: str | None = None,
    keep_linked: bool = False,
) -> Mapping[str, int]:
    """Upsert the evaluated rules, replace their earlier faults, and write ``records``.

    ``keep_linked`` keeps an earlier fault that a card, a judgment or a note points at.
    """
    evaluated = [d.binding for d in result.detections]
    rules = {b.rule.id: b.rule for b in evaluated} | {r.rule.id: r.rule for r in records}
    thresholds = json.dumps(config.model_dump(mode="json"), sort_keys=True)
    phrases = rule_phrases()
    zones = downstream_zones(db, [r.equipment_id for r in records])
    rows = [_fault_row(r, zones.get(r.equipment_id, [])) for r in records]
    with transaction(db):
        db.execute(
            _UPSERT_RULES,
            {"rules": [_rule_row(r, thresholds, phrases.get(r.id)) for r in rules.values()]},
        ).consume()
        db.execute(
            _DELETE_PREVIOUS,
            {
                "rules": sorted(rules),
                "equipment": sorted({b.equipment_id for b in evaluated} | {r.equipment_id for r in records}),
                "scenario": scenario or "",
                "keep_linked": keep_linked,
            },
        ).consume()
        if rows:
            db.execute(_MERGE_FAULTS, {"faults": rows}).consume()
    return {"rules": len(rules), "faults": len(rows)}
