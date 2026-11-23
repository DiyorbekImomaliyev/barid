"""The LBNL single-duct AHU dataset: scenarios, point metadata, topology and series.

Source: LBNL Fault Detection and Diagnostics Data Sets, single-duct AHU (SDAHU), DOI
10.25984/1881324, CC BY 4.0 (Granderson et al., Scientific Data 10, 342, 2023). One
simulated AHU on the middle floor of the DOE large-office reference building, Chicago TMY
weather, one CSV per fault scenario at one-minute resolution, plus a Brick 1.2 model.

The topology comes from the dataset's Brick Turtle. Two things the Turtle leaves out are
added from the dataset's own inventory, and marked as such on the nodes: the five VAV boxes
between the AHU and its zones (the Turtle has the AHU feed zones directly, which the Barid
graph type does not allow), and which of the two ``brick:Fan`` parts is the supply fan.
Point quality comes from the Barid data card: pressure and airflow columns are flagged
``unreliable`` so no binding query can pick them up.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import pyarrow.csv as pacsv
import rdflib
import relate
from rdflib.term import Node

from barid.fdd.rules import Diagnosis
from barid.fdd.series import to_si
from barid.schema import Label, Rel
from barid.store import merge_nodes, merge_relationships

__all__ = [
    "BUILDING_ID",
    "LBNL_TZ",
    "POINTS",
    "SCENARIOS",
    "SDAHU_DIR",
    "UNITS",
    "PointMeta",
    "Scenario",
    "build_lbnl_graph",
    "read_scenario",
    "ttl_text",
]

SDAHU_DIR = Path(__file__).resolve().parents[3] / "data" / "raw" / "D004_lbnl_fdd" / "sdahu"
TTL_ZIP = "LBNL_FDD_Data_Sets_SDAHU_ttl.zip"

BUILDING_ID = "LBNL-SDAHU"

LBNL_TZ = dt.timezone(dt.timedelta(hours=-6), "UTC-06:00")
"""Timestamps are local standard time (UTC-6): the occupied schedule shifts an hour with
daylight saving while the stamps do not, which is how EnergyPlus reports."""

_BRICK = rdflib.Namespace("https://brickschema.org/schema/Brick#")
_BASE = "https://fdd.lbl.gov/sdahu/"


@dataclass(frozen=True, slots=True)
class Scenario:
    key: str
    file: str
    title: str
    expected: Diagnosis | None
    """The diagnosis that counts as correct; None for the fault-free baseline."""
    excluded: str | None = None
    """Why the scenario is left out of scoring, if it is."""


SCENARIOS: tuple[Scenario, ...] = (
    Scenario("fault_free", "AHU_annual.csv", "Fault-free baseline", None),
    Scenario(
        "sat_bias",
        "coi_bias_4_annual.csv",
        "Supply-air temperature sensor bias +4 °C",
        Diagnosis.TEMPERATURE_SENSOR,
    ),
    Scenario(
        "valve_stuck",
        "coi_stuck_050_annual.csv",
        "Cooling-coil valve stuck at 50 %",
        Diagnosis.COOLING_VALVE_STUCK,
    ),
    Scenario(
        "valve_leak",
        "coi_leakage_050_annual.csv",
        "Cooling-coil valve leakage (all severities identical)",
        Diagnosis.COOLING_VALVE_LEAK,
    ),
    Scenario(
        "damper_stuck",
        "damper_stuck_075_annual.csv",
        "Outdoor-air damper stuck at 75 %",
        Diagnosis.OA_DAMPER,
    ),
    Scenario(
        "oa_bias",
        "oa_bias_4_annual.csv",
        "Outdoor-air temperature sensor bias +4 °C",
        Diagnosis.TEMPERATURE_SENSOR,
        excluded="The four oa_bias files are byte-identical in the archive and their logged outdoor-air "
        "temperature matches the fault-free run, so the bias is not observable in the data.",
    ),
)


@dataclass(frozen=True, slots=True)
class PointMeta:
    unit: str
    basic: bool
    """Listed as a basic point (commonly available in a BAS) in the dataset inventory, Table 2."""
    part_class: str | None = None
    """Brick class of the AHU part that carries the point, refined from the inventory."""
    quality: str = "ok"
    quality_note: str | None = None


_PRESSURE = "Pressure columns disagree between files (data card D004, issue 4)."
_AIRFLOW = "Airflow columns are constant or implausible (data card D004, issue 4)."

POINTS: dict[str, PointMeta] = {
    "SA_TEMP": PointMeta("degF", basic=True),
    "SA_TEMPSPT": PointMeta("degF", basic=True),
    "OA_TEMP": PointMeta("degF", basic=True),
    "MA_TEMP": PointMeta("degF", basic=True),
    "RA_TEMP": PointMeta("degF", basic=True),
    "SF_SPD_DM": PointMeta("status", basic=True, part_class="Supply_Fan"),
    "RF_SPD_DM": PointMeta("status", basic=True, part_class="Return_Fan"),
    "SF_CS": PointMeta("fraction", basic=True, part_class="Supply_Fan"),
    "RF_CS": PointMeta("fraction", basic=True, part_class="Return_Fan"),
    "SF_SPD": PointMeta(
        "fraction",
        basic=False,
        part_class="Supply_Fan",
        quality="unreliable",
        quality_note="Constant 0.9 in every file.",
    ),
    "RF_SPD": PointMeta("fraction", basic=False, part_class="Return_Fan"),
    "SF_WAT": PointMeta("W", basic=False, part_class="Supply_Fan"),
    "RF_WAT": PointMeta("W", basic=False, part_class="Return_Fan"),
    "OA_DMPR_DM": PointMeta("fraction", basic=True, part_class="Outside_Damper"),
    "OA_DMPR": PointMeta("fraction", basic=False, part_class="Outside_Damper"),
    "RA_DMPR_DM": PointMeta("fraction", basic=True, part_class="Return_Damper"),
    "RA_DMPR": PointMeta("fraction", basic=False, part_class="Return_Damper"),
    "CHWC_VLV_DM": PointMeta("fraction", basic=True, part_class="Chilled_Water_Coil"),
    "CHWC_VLV": PointMeta("fraction", basic=False, part_class="Chilled_Water_Coil"),
    "SA_SP": PointMeta("inH2O", basic=True, quality="unreliable", quality_note=_PRESSURE),
    "SA_SPSPT": PointMeta("inH2O", basic=True, quality="unreliable", quality_note=_PRESSURE),
    "SA_CFM": PointMeta("cfm", basic=False, quality="unreliable", quality_note=_AIRFLOW),
    "RA_CFM": PointMeta("cfm", basic=False, quality="unreliable", quality_note=_AIRFLOW),
    "OA_CFM": PointMeta("cfm", basic=False, quality="unreliable", quality_note=_AIRFLOW),
    "SYS_CTL": PointMeta("status", basic=False),
    **{f"ZONE_TEMP_{i}": PointMeta("degF", basic=True) for i in range(1, 6)},
}

ZONE_SETPOINTS_C = {"setpoint_c": 23.9, "heating_setpoint_c": 21.1}
"""Occupied cooling and heating setpoints, 75 °F and 70 °F (inventory, section 1.2)."""

AHU_DESIGN = {"min_oa_damper": 0.10, "min_oa_fraction": 0.10}
"""The inventory documents a 10 % minimum damper position; with no design outdoor-air
fraction published, APAR's (Qoa/Qsa)min is taken as the same 10 %."""


def ttl_text(directory: Path = SDAHU_DIR) -> str:
    """The dataset's Brick Turtle, read from its zip without extracting anything to disk."""
    with zipfile.ZipFile(directory / TTL_ZIP) as archive:
        member = next(n for n in archive.namelist() if n.endswith(".ttl"))
        return archive.read(member).decode("utf-8")


def _local(node: Node) -> str:
    return str(node).rsplit("#", 1)[-1]


def _brick_class(graph: rdflib.Graph, node: Node) -> str:
    classes = sorted(
        _local(c) for c in graph.objects(node, rdflib.RDF.type) if str(c).startswith(str(_BRICK))
    )
    return classes[0] if classes else "Point"


def _pid(column: str) -> str:
    return f"{BUILDING_ID}:{column}"


def build_lbnl_graph(db: relate.Connection, ttl: str, *, include_non_basic: bool = True) -> dict[str, int]:
    """Write the SDAHU topology into ``db`` from the dataset's Brick Turtle.

    With ``include_non_basic=False`` the points the inventory marks as non-basic (actuator
    feedback, fan power, occupancy indicator) are left out, which is how the evaluation asks
    "what if this AHU had only a typical BAS point list?" without touching any rule.
    """
    graph = rdflib.Graph()
    graph.parse(data=ttl, format="turtle", publicID=_BASE)
    ahu_node = next(iter(graph.subjects(rdflib.RDF.type, _BRICK.AHU)))
    zones = sorted(graph.objects(ahu_node, _BRICK.feeds), key=_local)
    ahu_id, floor_id = f"{BUILDING_ID}:AHU", f"{BUILDING_ID}:F2"
    sha = hashlib.sha256(ttl.encode()).hexdigest()

    merge_nodes(
        db,
        Label.BUILDING,
        [
            {
                "id": BUILDING_ID,
                "name": "DOE large office reference building (simulated), middle floor",
                "use_type": "office",
                "simulated": True,
                "weather": "Chicago TMY",
                "source": "LBNL FDD Data Sets, single-duct AHU",
                "doi": "10.25984/1881324",
                "licence": "CC-BY-4.0",
                "brick_version": "1.2",
                "brick_sha256": sha,
            }
        ],
    )
    plant_id = f"{BUILDING_ID}:CHW_PLANT"
    merge_nodes(db, Label.FLOOR, [{"id": floor_id, "level": 2}])
    merge_nodes(db, Label.CHILLER, [{"id": plant_id, "name": "Central chiller plant (not modelled)"}])
    merge_nodes(db, Label.AHU, [{"id": ahu_id, "brick_class": _brick_class(graph, ahu_node), **AHU_DESIGN}])
    zone_rows = [
        {"id": f"{BUILDING_ID}:{_local(z)}", "brick_class": _brick_class(graph, z), **ZONE_SETPOINTS_C}
        for z in zones
    ]
    merge_nodes(db, Label.ZONE, zone_rows)
    vav_rows = [
        {"id": f"{BUILDING_ID}:VAV_{i}", "brick_class": "VAV", "source": "inventory"}
        for i in range(1, len(zones) + 1)
    ]
    merge_nodes(db, Label.VAV, vav_rows)

    floor_link = [{"src": BUILDING_ID, "dst": floor_id}]
    merge_relationships(db, Rel.HAS_FLOOR, Label.BUILDING, Label.FLOOR, floor_link)
    zone_links = [{"src": floor_id, "dst": z["id"]} for z in zone_rows]
    merge_relationships(db, Rel.HAS_ZONE, Label.FLOOR, Label.ZONE, zone_links)
    merge_relationships(db, Rel.CHW_SUPPLIES, Label.CHILLER, Label.AHU, [{"src": plant_id, "dst": ahu_id}])
    merge_relationships(
        db, Rel.FEEDS, Label.AHU, Label.VAV, [{"src": ahu_id, "dst": v["id"]} for v in vav_rows]
    )
    merge_relationships(
        db,
        Rel.SERVES,
        Label.VAV,
        Label.ZONE,
        [{"src": v["id"], "dst": z["id"]} for v, z in zip(vav_rows, zone_rows, strict=True)],
    )

    owners: dict[str, tuple[Node, Label, str, str | None]] = {}
    for point in graph.objects(ahu_node, _BRICK.hasPoint):
        owners[_local(point)] = (point, Label.AHU, ahu_id, None)
    for part in graph.objects(ahu_node, _BRICK.hasPart):
        for point in graph.objects(part, _BRICK.hasPoint):
            owners[_local(point)] = (point, Label.AHU, ahu_id, _local(part))
    for zone in zones:
        for point in graph.objects(zone, _BRICK.hasPoint):
            owners[_local(point)] = (point, Label.ZONE, f"{BUILDING_ID}:{_local(zone)}", None)

    point_rows: list[dict[str, object]] = []
    links: dict[Label, list[dict[str, object]]] = {Label.AHU: [], Label.ZONE: []}
    for column, (node, label, owner, part) in sorted(owners.items()):
        meta = POINTS[column]
        if not include_non_basic and not meta.basic:
            continue
        point_rows.append(
            {
                "id": _pid(column),
                "name": column,
                "stream_id": column,
                "brick_class": _brick_class(graph, node),
                "part": part,
                "part_class": meta.part_class,
                "unit": meta.unit,
                "basic": meta.basic,
                "quality": meta.quality,
                "quality_note": meta.quality_note,
            }
        )
        links[label].append({"src": _pid(column), "dst": owner})
    merge_nodes(db, Label.POINT, point_rows)
    for label, rows in links.items():
        merge_relationships(db, Rel.POINT_OF, Label.POINT, label, rows)
    return {"zones": len(zone_rows), "points": len(point_rows)}


UNITS = {column: meta.unit for column, meta in POINTS.items()}
"""Logged unit of every column; the graph's points carry the same, so the engine converts."""


def read_scenario(path: Path, columns: Sequence[str], *, si: bool = False) -> pd.DataFrame:
    """Read the named columns of one SDAHU CSV, indexed by local standard time.

    Values are as logged (temperatures in Fahrenheit) unless ``si`` is set: the rule engine
    converts by the unit on each graph point, so the evaluation feeds it the raw file.
    """
    table = pacsv.read_csv(path, convert_options=pacsv.ConvertOptions(include_columns=["Datetime", *columns]))
    frame = table.to_pandas()
    index = pd.DatetimeIndex(pd.to_datetime(frame.pop("Datetime"))).tz_localize(LBNL_TZ)
    frame.index = index
    frame = frame.astype(float)
    return to_si(frame, UNITS) if si else frame
