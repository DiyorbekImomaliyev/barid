"""Write the simulated QA-DOH hotel into a Relate store (graph schema 2.0.0).

Places (site, building, 28 floors, zones, rooms with every guest room a ``:GuestRoom:Room``),
the district plant, the ETS and every AHU, VAV box, fan coil and MAU with what each supplies
and serves, the two guest risers as ``Collection`` nodes holding their fan coils, a Point or
Meter per published stream, a DayProfile per chilled-water meter and day, the calendar, the
ballroom's bookings, every room stay and the work orders the hotel carried out (approved
``Intervention`` nodes, which M&V measures). Raw series stay in Parquet (ADR-002).

A stay is what a property-management system knows about a room, minus the guest: a status,
arrival and departure dates and a head count. No name, booking reference, contact detail or
nationality exists anywhere in the twin, so none can reach the graph. Stays are written for the
GRMS trend window, where the room points are (see :func:`stay_rows`).

The riser and MAU meters measure branches of the ETS's secondary circuit, so they meter the
ETS and carry the branch they measure (``branch``); the building's own meters meter the
building, as the agent's queries expect.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import numpy as np
import relate

from barid.features.calendar import EID_DAYS, QATAR, hijri_date, islamic_year, public_holidays
from barid.schema import stamp_labels
from barid.schema.vocabulary import Label, Rel
from barid.store import merge_nodes, merge_relationships
from barid.twin.hotel.scenario import HotelIntervention, HotelScenario
from barid.twin.hotel.series import ROOM_EVENTS, HotelSeries
from barid.twin.hotel.simulate import USES, HotelResult
from barid.twin.hotel.stays import ramadan_days, season
from barid.twin.outputs import weather_stream_info
from barid.twin.simulate import TR_KW, StreamInfo, ahu_meter_id

__all__ = [
    "build_hotel_graph",
    "hotel_day_profile_rows",
    "hotel_events",
    "hotel_provenance",
    "intervention_rows",
    "stay_rows",
]

Row = dict[str, Any]

ETS_DESIGN_DELTA_T_C = 8.0
ETS_DESIGN_SUPPLY_C = 6.5
WEEKEND_DOWS = [5, 6]
METER_CLASSES = frozenset(
    {"Building_Chilled_Water_Meter", "Building_Electrical_Meter", "Chilled_Water_Meter", "Electrical_Meter"}
)
TZ_OFFSET = "+03:00"
RISER_METER_ASSUMPTION = (
    "An assumption about the plant: a BTU meter on each guest riser, so a guest-room fix is measured "
    "where it is a large share of the load. Many hotels meter only the building."
)

_EVENT_STATEMENT = (
    "UNWIND $rows AS r MERGE (e:Event {id: r.id}) "
    "SET e += r.props, e.start = datetime(r.start), e.end = datetime(r.end), "
    "e.first_day = date(r.first_day), e.last_day = date(r.last_day)"
)
_STAY_STATEMENT = (
    "UNWIND $rows AS r MERGE (s:RoomStay {id: r.id}) "
    "SET s.status = r.status, s.arrive = date(r.arrive), s.depart = date(r.depart), s.guests = r.guests"
)
_KNOWN_NIGHTS_STATEMENT = (
    f"MATCH (r:{Label.GUEST_ROOM}) SET r.stays_from = date($first), r.stays_until = date($last)"
)
"""The nights a room's stays are known for: inside them a night with no stay is a vacant night."""
_PROFILE_STATEMENT = (
    "UNWIND $rows AS r MERGE (d:DayProfile {id: r.id}) "
    "SET d += r.props, d.day = date(r.day), d.shape = vector(r.shape, 24, FLOAT32)"
)
_LOCATION_STATEMENT = (
    "UNWIND $rows AS r MATCH (n {id: r.id}) WHERE n:Site OR n:Building OR n:WeatherStation OR n:CoolingPlant "
    "SET n.location = point({latitude: r.lat, longitude: r.lon})"
)


def hotel_provenance(hotel: HotelScenario) -> str:
    """The Site node's provenance note, naming the simulated period of this store."""
    return (
        "Fictional hotel authored by Barid. Topology, guest-room control, planted faults and work orders "
        "come from src/barid/twin/scenarios/doha_hotel.yaml; meters, points and room states are simulated "
        f"from {hotel.start.isoformat()} to {hotel.end.isoformat()} by barid.twin.hotel from ERA5 reanalysis "
        "for Doha (Copernicus Climate Change Service, via Open-Meteo, CC BY 4.0). Room stays, from "
        f"{hotel.grms.trend_from.isoformat()} (the GRMS trend window), carry a status and a head count "
        "only. Not measured data."
    )


def _batched(db: relate.Connection, statement: str, rows: list[Row], size: int = 2000) -> int:
    for i in range(0, len(rows), size):
        db.execute(statement, {"rows": rows[i : i + size]}).consume()
    return len(rows)


# --------------------------------------------------------------------------- places


def _places(db: relate.Connection, result: HotelResult) -> dict[str, int]:
    hotel = result.hotel
    site, station, b = hotel.site, hotel.weather_station, hotel.building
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
                "provenance": hotel_provenance(hotel),
                "scenario": hotel.id,
                "scenario_version": hotel.version,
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
    merge_nodes(
        db,
        Label.BUILDING,
        [
            {
                "id": b.id,
                "name": b.name,
                "code": b.code,
                "use_type": b.use_type,
                "floor_area_m2": float(b.gross_floor_area_m2),
                "keys": b.keys,
                "stars": b.stars,
                "year_built": b.year_built,
                "check_in_min": b.check_in,
                "check_out_min": b.check_out,
                "lat": b.lat,
                "lon": b.lon,
                "brick_class": "Building",
                "weekend_dows": WEEKEND_DOWS,
            }
        ],
    )
    floors, zones, rooms, guest_rooms, has_zone, has_room = _place_rows(result)
    merge_nodes(db, Label.FLOOR, floors)
    merge_nodes(db, Label.ZONE, zones)
    merge_nodes(db, Label.ROOM, rooms)
    merge_nodes(db, Label.ROOM, guest_rooms, extra_labels=(Label.GUEST_ROOM,))
    merge_relationships(db, Rel.LOCATED_AT, Label.BUILDING, Label.SITE, [{"src": b.id, "dst": site.id}])
    merge_relationships(
        db, Rel.NEAREST_STATION, Label.SITE, Label.WEATHER_STATION, [{"src": site.id, "dst": station.id}]
    )
    merge_relationships(
        db, Rel.HAS_FLOOR, Label.BUILDING, Label.FLOOR, [{"src": b.id, "dst": f["id"]} for f in floors]
    )
    merge_relationships(db, Rel.HAS_ZONE, Label.FLOOR, Label.ZONE, has_zone)
    merge_relationships(db, Rel.HAS_ROOM, Label.ZONE, Label.ROOM, has_room)
    located = [
        {"id": site.id, "lat": site.lat, "lon": site.lon},
        {"id": station.id, "lat": station.lat, "lon": station.lon},
        {"id": b.id, "lat": b.lat, "lon": b.lon},
        {"id": hotel.district_plant.id, "lat": hotel.district_plant.lat, "lon": hotel.district_plant.lon},
    ]
    _batched(db, _LOCATION_STATEMENT, located)
    return {
        "Building": 1,
        "Floor": len(floors),
        "Zone": len(zones),
        "Room": len(rooms) + len(guest_rooms),
        "GuestRoom": len(guest_rooms),
    }


def _place_rows(result: HotelResult) -> tuple[list[Row], ...]:
    """Floors, zones, rooms, guest rooms and the floor-zone and zone-room links."""
    hotel, layout = result.hotel, result.layout
    b, grms = hotel.building, hotel.grms
    floors: list[Row] = []
    zones: list[Row] = []
    rooms: list[Row] = []
    guest_rooms: list[Row] = []
    has_zone: list[Row] = []
    has_room: list[Row] = []
    for floor in b.podium:
        floors.append(
            {
                "id": floor.id,
                "name": f"{b.name}, level {floor.level}",
                "level": floor.level,
                "brick_class": "Floor",
            }
        )
        for zone in floor.zones:
            use = zone.rooms[0].use
            zones.append(
                {
                    "id": zone.id,
                    "area_m2": float(zone.area_m2),
                    "setpoint_c": USES[use].setpoint_c,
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
                        "capacity": room.capacity,
                        "brick_class": USES[room.use].brick_class,
                    }
                )
                has_room.append({"src": zone.id, "dst": room.id})
    corridor_m2 = float(b.guest_tower.corridor_m2)
    for level in b.guest_levels:
        floor, zone = b.floor_id(level), b.corridor_zone_id(level)
        floors.append(
            {"id": floor, "name": f"{b.name}, level {level}", "level": level, "brick_class": "Floor"}
        )
        zones.append(
            {
                "id": zone,
                "area_m2": corridor_m2,
                "setpoint_c": USES["corridor"].setpoint_c,
                "brick_class": "HVAC_Zone",
            }
        )
        has_zone.append({"src": floor, "dst": zone})
        rooms.append(
            {
                "id": f"{floor}-CORRIDOR",
                "name": f"Level {level} corridor",
                "use": "corridor",
                "area_m2": corridor_m2,
                "brick_class": USES["corridor"].brick_class,
            }
        )
        has_room.append({"src": zone, "dst": f"{floor}-CORRIDOR"})
    for r, room in enumerate(hotel.guest_rooms):
        zones.append(
            {
                "id": room.zone_id,
                "area_m2": float(layout.zone_area[r]),
                "setpoint_c": grms.default_comfort_c,
                "unoccupied_setpoint_c": round(grms.default_comfort_c + grms.rented_unoccupied.rise_k, 2),
                "unrented_setpoint_c": grms.unrented.setpoint_c,
                "brick_class": "HVAC_Zone",
            }
        )
        has_zone.append({"src": room.floor_id, "dst": room.zone_id})
        guest_rooms.append(
            {
                "id": room.room_id,
                "name": f"Room {room.number}",
                "number": room.number,
                "room_type": room.room_type,
                "has_balcony": room.balcony,
                "use": "guest_room",
                "area_m2": float(room.area_m2),
                "capacity": room.beds,
                "riser": room.riser,
                "brick_class": USES["guest_room"].brick_class,
            }
        )
        has_room.append({"src": room.zone_id, "dst": room.room_id})
    return floors, zones, rooms, guest_rooms, has_zone, has_room


# --------------------------------------------------------------------------- plant and HVAC


def _hvac(db: relate.Connection, result: HotelResult) -> dict[str, int]:
    hotel, layout, sizing = result.hotel, result.layout, result.sizing
    b, plant = hotel.building, hotel.district_plant
    ets = b.ets.id

    def kw(unit: str) -> float:
        return round(float(sizing.unit_capacity_w[layout.unit(unit)]) / 1000.0, 1)

    merge_nodes(
        db,
        Label.COOLING_PLANT,
        [
            {
                "id": plant.id,
                "name": plant.name,
                "district": True,
                "electricity_kwh_per_tr_h": plant.electricity_kwh_per_tr_h,
                "brick_class": "Chiller_Plant",
            }
        ],
    )
    merge_nodes(
        db,
        Label.ETS,
        [
            {
                "id": ets,
                "contracted_tr": float(b.ets.contracted_tr),
                "design_delta_t_c": ETS_DESIGN_DELTA_T_C,
                "design_supply_c": ETS_DESIGN_SUPPLY_C,
                "design_load_tr": round(sizing.building_design_w / 1000.0 / TR_KW, 1),
                "brick_class": "barid:Energy_Transfer_Station",
            }
        ],
    )
    merge_relationships(db, Rel.SUPPLIES_ETS, Label.COOLING_PLANT, Label.ETS, [{"src": plant.id, "dst": ets}])
    merge_relationships(db, Rel.SERVES_BUILDING, Label.ETS, Label.BUILDING, [{"src": ets, "dst": b.id}])
    ahus = [
        {
            "id": a.id,
            "name": a.name,
            "operation": a.operation,
            "cooling_capacity_kw": kw(a.id),
            "design_flow_m3_s": round(float(sizing.unit_design_flow_m3_s[layout.unit(a.id)]), 2),
            "heating_kw": float(a.heating_kw),
            "brick_class": "AHU",
        }
        for a in b.ahus
    ]
    maus = [
        {
            "id": m.id,
            "name": m.name,
            "serves_role": m.serves_role,
            "design_flow_m3_s": float(m.design_flow_m3_s),
            "supply_air_c": float(m.supply_c),
            "cooling_capacity_kw": round(float(sizing.mau_capacity_w[i]) / 1000.0, 1),
            "brick_class": "Makeup_Air_Unit",
        }
        for i, m in enumerate(b.maus)
    ]
    vavs: list[Row] = []
    fcus: list[Row] = []
    feeds: list[Row] = []
    serves_vav: list[Row] = []
    serves_fcu: list[Row] = []
    for _, zone in b.podium_zones():
        if zone.is_fcu:
            fcus.append(
                {"id": zone.terminal_id, "cooling_capacity_kw": kw(zone.terminal_id), "brick_class": "FCU"}
            )
            serves_fcu.append({"src": zone.terminal_id, "dst": zone.id})
        else:
            vavs.append({"id": zone.terminal_id, "brick_class": "VAV"})
            feeds.append({"src": zone.served_by, "dst": zone.terminal_id})
            serves_vav.append({"src": zone.terminal_id, "dst": zone.id})
    for level in b.guest_levels:
        zone = b.corridor_zone_id(level)
        fcus.append({"id": f"{zone}-FCU", "cooling_capacity_kw": kw(f"{zone}-FCU"), "brick_class": "FCU"})
        serves_fcu.append({"src": f"{zone}-FCU", "dst": zone})
    for room in hotel.guest_rooms:
        fcus.append(
            {
                "id": room.fcu_id,
                "cooling_capacity_kw": kw(room.fcu_id),
                "riser": room.riser,
                "brick_class": "FCU",
            }
        )
        serves_fcu.append({"src": room.fcu_id, "dst": room.zone_id})
    corridor_zones = [b.corridor_zone_id(level) for level in b.guest_levels]
    serves_mau = [{"src": b.guest_tower.corridor_mau, "dst": z} for z in corridor_zones]
    serves_mau += [{"src": b.guest_tower.corridor_mau, "dst": r.zone_id} for r in hotel.guest_rooms]
    serves_mau += [{"src": z.mau, "dst": z.id} for _, z in b.podium_zones() if z.mau is not None]
    risers = [
        {"id": r.id, "name": r.name, "brick_class": "Chilled_Water_Loop", "stacks": list(r.stacks)}
        for r in b.guest_tower.risers
    ]
    merge_nodes(db, Label.AHU, ahus)
    merge_nodes(db, Label.MAU, maus)
    merge_nodes(db, Label.VAV, vavs)
    merge_nodes(db, Label.FCU, fcus)
    merge_nodes(db, Label.COLLECTION, risers)
    merge_relationships(
        db, Rel.CHW_SUPPLIES, Label.ETS, Label.AHU, [{"src": ets, "dst": a["id"]} for a in ahus]
    )
    merge_relationships(
        db, Rel.CHW_SUPPLIES, Label.ETS, Label.MAU, [{"src": ets, "dst": m["id"]} for m in maus]
    )
    merge_relationships(
        db, Rel.CHW_SUPPLIES, Label.ETS, Label.FCU, [{"src": ets, "dst": f["id"]} for f in fcus]
    )
    merge_relationships(db, Rel.FEEDS, Label.AHU, Label.VAV, feeds)
    merge_relationships(db, Rel.SERVES, Label.VAV, Label.ZONE, serves_vav)
    merge_relationships(db, Rel.SERVES, Label.FCU, Label.ZONE, serves_fcu)
    merge_relationships(db, Rel.SERVES, Label.MAU, Label.ZONE, serves_mau)
    merge_relationships(
        db,
        Rel.HAS_PART,
        Label.COLLECTION,
        Label.FCU,
        [{"src": room.riser, "dst": room.fcu_id} for room in hotel.guest_rooms],
    )
    return {
        "ETS": 1,
        "AHU": len(ahus),
        "MAU": len(maus),
        "VAV": len(vavs),
        "FCU": len(fcus),
        "Collection": len(risers),
    }


# --------------------------------------------------------------------------- points and meters


def _owner_labels(result: HotelResult) -> dict[str, Label]:
    """The label of every node a stream can belong to, by id."""
    hotel = result.hotel
    b = hotel.building
    owners: dict[str, Label] = {
        hotel.weather_station.id: Label.WEATHER_STATION,
        b.id: Label.BUILDING,
        b.ets.id: Label.ETS,
    }
    owners |= {a.id: Label.AHU for a in b.ahus}
    owners |= {m.id: Label.MAU for m in b.maus}
    owners |= {r.id: Label.COLLECTION for r in b.guest_tower.risers}
    owners |= dict.fromkeys(result.layout.zone_ids, Label.ZONE)
    owners |= {r.room_id: Label.ROOM for r in hotel.guest_rooms}
    owners |= {r.fcu_id: Label.FCU for r in hotel.guest_rooms}
    return owners


def _points_and_meters(db: relate.Connection, result: HotelResult, series: HotelSeries) -> dict[str, int]:
    hotel = result.hotel
    b = hotel.building
    owners = _owner_labels(result)
    infos: list[tuple[StreamInfo, str]] = [(s.info, s.interval) for s in series.streams.values()]
    infos += [(i, "PT1H") for i in weather_stream_info(hotel.weather_station.id)]
    meters = [i for i, _ in infos if i.brick_class in METER_CLASSES]
    risers = {b.unit_meter_id(r.id): r.id for r in b.guest_tower.risers}
    branch = risers | {b.unit_meter_id(m.id): m.id for m in b.maus}
    on_ahu = {ahu_meter_id(a.id): a.id for a in b.ahus}
    rows: list[Row] = []
    for m in meters:
        row: Row = {
            "id": m.stream_id,
            "stream_id": m.stream_id,
            "kind": m.kind,
            "unit": m.unit,
            "interval": "PT1H",
            "brick_class": m.brick_class,
            "simulated": True,
        }
        if m.stream_id in branch:
            row["branch"] = branch[m.stream_id]
        if m.stream_id in risers:
            row["assumption"] = RISER_METER_ASSUMPTION
        rows.append(row)
    merge_nodes(db, Label.METER, rows)
    on_building = [m.stream_id for m in meters if m.stream_id not in branch and m.stream_id not in on_ahu]
    merge_relationships(
        db, Rel.METERS, Label.METER, Label.BUILDING, [{"src": m, "dst": b.id} for m in on_building]
    )
    merge_relationships(
        db, Rel.METERS, Label.METER, Label.AHU, [{"src": m, "dst": a} for m, a in on_ahu.items()]
    )
    merge_relationships(db, Rel.METERS, Label.METER, Label.ETS, [{"src": m, "dst": b.ets.id} for m in branch])
    points: list[Row] = []
    edges: dict[Label, list[Row]] = {}
    for info, interval in infos:
        if info.brick_class in METER_CLASSES:
            continue
        row = {
            "id": info.stream_id,
            "stream_id": info.stream_id,
            "kind": info.kind,
            "unit": info.unit,
            "interval": interval,
            "brick_class": info.brick_class,
            "simulated": owners[info.entity] is not Label.WEATHER_STATION,
        }
        if info.part_class:
            row["part_class"] = info.part_class
        if interval == ROOM_EVENTS:
            row["clock_minutes"] = hotel.grms.step_minutes
        points.append(row)
        edges.setdefault(owners[info.entity], []).append({"src": info.stream_id, "dst": info.entity})
    merge_nodes(db, Label.POINT, points)
    for label in sorted(edges):
        merge_relationships(db, Rel.POINT_OF, Label.POINT, label, edges[label])
    return {"Meter": len(meters), "Point": len(points)}


# --------------------------------------------------------------------------- day profiles


def _day_type(day: dt.date, ramadan: frozenset[dt.date], eid: frozenset[dt.date]) -> str:
    if day in eid:
        return "eid"
    if day in ramadan:
        return "ramadan"
    return "weekend" if day.isoweekday() in WEEKEND_DOWS else "weekday"


def _eid_days(start: dt.date, end: dt.date) -> frozenset[dt.date]:
    days: set[dt.date] = set()
    for hijri_year in range(hijri_date(start)[0], hijri_date(end)[0] + 1):
        year = islamic_year(hijri_year)
        for first in (year.eid_al_fitr, year.eid_al_adha):
            days |= {first + dt.timedelta(days=i) for i in range(EID_DAYS)}
    return frozenset(days)


def _occupancy_by_day(result: HotelResult) -> np.ndarray[Any, np.dtype[np.float64]]:
    hotel = result.hotel
    n_days = (hotel.end - hotel.start).days + 1
    rented = np.zeros(n_days)
    for stay in result.occupants.stays:
        if stay.status == "rented":
            rented[(stay.arrive - hotel.start).days : (stay.depart - hotel.start).days] += 1.0
    return rented[:n_days] / hotel.building.keys


def hotel_day_profile_rows(result: HotelResult, series: HotelSeries) -> list[Row]:
    """One DayProfile per chilled-water meter and day: daily total and 24-value hourly shape."""
    hotel = result.hotel
    days = [hotel.start + dt.timedelta(days=i) for i in range(len(series.index) // 24)]
    ramadan, eid = ramadan_days(hotel.start, hotel.end), _eid_days(hotel.start, hotel.end)
    occupancy = _occupancy_by_day(result)
    meters = sorted(k for k, s in series.streams.items() if s.info.kind == "chilledwater")
    rows: list[Row] = []
    for meter in meters:
        daily = series.hourly[meter].reshape(len(days), 24)
        for d, day in enumerate(days):
            values = np.maximum(daily[d], 0.0)
            total = float(values.sum())
            idle = total <= 0.0
            shape = np.full(24, 1.0 / 24.0) if idle else values / total
            rows.append(
                {
                    "id": f"{meter}:{day.isoformat()}",
                    "day": day.isoformat(),
                    "shape": [round(float(v), 6) for v in shape],
                    "props": {
                        "meter": meter,
                        "kwh": round(total, 1),
                        "peak_kwh": round(float(values.max()), 1),
                        "building": hotel.building.id,
                        "season": season(day),
                        "dow": day.isoweekday(),
                        "day_type": _day_type(day, ramadan, eid),
                        "occupancy_pct": round(100.0 * float(occupancy[d]), 1),
                        "idle": idle,
                        "simulated": True,
                    },
                }
            )
    return rows


def _day_profiles(db: relate.Connection, result: HotelResult, series: HotelSeries) -> dict[str, int]:
    rows = hotel_day_profile_rows(result, series)
    _batched(db, _PROFILE_STATEMENT, rows, size=1000)
    merge_relationships(
        db,
        Rel.HAS_DAY,
        Label.METER,
        Label.DAY_PROFILE,
        [{"src": r["props"]["meter"], "dst": r["id"]} for r in rows],
    )
    return {"DayProfile": len(rows)}


# --------------------------------------------------------------------------- calendar, bookings, stays


def _event(event_id: str, kind: str, name: str, days: tuple[dt.date, dt.date], **props: Any) -> Row:
    first, last = days
    end = last + dt.timedelta(days=1)
    return {
        "id": event_id,
        "start": f"{first.isoformat()}T00:00:00{TZ_OFFSET}",
        "end": f"{end.isoformat()}T00:00:00{TZ_OFFSET}",
        "first_day": first.isoformat(),
        "last_day": last.isoformat(),
        "props": {"kind": kind, "name": name, **props},
    }


def hotel_events(hotel: HotelScenario) -> list[Row]:
    """Ramadan, the two Eids and Qatar's public holidays over the scenario period."""
    start, end = hotel.start, hotel.end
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
                    hijri_year=hijri_year,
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
                        hijri_year=hijri_year,
                        confirmed=f"eid_al_{which}" in year.confirmed,
                    )
                )
    for day, name in sorted(public_holidays(QATAR, range(start.year, end.year + 1)).items()):
        if start <= day <= end and "Eid" not in name:
            events.append(_event(f"EV-HOLIDAY-{day.isoformat()}", "public_holiday", name, (day, day)))
    return events


def _calendar(db: relate.Connection, result: HotelResult) -> dict[str, int]:
    hotel = result.hotel
    events = hotel_events(hotel)
    _batched(db, _EVENT_STATEMENT, events)
    merge_relationships(
        db, Rel.AFFECTS, Label.EVENT, Label.SITE, [{"src": e["id"], "dst": hotel.site.id} for e in events]
    )
    bookings = [
        {
            "id": bk.id,
            "start": bk.start.isoformat(),
            "end": bk.end.isoformat(),
            "first_day": bk.start.date().isoformat(),
            "last_day": bk.end.date().isoformat(),
            "props": {"kind": bk.kind, "name": bk.name, "attendance": bk.attendance, "simulated": True},
        }
        for bk in result.bookings
    ]
    _batched(db, _EVENT_STATEMENT, bookings)
    merge_relationships(
        db,
        Rel.BOOKS,
        Label.EVENT,
        Label.ROOM,
        [{"src": bk["id"], "dst": hotel.function_space.room} for bk in bookings],
    )
    return {"Event": len(events) + len(bookings), "Booking": len(bookings)}


def stay_rows(result: HotelResult) -> list[Row]:
    """The stays of the GRMS trend window as the PMS states them: status, dates and a head count.

    Only stays with a night in the trend window are written: that is where the room points are,
    so that is where a room's state per night is read. The store check that no two rented stays
    of a room share a night compares every pair of a room's stays; on the whole period (about
    250 stays a room) it runs past the CI gate's 30 s budget, on the window in about a second.
    Occupancy over the whole period stays in the graph as each DayProfile's ``occupancy_pct``.
    """
    rooms, trend_from = result.hotel.guest_rooms, result.hotel.grms.trend_from
    return [
        {
            "id": f"RS-{rooms[s.room].room_id}-{s.arrive.isoformat()}",
            "room": rooms[s.room].room_id,
            "status": s.status,
            "arrive": s.arrive.isoformat(),
            "depart": s.depart.isoformat(),
            "guests": s.guests,
        }
        for s in result.occupants.stays
        if s.depart > trend_from
    ]


def _stays(db: relate.Connection, result: HotelResult) -> dict[str, int]:
    rows = stay_rows(result)
    _batched(db, _STAY_STATEMENT, rows)
    merge_relationships(
        db, Rel.IN_ROOM, Label.ROOM_STAY, Label.ROOM, [{"src": r["id"], "dst": r["room"]} for r in rows]
    )
    hotel = result.hotel
    known = {"first": hotel.grms.trend_from.isoformat(), "last": hotel.end.isoformat()}
    db.execute(_KNOWN_NIGHTS_STATEMENT, known).consume()
    return {"RoomStay": len(rows)}


_INTERVENTION_STATEMENT = (
    "UNWIND $rows AS r MERGE (i:Intervention {id: r.id}) SET i += r.props, i.start = date(r.start)"
)


def _clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _param(fix: HotelIntervention, name: str) -> float | str:
    """A work order's parameter as the graph holds it: a number, or clock windows as text."""
    value = fix.params[name]
    if isinstance(value, list):
        return ", ".join(f"{_clock(a)}-{_clock(b)}" for a, b in fix.windows(name))
    return value


def intervention_rows(hotel: HotelScenario) -> list[Row]:
    """Each work order as an approved ``Intervention`` with its M&V periods, as the campus writes them."""
    rows: list[Row] = []
    for fix in hotel.interventions:
        meter = fix.mv.get("meter")
        props: Row = {
            "title": fix.title,
            "action": " ".join(fix.action.split()),
            "status": "approved",
            "kind": fix.kind,
            "fixes": fix.fixes,
            "building": fix.building,
            "simulated": True,
            **{f"param_{k}": _param(fix, k) for k in fix.params},
            **({"mv_meter": meter} if isinstance(meter, str) else {}),
            **{
                f"mv_{k}_{edge}": d.isoformat()
                for k in ("baseline", "reporting")
                for edge, d in zip(("start", "end"), fix.period(k), strict=True)
            },
        }
        rows.append({"id": fix.id, "start": fix.date.isoformat(), "props": props})
    return rows


def _interventions(db: relate.Connection, result: HotelResult) -> dict[str, int]:
    """The work orders the hotel carried out, approved and ``APPLIED_TO`` the unit and rooms they change.

    The twin plays the operator, as on the campus: M&V then measures each one
    (``Intervention -[:VERIFIED_BY]-> Outcome``).
    """
    hotel = result.hotel
    rows = intervention_rows(hotel)
    _batched(db, _INTERVENTION_STATEMENT, rows)
    ahus = {a.id for a in hotel.building.ahus}
    applied: dict[Label, list[Row]] = {Label.AHU: [], Label.ROOM: []}
    for fix in hotel.interventions:
        units = [u for u in fix.entities.get("equipment", ()) if u in ahus]
        applied[Label.AHU] += [{"src": fix.id, "dst": u} for u in units]
        applied[Label.ROOM] += [{"src": fix.id, "dst": r} for r in fix.entities.get("rooms", ())]
    for label, links in applied.items():
        merge_relationships(db, Rel.APPLIED_TO, Label.INTERVENTION, label, links)
    return {"Intervention": len(rows)}


def build_hotel_graph(db: relate.Connection, result: HotelResult, series: HotelSeries) -> dict[str, int]:
    """Write the whole hotel into ``db`` (idempotent: every write is a MERGE on ``id``).

    Every node leaves with its ``primary_label`` and, when it has an id, the ``Addressable``
    label (:func:`barid.schema.stamp_labels`), so the hotel meets schema 2.0.0 as written.
    """
    counts: dict[str, int] = {}
    counts |= _places(db, result)
    counts |= _hvac(db, result)
    counts |= _points_and_meters(db, result, series)
    counts |= _day_profiles(db, result, series)
    counts |= _calendar(db, result)
    counts |= _stays(db, result)
    counts |= _interventions(db, result)
    stamp_labels(db)
    return counts
