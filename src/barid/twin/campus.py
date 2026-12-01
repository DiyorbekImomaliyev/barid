"""The QA-DOH campus as a property graph: topology, timetable, calendar and day profiles.

The campus is fictional ("QA-DOH Campus", Education City coordinates, no real university)
and every load in it is simulated (:mod:`barid.twin.simulate`); the Site node says so with
``simulated: true`` and a provenance note. Node ids are the ids of the scenario file, and a
Point's ``stream_id`` is its id in ``stores/timeseries/qa-doh-campus/``.

Conventions other stages rely on
    * ``brick_class`` is a Brick local name (``Supply_Air_Temperature_Sensor``); classes from
      other namespaces carry a prefix (``rec:Classroom``, ``barid:Energy_Transfer_Station``).
      A point that describes part of its equipment also has ``part_class`` (``Supply_Fan``).
    * Weekdays are ISO (Monday 1 ... Sunday 7), as Cypher's ``date.dayOfWeek``: the Qatari
      weekend is ``weekend_dows = [5, 6]``. The library also opens on term Saturdays, so its
      building overrides that with ``[5]``.
    * Events carry ``start`` (inclusive) and ``end`` (exclusive) as datetimes at local
      midnight, plus inclusive ``first_day`` / ``last_day`` dates for people.
    * ``SCHEDULED_IN`` has one relationship per weekly meeting (``dow``, ``start_min``,
      ``end_min``, ``regime``), so the store helpers' MERGE-by-endpoints is not used for it.
    * DayProfile ``shape`` is the day's hourly chilled-water use divided by its total (24
      values); a day with no use gets a flat shape and ``idle: true``.
    * Every AHU and FCU ``FOLLOWS_SCHEDULE`` an OperatingSchedule its building
      ``HAS_OPERATING_SCHEDULE``: the hours it is meant to run, as ``<day type>_start_min`` /
      ``<day type>_end_min`` lists (minutes after local midnight, one entry per window, empty
      when off) for the day types ``term``, ``break``, ``ramadan``, ``saturday`` and ``closed``.
      A date takes the first day type of ``precedence`` that applies to it (see
      :data:`DAY_TYPE_PRECEDENCE`), so a term Saturday in Ramadan keeps Saturday hours. A
      schedule with a setback also has ``<day type>_setback_c``: within that day type's hours,
      a zone nobody occupies all day is held at this setpoint instead of the occupied one.
    * ``FOLLOWS_SCHEDULE`` is versioned: its ``from`` and ``until`` DATE properties (both
      inclusive, a missing bound unbounded) say when the unit keeps those hours, and at most one
      edge of a unit is in force on any date. A schedule-change intervention closes the old edge
      on the eve of its date and opens one to the new schedule, whose node has
      ``effective_from``; the old node gets ``effective_until`` once no unit follows it after.

What the graph deliberately does NOT contain: the planted scenarios S1-S5 (they are the
evaluation's answers) and any raw time series (ADR-002). The interventions are written by
:func:`write_interventions`, the store's first post-build hook, as the operator's approvals.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Iterator
from typing import Any

import numpy as np
import relate

from barid.features.calendar import EID_DAYS, QATAR, WORK_BAN, hijri_date, islamic_year, public_holidays
from barid.schema import stamp_labels
from barid.schema.vocabulary import Label, Rel
from barid.store import merge_nodes, merge_relationships
from barid.twin.layout import USES
from barid.twin.outputs import weather_stream_info
from barid.twin.scenario import CampusScenario, Intervention
from barid.twin.simulate import TR_KW, SimulationResult, StreamInfo, ahu_meter_id
from barid.twin.timetable import DayInfo, campus_closures

__all__ = [
    "DAY_TYPE_PRECEDENCE",
    "build_graph",
    "campus_events",
    "day_profile_rows",
    "operating_schedule_rows",
    "provenance",
    "schedule_id",
    "season",
    "write_interventions",
]

Row = dict[str, Any]


def provenance(campus: CampusScenario) -> str:
    """The Site node's provenance note, naming the simulated period of this store."""
    return (
        "Fictional campus authored by Barid. Topology, timetable and planted faults come from "
        "src/barid/twin/scenarios/doha_campus.yaml; meters and points are simulated hourly from "
        f"{campus.start.isoformat()} to {campus.end.isoformat()} by barid.twin.simulate from ERA5 "
        "reanalysis for Doha (Copernicus Climate Change Service, via Open-Meteo, CC BY 4.0). "
        "Not measured data."
    )


RAMADAN_WORK_MIN = (9 * 60, 14 * 60)
"""Qatar's working day during Ramadan, 09:00-14:00 (the campus BMS follows it)."""
ETS_DESIGN_DELTA_T_C = 8.0
ETS_DESIGN_SUPPLY_C = 6.5
WEEKEND_DOWS = [5, 6]
SATURDAY_OPEN_WEEKEND_DOWS = [5]
METER_CLASSES = frozenset(
    {"Building_Chilled_Water_Meter", "Building_Electrical_Meter", "Chilled_Water_Meter", "Electrical_Meter"}
)
"""Streams of these Brick classes become Meter nodes; every other stream is a Point."""

_EVENT_STATEMENT = (
    "UNWIND $rows AS r MERGE (e:Event {id: r.id}) "
    "SET e += r.props, e.start = datetime(r.start), e.end = datetime(r.end), "
    "e.first_day = date(r.first_day), e.last_day = date(r.last_day)"
)
_SCHEDULE_STATEMENT = (
    "UNWIND $rows AS r MATCH (c:Course {id: r.src}), (room:Room {id: r.dst}) "
    "MERGE (c)-[s:SCHEDULED_IN {dow: r.dow, start_min: r.start_min, end_min: r.end_min, "
    "regime: r.regime}]->(room)"
)
_PROFILE_STATEMENT = (
    "UNWIND $rows AS r MERGE (d:DayProfile {id: r.id}) "
    "SET d += r.props, d.day = date(r.day), d.shape = vector(r.shape, 24, FLOAT32)"
)
_LOCATION_STATEMENT = (
    "UNWIND $rows AS r MATCH (n {id: r.id}) WHERE n:Site OR n:Building OR n:WeatherStation "
    "SET n.location = point({latitude: r.lat, longitude: r.lon})"
)


def season(day: dt.date) -> str:
    """Doha cooling season of a day: summer (Jun-Sep), shoulder (Apr, May, Oct, Nov), winter."""
    if 6 <= day.month <= 9:
        return "summer"
    return "shoulder" if day.month in {4, 5, 10, 11} else "winter"


def _batched(db: relate.Connection, statement: str, rows: list[Row], size: int = 2000) -> int:
    for i in range(0, len(rows), size):
        db.execute(statement, {"rows": rows[i : i + size]}).consume()
    return len(rows)


# --------------------------------------------------------------------------- places


def _places(db: relate.Connection, campus: CampusScenario, result: SimulationResult) -> dict[str, int]:
    site, station = campus.site, campus.weather_station
    merge_nodes(
        db,
        Label.SITE,
        [
            {
                "id": site.id,
                "name": site.name,
                "tz": site.tz,
                "lat": site.lat,
                "lon": site.lon,
                "weekend_dows": WEEKEND_DOWS,
                "brick_class": "Site",
                "simulated": True,
                "provenance": provenance(campus),
                "scenario": campus.id,
                "scenario_version": campus.version,
            }
        ],
    )
    merge_nodes(
        db,
        Label.WEATHER_STATION,
        [
            {
                "id": station.id,
                "name": station.name,
                "lat": station.lat,
                "lon": station.lon,
                "brick_class": "Weather_Station",
                "source": "ERA5 reanalysis (Hersbach et al. 2020) via Open-Meteo",
                "licence": "CC BY 4.0",
            }
        ],
    )
    gross = dict(zip(result.layout.building_ids, result.layout.building_gross_m2.tolist(), strict=True))
    buildings, floors, zones, rooms = [], [], [], []
    has_floor, has_zone, has_room = [], [], []
    for b in campus.buildings:
        saturday = any(campus.schedules[a.schedule].saturday for a in b.ahus)
        buildings.append(
            {
                "id": b.id,
                "name": b.name,
                "code": b.code,
                "use_type": b.use_type,
                "floor_area_m2": float(gross[b.id]),
                "net_area_m2": float(b.net_area_m2),
                "year_built": b.year_built,
                "lat": b.lat,
                "lon": b.lon,
                "brick_class": "Building",
                "weekend_dows": SATURDAY_OPEN_WEEKEND_DOWS if saturday else WEEKEND_DOWS,
            }
        )
        for floor in b.floors:
            floors.append(
                {
                    "id": floor.id,
                    "name": f"{b.name}, level {floor.level}",
                    "level": floor.level,
                    "brick_class": "Floor",
                }
            )
            has_floor.append({"src": b.id, "dst": floor.id})
            for zone in floor.zones:
                zones.append(
                    {
                        "id": zone.id,
                        "area_m2": float(zone.area_m2),
                        "setpoint_c": campus.setpoints.occupied_c,
                        "unoccupied_setpoint_c": campus.setpoints.unoccupied_c,
                        "brick_class": "HVAC_Zone",
                    }
                )
                has_zone.append({"src": floor.id, "dst": zone.id})
                for room in zone.rooms:
                    rooms.append(
                        {
                            "id": room.id,
                            "name": room.name,
                            "use": room.use,
                            "area_m2": float(room.area_m2),
                            "capacity": int(room.capacity),
                            "brick_class": USES[room.use].brick_class,
                        }
                    )
                    has_room.append({"src": zone.id, "dst": room.id})
    merge_nodes(db, Label.BUILDING, buildings)
    merge_nodes(db, Label.FLOOR, floors)
    merge_nodes(db, Label.ZONE, zones)
    merge_nodes(db, Label.ROOM, rooms)
    merge_relationships(
        db, Rel.LOCATED_AT, Label.BUILDING, Label.SITE, [{"src": b["id"], "dst": site.id} for b in buildings]
    )
    merge_relationships(
        db, Rel.NEAREST_STATION, Label.SITE, Label.WEATHER_STATION, [{"src": site.id, "dst": station.id}]
    )
    merge_relationships(db, Rel.HAS_FLOOR, Label.BUILDING, Label.FLOOR, has_floor)
    merge_relationships(db, Rel.HAS_ZONE, Label.FLOOR, Label.ZONE, has_zone)
    merge_relationships(db, Rel.HAS_ROOM, Label.ZONE, Label.ROOM, has_room)
    located = [
        {"id": site.id, "lat": site.lat, "lon": site.lon},
        {"id": station.id, "lat": station.lat, "lon": station.lon},
    ]
    located += [{"id": b["id"], "lat": b["lat"], "lon": b["lon"]} for b in buildings]
    _batched(db, _LOCATION_STATEMENT, located)
    return {"Building": len(buildings), "Floor": len(floors), "Zone": len(zones), "Room": len(rooms)}


# --------------------------------------------------------------------------- plant and HVAC


def _hvac(db: relate.Connection, campus: CampusScenario, result: SimulationResult) -> dict[str, int]:
    plant, layout, sizing = campus.plant, result.layout, result.sizing
    storage = plant.storage
    merge_nodes(
        db,
        Label.COOLING_PLANT,
        [
            {
                "id": plant.id,
                "name": plant.name,
                "capacity_tr": float(plant.capacity_tr),
                "brick_class": "Chiller_Plant",
            }
        ],
    )
    merge_nodes(
        db,
        Label.THERMAL_STORAGE,
        [
            {
                "id": storage.id,
                "capacity_tr_h": round(storage.capacity_kwh_th / TR_KW, 1),
                "capacity_kwh_th": float(storage.capacity_kwh_th),
                "max_rate_kw_th": float(storage.max_rate_kw_th),
                "discharge_hours": list(storage.discharge_hours),
                "charge_hours": list(storage.charge_hours),
                "brick_class": "Chilled_Water_Thermal_Energy_Storage_Tank",
            }
        ],
    )
    merge_relationships(
        db, Rel.BUFFERS, Label.THERMAL_STORAGE, Label.COOLING_PLANT, [{"src": storage.id, "dst": plant.id}]
    )
    ets_rows, ahus, vavs, fcus = [], [], [], []
    supplies_ets, serves_building, ahu_supply, fcu_supply, feeds, vav_serves, fcu_serves = (
        [],
        [],
        [],
        [],
        [],
        [],
        [],
    )
    for b in campus.buildings:
        ets = b.ets.id
        ets_rows.append(
            {
                "id": ets,
                "contracted_tr": float(b.ets.contracted_tr),
                "design_delta_t_c": ETS_DESIGN_DELTA_T_C,
                "design_supply_c": ETS_DESIGN_SUPPLY_C,
                "brick_class": "barid:Energy_Transfer_Station",
            }
        )
        supplies_ets.append({"src": plant.id, "dst": ets})
        serves_building.append({"src": ets, "dst": b.id})
        for ahu in b.ahus:
            u = layout.unit_index(ahu.id)
            ahus.append(
                {
                    "id": ahu.id,
                    "name": ahu.name,
                    "schedule": ahu.schedule,
                    "outdoor_air": ahu.outdoor_air,
                    "cooling_capacity_kw": round(float(sizing.unit_capacity_w[u]) / 1000.0, 1),
                    "design_flow_m3_s": round(float(sizing.unit_design_flow_m3_s[u]), 2),
                    "brick_class": "AHU",
                }
            )
            ahu_supply.append({"src": ets, "dst": ahu.id})
        for _, zone in b.zones():
            if zone.is_fcu:
                u = layout.unit_index(zone.terminal_id)
                fcus.append(
                    {
                        "id": zone.terminal_id,
                        "schedule": zone.schedule or "office",
                        "cooling_capacity_kw": round(float(sizing.unit_capacity_w[u]) / 1000.0, 1),
                        "brick_class": "FCU",
                    }
                )
                fcu_supply.append({"src": ets, "dst": zone.terminal_id})
                fcu_serves.append({"src": zone.terminal_id, "dst": zone.id})
            else:
                vavs.append({"id": zone.terminal_id, "brick_class": "VAV"})
                feeds.append({"src": zone.served_by, "dst": zone.terminal_id})
                vav_serves.append({"src": zone.terminal_id, "dst": zone.id})
    merge_nodes(db, Label.ETS, ets_rows)
    merge_nodes(db, Label.AHU, ahus)
    merge_nodes(db, Label.VAV, vavs)
    merge_nodes(db, Label.FCU, fcus)
    merge_relationships(db, Rel.SUPPLIES_ETS, Label.COOLING_PLANT, Label.ETS, supplies_ets)
    merge_relationships(db, Rel.SERVES_BUILDING, Label.ETS, Label.BUILDING, serves_building)
    merge_relationships(db, Rel.CHW_SUPPLIES, Label.ETS, Label.AHU, ahu_supply)
    merge_relationships(db, Rel.CHW_SUPPLIES, Label.ETS, Label.FCU, fcu_supply)
    merge_relationships(db, Rel.FEEDS, Label.AHU, Label.VAV, feeds)
    merge_relationships(db, Rel.SERVES, Label.VAV, Label.ZONE, vav_serves)
    merge_relationships(db, Rel.SERVES, Label.FCU, Label.ZONE, fcu_serves)
    return {"ETS": len(ets_rows), "AHU": len(ahus), "VAV": len(vavs), "FCU": len(fcus)}


# --------------------------------------------------------------------------- points and meters


def _owner_labels(campus: CampusScenario) -> dict[str, Label]:
    """The label of every node a stream can belong to, by id."""
    owners: dict[str, Label] = {
        campus.weather_station.id: Label.WEATHER_STATION,
        campus.plant.id: Label.COOLING_PLANT,
    }
    for b in campus.buildings:
        owners[b.id] = Label.BUILDING
        owners[b.ets.id] = Label.ETS
        owners.update({a.id: Label.AHU for a in b.ahus})
        owners.update({z.id: Label.ZONE for _, z in b.zones()})
    return owners


def _points_and_meters(
    db: relate.Connection, campus: CampusScenario, result: SimulationResult
) -> dict[str, int]:
    owners = _owner_labels(campus)
    infos: list[StreamInfo] = [*result.stream_info.values(), *weather_stream_info(campus.weather_station.id)]
    meters = [i for i in infos if i.brick_class in METER_CLASSES]
    points = [i for i in infos if i.brick_class not in METER_CLASSES]
    merge_nodes(
        db,
        Label.METER,
        [
            {
                "id": m.stream_id,
                "stream_id": m.stream_id,
                "kind": m.kind,
                "unit": m.unit,
                "interval": "PT1H",
                "brick_class": m.brick_class,
                "simulated": True,
            }
            for m in meters
        ],
    )
    unit_of = {ahu_meter_id(a.id): a.id for b in campus.buildings for a in b.ahus}
    for label in (Label.BUILDING, Label.COOLING_PLANT):
        rows = [
            {"src": m.stream_id, "dst": m.building}
            for m in meters
            if m.stream_id not in unit_of and owners[m.building] is label
        ]
        merge_relationships(db, Rel.METERS, Label.METER, label, rows)
    merge_relationships(
        db, Rel.METERS, Label.METER, Label.AHU, [{"src": m, "dst": a} for m, a in unit_of.items()]
    )
    rows: list[Row] = []
    for p in points:
        row: Row = {
            "id": p.stream_id,
            "stream_id": p.stream_id,
            "kind": p.kind,
            "unit": p.unit,
            "brick_class": p.brick_class,
        }
        if p.part_class:
            row["part_class"] = p.part_class
        row["simulated"] = owners[p.entity] is not Label.WEATHER_STATION
        rows.append(row)
    merge_nodes(db, Label.POINT, rows)
    for label in sorted({owners[p.entity] for p in points}):
        edges = [{"src": p.stream_id, "dst": p.entity} for p in points if owners[p.entity] is label]
        merge_relationships(db, Rel.POINT_OF, Label.POINT, label, edges)
    return {"Meter": len(meters), "Point": len(points)}


# --------------------------------------------------------------------------- timetable


def _courses(db: relate.Connection, result: SimulationResult) -> dict[str, int]:
    courses = [
        {
            "id": c.id,
            "code": c.code,
            "title": c.title,
            "building": c.building,
            "enrolment": c.enrolment,
            "summer": c.summer,
        }
        for c in result.courses
    ]
    merge_nodes(db, Label.COURSE, courses)
    meetings = [
        {
            "src": c.id,
            "dst": c.room,
            "dow": m.dow,
            "start_min": m.start_min,
            "end_min": m.end_min,
            "regime": m.regime,
        }
        for c in result.courses
        for m in c.meetings
    ]
    _batched(db, _SCHEDULE_STATEMENT, meetings)
    return {"Course": len(courses), "SCHEDULED_IN": len(meetings)}


# --------------------------------------------------------------------------- calendar


def _event(
    event_id: str, kind: str, name: str, days: tuple[dt.date, dt.date], tz_offset: str, **props: Any
) -> Row:
    first, last = days
    end = last + dt.timedelta(days=1)
    return {
        "id": event_id,
        "start": f"{first.isoformat()}T00:00:00{tz_offset}",
        "end": f"{end.isoformat()}T00:00:00{tz_offset}",
        "first_day": first.isoformat(),
        "last_day": last.isoformat(),
        "props": {"kind": kind, "name": name, **props},
    }


def _runs(days: Iterable[dt.date]) -> Iterator[tuple[dt.date, dt.date]]:
    """Consecutive runs of days as (first, last)."""
    ordered = sorted(set(days))
    if not ordered:
        return
    first = prev = ordered[0]
    for day in ordered[1:]:
        if day - prev > dt.timedelta(days=1):
            yield first, prev
            first = day
        prev = day
    yield first, prev


def campus_events(campus: CampusScenario, tz_offset: str = "+03:00") -> list[Row]:
    """Calendar events affecting the site over the scenario period.

    Ramadan and Eid dates are the override-aware dates of :mod:`barid.features.calendar`
    (announced Qatari dates where available); public holidays come from the ``holidays``
    package; the summer outdoor-work ban is Qatar's midday ban (1 Jun - 15 Sep, 10:00-15:30);
    academic terms and Eid closures come from the scenario file.
    """
    start, end = campus.start, campus.end
    events: list[Row] = []
    for hijri_year in range(hijri_date(start)[0], hijri_date(end)[0] + 1):
        year = islamic_year(hijri_year)
        ramadan_last = year.eid_al_fitr - dt.timedelta(days=1)
        if year.ramadan_start <= end and ramadan_last >= start:
            events.append(
                _event(
                    f"EV-RAMADAN-{hijri_year}",
                    "ramadan",
                    f"Ramadan {hijri_year}",
                    (year.ramadan_start, ramadan_last),
                    tz_offset,
                    hijri_year=hijri_year,
                    work_start_min=RAMADAN_WORK_MIN[0],
                    work_end_min=RAMADAN_WORK_MIN[1],
                    confirmed="ramadan_start" in year.confirmed,
                )
            )
        for which, first, name in (
            ("fitr", year.eid_al_fitr, "Eid al-Fitr"),
            ("adha", year.eid_al_adha, "Eid al-Adha"),
        ):
            last = first + dt.timedelta(days=EID_DAYS - 1)
            if first <= end and last >= start:
                events.append(
                    _event(
                        f"EV-EID-{which.upper()}-{hijri_year}",
                        "eid",
                        f"{name} {hijri_year}",
                        (first, last),
                        tz_offset,
                        hijri_year=hijri_year,
                        confirmed=f"eid_al_{which}" in year.confirmed,
                    )
                )
    years = range(start.year, end.year + 1)
    for day, name in sorted(public_holidays(QATAR, years).items()):
        if start <= day <= end and "Eid" not in name:
            events.append(
                _event(f"EV-HOLIDAY-{day.isoformat()}", "public_holiday", name, (day, day), tz_offset)
            )
    for year in years:
        first = dt.date(year, *WORK_BAN.first_day)
        last = dt.date(year, *WORK_BAN.last_day)
        events.append(
            _event(
                f"EV-WORK-BAN-{year}",
                "outdoor_work_ban",
                f"Midday outdoor work ban {year}",
                (first, last),
                tz_offset,
                daily_start_min=WORK_BAN.start.hour * 60 + WORK_BAN.start.minute,
                daily_end_min=WORK_BAN.end.hour * 60 + WORK_BAN.end.minute,
            )
        )
    for term in campus.academic_terms:
        events.append(
            _event(
                f"EV-{term.id}",
                "academic_term",
                term.name,
                (term.start, term.end),
                tz_offset,
                term_kind=term.kind,
            )
        )
    closures = campus_closures(campus)
    for first, last in _runs(d for d in closures if start <= d <= end):
        reasons = sorted({closures[first + dt.timedelta(days=i)] for i in range((last - first).days + 1)})
        events.append(
            _event(
                f"EV-CLOSURE-{first.isoformat()}",
                "holiday",
                "Campus closed: " + "; ".join(reasons),
                (first, last),
                tz_offset,
            )
        )
    return events


def _events(db: relate.Connection, campus: CampusScenario) -> dict[str, int]:
    events = campus_events(campus)
    _batched(db, _EVENT_STATEMENT, events)
    merge_relationships(
        db, Rel.AFFECTS, Label.EVENT, Label.SITE, [{"src": e["id"], "dst": campus.site.id} for e in events]
    )
    return {"Event": len(events)}


# --------------------------------------------------------------------------- day profiles


def day_profile_rows(result: SimulationResult) -> list[Row]:
    """One DayProfile per chilled-water meter and day: daily total and 24-value hourly shape."""
    days: tuple[DayInfo, ...] = result.days
    meters = sorted(k for k, i in result.stream_info.items() if i.kind == "chilledwater")
    rows: list[Row] = []
    for meter in meters:
        info = result.stream_info[meter]
        daily = result.streams[meter].reshape(len(days), 24)
        for d, day in enumerate(days):
            values = np.maximum(daily[d], 0.0)
            total = float(values.sum())
            idle = total <= 0.0
            shape = np.full(24, 1.0 / 24.0) if idle else values / total
            rows.append(
                {
                    "id": f"{meter}:{day.day.isoformat()}",
                    "day": day.day.isoformat(),
                    "shape": [round(float(v), 6) for v in shape],
                    "props": {
                        "meter": meter,
                        "kwh": round(total, 1),
                        "peak_kwh": round(float(values.max()), 1),
                        "building": info.building,
                        "season": season(day.day),
                        "dow": day.day.isoweekday(),
                        "day_type": day.day_type,
                        "regime": day.regime,
                        "idle": idle,
                        "simulated": True,
                    },
                }
            )
    return rows


def _day_profiles(db: relate.Connection, result: SimulationResult) -> dict[str, int]:
    rows = day_profile_rows(result)
    _batched(db, _PROFILE_STATEMENT, rows, size=1000)
    merge_relationships(
        db,
        Rel.HAS_DAY,
        Label.METER,
        Label.DAY_PROFILE,
        [{"src": r["props"]["meter"], "dst": r["id"]} for r in rows],
    )
    return {"DayProfile": len(rows)}


# --------------------------------------------------------------------------- operating hours

DAY_TYPE_PRECEDENCE = ("closed", "saturday", "ramadan", "term", "break")
"""How a date resolves to a day type (as :func:`barid.twin.timetable.day_calendar` does):
``closed`` for Fridays, holidays, campus closures and Saturdays outside term; ``saturday`` for
term Saturdays, Ramadan included; ``ramadan`` for other Ramadan days; then ``term`` or
``break`` by the academic calendar."""


def operating_schedule_rows(campus: CampusScenario) -> tuple[list[Row], list[Row], list[tuple[Label, Row]]]:
    """Schedule nodes, building links and equipment links for every schedule in use.

    One node per building and schedule name, because a building's AHUs can keep different
    hours (the engineering laboratories against its classrooms).
    """
    nodes: dict[str, Row] = {}
    owns: list[Row] = []
    follows: list[tuple[Label, Row]] = []
    for b in campus.buildings:
        for label, unit, name in _schedule_users(campus, b.id):
            sid = schedule_id(b.id, name)
            if sid not in nodes:
                nodes[sid] = _schedule_row(campus, b.id, name)
                owns.append({"src": b.id, "dst": sid})
            follows.append((label, {"src": unit, "dst": sid}))
    return list(nodes.values()), owns, follows


def schedule_id(building: str, name: str) -> str:
    """The OperatingSchedule node id of a building's schedule ``name``."""
    return f"{building}:SCHEDULE:{name}"


def _schedule_users(campus: CampusScenario, building: str) -> list[tuple[Label, str, str]]:
    """``(label, unit id, schedule name)`` of every AHU and FCU of the building, as designed."""
    b = next(b for b in campus.buildings if b.id == building)
    users: list[tuple[Label, str, str]] = [(Label.AHU, a.id, a.schedule) for a in b.ahus]
    users += [(Label.FCU, z.terminal_id, z.schedule or "office") for _, z in b.zones() if z.is_fcu]
    return users


def _schedule_row(campus: CampusScenario, building: str, name: str) -> Row:
    table = campus.schedules[name]
    row: Row = {
        "id": schedule_id(building, name),
        "name": name,
        "building": building,
        "precedence": list(DAY_TYPE_PRECEDENCE),
    }
    for day_type in DAY_TYPE_PRECEDENCE:
        windows = table.windows(day_type)
        row[f"{day_type}_start_min"] = [w[0] for w in windows]
        row[f"{day_type}_end_min"] = [w[1] for w in windows]
    for day_type in table.setback:
        row[f"{day_type}_setback_c"] = campus.setpoints.unoccupied_c
    return row


def _operating_schedules(db: relate.Connection, campus: CampusScenario) -> dict[str, int]:
    nodes, owns, follows = operating_schedule_rows(campus)
    merge_nodes(db, Label.OPERATING_SCHEDULE, nodes)
    merge_relationships(db, Rel.HAS_OPERATING_SCHEDULE, Label.BUILDING, Label.OPERATING_SCHEDULE, owns)
    for label in (Label.AHU, Label.FCU):
        rows = [row for owner, row in follows if owner == label]
        merge_relationships(db, Rel.FOLLOWS_SCHEDULE, label, Label.OPERATING_SCHEDULE, rows)
    return {"OperatingSchedule": len(nodes)}


# --------------------------------------------------------------------------- interventions

_INTERVENTION_STATEMENT = (
    "UNWIND $rows AS r MERGE (i:Intervention {id: r.id}) SET i += r.props, i.start = date(r.start)"
)
_EFFECTIVE_STATEMENT = (
    f"MATCH (s:`{Label.OPERATING_SCHEDULE}` {{id: $id}}) "
    "SET s.effective_from = coalesce(date($effective_from), s.effective_from), "
    "s.effective_until = coalesce(date($effective_until), s.effective_until)"
)


def _version_statement(unit: Label) -> str:
    """Close a unit's edge to the replaced schedule on the eve and open one to the new schedule."""
    return (
        f"UNWIND $rows AS r "
        f"MATCH (u:`{unit}` {{id: r.unit}})-[old:`{Rel.FOLLOWS_SCHEDULE}`]->"
        f"(:`{Label.OPERATING_SCHEDULE}` {{id: r.replaces}}) "
        f"MATCH (new:`{Label.OPERATING_SCHEDULE}` {{id: r.schedule}}) "
        f"SET old.until = date(r.until) "
        f"MERGE (u)-[v:`{Rel.FOLLOWS_SCHEDULE}`]->(new) SET v.from = date(r.from)"
    )


def _schedule_change(db: relate.Connection, campus: CampusScenario, item: Intervention) -> None:
    """Version the schedule edges of the units ``item`` moves to a new schedule.

    The new schedule's node is created in force from the intervention's date; the replaced
    node is marked as no longer in force only when every unit that followed it has moved.
    """
    name, replaces = item.text("schedule"), item.text("replaces")
    new_id, old_id = schedule_id(item.building, name), schedule_id(item.building, replaces)
    eve = (item.date - dt.timedelta(days=1)).isoformat()
    merge_nodes(db, Label.OPERATING_SCHEDULE, [_schedule_row(campus, item.building, name)])
    merge_relationships(
        db,
        Rel.HAS_OPERATING_SCHEDULE,
        Label.BUILDING,
        Label.OPERATING_SCHEDULE,
        [{"src": item.building, "dst": new_id}],
    )
    users = _schedule_users(campus, item.building)
    moved = set(item.entities["equipment"])
    followers = {unit for _, unit, n in users if n == replaces}
    effective: dict[str, tuple[str | None, str | None]] = {new_id: (item.date.isoformat(), None)}
    if followers <= moved:
        effective[old_id] = (None, eve)
    for sid, (first, last) in effective.items():
        db.execute(
            _EFFECTIVE_STATEMENT, {"id": sid, "effective_from": first, "effective_until": last}
        ).consume()
    for label in (Label.AHU, Label.FCU):
        rows = [
            {
                "unit": unit,
                "replaces": old_id,
                "schedule": new_id,
                "until": eve,
                "from": item.date.isoformat(),
            }
            for owner, unit, _ in users
            if owner == label and unit in moved
        ]
        _batched(db, _version_statement(label), rows)


def _unit_labels(campus: CampusScenario) -> dict[str, Label]:
    return {unit: label for b in campus.buildings for label, unit, _ in _schedule_users(campus, b.id)}


def write_interventions(db: relate.Connection, campus: CampusScenario) -> dict[str, int]:
    """Write each scenario intervention as approved, ``APPLIED_TO`` what it changes.

    The twin plays the operator: the fix was approved and applied on its date, which is
    what M&V then verifies (``Intervention -[:VERIFIED_BY]-> Outcome``). A schedule change
    also versions the ``FOLLOWS_SCHEDULE`` edges of its units, so the graph shows which hours
    each unit was meant to keep on every date. New nodes are stamped like the rest of the graph.
    """
    rows: list[Row] = []
    applied: dict[Label, list[Row]] = {Label.ZONE: [], Label.BUILDING: [], Label.AHU: [], Label.FCU: []}
    units = _unit_labels(campus)
    for item in campus.interventions:
        mv = {k: v for k, v in item.mv.items() if isinstance(v, str)}
        windows = {k: v for k, v in item.mv.items() if not isinstance(v, str)}
        props: Row = {
            "title": item.title,
            "action": " ".join(item.action.split()),
            "status": "approved",
            "kind": item.kind,
            "fixes": item.fixes,
            "building": item.building,
            "simulated": True,
            **{f"param_{k}": v for k, v in item.params.items()},
            **{f"mv_{k}": v for k, v in mv.items()},
            **{
                f"mv_{k}_{edge}": d.isoformat()
                for k, w in windows.items()
                for edge, d in zip(("start", "end"), w, strict=True)
            },
        }
        rows.append({"id": item.id, "start": item.date.isoformat(), "props": props})
        zones = item.entities.get("zones", ())
        equipment = item.entities.get("equipment", ())
        applied[Label.ZONE] += [{"src": item.id, "dst": z} for z in zones]
        for unit in equipment:
            applied[units[unit]].append({"src": item.id, "dst": unit})
        if not zones and not equipment:
            applied[Label.BUILDING].append({"src": item.id, "dst": item.building})
    _batched(db, _INTERVENTION_STATEMENT, rows)
    for label, links in applied.items():
        merge_relationships(db, Rel.APPLIED_TO, Label.INTERVENTION, label, links)
    for item in campus.interventions:
        if item.kind == "schedule_change":
            _schedule_change(db, campus, item)
    stamp_labels(db)
    return {"Intervention": len(rows)}


def build_graph(db: relate.Connection, result: SimulationResult) -> dict[str, int]:
    """Write the whole campus into ``db`` (idempotent: every write is a MERGE on ``id``).

    Every node leaves with its ``primary_label`` and, when it has an id, the ``Addressable``
    label (:func:`barid.schema.stamp_labels`), so the campus meets schema 2.0.0 as written.
    """
    campus = result.campus
    counts: dict[str, int] = {}
    counts |= _places(db, campus, result)
    counts |= _hvac(db, campus, result)
    counts |= _operating_schedules(db, campus)
    counts |= _points_and_meters(db, campus, result)
    counts |= _courses(db, result)
    counts |= _events(db, campus)
    counts |= _day_profiles(db, result)
    stamp_labels(db)
    return counts
