"""Hourly simulation of the QA-DOH hotel (simulated data, driven by real Doha weather).

The model is the campus model (:mod:`barid.twin.simulate`) applied to a hotel tower on
district cooling: a lumped, zone-level heat balance stepped hourly, coupled to fan-coil
units, AHUs, make-up air units and the building's energy transfer station (ETS). Two things
are new. Guest rooms carry a moisture balance as well, because a hotel's empty rooms are
where Gulf humidity does its damage, and their set points come from the guest-room
management system (:mod:`barid.twin.hotel.grms`), which runs on a 10-minute clock and is
read here as hourly means. As for the campus, the point is plausible signals with an exact
ground truth; it is not a calibrated EnergyPlus model and nothing from it is a measurement.

Zones and units
    * 300 guest rooms, each its own zone and fan-coil unit, on one of two chilled-water
      risers; 25 corridor zones with fan coils, which take the corridor MAU's air the guest
      rooms leave; podium
      zones on AHUs (lobby, restaurants, ballroom, meeting rooms, pool hall) or on fan coils
      (kitchen, office, laundry). The kitchen MAU supplies the kitchen.
    * Heat balance per zone and hour, as the campus: ``gain = UA (T_out - T) + A_sol GHI +
      internal gains``, the coil removes ``gain + C (T - T_set) / 3 h`` while the zone runs,
      a coil short of capacity leaves the shortfall in the zone, and a zone that is off floats.

Guest rooms
    * Air paths: the corridor MAU ducts ``ROOM_AIR_L_S`` of treated outdoor air into each
      room at its off-coil state, balanced by the bathroom exhaust (both turn down together
      at night; the MAU's flow follows the open dampers); outdoor air leaks in through the
      facade (``INFILTRATION_ACH``) and through an open balcony door (``DOOR_KG_S`` while
      open). People add 70 W sensible and 50 W latent.
    * Moisture balance per room, implicit in time: ``M dW/dt = sum m_i (W_i - W) + G - R``,
      where ``M`` is the room air times ``MOISTURE_BUFFER`` (furnishings and finishes store
      moisture; an EMPD-style lumped capacity), ``G`` the occupants' latent gain and ``R`` the
      fan coil's condensate. A wet coil with apparatus dew point ``ADP_C`` removes latent
      over sensible heat as ``h_fg (W - W_adp) / (cp (T - T_adp))`` (the bypass factor cancels),
      so it dries a humid room fast while it runs, and a room whose fan coil barely runs (set
      back on a mild, humid night) drifts towards the outdoor humidity.
    * An unrented room's fresh-air damper closes with its unrented set point and the corridor
      MAU turns down, but the central bathroom exhaust keeps drawing, so humid outdoor air
      leaks in to replace it: unsold rooms save fresh-air energy and take on moisture.
    * Dehumidify mode (90.1 exception 2): an unoccupied room above the humidity cap has its
      fan coil run at ``DEHUMIDIFY_W_M2`` of sensible work until it falls below the release
      limit, whatever its set point, but not below ``DEHUMIDIFY_MIN_C``: in a cool winter
      room more cooling only raises the relative humidity. A door interlock stops the fan
      coil while the balcony door is open.

Equipment and services (model inputs, from the campus where they are the same)
    * Coils, fans, secondary pumps and the ETS as in :mod:`barid.twin.simulate`: coils sized
      at 1.15 x the 99.5th-percentile load of a fault-free, unconstrained run over the design
      period; SFP 1.5 kW per m3/s for AHUs and 2.0 for MAUs (filters and a deep coil); fan
      coils 0.018 kW per kW of capacity. AHU outdoor air per ASHRAE 62.1 Table 6.2.2.1 at
      design occupancy, without demand control.
    * MAUs cool outdoor air to their off-coil temperature (12.5 degC for the guest tower, a
      tempering 21 degC for the kitchen) at 95 % RH; below it they pass outdoor air untreated.
    * The pool hall unit removes the pool's evaporation and reheats half of that heat;
      heating comes from air-to-water heat pumps (COP in the scenario), as does domestic hot
      water, per occupied room-night.
    * Back-of-house spaces the twin does not zone are cooled 24/7 at a fixed W/m2, and lifts,
      back-of-house lighting, IT and exterior lighting draw a fixed W/m2: both over the gross
      floor area, from the scenario file.
    * Sensor noise as the campus; on the guest-room trends 0.15 K, 1 % RH and 1 % of valve.

Planted faults change the controls (:func:`run` reads them through the drivers and the GRMS),
and a counterfactual run with each one switched off in turn gives its exact energy impact.
A work order (the scenario's ``interventions``) acts from its date in every run; a
counterfactual run with it withheld gives the saving M&V should find.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import numpy as np
import numpy.typing as npt
import pandas as pd

from barid.twin.era5 import Weather
from barid.twin.hotel.air import H_FG_J_PER_KG, enthalpy_kj_per_kg, humidity_ratio, relative_humidity_pct
from barid.twin.hotel.grms import GuestControls, guest_controls
from barid.twin.hotel.scenario import HotelAhu, HotelIntervention, HotelScenario, HotelUse, PodiumZone
from barid.twin.hotel.stays import Booking, Occupants, draw_bookings, draw_occupants
from barid.twin.layout import AIR_DENSITY_KG_M3
from barid.twin.scenario import Scenario
from barid.twin.simulate import (
    CP_AIR_J_KG_K,
    CP_WATER_KJ_KG_K,
    ETS_DESIGN_DT_K,
    FCU_FAN_KW_PER_KW,
    LATENT_W_PER_PERSON,
    PULL_DOWN_H,
    PUMP_KW_PER_KW,
    SAT_DESIGN_C,
    SENSIBLE_W_PER_PERSON,
    SFP_KW_PER_M3_S,
    SIZING_MARGIN,
    SIZING_PERCENTILE,
    TR_KW,
    VAV_MIN_FLOW,
    ets_states,
)

__all__ = [
    "USES",
    "HotelLayout",
    "HotelResult",
    "HotelRun",
    "HotelSizing",
    "MeterLoads",
    "build_hotel_layout",
    "hotel_drivers",
    "simulate_hotel",
]

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]
IntArray = npt.NDArray[np.int64]

CEILING_M = 3.0
ROOM_AIR_L_S = 20.0
"""Treated outdoor air ducted into each guest room, balancing its bathroom exhaust."""
INFILTRATION_ACH = 0.25
"""Facade and balcony-door leakage of a guest room, air changes per hour [assumption]."""
DOOR_KG_S = 0.12
"""Air exchanged through an open balcony door (about 0.1 m3/s)."""
MOISTURE_BUFFER = 6.0
ADP_C = 11.0
"""Apparatus dew point of a fan-coil coil on 6.5 degC chilled water."""
W_ADP = float(humidity_ratio(ADP_C, 100.0))
W_START = float(humidity_ratio(24.0, 50.0))
DEHUMIDIFY_W_M2 = 30.0
DEHUMIDIFY_MIN_C = 21.0
"""Dehumidify mode stops when it has cooled the room to this: below it cooling raises RH."""
MAU_SUPPLY_RH = 95.0
"""Air leaving a make-up air unit's coil is close to saturated."""
MAU_SFP_KW_PER_M3_S = 2.0
POOL_REHEAT_SHARE = 0.5
SMALLEST_UNIT_W = 1500.0
"""The smallest catalogue fan coil, about 0.4 TR."""
MINIBAR_W = 50.0
STANDBY_W = 5.0
GUEST_LIGHTS_NIGHT = 0.15
"""Share of a guest room's lights on while its guests sleep (00:00-07:00)."""


@dataclass(frozen=True, slots=True)
class Use:
    """Gains, ventilation and use pattern of a space use."""

    lpd_w_m2: float
    epd_w_m2: float
    epd_base: float
    rp_l_s_person: float
    """ASHRAE 62.1 people outdoor-air rate (AHU zones)."""
    ra_l_s_m2: float
    gain_share: float
    """Share of the plug load released into the space (hoods exhaust the rest of a kitchen's)."""
    setpoint_c: float
    brick_class: str
    profile: tuple[float, ...] = ()
    """Share of capacity present by hour while open; empty for event or guest spaces."""


_FLAT = (1.0,) * 24
_LOBBY = (
    (0.05,) * 6
    + (0.15, 0.3, 0.35, 0.3, 0.25, 0.25, 0.3, 0.3, 0.3, 0.35, 0.35, 0.35)
    + (0.3, 0.25, 0.2, 0.15, 0.1, 0.08)
)
_MEALS = (
    (0.0,) * 6
    + (0.3, 0.55, 0.55, 0.35, 0.1, 0.1, 0.4, 0.4, 0.2, 0.05, 0.05, 0.1)
    + (0.3, 0.55, 0.55, 0.45, 0.25, 0.1)
)
_POOL = (0.0,) * 7 + (0.15, 0.2, 0.2, 0.25, 0.3, 0.3, 0.3, 0.3, 0.35, 0.35, 0.3, 0.25, 0.2, 0.15) + (0.0,) * 3

USES: dict[HotelUse, Use] = {
    "guest_room": Use(6.0, 4.0, 0.0, 0.0, 0.0, 1.0, 0.0, "barid:Guest_Room"),
    "corridor": Use(6.0, 0.5, 1.0, 0.0, 0.0, 1.0, 24.0, "Hallway", _FLAT),
    "lobby": Use(14.0, 4.0, 0.5, 3.8, 0.3, 1.0, 23.0, "Lobby", _LOBBY),
    "restaurant": Use(14.0, 8.0, 0.3, 3.8, 0.9, 1.0, 23.0, "rec:DiningRoom", _MEALS),
    "kitchen": Use(12.0, 120.0, 0.25, 0.0, 0.0, 0.35, 26.0, "barid:Kitchen", tuple(0.8 for _ in range(24))),
    "office": Use(10.0, 12.0, 0.2, 2.5, 0.3, 1.0, 23.0, "Office", tuple(0.7 for _ in range(24))),
    "ballroom": Use(15.0, 3.0, 0.1, 2.5, 0.3, 1.0, 23.0, "barid:Ballroom"),
    "prefunction": Use(12.0, 2.0, 0.1, 3.8, 0.3, 1.0, 23.0, "Lobby"),
    "meeting_room": Use(
        12.0, 6.0, 0.1, 2.5, 0.3, 1.0, 23.0, "Conference_Room", tuple(0.45 for _ in range(24))
    ),
    "pool_hall": Use(10.0, 2.0, 0.5, 0.0, 2.4, 1.0, 28.0, "barid:Pool_Hall", _POOL),
    "laundry": Use(10.0, 90.0, 0.3, 2.5, 0.6, 0.4, 26.0, "barid:Laundry", tuple(0.8 for _ in range(24))),
}
"""Lighting and plug densities of the order of ASHRAE 90.1 space allowances and the ASHRAE
Handbook (Fundamentals ch. 18); outdoor air per ASHRAE 62.1 Table 6.2.2.1 (lobbies and
pre-function 3.8 L/s per person + 0.3 L/s per m2, dining 3.8 + 0.9, meeting and multipurpose
2.5 + 0.3, pool deck 2.4 per m2, commercial laundry 2.5 + 0.6). Kitchen air comes from its MAU."""


@dataclass(frozen=True)
class HotelLayout:
    """The hotel as arrays: zones (guest rooms first, then corridors, then the podium) and units."""

    zone_ids: tuple[str, ...]
    zone_use: tuple[HotelUse, ...]
    zone_area: FloatArray
    zone_ua: FloatArray
    zone_cap: FloatArray
    """Heat capacity, J/K."""
    zone_solar: FloatArray
    zone_unit: IntArray
    zone_oa_kg_s: FloatArray
    """Design outdoor air handled by the zone's AHU while it runs."""
    unit_ids: tuple[str, ...]
    unit_is_ahu: BoolArray
    n_guest: int
    riser_of_guest: IntArray
    risers: tuple[str, ...]
    corridors: IntArray
    """Zone indices of the corridors, level by level."""
    zoned_area_m2: float

    @property
    def n_zones(self) -> int:
        return len(self.zone_ids)

    @property
    def n_units(self) -> int:
        return len(self.unit_ids)

    def zone(self, zone_id: str) -> int:
        return self.zone_ids.index(zone_id)

    def unit(self, unit_id: str) -> int:
        return self.unit_ids.index(unit_id)

    def zones_of_unit(self, unit_id: str) -> IntArray:
        return np.flatnonzero(self.zone_unit == self.unit(unit_id))


def build_hotel_layout(hotel: HotelScenario) -> HotelLayout:
    b = hotel.building
    env = b.envelopes
    ids: list[str] = []
    uses: list[HotelUse] = []
    area: list[float] = []
    ua: list[float] = []
    cap: list[float] = []
    solar: list[float] = []
    terminals: list[str] = []
    oa: list[float] = []
    for room in hotel.guest_rooms:
        ids.append(room.zone_id)
        uses.append("guest_room")
        area.append(room.area_m2)
        ua.append(env["guest"].ua_w_per_m2k * room.area_m2)
        cap.append(env["guest"].capacitance_kj_per_m2k * 1000.0 * room.area_m2)
        solar.append(env["guest"].solar_aperture * room.solar_factor * room.area_m2)
        terminals.append(room.fcu_id)
        oa.append(0.0)
    corridor_start = len(ids)
    for level in b.guest_levels:
        zone = b.corridor_zone_id(level)
        ids.append(zone)
        uses.append("corridor")
        area.append(b.guest_tower.corridor_m2)
        ua.append(env["core"].ua_w_per_m2k * b.guest_tower.corridor_m2)
        cap.append(env["core"].capacitance_kj_per_m2k * 1000.0 * b.guest_tower.corridor_m2)
        solar.append(0.0)
        terminals.append(f"{zone}-FCU")
        oa.append(0.0)
    for _, zone in b.podium_zones():
        use = zone.rooms[0].use
        profile = USES[use]
        ids.append(zone.id)
        uses.append(use)
        area.append(zone.area_m2)
        ua.append(env["podium"].ua_w_per_m2k * zone.area_m2)
        cap.append(env["podium"].capacitance_kj_per_m2k * 1000.0 * zone.area_m2)
        solar.append(env["podium"].solar_aperture * zone.area_m2)
        terminals.append(zone.terminal_id if zone.is_fcu else zone.served_by)
        oa_l_s = (
            0.0 if zone.is_fcu else profile.rp_l_s_person * zone.capacity + profile.ra_l_s_m2 * zone.area_m2
        )
        oa.append(oa_l_s / 1000.0 * AIR_DENSITY_KG_M3)
    unit_ids = tuple(dict.fromkeys(terminals))
    risers = tuple(r.id for r in b.guest_tower.risers)
    levels = list(b.guest_levels)
    return HotelLayout(
        zone_ids=tuple(ids),
        zone_use=tuple(uses),
        zone_area=np.array(area),
        zone_ua=np.array(ua),
        zone_cap=np.array(cap),
        zone_solar=np.array(solar),
        zone_unit=np.array([unit_ids.index(t) for t in terminals]),
        zone_oa_kg_s=np.array(oa),
        unit_ids=unit_ids,
        unit_is_ahu=np.array([u in {a.id for a in b.ahus} for u in unit_ids]),
        n_guest=len(hotel.guest_rooms),
        riser_of_guest=np.array([risers.index(r.riser) for r in hotel.guest_rooms]),
        risers=risers,
        corridors=np.arange(corridor_start, corridor_start + len(levels)),
        zoned_area_m2=float(sum(area)),
    )


# --------------------------------------------------------------------------- drivers


@dataclass(frozen=True)
class Drivers:
    """Everything outside the guest rooms that a run's controls depend on, hourly."""

    on: BoolArray
    """Per zone: the zone's unit conditions it (guest rooms and corridors always)."""
    people: FloatArray
    """Per zone, people present (guest rooms are filled from the GRMS)."""
    setpoint: FloatArray
    mau_fraction: FloatArray
    """Per MAU, share of design flow (0 when off)."""
    reheat_w: FloatArray
    """Per zone, heating-coil heat its AHU adds (and its cooling coil must then remove)."""
    evaporation_w: FloatArray
    """Per zone, latent heat of the pool's evaporation the AHU's coil removes."""
    dt_factor: FloatArray
    rented_rooms: FloatArray
    """Guest rooms rented in each hour (domestic hot water)."""


def _window_mask(index: pd.DatetimeIndex, windows: Iterable[tuple[int, int]]) -> BoolArray:
    minute = (index.hour * 60).to_numpy()
    mask = np.zeros(len(index), dtype=bool)
    for start, end in windows:
        mask |= (minute >= start) & (minute < end)
    return mask


def _days(index: pd.DatetimeIndex, start: dt.date, end: dt.date) -> BoolArray:
    dates = index.date
    return (dates >= start) & (dates <= end)


def _event_hours(
    index: pd.DatetimeIndex, bookings: Iterable[Booking], before: int, after: int
) -> tuple[BoolArray, FloatArray]:
    """Hours the ballroom runs for its bookings, and its attendance per hour."""
    on = np.zeros(len(index), dtype=bool)
    people = np.zeros(len(index))
    first: dt.datetime = index.to_pydatetime()[0]

    def hour(moment: dt.datetime) -> float:
        return (moment - first).total_seconds() / 3600.0

    for b in bookings:
        run0 = int(hour(b.start - dt.timedelta(minutes=before)))
        run1 = int(np.ceil(hour(b.end + dt.timedelta(minutes=after))))
        on[max(run0, 0) : max(run1, 0)] = True
        people[max(int(hour(b.start)), 0) : max(int(np.ceil(hour(b.end))), 0)] = b.attendance
    return on, people


def _faults_on(active: list[Scenario], kind: str, unit: str) -> Scenario | None:
    """The planted fault of ``kind`` in force on ``unit``, if any."""
    return next((s for s in active if s.kind == kind and unit in s.entities.get("equipment", ())), None)


def _ahu_hours(
    ahu: HotelAhu, index: pd.DatetimeIndex, events_on: BoolArray, active: list[Scenario]
) -> BoolArray:
    """Hours an AHU runs: always, its opening hours, or its room's bookings (plus any override)."""
    if ahu.operation == "always":
        return np.ones(len(index), dtype=bool)
    if ahu.operation == "hours":
        return _window_mask(index, ahu.hours) & np.isin(index.day_of_week.to_numpy() + 1, ahu.days)
    on = events_on.copy()
    override = _faults_on(active, "ballroom_schedule_override", ahu.id)
    if override is not None:
        on |= _days(index, override.start, override.end) & _window_mask(index, override.windows("hours"))
    return on


def _evaporation(ahu: HotelAhu, index: pd.DatetimeIndex, fixes: Sequence[HotelIntervention]) -> FloatArray:
    """The pool's evaporation the unit removes, W per hour; a cover cuts it in its hours from its date."""
    full = ahu.pool_evaporation_kg_h / 3600.0 * H_FG_J_PER_KG if ahu.reheat_by_design else 0.0
    evaporation = np.full(len(index), full)
    for fix in fixes:
        if fix.kind == "pool_cover" and ahu.id in fix.entities.get("equipment", ()):
            covered = (index.date >= fix.date) & _window_mask(index, fix.windows("hours"))
            evaporation[covered] *= 1.0 - fix.number("evaporation_cut")
    return evaporation


def _ahu_heat(
    hotel: HotelScenario,
    ahu: HotelAhu,
    zone: PodiumZone,
    index: pd.DatetimeIndex,
    active: list[Scenario],
    *,
    fixes: Sequence[HotelIntervention] = (),
) -> tuple[FloatArray, FloatArray]:
    """Heat an AHU's heating coil adds to ``zone`` (W per hour), and the pool's evaporation (W per hour)."""
    evaporation = _evaporation(ahu, index, fixes)
    reheat = POOL_REHEAT_SHARE * evaporation
    stuck = _faults_on(active, "stuck_heating_valve", ahu.id)
    if stuck is not None:
        served = sum(other.area_m2 for _, other in hotel.building.podium_zones() if other.served_by == ahu.id)
        heat = stuck.number("valve_pct") / 100.0 * ahu.heating_kw * 1000.0 * zone.area_m2 / served
        reheat += np.where(_days(index, stuck.start, stuck.end), heat, 0.0)
    return reheat, evaporation


def _mau_fractions(hotel: HotelScenario, index: pd.DatetimeIndex, active: list[Scenario]) -> FloatArray:
    """Each MAU's share of its design flow per hour: its hours, the corridor unit's night setback."""
    fractions = np.zeros((len(index), len(hotel.building.maus)))
    for m, mau in enumerate(hotel.building.maus):
        fractions[:, m] = _window_mask(index, mau.hours)
        if mau.night is not None:
            night = _window_mask(index, [mau.night])
            fractions[night, m] = mau.night_fraction
            lost = _faults_on(active, "night_air_reduction_lost", mau.id)
            if lost is not None:
                fractions[night & _days(index, lost.start, lost.end), m] = lost.number("night_fraction")
    return fractions


def _drivers(
    hotel: HotelScenario,
    layout: HotelLayout,
    index: pd.DatetimeIndex,
    *,
    occupants: Occupants,
    bookings: tuple[Booking, ...],
    active: list[Scenario],
    fixes: Sequence[HotelIntervention] = (),
) -> Drivers:
    """Hours each zone runs, its people and set point, MAU flows and plant faults, per hour."""
    b, fs = hotel.building, hotel.function_space
    shape = (len(index), layout.n_zones)
    hour = index.hour.to_numpy()
    on = np.zeros(shape, dtype=bool)
    people = np.zeros(shape)
    setpoint = np.zeros(shape)
    reheat = np.zeros(shape)
    evaporation = np.zeros(shape)
    on[:, : layout.n_guest] = True
    on[:, layout.corridors] = True
    setpoint[:, layout.corridors] = USES["corridor"].setpoint_c
    events_on, attendance = _event_hours(index, bookings, fs.precool_min, fs.after_min)
    for _, zone in b.podium_zones():
        z = layout.zone(zone.id)
        use = USES[zone.rooms[0].use]
        setpoint[:, z] = use.setpoint_c
        if zone.is_fcu:
            on[:, z] = _window_mask(index, zone.hours)
        else:
            ahu = b.ahu(zone.served_by)
            on[:, z] = _ahu_hours(ahu, index, events_on, active)
            reheat[:, z], evaporation[:, z] = _ahu_heat(hotel, ahu, zone, index, active, fixes=fixes)
        hosts_events = any(room.id == fs.room for room in zone.rooms)
        people[:, z] = attendance if hosts_events else np.array(use.profile)[hour] * zone.capacity * on[:, z]
    dt_factor = np.ones(len(index))
    low = _faults_on(active, "low_delta_t", b.ets.id)
    if low is not None:
        dt_factor[_days(index, low.start, low.end)] = low.number("delta_t_factor")
    return Drivers(
        on=on,
        people=people,
        setpoint=setpoint,
        mau_fraction=_mau_fractions(hotel, index, active),
        reheat_w=np.where(on, reheat, 0.0),
        evaporation_w=np.where(on, evaporation, 0.0),
        dt_factor=dt_factor,
        rented_rooms=_rented_rooms(occupants, len(index)),
    )


def _rented_rooms(occupants: Occupants, hours: int) -> FloatArray:
    per_hour = occupants.clock.steps_per_hour
    diff = np.zeros(hours + 1)
    for stay in occupants.stays:
        if stay.status == "rented":
            diff[min(stay.check_in // per_hour, hours)] += 1
            diff[min(stay.check_out // per_hour, hours)] -= 1
    return np.cumsum(diff[:-1])


# --------------------------------------------------------------------------- the run


@dataclass(frozen=True)
class HotelSizing:
    """Autosized capacities from the fault-free, unconstrained run."""

    unit_capacity_w: FloatArray
    unit_design_sensible_w: FloatArray
    unit_design_flow_m3_s: FloatArray
    building_design_w: float
    mau_capacity_w: FloatArray


@dataclass(frozen=True)
class MeterLoads:
    """What the hotel's meters measure in one run, hourly, without sensor noise."""

    building_chw_w: FloatArray
    building_elec_w: FloatArray
    riser_w: FloatArray
    """Per guest riser (``HotelLayout.risers`` order)."""
    ahu_w: FloatArray
    """Per AHU (scenario order)."""
    mau_w: FloatArray
    """Per MAU (scenario order)."""
    heating_w: FloatArray
    guest_elec_w: FloatArray
    """Guest rooms' own electricity: lights, sockets, minibars and fan-coil fans."""


@dataclass(frozen=True)
class HotelRun:
    """Every hourly state of one run (no sensor noise)."""

    meters: MeterLoads
    balance: Balance
    on: BoolArray
    setpoint: npt.NDArray[np.float32]
    unit_load_w: npt.NDArray[np.float32]
    """Coil load each unit delivered."""
    unit_capacity_w: FloatArray
    reheat_w: FloatArray
    mau_fraction: FloatArray
    mau_supply_c: FloatArray
    ets_supply_c: FloatArray
    ets_return_c: FloatArray
    ets_flow_l_s: FloatArray


def _internal_gains(
    hotel: HotelScenario, layout: HotelLayout, index: pd.DatetimeIndex, controls: GuestControls, d: Drivers
) -> tuple[FloatArray, FloatArray]:
    """(sensible gain released into each zone, electricity drawn in it), W per hour."""
    ng = layout.n_guest
    area = layout.zone_area
    guest = USES["guest_room"]
    awake = np.where(index.hour.to_numpy() < 7, GUEST_LIGHTS_NIGHT, 1.0)[:, None]
    present = controls.occupied.astype(np.float64)
    guest_elec = (
        (guest.lpd_w_m2 * awake + guest.epd_w_m2) * area[None, :ng] * present
        + MINIBAR_W
        + STANDBY_W * (1.0 - present)
    )
    capacity = np.zeros(layout.n_zones)
    for _, zone in hotel.building.podium_zones():
        capacity[layout.zone(zone.id)] = max(zone.capacity, 1)
    lights = np.zeros((len(index), layout.n_zones))
    plug = np.zeros_like(lights)
    share = np.ones(layout.n_zones)
    for z in range(ng, layout.n_zones):
        use = USES[layout.zone_use[z]]
        on = d.on[:, z]
        lights[:, z] = use.lpd_w_m2 * area[z] * np.where(on, 0.9, 0.1)
        busy = np.clip(d.people[:, z] / capacity[z], 0.0, 1.0) if capacity[z] else np.ones(len(index))
        plug[:, z] = use.epd_w_m2 * area[z] * (use.epd_base + (1.0 - use.epd_base) * busy * on)
        share[z] = use.gain_share
    gain = lights + plug * share[None, :]
    gain[:, :ng] = guest_elec
    elec = lights + plug
    elec[:, :ng] = guest_elec
    return gain, elec


def _room_enthalpy(setpoint: FloatArray) -> FloatArray:
    return enthalpy_kj_per_kg(setpoint, humidity_ratio(setpoint, 50.0))


@dataclass(frozen=True)
class AirPaths:
    """Where each zone's air comes from, per hour."""

    supply_kg_s: FloatArray
    """Make-up air into each zone (corridors take what the guest rooms leave)."""
    supply_c: FloatArray
    room_air_kg_s: FloatArray
    """Treated outdoor air ducted into each guest room (zero while its dampers are closed)."""
    room_air_c: FloatArray
    room_air_w: FloatArray
    outdoor_kg_s: FloatArray
    """Untreated outdoor air into each guest room: facade leaks, exhaust not made up, an open door."""
    mau_load_w: FloatArray
    mau_supply_c: FloatArray
    mau_fraction: FloatArray
    """Each MAU's flow as a share of its design flow."""


def _air_paths(
    hotel: HotelScenario, layout: HotelLayout, weather: Weather, d: Drivers, controls: GuestControls
) -> AirPaths:
    b, ng = hotel.building, layout.n_guest
    ids = [m.id for m in b.maus]
    coil_c = np.minimum(weather.t_out[:, None], np.array([m.supply_c for m in b.maus])[None, :])
    coil_w = np.minimum(weather.w_out[:, None], humidity_ratio(coil_c, MAU_SUPPLY_RH))
    design = np.array([m.design_flow_m3_s for m in b.maus]) * AIR_DENSITY_KG_M3
    kg_s = d.mau_fraction * design[None, :]
    corridor = ids.index(b.guest_tower.corridor_mau)
    room_full = ROOM_AIR_L_S / 1000.0 * AIR_DENSITY_KG_M3
    room = room_full * d.mau_fraction[:, [corridor]] * controls.fresh_air
    rest = d.mau_fraction[:, corridor] * max(design[corridor] - ng * room_full, 0.0)
    kg_s[:, corridor] = rest + room.sum(axis=1)
    load = kg_s * np.maximum(weather.h_out[:, None] - enthalpy_kj_per_kg(coil_c, coil_w), 0.0) * 1000.0
    supply = np.zeros((len(weather.index), layout.n_zones))
    supply_c = np.zeros_like(supply)
    supply[:, layout.corridors] = (rest / len(layout.corridors))[:, None]
    supply_c[:, layout.corridors] = coil_c[:, [corridor]]
    podium = [(layout.zone(z.id), ids.index(z.mau)) for _, z in b.podium_zones() if z.mau is not None]
    for z, m in podium:
        supply[:, z] = kg_s[:, m] / sum(1 for _, other in podium if other == m)
        supply_c[:, z] = coil_c[:, m]
    leak = INFILTRATION_ACH * layout.zone_area[:ng] * CEILING_M * AIR_DENSITY_KG_M3 / 3600.0
    exhaust = room_full * d.mau_fraction[:, [corridor]]
    outdoor = leak[None, :] + exhaust - room + DOOR_KG_S * controls.door
    return AirPaths(
        supply_kg_s=supply,
        supply_c=supply_c,
        room_air_kg_s=room,
        room_air_c=coil_c[:, corridor],
        room_air_w=coil_w[:, corridor],
        outdoor_kg_s=outdoor,
        mau_load_w=load,
        mau_supply_c=coil_c,
        mau_fraction=kg_s / design[None, :],
    )


@dataclass(frozen=True)
class Balance:
    """The hourly heat and moisture balance's states and coil loads."""

    zone_temp: npt.NDArray[np.float32]
    guest_rh: npt.NDArray[np.float32]
    dehumidify: BoolArray
    required_w: npt.NDArray[np.float32]
    sensible_w: npt.NDArray[np.float32]
    fraction: npt.NDArray[np.float32]


def _balance(
    hotel: HotelScenario,
    layout: HotelLayout,
    weather: Weather,
    controls: GuestControls,
    *,
    on: BoolArray,
    setpoint: FloatArray,
    gains_w: FloatArray,
    coil_extra_w: FloatArray,
    air: AirPaths,
    capacity: FloatArray,
) -> Balance:
    """Step every zone's temperature and every guest room's humidity ratio through the period."""
    n, nu, ng = len(weather.index), layout.n_units, layout.n_guest
    t_out, w_out = weather.t_out, weather.w_out
    mass = layout.zone_area[:ng] * CEILING_M * AIR_DENSITY_KG_M3 * MOISTURE_BUFFER
    people_kg_s = controls.people * LATENT_W_PER_PERSON / H_FG_J_PER_KG
    dehumidify_w = DEHUMIDIFY_W_M2 * layout.zone_area[:ng]
    limits = hotel.grms.humidity
    unit, cap = layout.zone_unit, layout.zone_cap
    out = Balance(
        zone_temp=np.empty((n, layout.n_zones), dtype=np.float32),
        guest_rh=np.empty((n, ng), dtype=np.float32),
        dehumidify=np.zeros((n, ng), dtype=bool),
        required_w=np.empty((n, nu), dtype=np.float32),
        sensible_w=np.empty((n, nu), dtype=np.float32),
        fraction=np.ones((n, nu), dtype=np.float32),
    )
    state = setpoint[0].copy()
    w_room = np.full(ng, W_START)
    dehum = np.zeros(ng, dtype=bool)
    for t in range(n):
        guest = state[:ng]
        gain = (
            layout.zone_ua * (t_out[t] - state)
            + gains_w[t]
            + CP_AIR_J_KG_K * air.supply_kg_s[t] * (air.supply_c[t] - state)
        )
        gain[:ng] += CP_AIR_J_KG_K * (
            air.room_air_kg_s[t] * (air.room_air_c[t] - guest) + air.outdoor_kg_s[t] * (t_out[t] - guest)
        )
        need = np.where(
            on[t], np.maximum(gain + cap * (state - setpoint[t]) / (PULL_DOWN_H * 3600.0), 0.0), 0.0
        )
        rh = relative_humidity_pct(guest, w_room)
        humid = (rh > limits.cap_pct) | (dehum & (rh > limits.release_pct))
        dehum = controls.dehumidify_allowed[t] & humid & (guest > DEHUMIDIFY_MIN_C)
        sensible = need.copy()
        sensible[:ng] = np.where(dehum, np.maximum(need[:ng], dehumidify_w), need[:ng]) * controls.cooling[t]
        latent = (
            sensible[:ng]
            * H_FG_J_PER_KG
            * np.maximum(w_room - W_ADP, 0.0)
            / (CP_AIR_J_KG_K * np.maximum(guest - ADP_C, 3.0))
        )
        coil = sensible + coil_extra_w[t]
        coil[:ng] += latent
        required = np.maximum(np.bincount(unit, weights=coil, minlength=nu), 0.0)
        f = np.where(required > capacity, capacity / np.maximum(required, 1e-9), 1.0)
        state = (
            state
            + (gain - np.maximum(sensible - (1.0 - f[unit]) * np.maximum(coil, 0.0), 0.0)) * 3600.0 / cap
        )
        room_kg_s, outdoor_kg_s = air.room_air_kg_s[t], air.outdoor_kg_s[t]
        sources = room_kg_s * air.room_air_w[t] + outdoor_kg_s * w_out[t] + people_kg_s[t]
        removal = latent * f[unit[:ng]] / H_FG_J_PER_KG
        w_room = np.maximum(
            (w_room * mass + 3600.0 * (sources - removal)) / (mass + 3600.0 * (room_kg_s + outdoor_kg_s)),
            W_ADP,
        )
        out.zone_temp[t] = state
        out.guest_rh[t] = relative_humidity_pct(state[:ng], w_room)
        out.dehumidify[t] = dehum
        out.required_w[t] = required
        out.sensible_w[t] = np.bincount(unit, weights=sensible, minlength=nu)
        out.fraction[t] = f
    return out


def run(
    hotel: HotelScenario,
    layout: HotelLayout,
    weather: Weather,
    controls: GuestControls,
    d: Drivers,
    *,
    sizing: HotelSizing | None,
) -> HotelRun:
    """One simulation run. ``sizing=None`` means unconstrained coils (the sizing run)."""
    ng = layout.n_guest
    air = _air_paths(hotel, layout, weather, d, controls)
    setpoint = d.setpoint.copy()
    setpoint[:, :ng] = controls.setpoint
    people = d.people.copy()
    people[:, :ng] = controls.people
    q_int, elec_zone = _internal_gains(hotel, layout, weather.index, controls, d)
    gains = q_int + people * SENSIBLE_W_PER_PERSON + layout.zone_solar[None, :] * weather.ghi[:, None]
    ventilation = layout.zone_oa_kg_s[None, :] * (weather.h_out[:, None] - _room_enthalpy(setpoint)) * 1000.0
    extra = d.reheat_w + d.evaporation_w + np.where(d.on, ventilation, 0.0)
    extra[:, ng:] += people[:, ng:] * LATENT_W_PER_PERSON
    capacity = np.full(layout.n_units, np.inf) if sizing is None else sizing.unit_capacity_w
    balance = _balance(
        hotel,
        layout,
        weather,
        controls,
        on=d.on,
        setpoint=setpoint,
        gains_w=gains,
        coil_extra_w=extra,
        air=air,
        capacity=capacity,
    )
    delivered = balance.required_w.astype(np.float64) * balance.fraction
    meters, ets = _meters(hotel, layout, d, delivered=delivered, mau_load=air.mau_load_w, sizing=sizing)
    unit_fans, mau_fans = _fans(
        hotel,
        layout,
        d,
        delivered=delivered,
        sensible=balance.sensible_w,
        mau_fraction=air.mau_fraction,
        sizing=sizing,
    )
    heating = d.reheat_w.sum(axis=1)
    elec = (
        elec_zone.sum(axis=1)
        + unit_fans.sum(axis=1)
        + mau_fans
        + _plant_electricity(hotel, d, meters, ets_flow_l_s=ets[2], heating_w=heating, sizing=sizing)
    )
    guest_units = layout.zone_unit[:ng]
    return HotelRun(
        meters=MeterLoads(
            building_chw_w=meters.building_chw_w,
            building_elec_w=elec,
            riser_w=meters.riser_w,
            ahu_w=meters.ahu_w,
            mau_w=air.mau_load_w,
            heating_w=heating,
            guest_elec_w=elec_zone[:, :ng].sum(axis=1) + unit_fans[:, guest_units].sum(axis=1),
        ),
        balance=balance,
        on=d.on,
        setpoint=setpoint.astype(np.float32),
        unit_load_w=delivered.astype(np.float32),
        unit_capacity_w=capacity,
        reheat_w=d.reheat_w,
        mau_fraction=air.mau_fraction,
        mau_supply_c=air.mau_supply_c,
        ets_supply_c=ets[0],
        ets_return_c=ets[1],
        ets_flow_l_s=ets[2],
    )


def _plant_electricity(
    hotel: HotelScenario,
    d: Drivers,
    meters: MeterLoads,
    *,
    ets_flow_l_s: FloatArray,
    heating_w: FloatArray,
    sizing: HotelSizing | None,
) -> FloatArray:
    """Secondary pumps, heat pumps (heating and hot water) and the fixed services, W."""
    services = hotel.building.services
    design = meters_design(meters, sizing)
    flow_design = design / 1000.0 / (CP_WATER_KJ_KG_K * ETS_DESIGN_DT_K)
    pump = PUMP_KW_PER_KW * design * np.clip(ets_flow_l_s / max(flow_design, 1e-9), 0.0, 1.6) ** 2.5
    dhw = services.dhw_kwh_th_per_room_night * 1000.0 / 24.0 * d.rented_rooms
    base = services.base_electricity_w_m2 * hotel.building.gross_floor_area_m2
    return pump + (heating_w + dhw) / services.heat_pump_cop + base


def meters_design(meters: MeterLoads, sizing: HotelSizing | None) -> float:
    """The building's design cooling load: its sizing, or the run's own peak while sizing."""
    return float(meters.building_chw_w.max()) if sizing is None else sizing.building_design_w


def _meters(
    hotel: HotelScenario,
    layout: HotelLayout,
    d: Drivers,
    *,
    delivered: FloatArray,
    mau_load: FloatArray,
    sizing: HotelSizing | None,
) -> tuple[MeterLoads, tuple[FloatArray, FloatArray, FloatArray]]:
    """Cooling through each meter, and the ETS's states carrying the building's load."""
    b = hotel.building
    guest_units = layout.zone_unit[: layout.n_guest]
    riser = np.stack(
        [
            delivered[:, guest_units[layout.riser_of_guest == r]].sum(axis=1)
            for r in range(len(layout.risers))
        ],
        axis=1,
    )
    ahu = np.stack([delivered[:, layout.unit(a.id)] for a in b.ahus], axis=1)
    back_of_house = b.services.back_of_house_cooling_w_m2 * (b.gross_floor_area_m2 - layout.zoned_area_m2)
    chw = delivered.sum(axis=1) + mau_load.sum(axis=1) + back_of_house
    zeros = np.zeros(len(chw))
    meters = MeterLoads(chw, zeros, riser, ahu, mau_load, zeros, zeros)
    design = meters_design(meters, sizing)
    contracted = b.ets.contracted_tr * TR_KW * 1000.0
    supply, ret, flow = ets_states(
        chw[:, None], np.array([design]), np.array([contracted]), d.dt_factor[:, None]
    )
    return meters, (supply[:, 0], ret[:, 0], flow[:, 0])


def _fans(
    hotel: HotelScenario,
    layout: HotelLayout,
    d: Drivers,
    *,
    delivered: FloatArray,
    sensible: npt.NDArray[np.float32],
    mau_fraction: FloatArray,
    sizing: HotelSizing | None,
) -> tuple[FloatArray, FloatArray]:
    """Fan power, W, per unit (AHUs by flow, power as flow^2.5; fan coils by load) and of the MAUs."""
    if sizing is None:
        return np.zeros(delivered.shape), np.zeros(len(delivered))
    unit_on = np.stack([d.on[:, layout.zone_unit == u].any(axis=1) for u in range(layout.n_units)], axis=1)
    flow = np.clip(sensible / np.maximum(sizing.unit_design_sensible_w, 1.0), VAV_MIN_FLOW, 1.0)
    ahu = SFP_KW_PER_M3_S * sizing.unit_design_flow_m3_s * flow**2.5 * 1000.0
    run_share = np.clip(delivered / np.maximum(sizing.unit_capacity_w, 1.0), 0.3, 1.0)
    fcu = FCU_FAN_KW_PER_KW * sizing.unit_capacity_w * run_share * (delivered > 0)
    units = np.where(layout.unit_is_ahu, np.where(unit_on, ahu, 0.0), fcu)
    design = np.array([m.design_flow_m3_s for m in hotel.building.maus])
    return units, (MAU_SFP_KW_PER_M3_S * design * mau_fraction**2.5 * 1000.0).sum(axis=1)


def _running_peak(values: npt.NDArray[np.float32]) -> FloatArray:
    """Each column's 99.5th percentile over the hours it runs; 0 for a column that never runs."""
    peaks = np.zeros(values.shape[1])
    for column in range(values.shape[1]):
        running = values[values[:, column] > 0, column]
        if running.size:
            peaks[column] = np.percentile(running.astype(np.float64), SIZING_PERCENTILE)
    return peaks


def size_equipment(run_: HotelRun, design: BoolArray) -> HotelSizing:
    """Capacities from the unconstrained, fault-free run (1.15 x the 99.5th percentile).

    Only the ``design`` hours count, so a longer horizon never resizes the equipment. A unit the
    fault-free run never loads (a corridor fan coil the make-up air already cools) is still
    installed, at the smallest catalogue size.
    """
    capacity = np.maximum(SIZING_MARGIN * _running_peak(run_.unit_load_w[design]), SMALLEST_UNIT_W)
    design_sensible = np.maximum(_running_peak(run_.balance.sensible_w[design]), SMALLEST_UNIT_W)
    flow = design_sensible / (AIR_DENSITY_KG_M3 * CP_AIR_J_KG_K * (24.0 - SAT_DESIGN_C))
    building = SIZING_MARGIN * float(np.percentile(run_.meters.building_chw_w[design], SIZING_PERCENTILE))
    return HotelSizing(
        unit_capacity_w=capacity,
        unit_design_sensible_w=design_sensible,
        unit_design_flow_m3_s=flow,
        building_design_w=building,
        mau_capacity_w=SIZING_MARGIN * _running_peak(run_.meters.mau_w[design].astype(np.float32)),
    )


# --------------------------------------------------------------------------- the simulation


@dataclass
class HotelResult:
    """The simulated hotel: its actual run, the counterfactual meters, and their inputs."""

    hotel: HotelScenario
    layout: HotelLayout
    weather: Weather
    occupants: Occupants
    bookings: tuple[Booking, ...]
    sizing: HotelSizing
    actual: HotelRun
    counterfactuals: dict[str, MeterLoads]

    @property
    def index(self) -> pd.DatetimeIndex:
        return self.weather.index


def simulate_hotel(
    hotel: HotelScenario,
    weather: Weather,
    *,
    counterfactuals: bool = True,
    sizing: HotelSizing | None = None,
) -> HotelResult:
    """Simulate the hotel with every planted scenario active and every work order from its date.

    With ``counterfactuals``, also re-run with each scenario switched off in turn, and with
    each work order withheld in turn, so the exact energy impact of every planted fault and the
    true saving of every work order are known (both keyed by their ids).

    Equipment is autosized over the design period of this run unless ``sizing`` installs it:
    the building keeps its equipment when only the weather changes (:mod:`barid.twin.placebo`).
    The sizing run has no fault and no work order.
    """
    expected = pd.date_range(
        pd.Timestamp(hotel.start, tz=hotel.site.tz),
        pd.Timestamp(hotel.end, tz=hotel.site.tz) + pd.Timedelta(hours=23),
        freq="h",
    )
    if not weather.index.equals(expected):
        msg = "weather index must cover every local hour of the scenario period"
        raise ValueError(msg)
    layout = build_hotel_layout(hotel)
    occupants = draw_occupants(hotel)
    bookings = draw_bookings(hotel, ZoneInfo(hotel.site.tz))
    everything = list(hotel.scenarios)
    works = list(hotel.interventions)

    def one(
        active: list[Scenario],
        sizing: HotelSizing | None,
        controls: GuestControls | None = None,
        fixes: Sequence[HotelIntervention] = (),
    ) -> HotelRun:
        controls = controls or guest_controls(hotel, occupants, active)
        drivers = _drivers(
            hotel, layout, weather.index, occupants=occupants, bookings=bookings, active=active, fixes=fixes
        )
        return run(hotel, layout, weather, controls, drivers, sizing=sizing)

    if sizing is None:
        design = (weather.index.date >= hotel.start) & (weather.index.date <= hotel.design_end)
        sizing = size_equipment(one([], None), design)
    elif sizing.unit_capacity_w.shape != (layout.n_units,):
        msg = f"the sizing is for {len(sizing.unit_capacity_w)} units; the hotel has {layout.n_units}"
        raise ValueError(msg)
    actual_controls = guest_controls(hotel, occupants, everything)
    actual = one(everything, sizing, actual_controls, works)
    alternatives: dict[str, MeterLoads] = {}
    if counterfactuals:
        for s in hotel.scenarios:
            others = [x for x in everything if x.id != s.id]
            same_rooms = not hotel.rooms_of(s)
            alternatives[s.id] = one(others, sizing, actual_controls if same_rooms else None, works).meters
        for work in works:
            withheld = [w for w in works if w.id != work.id]
            alternatives[work.id] = one(everything, sizing, actual_controls, withheld).meters
    return HotelResult(
        hotel=hotel,
        layout=layout,
        weather=weather,
        occupants=occupants,
        bookings=bookings,
        sizing=sizing,
        actual=actual,
        counterfactuals=alternatives,
    )


def hotel_drivers(
    hotel: HotelScenario,
    layout: HotelLayout,
    index: pd.DatetimeIndex,
    *,
    occupants: Occupants,
    bookings: tuple[Booking, ...],
    active: list[Scenario],
    fixes: Sequence[HotelIntervention] = (),
) -> Drivers:
    """The drivers of one run with the planted scenarios in ``active`` and the work orders in
    ``fixes`` (each from its date), for a caller that steps :func:`run` itself on a part of the
    period (the what-if preview, :mod:`barid.live.whatif`).

    Exactly what :func:`simulate_hotel` hands :func:`run`; every array is hourly on ``index``.
    """
    return _drivers(hotel, layout, index, occupants=occupants, bookings=bookings, active=active, fixes=fixes)
