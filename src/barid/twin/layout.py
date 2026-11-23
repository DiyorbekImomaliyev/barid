"""The campus as arrays: one row per zone, per air-side unit and per building.

The simulation is vectorised over zones and steps through hours, so the nested scenario
(buildings -> floors -> zones -> rooms) is flattened once into index arrays here. Space
use sets the internal gains and ventilation of every room; the values and their sources
are listed in the :mod:`barid.twin.simulate` docstring.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from barid.twin.scenario import CampusScenario, RoomUse

__all__ = ["USES", "Layout", "UseProfile", "build_layout"]

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]
BoolArray = npt.NDArray[np.bool_]

AIR_DENSITY_KG_M3 = 1.2
NET_TO_GROSS = 0.85
"""Net (zoned) floor area over gross floor area; gross area is what EUI divides by."""
TOP_FLOOR_UA_FACTOR = 1.4
"""Roof exposure raises the envelope conductance of top-floor zones."""
LAB_AIR_CHANGES_PER_H = 6.0
CEILING_HEIGHT_M = 3.5


@dataclass(frozen=True, slots=True)
class UseProfile:
    """Gains and ventilation per space use."""

    lpd_w_m2: float
    """Lighting power density."""
    epd_w_m2: float
    """Equipment (plug) power density at full use."""
    epd_base: float
    """Share of the plug load that never switches off."""
    rp_l_s_person: float
    """ASHRAE 62.1 people outdoor-air rate."""
    ra_l_s_m2: float
    """ASHRAE 62.1 area outdoor-air rate."""
    presence: float
    """Share of capacity present during the space's open hours when no class is scheduled."""
    brick_class: str
    """Class of rooms with this use: a Brick local name, or ``rec:`` for RealEstateCore."""


USES: dict[RoomUse, UseProfile] = {
    "auditorium": UseProfile(10.0, 3.0, 0.1, 3.8, 0.3, 0.0, "Auditorium"),
    "classroom": UseProfile(12.0, 5.0, 0.1, 3.8, 0.3, 0.0, "rec:Classroom"),
    "laboratory": UseProfile(14.0, 25.0, 0.15, 5.0, 0.9, 0.1, "Laboratory"),
    "computer_lab": UseProfile(12.0, 30.0, 0.1, 5.0, 0.6, 0.05, "Laboratory"),
    "lobby": UseProfile(10.0, 2.0, 0.3, 2.5, 0.3, 0.25, "Lobby"),
    "office": UseProfile(11.0, 12.0, 0.2, 2.5, 0.3, 0.8, "Enclosed_Office"),
    "open_office": UseProfile(10.0, 12.0, 0.2, 2.5, 0.3, 0.75, "Open_Office"),
    "conference_room": UseProfile(12.0, 6.0, 0.1, 2.5, 0.3, 0.3, "Conference_Room"),
    "library": UseProfile(11.0, 4.0, 0.2, 2.5, 0.6, 0.4, "Library"),
    "study_room": UseProfile(11.0, 8.0, 0.1, 2.5, 0.6, 0.55, "rec:SmallStudyRoom"),
    "archive": UseProfile(6.0, 2.0, 0.5, 2.5, 0.6, 0.15, "Storage_Room"),
    "server_room": UseProfile(6.0, 400.0, 1.0, 0.0, 0.0, 0.0, "Server_Room"),
}


@dataclass(frozen=True)
class Layout:
    """Static per-zone, per-unit and per-building arrays."""

    zone_ids: tuple[str, ...]
    zone_building: IntArray
    zone_unit: IntArray
    zone_schedule: tuple[str, ...]
    zone_area: FloatArray
    zone_capacity: FloatArray
    zone_ua: FloatArray
    """Envelope conductance, W/K."""
    zone_solar: FloatArray
    """Effective solar aperture, m2 (gain = aperture x GHI)."""
    zone_cap: FloatArray
    """Thermal capacitance, J/K."""
    zone_oa: FloatArray
    """Design outdoor air while the zone is ventilated, kg/s."""
    zone_lpd_w: FloatArray
    zone_epd_w: FloatArray
    zone_epd_base: FloatArray
    unit_ids: tuple[str, ...]
    unit_building: IntArray
    unit_is_ahu: BoolArray
    unit_full_oa: BoolArray
    building_ids: tuple[str, ...]
    building_codes: tuple[str, ...]
    building_gross_m2: FloatArray

    @property
    def n_zones(self) -> int:
        return len(self.zone_ids)

    @property
    def n_units(self) -> int:
        return len(self.unit_ids)

    def zone_index(self, zone_id: str) -> int:
        return self.zone_ids.index(zone_id)

    def unit_index(self, unit_id: str) -> int:
        return self.unit_ids.index(unit_id)

    def zones_of_unit(self, unit_id: str) -> IntArray:
        return np.flatnonzero(self.zone_unit == self.unit_index(unit_id))


def build_layout(campus: CampusScenario) -> Layout:
    """Flatten the scenario into arrays (units: every AHU, then one FCU per FCU zone)."""
    unit_ids: list[str] = []
    unit_building: list[int] = []
    unit_full_oa: list[bool] = []
    unit_is_ahu: list[bool] = []
    for b, building in enumerate(campus.buildings):
        for ahu in building.ahus:
            unit_ids.append(ahu.id)
            unit_building.append(b)
            unit_full_oa.append(ahu.outdoor_air == "full")
            unit_is_ahu.append(True)

    zones: dict[str, list[float]] = {
        k: [] for k in ("area", "capacity", "ua", "solar", "cap", "oa", "lpd", "epd", "epd_base")
    }
    zone_ids: list[str] = []
    zone_building: list[int] = []
    zone_unit: list[int] = []
    zone_schedule: list[str] = []
    schedules = {ahu.id: ahu.schedule for building in campus.buildings for ahu in building.ahus}
    for b, building in enumerate(campus.buildings):
        env = building.envelope
        for floor, zone in building.zones():
            if zone.is_fcu:
                unit_ids.append(zone.terminal_id)
                unit_building.append(b)
                unit_full_oa.append(False)
                unit_is_ahu.append(False)
                unit = len(unit_ids) - 1
                schedule = zone.schedule or "office"
            else:
                unit = unit_ids.index(zone.served_by)
                schedule = schedules[zone.served_by]
            area = zone.area_m2
            exposure = TOP_FLOOR_UA_FACTOR if floor.level == building.top_level else 1.0
            oa_l_s = sum(
                USES[r.use].rp_l_s_person * r.capacity + USES[r.use].ra_l_s_m2 * r.area_m2 for r in zone.rooms
            )
            if unit_full_oa[unit]:
                oa_l_s = max(oa_l_s, area * CEILING_HEIGHT_M * LAB_AIR_CHANGES_PER_H / 3.6)
            zone_ids.append(zone.id)
            zone_building.append(b)
            zone_unit.append(unit)
            zone_schedule.append(schedule)
            zones["area"].append(area)
            zones["capacity"].append(float(zone.capacity))
            zones["ua"].append(env.ua_w_per_m2k * area * exposure)
            zones["solar"].append(env.solar_aperture * area)
            zones["cap"].append(env.capacitance_kj_per_m2k * 1000.0 * area)
            zones["oa"].append(oa_l_s * AIR_DENSITY_KG_M3 / 1000.0)
            zones["lpd"].append(sum(USES[r.use].lpd_w_m2 * r.area_m2 for r in zone.rooms))
            epd = [USES[r.use].epd_w_m2 * r.area_m2 for r in zone.rooms]
            zones["epd"].append(sum(epd))
            zones["epd_base"].append(
                sum(USES[r.use].epd_base * e for r, e in zip(zone.rooms, epd, strict=True))
                / max(sum(epd), 1e-9)
            )

    def arr(key: str) -> FloatArray:
        return np.asarray(zones[key], dtype=float)

    return Layout(
        zone_ids=tuple(zone_ids),
        zone_building=np.asarray(zone_building, dtype=np.int64),
        zone_unit=np.asarray(zone_unit, dtype=np.int64),
        zone_schedule=tuple(zone_schedule),
        zone_area=arr("area"),
        zone_capacity=arr("capacity"),
        zone_ua=arr("ua"),
        zone_solar=arr("solar"),
        zone_cap=arr("cap"),
        zone_oa=arr("oa"),
        zone_lpd_w=arr("lpd"),
        zone_epd_w=arr("epd"),
        zone_epd_base=arr("epd_base"),
        unit_ids=tuple(unit_ids),
        unit_building=np.asarray(unit_building, dtype=np.int64),
        unit_is_ahu=np.asarray(unit_is_ahu, dtype=bool),
        unit_full_oa=np.asarray(unit_full_oa, dtype=bool),
        building_ids=tuple(b.id for b in campus.buildings),
        building_codes=tuple(b.code for b in campus.buildings),
        building_gross_m2=np.asarray(
            [round(b.net_area_m2 / NET_TO_GROSS) for b in campus.buildings], dtype=float
        ),
    )
