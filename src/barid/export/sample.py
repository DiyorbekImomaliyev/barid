"""A small simulated campus for developing and testing the browser explorer.

Three buildings on one district-cooling loop: two with air handlers and VAV boxes, one with
fan-coil units. It is tiny (about 850 nodes), deterministic, written only through the
``barid.store`` helpers and labelled simulated on every Site and Building, so it can be
committed and published without any dataset licence.

It exists so the explorer and its tests have every shape the real twin produces: the
chilled-water chain, points, meters with daily profiles, open and resolved faults with a
blast radius, and one judgment traced through evidence and intervention to a verified
outcome with an M&V series. The demo data proper is the Doha campus built by the twin stage.

Loads follow a simple weather-driven model with a Friday/Saturday weekend. Tariff and
emission factor are illustrative constants, not quoted rates.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import relate

from barid.export.series import MvPoint
from barid.schema import BRICK_CLASS, DAY_PROFILE_DIM, Label, Rel
from barid.store import merge_nodes, merge_relationships, open_store, transaction

__all__ = ["SAMPLE_ID", "Sample", "build_sample"]

SAMPLE_ID = "sample"
SITE_ID = "SMP-SITE"
TARIFF_QAR_PER_KWH = 0.32
"""Illustrative electricity price for the savings tile; not a quoted Kahramaa tariff."""
KGCO2_PER_KWH = 0.49
"""Illustrative grid emission factor for a gas-fired grid; not an official figure."""

_TZ = ZoneInfo("Asia/Qatar")
_START = dt.date(2026, 5, 1)
_DAYS = 120
_INTERVENTION_DAY = 76  # 2026-07-16, the first day of the reporting period
_WEEKEND = {5, 6}  # Friday and Saturday (ISO weekday numbers)
_Z90 = 1.645

_DAY_PROFILES = (
    f"UNWIND $rows AS r MERGE (d:`{Label.DAY_PROFILE}` {{id: r.id}}) "
    f"SET d += r.props, d.shape = vector(r.shape, {DAY_PROFILE_DIM}, FLOAT32)"
)


@dataclass(frozen=True, slots=True)
class _Building:
    id: str
    name: str
    use: str
    area: float
    lon: float
    lat: float
    floors: int
    ets_tr: float
    ahus: tuple[tuple[str, tuple[str, ...]], ...]
    """(AHU suffix, zone names); an empty AHU suffix means the zones are on fan coils."""


_BUILDINGS = (
    _Building(
        "SMP-B1",
        "Library",
        "library",
        5200.0,
        51.43905,
        25.31640,
        2,
        450.0,
        (("AHU-1", ("Reading hall", "Group study", "Archive stacks")),),
    ),
    _Building(
        "SMP-B2",
        "Engineering",
        "teaching_lab",
        8600.0,
        51.44035,
        25.31560,
        3,
        700.0,
        (
            ("AHU-1", ("Fluids lab", "Workshop", "Lecture theatre")),
            ("AHU-2", ("Design studio", "Seminar rooms", "Faculty offices")),
        ),
    ),
    _Building(
        "SMP-B3",
        "Student centre",
        "assembly",
        2400.0,
        51.43820,
        25.31520,
        1,
        250.0,
        (("", ("Cafe", "Prayer room")),),
    ),
)


@dataclass(frozen=True, slots=True)
class Sample:
    """The built sample store and the M&V series that belongs beside it."""

    path: Path
    mv: list[MvPoint]


def _brick(label: Label, **props: Any) -> dict[str, Any]:
    return {"brick_class": BRICK_CLASS[label], **props} if label in BRICK_CLASS else props


def _at(day: int, hour: int) -> dt.datetime:
    return dt.datetime.combine(_START + dt.timedelta(days=day), dt.time(hour), tzinfo=_TZ)


class _Writer:
    """Collects rows per label and relationship type, then writes them in one transaction."""

    def __init__(self) -> None:
        self.nodes: dict[Label, list[dict[str, Any]]] = {}
        self.rels: dict[tuple[Rel, Label, Label], list[dict[str, Any]]] = {}

    def node(self, label: Label, node_id: str, **props: Any) -> str:
        self.nodes.setdefault(label, []).append({"id": node_id, **_brick(label, **props)})
        return node_id

    def rel(self, rel: Rel, src: tuple[Label, str], dst: tuple[Label, str], **props: Any) -> None:
        row: dict[str, Any] = {"src": src[1], "dst": dst[1]}
        if props:
            row["props"] = props
        self.rels.setdefault((rel, src[0], dst[0]), []).append(row)

    def flush(self, db: relate.Connection, profiles: list[dict[str, Any]]) -> None:
        with transaction(db):
            for label, rows in self.nodes.items():
                merge_nodes(db, label, rows)
            db.execute(_DAY_PROFILES, {"rows": profiles}).consume()
            for (rel, src, dst), rows in self.rels.items():
                merge_relationships(db, rel, src, dst, rows)


def _weather(rng: np.random.Generator) -> np.ndarray:
    """Daily mean outdoor temperature (deg C) rising through a Doha summer."""
    days = np.arange(_DAYS)
    return 32.0 + 4.0 * np.sin(np.pi * days / (_DAYS * 1.4)) + rng.normal(0.0, 0.8, _DAYS)


def _occupancy(day: int) -> float:
    weekday = (_START + dt.timedelta(days=day)).isoweekday()
    return 0.55 if weekday in _WEEKEND else 1.0


def _shape(rng: np.random.Generator, occupied: float, night: float) -> list[float]:
    hours = np.arange(DAY_PROFILE_DIM)
    bump = np.exp(-(((hours - 13.0) / 4.5) ** 2)) * occupied
    raw = night + bump + rng.normal(0.0, 0.01, DAY_PROFILE_DIM)
    clipped = np.clip(raw, 0.01, None)
    return [round(float(v), 6) for v in clipped / clipped.sum()]


def _meter_days(
    rng: np.random.Generator, temp: np.ndarray, base: float, slope: float
) -> Iterator[tuple[int, float, float]]:
    """(day, predicted kWh, metered kWh) for one meter before any intervention."""
    for day in range(_DAYS):
        predicted = (base + slope * (temp[day] - 24.0)) * (0.6 + 0.4 * _occupancy(day))
        yield day, predicted, predicted * (1.0 + rng.normal(0.0, 0.04))


def _topology(w: _Writer) -> dict[str, tuple[Label, str]]:
    """Write the site, plant and building hierarchy; return equipment keyed by short name."""
    site = (
        Label.SITE,
        w.node(
            Label.SITE,
            SITE_ID,
            name="Barid sample campus",
            tz="Asia/Qatar",
            simulated=True,
            source="Barid sample generator",
            licence="Apache-2.0",
            loc=relate.Point(4326, 51.4393, 25.3158),
        ),
    )
    plant = (
        Label.COOLING_PLANT,
        w.node(
            Label.COOLING_PLANT,
            "SMP-DCP",
            name="District cooling plant",
            capacity_tr=2500.0,
            loc=relate.Point(4326, 51.4412, 25.3168),
        ),
    )
    tes = (
        Label.THERMAL_STORAGE,
        w.node(Label.THERMAL_STORAGE, "SMP-TES", name="Chilled-water storage tank", capacity_tr_h=9000.0),
    )
    w.rel(Rel.BUFFERS, tes, plant)
    equipment: dict[str, tuple[Label, str]] = {"plant": plant}
    for b in _BUILDINGS:
        bldg = (
            Label.BUILDING,
            w.node(
                Label.BUILDING,
                b.id,
                name=b.name,
                use_type=b.use,
                floor_area_m2=b.area,
                floors=b.floors,
                simulated=True,
                loc=relate.Point(4326, b.lon, b.lat),
            ),
        )
        w.rel(Rel.LOCATED_AT, bldg, site)
        ets = (
            Label.ETS,
            w.node(
                Label.ETS, f"{b.id}-ETS", name=f"{b.name} energy transfer station", contracted_tr=b.ets_tr
            ),
        )
        w.rel(Rel.SUPPLIES_ETS, plant, ets)
        w.rel(Rel.SERVES_BUILDING, ets, bldg)
        equipment[f"{b.id}-ETS"] = ets
        floors = [
            (Label.FLOOR, w.node(Label.FLOOR, f"{b.id}-L{n}", level=n, name=f"Level {n}"))
            for n in range(b.floors)
        ]
        for floor in floors:
            w.rel(Rel.HAS_FLOOR, bldg, floor)
        zone_index = 0
        for ahu_suffix, zones in b.ahus:
            ahu = None
            if ahu_suffix:
                ahu = (Label.AHU, w.node(Label.AHU, f"{b.id}-{ahu_suffix}", name=f"{b.name} {ahu_suffix}"))
                w.rel(Rel.CHW_SUPPLIES, ets, ahu)
                equipment[ahu[1]] = ahu
            for zone_name in zones:
                zone_index += 1
                unit_label = Label.VAV if ahu else Label.FCU
                prefix = ahu[1] if ahu else b.id
                kind = "VAV" if ahu else "FCU"
                unit = (
                    unit_label,
                    w.node(unit_label, f"{prefix}-{kind}-{zone_index}", name=f"{kind} {zone_index}"),
                )
                if ahu:
                    w.rel(Rel.FEEDS, ahu, unit)
                else:
                    w.rel(Rel.CHW_SUPPLIES, ets, unit)
                zone = (
                    Label.ZONE,
                    w.node(
                        Label.ZONE,
                        f"{b.id}-Z{zone_index}",
                        name=zone_name,
                        setpoint_c=23.0 if b.use != "assembly" else 24.0,
                    ),
                )
                w.rel(Rel.SERVES, unit, zone)
                w.rel(Rel.HAS_ZONE, floors[(zone_index - 1) % len(floors)], zone)
                for r in (1, 2):
                    room = (
                        Label.ROOM,
                        w.node(
                            Label.ROOM,
                            f"{zone[1]}-R{r}",
                            name=f"{zone_name} {r}",
                            area_m2=round(b.area / (len(zones) * len(b.ahus) * 2.6), 1),
                            capacity=24 * r,
                        ),
                    )
                    w.rel(Rel.HAS_ROOM, zone, room)
                equipment[unit[1]] = unit
                equipment[zone[1]] = zone
    return equipment


_AHU_POINTS = (
    ("SAT", "Supply_Air_Temperature_Sensor", "degC", 13.2),
    ("SATSP", "Supply_Air_Temperature_Setpoint", "degC", 13.0),
    ("CHWV", "Chilled_Water_Valve_Command", "%", 64.0),
    ("SF", "Supply_Fan_Speed_Command", "%", 72.0),
)
_TERMINAL_POINTS = {
    Label.VAV: (
        ("DMP", "Damper_Position_Command", "%", 48.0),
        ("FLOW", "Supply_Air_Flow_Sensor", "L/s", 410.0),
    ),
    Label.FCU: (("CHWV", "Chilled_Water_Valve_Command", "%", 55.0),),
    Label.ZONE: (("ZAT", "Zone_Air_Temperature_Sensor", "degC", 23.4),),
}


def _points(w: _Writer, equipment: dict[str, tuple[Label, str]]) -> None:
    brick = "https://brickschema.org/schema/Brick#"
    for key, target in equipment.items():
        specs = _AHU_POINTS if target[0] is Label.AHU else _TERMINAL_POINTS.get(target[0], ())
        for code, cls, unit, value in specs:
            point = (
                Label.POINT,
                w.node(
                    Label.POINT,
                    f"{key}-{code}",
                    name=code,
                    brick_class=brick + cls,
                    unit=unit,
                    last_value=value,
                    stream_id=f"{key}/{code}".lower(),
                ),
            )
            w.rel(Rel.POINT_OF, point, target)


def _meters(w: _Writer, rng: np.random.Generator) -> tuple[list[dict[str, Any]], list[MvPoint]]:
    temp = _weather(rng)
    profiles: list[dict[str, Any]] = []
    mv: list[MvPoint] = []
    for b in _BUILDINGS:
        scale = b.area / 5000.0
        for kind, target, base, slope, night in (
            ("electricity", (Label.BUILDING, b.id), 2600.0 * scale, 95.0 * scale, 0.35),
            ("chilled_water", (Label.ETS, f"{b.id}-ETS"), 7800.0 * scale, 310.0 * scale, 0.55),
        ):
            meter = (
                Label.METER,
                w.node(
                    Label.METER,
                    f"{b.id}-{'EM' if kind == 'electricity' else 'CHW'}",
                    kind=kind,
                    unit="kWh",
                    name=f"{b.name} {kind.replace('_', ' ')}",
                ),
            )
            w.rel(Rel.METERS, meter, target)
            tracked = meter[1] == "SMP-B2-EM"
            for day, predicted, metered in _meter_days(rng, temp, base, slope):
                actual = metered
                if tracked and day >= _INTERVENTION_DAY:
                    ramp = min(1.0, (day - _INTERVENTION_DAY + 1) / 5.0)
                    actual = metered * (1.0 - 0.11 * ramp)
                if tracked:
                    band = _Z90 * 0.04 * predicted
                    mv.append(
                        MvPoint(
                            _START + dt.timedelta(days=day),
                            predicted,
                            actual,
                            predicted - band,
                            predicted + band,
                        )
                    )
                date = _START + dt.timedelta(days=day)
                profile_id = f"{meter[1]}-{date.isoformat()}"
                profiles.append(
                    {
                        "id": profile_id,
                        "props": {
                            "day": date,
                            "kwh": round(actual, 1),
                            "building": b.id,
                            "season": "summer" if date.month >= 6 else "shoulder",
                            "dow": date.isoweekday(),
                            "mean_temp_c": round(float(temp[day]), 1),
                        },
                        "shape": _shape(rng, _occupancy(day), night),
                    }
                )
                w.rel(Rel.HAS_DAY, meter, (Label.DAY_PROFILE, profile_id))
    return profiles, mv


def _faults(w: _Writer, equipment: dict[str, tuple[Label, str]]) -> None:
    apar = "Adapted from the NIST APAR rule set (public domain)"
    rules = {
        "sat_high": w.node(
            Label.RULE,
            "rule-ahu-sat-high",
            title="Supply air too warm with the cooling valve open",
            source=apar,
            applies_to="AHU",
        ),
        "fan_schedule": w.node(
            Label.RULE,
            "rule-ahu-fan-unoccupied",
            title="Supply fan running outside occupied hours",
            source=apar,
            applies_to="AHU",
        ),
        "damper_stuck": w.node(
            Label.RULE,
            "rule-vav-damper-stuck",
            title="VAV damper not following its command",
            source=apar,
            applies_to="VAV",
        ),
        "overcool": w.node(
            Label.RULE,
            "rule-zone-overcool",
            title="Zone held well below its cooling setpoint",
            source="Barid",
            applies_to="Zone",
        ),
    }
    faults = (
        (
            "SMP-F-001",
            "sat_high",
            "SMP-B2-AHU-1",
            ("SMP-B2-Z1", "SMP-B2-Z2", "SMP-B2-Z3"),
            0.82,
            "resolved",
            61,
            "SAT_HIGH_VALVE_OPEN",
            "Chilled-water valve at 100% for 6 h while supply air stayed 2.6 K above setpoint; "
            "suspect a fouled cooling coil.",
        ),
        (
            "SMP-F-002",
            "fan_schedule",
            "SMP-B2-AHU-2",
            ("SMP-B2-Z4", "SMP-B2-Z5", "SMP-B2-Z6"),
            0.64,
            "open",
            108,
            "FAN_UNOCCUPIED",
            "Supply fan at 70% speed between 23:00 and 05:00 on weekdays; schedule override left on.",
        ),
        (
            "SMP-F-003",
            "damper_stuck",
            "SMP-B1-AHU-1-VAV-2",
            ("SMP-B1-Z2",),
            0.55,
            "open",
            112,
            "DAMPER_STUCK",
            "Damper position flat at 38% while the command swings 20-90%; actuator linkage suspected.",
        ),
        (
            "SMP-F-004",
            "overcool",
            "SMP-B3-FCU-1",
            ("SMP-B3-Z1",),
            0.31,
            "open",
            115,
            "ZONE_OVERCOOL",
            "Cafe held at 20.8 C against a 24 C setpoint through the afternoon.",
        ),
    )
    for fid, rule, target, zones, severity, status, day, code, note in faults:
        props: dict[str, Any] = {
            "code": code,
            "note": note,
            "severity": severity,
            "status": status,
            "valid_from": _at(day - 1, 22),
            "detected_at": _at(day, 6),
        }
        if status == "resolved":
            props["resolved_at"] = _at(_INTERVENTION_DAY, 15)
        fault = (Label.FAULT, w.node(Label.FAULT, fid, **props))
        w.rel(Rel.DETECTED_BY, fault, (Label.RULE, rules[rule]))
        w.rel(Rel.ON, fault, equipment[target])
        for zone in zones:
            w.rel(Rel.SYMPTOM_IN, fault, equipment[zone])


def _ledger(w: _Writer, equipment: dict[str, tuple[Label, str]], mv: list[MvPoint]) -> None:
    """One judgment, graded by reality: evidence, approved intervention, verified outcome."""
    baseline, reporting = mv[:_INTERVENTION_DAY], mv[_INTERVENTION_DAY:]
    residuals = np.array([p.actual - p.baseline for p in baseline])
    actual_mean = float(np.mean([p.actual for p in baseline]))
    saved = float(sum(p.baseline - p.actual for p in reporting))
    sigma = float(np.sqrt(np.sum(residuals**2) / (len(residuals) - 1)))
    half_width = _Z90 * sigma * float(np.sqrt(len(reporting)))
    ahu = equipment["SMP-B2-AHU-1"]

    judgment = (
        Label.JUDGMENT,
        w.node(
            Label.JUDGMENT,
            "SMP-J-001",
            model="sample-replay",
            status="verified",
            confidence=0.78,
            claim=(
                "The Engineering AHU-1 cooling coil is fouled: its valve saturates while supply air "
                "runs warm, and all three symptomatic zones sit downstream of it."
            ),
            created_at=_at(61, 9),
        ),
    )
    w.rel(Rel.ABOUT, judgment, (Label.FAULT, "SMP-F-001"))
    w.rel(Rel.ABOUT, judgment, ahu)
    # Query ids match the browser explorer's, so each piece of evidence opens in its console.
    evidence = (("SMP-QR-001", "fault_blast_radius", 3), ("SMP-QR-002", "fault_evidence_path", 4))
    for qid, query_id, rows in evidence:
        run = (Label.QUERY_RUN, w.node(Label.QUERY_RUN, qid, query_id=query_id, rows=rows, ran_at=_at(61, 9)))
        w.rel(Rel.EVIDENCED_BY, judgment, run)
    intervention = (
        Label.INTERVENTION,
        w.node(
            Label.INTERVENTION,
            "SMP-I-001",
            status="verified",
            approved_by="Facilities team (simulated)",
            action="Clean the cooling coil and recalibrate the chilled-water valve on Engineering AHU-1",
            applied_on=_START + dt.timedelta(days=_INTERVENTION_DAY),
        ),
    )
    w.rel(Rel.RECOMMENDS, judgment, intervention)
    w.rel(Rel.APPLIED_TO, intervention, ahu)
    outcome = (
        Label.OUTCOME,
        w.node(
            Label.OUTCOME,
            "SMP-O-001",
            meter="SMP-B2-EM",
            verdict="confirmed" if saved - half_width > 0 else "inconclusive",
            saved_kwh=round(saved, 0),
            saved_kwh_lo=round(saved - half_width, 0),
            saved_kwh_hi=round(saved + half_width, 0),
            confidence=0.9,
            saved_qar=round(saved * TARIFF_QAR_PER_KWH, 0),
            saved_tco2=round(saved * KGCO2_PER_KWH / 1000.0, 2),
            tariff_qar_per_kwh=TARIFF_QAR_PER_KWH,
            kgco2_per_kwh=KGCO2_PER_KWH,
            method="Weather-driven daily baseline; ASHRAE Guideline 14 metrics",
            cv_rmse_pct=round(100.0 * sigma / actual_mean, 1),
            nmbe_pct=round(100.0 * float(residuals.sum()) / ((len(residuals) - 1) * actual_mean), 2),
            baseline_start=baseline[0].day,
            baseline_end=baseline[-1].day,
            reporting_start=reporting[0].day,
            reporting_end=reporting[-1].day,
        ),
    )
    w.rel(Rel.VERIFIED_BY, intervention, outcome)


def build_sample(path: Path, *, seed: int = 7) -> Sample:
    """Write the sample campus to a new folder store at ``path`` and return it."""
    rng = np.random.default_rng(seed)
    writer = _Writer()
    equipment = _topology(writer)
    _points(writer, equipment)
    profiles, mv = _meters(writer, rng)
    _faults(writer, equipment)
    _ledger(writer, equipment, mv)
    db = open_store(path)
    try:
        writer.flush(db, profiles)
    finally:
        db.close()
    return Sample(path=path, mv=mv)
