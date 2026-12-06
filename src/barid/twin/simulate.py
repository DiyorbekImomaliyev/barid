"""Hourly simulation of the QA-DOH campus (simulated data, driven by real Doha weather).

The model is a lumped, zone-level heat balance stepped hourly over the scenario period, coupled to
AHUs, fan-coil units, one energy transfer station (ETS) per building and a district
cooling plant with chilled-water storage. It is deliberately simple: the goal is a twin
whose meters and BMS points respond to weather, the Gulf calendar and occupancy the way a
real campus does, so that fault detection, M&V and the agent have plausible signals and
an exact ground truth. It is not a substitute for a calibrated EnergyPlus model and no
result from it is presented as measured.

Drivers
    * Weather: ERA5 reanalysis for Doha (Hersbach et al. 2020, doi:10.1002/qj.3803) via
      Open-Meteo (CC BY 4.0), prepared by :mod:`barid.twin.era5`.
    * Calendar: Friday-Saturday weekend, Qatar public holidays, Ramadan and Eid with
      announced Qatari dates where available (:mod:`barid.features.calendar`), the
      fictional academic terms and Eid closures of the scenario file.
    * Occupancy: the generated teaching timetable plus presence in open spaces
      (:mod:`barid.twin.occupancy`).

Zone heat balance (per zone, per hour, W)
    gain = UA (T_out - T_zone) + A_sol GHI + Q_people,sens + Q_lights + Q_plug
    While the BMS has the zone on, the terminal removes ``gain`` plus a pull-down term
    C (T_zone - T_set) / (3 h), and the coil also removes the occupants' latent heat and the
    ventilation load ``m_oa (h_out - h_room)``. When the serving coil is short of capacity,
    the shortfall stays in the zone and warms it. When off, the zone floats:
    T_zone += gain dt / C. Explicit Euler is stable here (UA dt / C < 0.05).

    There is no night or weekend setback: outside its schedule a zone is not conditioned at
    all, so every off-schedule run in the data is a planted fault. Over the week-long Eid
    al-Adha closures in June the sealed, unconditioned zones reach 40-45 degC, which is what
    this envelope does under Doha's summer; real campuses usually hold a setback instead.

Assumptions and sources (every number below is a model input, not a finding)
    * Occupant gains: 70 W sensible and 50 W latent per person (ASHRAE Handbook,
      Fundamentals 2021, ch. 18, Table 1, seated or light work).
    * Outdoor air: ASHRAE Standard 62.1 Table 6.2.2.1 rates by space use (``layout.USES``;
      classroom 3.8 L/s per person + 0.3 L/s per m2, laboratory 5.0 + 0.9), without
      demand-controlled ventilation, as in most existing Gulf buildings. The teaching-lab
      AHU is 100 % outdoor air at 6 air changes per hour (3.5 m ceilings).
    * Lighting 6-14 W/m2 and plug loads 2-30 W/m2 (server room 400 W/m2): of the order of
      the ASHRAE 90.1-2010 space-by-space allowances for buildings of 2008-2013, plug loads
      per ASHRAE Fundamentals ch. 18. Lights run at 90 % when a zone is occupied, 30 % when
      it is conditioned but empty and 5 % when off.
    * Envelope: conductance plus infiltration 1.2-1.4 W/(m2 K) and solar aperture
      0.018-0.022 m2 per m2 of floor (scenario file); heat capacity per the ISO 13790:2008
      classes, 220-300 kJ/(m2 K) for concrete-frame buildings. Chosen so annual intensities
      fall in the bands of reports/twin/campus_calibration.md.
    * Room air at the setpoint and 50 % RH (ASHRAE 55 summer range) for ventilation loads.
    * Supply air 13 degC, reset to 14.5 degC below 22 degC outdoors (common Gulf VAV design).
    * Coil capacity 1.15 x the 99.5th-percentile load of a fault-free, unconstrained run
      over the design period (2024-2025), which is how simulation tools autosize: equipment
      is sized once, so a longer horizon does not resize it.
    * Fans: 1.5 kW per m3/s at design flow (EN 16798-3 class SFP 4), power following
      flow^2.5 with a 35 % VAV minimum; fan coils 0.018 kW per kW of cooling capacity.
    * Secondary pumps: 0.012 kW per kW of building design load, following flow^2.5.
    * ETS: 6.5 degC secondary supply and 8 K design delta-T, falling to 6.4 K at zero load
      (typical Qatari district-cooling design).
    * Base electricity 2.5 W/m2 at all times plus 4 W/m2 while the building is open (lifts,
      IT closets, exterior lighting, exhaust fans); base cooling 1.5 W/m2 at all times for
      comms rooms on 24/7 fan coils that are not modelled as zones (gross floor area).
    * Plant: COP 4.6 at 24 degC wet bulb and 70 % load, -2.5 % per K of wet bulb and a
      quadratic part-load penalty, for water-cooled centrifugal chillers with towers and
      primary pumps (about 0.76-0.95 kW/TR; ASHRAE Handbook, HVAC Systems and Equipment
      2020, ch. 43). Wet bulb from psychrolib (Meyer and Thevenard 2019).
    * Network heat gain 3 % of delivered energy (buried chilled-water pipes).
    * Storage discharges 12:00-18:00 and charges 22:00-06:00 with 0.05 %/h (about 1 %/day) standing loss:
      partial-storage peak shaving, the usual Gulf strategy.
    * Sensor noise: 0.15 K on zone temperature, 0.25 K on supply air, 1 % on meters.

Outputs are hourly, local time (Asia/Qatar), each value covering ``[t, t + 1 h)``.
Meters are energies per hour (chilled water in kWh_th, electricity in kWh); points are
instantaneous values. Counterfactual runs (each planted scenario switched off in turn,
and each intervention withheld) give the exact energy impact of every scenario, which the
M&V and diagnostic evaluations use as ground truth.

The run is causal: nothing in an hour depends on a later hour, and sizing and random draws
are fixed by the design period. :meth:`SimulationResult.until` therefore cuts a shorter
horizon out of a long run, and that cut is exactly what a run ending there would give.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from barid.features.psychro import STANDARD_PRESSURE_PA, humidity_ratio, moist_air_enthalpy_kj_per_kg
from barid.twin.era5 import Weather
from barid.twin.layout import AIR_DENSITY_KG_M3, Layout, build_layout
from barid.twin.occupancy import HOURS, Occupancy, build_occupancy, hours_on
from barid.twin.scenario import CampusScenario, Intervention, Scenario
from barid.twin.timetable import Course, DayInfo, day_calendar, generate_courses

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

__all__ = [
    "Run",
    "SimulationResult",
    "Sizing",
    "StreamInfo",
    "ahu_meter_id",
    "ets_states",
    "plant_cop",
    "run",
    "run_controls",
    "simulate",
    "size_equipment",
]

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]

SENSIBLE_W_PER_PERSON = 70.0
LATENT_W_PER_PERSON = 50.0
CP_AIR_J_KG_K = 1006.0
CP_WATER_KJ_KG_K = 4.19
ROOM_RH_PCT = 50.0
PULL_DOWN_H = 3.0
SIZING_PERCENTILE = 99.5
SIZING_MARGIN = 1.15
SAT_DESIGN_C = 13.0
SAT_RESET_C = 14.5
SAT_RESET_BELOW_C = 22.0
SFP_KW_PER_M3_S = 1.5
VAV_MIN_FLOW = 0.35
FCU_FAN_KW_PER_KW = 0.018
PUMP_KW_PER_KW = 0.012
ETS_SUPPLY_C = 6.5
ETS_DESIGN_DT_K = 8.0
ETS_MIN_FLOW = 0.05
BASE_W_M2 = 2.5
OPEN_W_M2 = 4.0
COMMS_COOLING_W_M2 = 1.5
NETWORK_GAIN = 0.03
TES_LOSS_PER_H = 0.0005
COP_REF = 4.6
COP_WB_REF_C = 24.0
COP_WB_SLOPE = 0.025
COP_PLR_REF = 0.7
COP_PLR_PENALTY = 0.6
TR_KW = 3.517
LIGHT_OCCUPIED, LIGHT_ON_EMPTY, LIGHT_OFF = 0.9, 0.3, 0.05
PRESENT = 0.5
"""People in a zone above which it counts as occupied (lights on, no setback)."""
NOISE = {"zone_temp": 0.15, "sat": 0.25, "ets_temp": 0.08, "meter": 0.01, "flow": 0.02, "valve": 1.0}


def plant_cop(t_wb: FloatArray, plr: FloatArray) -> FloatArray:
    """Plant COP (chillers, towers, primary pumps) against wet bulb and part-load ratio."""
    cop = (
        COP_REF
        * (1.0 - COP_WB_SLOPE * (t_wb - COP_WB_REF_C))
        * (1.0 - COP_PLR_PENALTY * (plr - COP_PLR_REF) ** 2)
    )
    return np.clip(cop, 2.5, 6.5)


@dataclass(frozen=True)
class Sizing:
    """Autosized capacities from the fault-free, unconstrained run."""

    unit_capacity_w: FloatArray
    unit_design_flow_m3_s: FloatArray
    unit_design_sensible_w: FloatArray
    building_design_w: FloatArray


@dataclass(frozen=True)
class Controls:
    """BMS state and fault effects for one run, all hourly."""

    on: BoolArray
    setpoint: FloatArray
    oa: FloatArray
    capacity_factor: FloatArray
    """Per unit: 1 normally, below 1 while a capacity fault is active."""
    dt_factor: FloatArray
    """Per building ETS: 1 normally, below 1 while a low delta-T fault is active."""


@dataclass
class Run:
    """Every hourly state of one simulation run (no sensor noise)."""

    controls: Controls
    zone_temp: FloatArray
    unit_required_w: FloatArray
    unit_delivered_w: FloatArray
    unit_sensible_w: FloatArray
    unit_fraction: FloatArray
    unit_capacity_w: FloatArray
    building_chw_w: FloatArray
    building_elec_w: FloatArray
    ets_supply_c: FloatArray
    ets_return_c: FloatArray
    ets_flow_l_s: FloatArray
    plant_chw_w: FloatArray
    plant_elec_w: FloatArray
    tes_soc_kwh: FloatArray


@dataclass(frozen=True)
class StreamInfo:
    """Metadata of one time series; the graph's Point and Meter nodes are built from it."""

    stream_id: str
    entity: str
    """The node the stream belongs to (equipment, zone, ETS, meter or weather station)."""
    kind: str
    unit: str
    building: str
    """Building id, or the plant or weather station id for campus-level streams."""
    brick_class: str
    """Brick local name of the point or meter class."""
    part_class: str = ""
    """Brick class of the equipment part the point describes (``Supply_Fan``), if any."""


@dataclass
class SimulationResult:
    """Simulated streams plus everything needed to explain them."""

    campus: CampusScenario
    layout: Layout
    weather: Weather
    days: tuple[DayInfo, ...]
    courses: tuple[Course, ...]
    sizing: Sizing
    actual: Run
    counterfactuals: dict[str, Run]
    streams: dict[str, FloatArray]
    stream_info: dict[str, StreamInfo]

    @property
    def index(self) -> pd.DatetimeIndex:
        return self.weather.index

    def until(self, horizon: dt.date) -> SimulationResult:
        """The result cut at ``horizon`` (inclusive): the campus as it stood that day.

        Interventions dated after ``horizon`` drop out with their counterfactuals; every
        remaining array keeps its first hours. Because the run is causal and its sizing and
        random draws are fixed by the design period, the cut equals a run that ended there.
        """
        hours = int(window_hours(self, self.campus.start, horizon).sum())
        campus = self.campus.until(horizon)
        kept = {s.id for s in campus.scenarios} | {i.id for i in campus.interventions}
        return SimulationResult(
            campus=campus,
            layout=self.layout,
            weather=self.weather.until(horizon),
            days=tuple(d for d in self.days if d.day <= horizon),
            courses=self.courses,
            sizing=self.sizing,
            actual=_head(self.actual, hours),
            counterfactuals={k: _head(v, hours) for k, v in self.counterfactuals.items() if k in kept},
            streams={k: v[:hours] for k, v in self.streams.items()},
            stream_info=self.stream_info,
        )


def _head[D: DataclassInstance](record: D, hours: int) -> D:
    """A dataclass of hourly arrays (nested ones included) cut to its first ``hours``."""
    changes: dict[str, Any] = {}
    for f in dataclasses.fields(record):
        value = getattr(record, f.name)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            changes[f.name] = _head(value, hours)
        elif isinstance(value, np.ndarray | pd.Index):
            changes[f.name] = value[:hours]
    return dataclasses.replace(record, **changes)


# --------------------------------------------------------------------------- controls


def _room_enthalpy(setpoint: FloatArray) -> FloatArray:
    """Room-air enthalpy (kJ/kg) at each setpoint and 50 % RH, looked up per distinct value."""
    values, inverse = np.unique(setpoint, return_inverse=True)
    w = humidity_ratio(values, ROOM_RH_PCT, STANDARD_PRESSURE_PA)
    return moist_air_enthalpy_kj_per_kg(values, w)[inverse].reshape(setpoint.shape)


def _iso_dow_of_hour(occ: Occupancy) -> npt.NDArray[np.int64]:
    return np.array([d.day.isoweekday() for d in occ.days])[occ.day_of_hour]


def _zones_of(layout: Layout, entities: Iterable[str]) -> list[int]:
    """Zones affected by a list of entity ids (zones directly, or the zones a unit serves)."""
    out: set[int] = set()
    for entity in entities:
        if entity in layout.zone_ids:
            out.add(layout.zone_index(entity))
        elif entity in layout.unit_ids:
            out |= {int(z) for z in layout.zones_of_unit(entity)}
    return sorted(out)


ScenarioEffect = Callable[[Scenario, Layout, Occupancy, Controls, BoolArray], None]


def _overcooling(s: Scenario, layout: Layout, occ: Occupancy, c: Controls, when: BoolArray) -> None:
    for z in _zones_of(layout, s.entities["zones"]):
        mask = when & c.on[:, z]
        c.setpoint[mask, z] = s.number("setpoint_c")


def _capacity_fault(s: Scenario, layout: Layout, occ: Occupancy, c: Controls, when: BoolArray) -> None:
    for unit in s.entities["equipment"]:
        if unit in layout.unit_ids:
            c.capacity_factor[when, layout.unit_index(unit)] = s.number("capacity_factor")


def _after_hours(s: Scenario, layout: Layout, occ: Occupancy, c: Controls, when: BoolArray) -> None:
    hour_on = hours_on(s.windows("hours"))[np.tile(np.arange(HOURS), len(occ.days))]
    mask = when & np.isin(_iso_dow_of_hour(occ), s.integers("days")) & hour_on
    for z in _zones_of(layout, s.entities["equipment"]):
        c.on[mask, z] = True


def _low_delta_t(s: Scenario, layout: Layout, occ: Occupancy, c: Controls, when: BoolArray) -> None:
    building = layout.building_ids.index(s.building)
    c.dt_factor[when, building] = s.number("delta_t_factor")


def _stale_ramadan_schedule(
    s: Scenario, layout: Layout, occ: Occupancy, c: Controls, when: BoolArray
) -> None:
    hour_on = hours_on(s.windows("schedule"))[np.tile(np.arange(HOURS), len(occ.days))]
    ramadan_workday = np.array([d.day_type == "ramadan" for d in occ.days])[occ.day_of_hour]
    mask = when & ramadan_workday
    for z in _zones_of(layout, s.entities["equipment"]):
        c.on[mask, z] = hour_on[mask]


SCENARIO_EFFECTS: dict[str, ScenarioEffect] = {
    "overcooling_unscheduled_rooms": _overcooling,
    "ahu_cooling_capacity_fault": _capacity_fault,
    "ahu_after_hours_operation": _after_hours,
    "low_delta_t": _low_delta_t,
    "ramadan_schedule_not_updated": _stale_ramadan_schedule,
}
"""How each scenario ``kind`` in the YAML changes the BMS or the plant."""
SCHEDULE_KINDS = frozenset({"ahu_after_hours_operation", "ramadan_schedule_not_updated"})
"""Kinds that change when zones run; they are applied before setpoints are set."""


def _zone_standby(
    campus: CampusScenario, i: Intervention, layout: Layout, occ: Occupancy, c: Controls
) -> None:
    when = occ.day_mask(i.date, occ.days[-1].day)
    for z in _zones_of(layout, i.entities["zones"]):
        mask = when & c.on[:, z]
        c.setpoint[mask, z] = float(i.params["standby_setpoint_c"])
        if not i.params.get("outdoor_air", True):
            c.oa[mask, z] = 0.0


def _schedule_hours(
    campus: CampusScenario, i: Intervention, layout: Layout, occ: Occupancy, c: Controls
) -> None:
    """From ``i.date`` on, the zones of ``i.entities.equipment`` run on the new schedule's hours."""
    table = campus.schedules[i.text("schedule")]
    by_type = {d.day_type: hours_on(table.windows(d.day_type)) for d in occ.days}
    hours = np.concatenate([by_type[d.day_type] for d in occ.days])
    when = occ.day_mask(i.date, occ.days[-1].day)
    for z in _zones_of(layout, i.entities["equipment"]):
        c.on[when, z] = hours[when]


def _schedule_setback(
    campus: CampusScenario, i: Intervention, layout: Layout, occ: Occupancy, c: Controls
) -> None:
    """From ``i.date`` on, hold the units' unoccupied zones at the unoccupied setpoint on the new
    schedule's setback day types.

    A zone is unoccupied for the whole day when nobody is in it at any hour (no class, no
    booking, no presence), so a zone people use keeps the occupied setpoint all day, and an
    empty one is still cooled whenever it would rise above the setback, never left to float.
    """
    table = campus.schedules[i.text("schedule")]
    if not table.setback:
        return
    n_days = len(occ.days)
    empty = (occ.people.reshape(n_days, 24, layout.n_zones) <= PRESENT).all(axis=1)
    setback_day = np.array([d.day_type in table.setback and d.day >= i.date for d in occ.days])
    for z in _zones_of(layout, i.entities["equipment"]):
        hours = np.repeat(setback_day & empty[:, z], 24) & c.on[:, z]
        c.setpoint[hours, z] = campus.setpoints.unoccupied_c


InterventionEffect = Callable[[CampusScenario, Intervention, Layout, Occupancy, Controls], None]

INTERVENTION_HOURS: dict[str, InterventionEffect] = {"schedule_change": _schedule_hours}
"""Interventions that change when units run: applied with the schedule faults, before setpoints
follow the on/off state."""
INTERVENTION_SETPOINTS: dict[str, InterventionEffect] = {
    "zone_standby": _zone_standby,
    "schedule_change": _schedule_setback,
}
"""Interventions that change setpoints or outdoor air: applied once setpoints follow on/off."""


def controls(
    campus: CampusScenario,
    layout: Layout,
    occ: Occupancy,
    active: frozenset[str],
    extended: frozenset[str] = frozenset(),
) -> Controls:
    """BMS schedule, setpoints and fault effects for the scenarios and interventions in ``active``.

    Scenarios in ``extended`` stay active to the end of the period: the counterfactual of an
    intervention is the fault it fixes carrying on, which is what M&V's baseline projects.
    """
    n = len(occ.index)
    c = Controls(
        on=occ.on.copy(),
        setpoint=np.zeros((n, layout.n_zones)),
        oa=np.zeros((n, layout.n_zones)),
        capacity_factor=np.ones((n, layout.n_units)),
        dt_factor=np.ones((n, len(layout.building_ids))),
    )
    planted = [s for s in campus.scenarios if s.id in active]

    def when(s: Scenario) -> BoolArray:
        return occ.day_mask(s.start, campus.end if s.id in extended else s.end)

    fixes = [i for i in campus.interventions if i.id in active]
    for s in planted:  # schedule faults first: setpoints and outdoor air follow the on/off state
        if s.kind in SCHEDULE_KINDS:
            SCENARIO_EFFECTS[s.kind](s, layout, occ, c, when(s))
    for i in fixes:
        if i.kind in INTERVENTION_HOURS:
            INTERVENTION_HOURS[i.kind](campus, i, layout, occ, c)
    c.setpoint[:] = np.where(c.on, campus.setpoints.occupied_c, campus.setpoints.unoccupied_c)
    c.oa[:] = np.where(c.on, layout.zone_oa[None, :], 0.0)
    for s in planted:
        if s.kind not in SCHEDULE_KINDS:
            SCENARIO_EFFECTS[s.kind](s, layout, occ, c, when(s))
    for i in fixes:
        if i.kind in INTERVENTION_SETPOINTS:
            INTERVENTION_SETPOINTS[i.kind](campus, i, layout, occ, c)
    return c


# --------------------------------------------------------------------------- physics


def _internal_gains(layout: Layout, occ: Occupancy, on: BoolArray) -> tuple[FloatArray, FloatArray]:
    """(lights, plug) electric power per zone, W; all of it ends up as sensible heat."""
    occupied = occ.people > PRESENT
    light = layout.zone_lpd_w * np.where(occupied, LIGHT_OCCUPIED, np.where(on, LIGHT_ON_EMPTY, LIGHT_OFF))
    use = np.clip(occ.people / np.maximum(0.5 * layout.zone_capacity, 1.0), 0.0, 1.0)
    base = layout.zone_epd_base
    plug = layout.zone_epd_w * (base + (1.0 - base) * use)
    return light, plug


def run(
    campus: CampusScenario,
    layout: Layout,
    occ: Occupancy,
    weather: Weather,
    *,
    active: frozenset[str],
    sizing: Sizing | None,
    extended: frozenset[str] = frozenset(),
) -> Run:
    """One simulation run. ``sizing=None`` means unconstrained coils (the sizing run)."""
    return run_controls(
        campus, layout, occ, weather, controls(campus, layout, occ, active, extended), sizing=sizing
    )


def run_controls(
    campus: CampusScenario,
    layout: Layout,
    occ: Occupancy,
    weather: Weather,
    c: Controls,
    *,
    sizing: Sizing | None,
) -> Run:
    """One simulation run on given BMS controls: :func:`run` once :func:`controls` has set them.

    A caller that changes the controls itself (the what-if preview, :mod:`barid.live.whatif`)
    steps the same physics; the run starts from the occupied setpoint at the first hour of ``occ``.
    """
    n, nz, nu = len(occ.index), layout.n_zones, layout.n_units
    light, plug = _internal_gains(layout, occ, c.on)
    q_int = occ.people * SENSIBLE_W_PER_PERSON + light + plug
    latent = occ.people * LATENT_W_PER_PERSON
    h_room = _room_enthalpy(c.setpoint)
    vent = c.oa * (weather.h_out[:, None] - h_room) * 1000.0
    solar = layout.zone_solar[None, :] * weather.ghi[:, None]
    unit_cap = (
        np.full((n, nu), np.inf) if sizing is None else sizing.unit_capacity_w[None, :] * c.capacity_factor
    )

    temp = np.empty((n, nz))
    unit_req = np.zeros((n, nu))
    unit_sens = np.zeros((n, nu))
    fraction = np.ones((n, nu))
    state = np.full(nz, campus.setpoints.occupied_c)
    zone_unit = layout.zone_unit
    for t in range(n):
        on = c.on[t]
        gain = layout.zone_ua * (weather.t_out[t] - state) + solar[t] + q_int[t]
        need = np.where(
            on,
            np.maximum(gain + layout.zone_cap * (state - c.setpoint[t]) / (PULL_DOWN_H * 3600.0), 0.0),
            0.0,
        )
        coil = np.where(on, need + latent[t] + vent[t], 0.0)
        required = np.maximum(np.bincount(zone_unit, weights=coil, minlength=nu), 0.0)
        f = np.where(required > unit_cap[t], unit_cap[t] / np.maximum(required, 1e-9), 1.0)
        shortfall = (1.0 - f[zone_unit]) * np.maximum(coil, 0.0)
        delivered = np.maximum(need - shortfall, 0.0)
        state = state + (gain - delivered) * 3600.0 / layout.zone_cap
        temp[t] = state
        unit_req[t] = required
        unit_sens[t] = np.bincount(zone_unit, weights=need, minlength=nu)
        fraction[t] = f
    delivered_units = unit_req * fraction
    unit_on = np.zeros((n, nu), dtype=bool)
    for u in range(nu):
        unit_on[:, u] = c.on[:, layout.zone_unit == u].any(axis=1)

    nb = len(layout.building_ids)
    building_chw = np.stack(
        [delivered_units[:, layout.unit_building == b].sum(axis=1) for b in range(nb)], axis=1
    )
    building_chw = building_chw + COMMS_COOLING_W_M2 * layout.building_gross_m2[None, :]
    design = building_chw.max(axis=0) if sizing is None else sizing.building_design_w
    supply, ret, flow = _ets(campus, building_chw, design, c.dt_factor)
    elec = _building_electricity(
        layout,
        occ,
        c,
        light=light,
        plug=plug,
        unit_on=unit_on,
        unit_sens=unit_sens,
        flow=flow,
        design_w=design,
        sizing=sizing,
    )
    plant_chw, plant_elec, soc = _plant(campus, weather, occ, building_chw.sum(axis=1) * (1.0 + NETWORK_GAIN))
    return Run(
        controls=c,
        zone_temp=temp,
        unit_required_w=unit_req,
        unit_delivered_w=delivered_units,
        unit_sensible_w=unit_sens,
        unit_fraction=fraction,
        unit_capacity_w=unit_cap,
        building_chw_w=building_chw,
        building_elec_w=elec,
        ets_supply_c=supply,
        ets_return_c=ret,
        ets_flow_l_s=flow,
        plant_chw_w=plant_chw,
        plant_elec_w=plant_elec,
        tes_soc_kwh=soc,
    )


def _ets(
    campus: CampusScenario, load_w: FloatArray, design_w: FloatArray, dt_factor: FloatArray
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Secondary-side supply and return temperature (degC) and flow (L/s) at each ETS."""
    contracted_w = np.array([b.ets.contracted_tr * TR_KW * 1000.0 for b in campus.buildings])
    return ets_states(load_w, design_w, contracted_w, dt_factor)


def ets_states(
    load_w: FloatArray, design_w: FloatArray, contracted_w: FloatArray, dt_factor: FloatArray
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Supply and return temperature (degC) and flow (L/s) of ETSs carrying ``load_w``.

    The supply rises 0.8 K as the load nears the contracted capacity, the delta-T falls from
    its design value towards 80 % at no load (times ``dt_factor``, below 1 while a low delta-T
    fault is active), and the flow never drops below 5 % of design.
    """
    plr = load_w / contracted_w
    supply = ETS_SUPPLY_C + 0.8 * np.clip((plr - 0.85) / 0.15, 0.0, 1.0)
    delta_t = ETS_DESIGN_DT_K * (0.8 + 0.2 * np.clip(plr, 0.0, 1.0)) * dt_factor
    design_flow = design_w / 1000.0 / (CP_WATER_KJ_KG_K * ETS_DESIGN_DT_K)
    flow = np.maximum(load_w / 1000.0 / (CP_WATER_KJ_KG_K * delta_t), ETS_MIN_FLOW * design_flow)
    delta_t = load_w / 1000.0 / (CP_WATER_KJ_KG_K * flow)
    return supply, supply + delta_t, flow


def _building_electricity(
    layout: Layout,
    occ: Occupancy,
    c: Controls,
    *,
    light: FloatArray,
    plug: FloatArray,
    unit_on: BoolArray,
    unit_sens: FloatArray,
    flow: FloatArray,
    design_w: FloatArray,
    sizing: Sizing | None,
) -> FloatArray:
    """Electric power per building, W: lights, plugs, fans, secondary pumps and base services."""
    nb = len(layout.building_ids)
    elec = np.zeros((len(occ.index), nb))
    if sizing is None:
        design_flow = np.zeros(layout.n_units)
        design_sens = np.ones(layout.n_units)
        capacity = np.zeros(layout.n_units)
    else:
        design_flow, design_sens, capacity = (
            sizing.unit_design_flow_m3_s,
            sizing.unit_design_sensible_w,
            sizing.unit_capacity_w,
        )
    flow_frac = np.where(
        layout.unit_full_oa[None, :],
        1.0,
        np.clip(unit_sens / np.maximum(design_sens, 1.0), VAV_MIN_FLOW, 1.0),
    )
    ahu_fan = (
        np.where(layout.unit_is_ahu, SFP_KW_PER_M3_S * design_flow, 0.0)[None, :] * flow_frac**2.5 * 1000.0
    )
    fcu_fan = np.where(layout.unit_is_ahu, 0.0, FCU_FAN_KW_PER_KW * capacity)[None, :]
    fans = np.where(unit_on, ahu_fan + fcu_fan, 0.0)
    building_open = np.stack([c.on[:, layout.zone_building == b].any(axis=1) for b in range(nb)], axis=1)
    design_flow_l_s = design_w / 1000.0 / (CP_WATER_KJ_KG_K * ETS_DESIGN_DT_K)
    pump = PUMP_KW_PER_KW * design_w * np.clip(flow / np.maximum(design_flow_l_s, 1e-9), 0.0, 1.6) ** 2.5
    for b in range(nb):
        zones = layout.zone_building == b
        units = layout.unit_building == b
        gross = layout.building_gross_m2[b]
        elec[:, b] = (
            light[:, zones].sum(axis=1)
            + plug[:, zones].sum(axis=1)
            + fans[:, units].sum(axis=1)
            + pump[:, b]
            + gross * (BASE_W_M2 + OPEN_W_M2 * building_open[:, b])
        )
    return elec


def _plant(
    campus: CampusScenario, weather: Weather, occ: Occupancy, demand_w: FloatArray
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Chiller production (W), plant electricity (W) and storage state of charge (kWh_th).

    Storage discharges evenly over the afternoon window and charges overnight, but only
    into the chillers' spare capacity; at any other hour it covers demand above capacity
    (the Sunday-morning pull-down after a weekend off) while it has charge left.
    """
    tes = campus.plant.storage
    capacity_kw = campus.plant.capacity_tr * TR_KW
    hours = occ.index.hour.to_numpy()
    d0, d1 = tes.discharge_hours
    c0, c1 = tes.charge_hours
    soc = 0.5 * tes.capacity_kwh_th
    production = np.empty_like(demand_w)
    socs = np.empty_like(demand_w)
    for t, hour in enumerate(hours):
        soc *= 1.0 - TES_LOSS_PER_H
        demand_kw = demand_w[t] / 1000.0
        excess = max(demand_kw - capacity_kw, 0.0)
        if d0 <= hour < d1:
            transfer = -min(tes.max_rate_kw_th, max(soc / (d1 - hour), excess), demand_kw, soc)
        elif (hour >= c0 or hour < c1) and not excess:
            left = (c1 - hour) % 24 or 24
            transfer = min(tes.max_rate_kw_th, (tes.capacity_kwh_th - soc) / left, capacity_kw - demand_kw)
        else:
            transfer = -min(tes.max_rate_kw_th, excess, soc)
        soc += transfer
        production[t] = (demand_kw + transfer) * 1000.0
        socs[t] = soc
    plr = production / (capacity_kw * 1000.0)
    return production, production / plant_cop(weather.t_wb, plr), socs


def size_equipment(layout: Layout, sizing_run: Run, design: BoolArray | None = None) -> Sizing:
    """Capacities from the unconstrained, fault-free run (1.15 x the 99.5th percentile).

    Only the ``design`` hours count (all hours when omitted): equipment is sized once.
    """
    hours = np.ones(len(sizing_run.unit_required_w), dtype=bool) if design is None else design
    req = np.where(sizing_run.unit_required_w[hours] > 0, sizing_run.unit_required_w[hours], np.nan)
    sens = np.where(sizing_run.unit_sensible_w[hours] > 0, sizing_run.unit_sensible_w[hours], np.nan)
    capacity = SIZING_MARGIN * np.nanpercentile(req, SIZING_PERCENTILE, axis=0)
    design_sens = np.nanpercentile(sens, SIZING_PERCENTILE, axis=0)
    flow = design_sens / (AIR_DENSITY_KG_M3 * CP_AIR_J_KG_K * (24.0 - SAT_DESIGN_C))
    oa_flow = (
        np.bincount(layout.zone_unit, weights=layout.zone_oa, minlength=layout.n_units) / AIR_DENSITY_KG_M3
    )
    flow = np.where(layout.unit_full_oa, np.maximum(flow, oa_flow), flow)
    building = SIZING_MARGIN * np.percentile(sizing_run.building_chw_w[hours], SIZING_PERCENTILE, axis=0)
    return Sizing(
        unit_capacity_w=capacity,
        unit_design_flow_m3_s=np.where(layout.unit_is_ahu, flow, 0.0),
        unit_design_sensible_w=design_sens,
        building_design_w=building,
    )


# --------------------------------------------------------------------------- streams


def ahu_meter_id(ahu_id: str) -> str:
    """The id of the chilled-water meter on an air-handling unit."""
    return f"{ahu_id}-M-CHW"


def _noise(seed: int, stream: str, size: int, scale: float) -> FloatArray:
    """Sensor noise, seeded per stream so one stream's noise never depends on another's."""
    rng = np.random.default_rng([seed, zlib.crc32(stream.encode())])
    return rng.normal(0.0, scale, size)


class _StreamWriter:
    """Collects streams and their metadata, adding seeded sensor noise."""

    def __init__(self, seed: int, size: int) -> None:
        self.seed, self.size = seed, size
        self.values: dict[str, FloatArray] = {}
        self.info: dict[str, StreamInfo] = {}

    def add(
        self,
        info: StreamInfo,
        values: FloatArray,
        noise: str | None = None,
        *,
        relative: bool = False,
        decimals: int = 2,
        bounds: tuple[float, float] | None = None,
    ) -> None:
        if noise is not None:
            jitter = _noise(self.seed, info.stream_id, self.size, NOISE[noise])
            values = values * (1.0 + jitter) if relative else values + jitter
        if bounds is not None:
            values = np.clip(values, *bounds)
        self.values[info.stream_id] = np.round(values, decimals)
        self.info[info.stream_id] = info


def _ahu_signals(
    layout: Layout, weather: Weather, r: Run, *, ahu_id: str, full_oa: bool
) -> dict[str, FloatArray]:
    """Noise-free SAT, SAT setpoint, cooling-valve command and fan status of one AHU."""
    u = layout.unit_index(ahu_id)
    zones = layout.zones_of_unit(ahu_id)
    area = layout.zone_area[zones]
    t_return = (r.zone_temp[:, zones] * area).sum(axis=1) / area.sum()
    fan_on = r.controls.on[:, zones].any(axis=1)
    sat_sp = np.where(weather.t_out >= SAT_RESET_BELOW_C, SAT_DESIGN_C, SAT_RESET_C)
    supply_mass = np.maximum(r.unit_sensible_w[:, u] / (CP_AIR_J_KG_K * (24.0 - SAT_DESIGN_C)), 1e-6)
    oa_mass = r.controls.oa[:, zones].sum(axis=1)
    oa_frac = np.ones_like(oa_mass) if full_oa else np.clip(oa_mass / supply_mass, 0.0, 1.0)
    t_mix = t_return + oa_frac * (weather.t_out - t_return)
    shortfall = 1.0 - r.unit_fraction[:, u]
    sat = np.where(fan_on, sat_sp + shortfall * np.maximum(t_mix - sat_sp, 0.0), t_return)
    load = np.clip(r.unit_required_w[:, u] / r.unit_capacity_w[:, u], 0.0, 1.0)
    valve = np.where(fan_on, 100.0 * load**0.8, 0.0)
    return {"SAT": sat, "SAT_SP": sat_sp, "CHW_VLV": valve, "FAN_STATUS": fan_on.astype(float)}


def _streams(campus: CampusScenario, layout: Layout, weather: Weather, r: Run) -> _StreamWriter:
    """Measured-looking meters and points, with seeded sensor noise."""
    w = _StreamWriter(campus.seed, len(weather.index))
    for b, building in enumerate(campus.buildings):
        bid, code, ets = building.id, building.code, building.ets.id
        chw, elec = f"{code}-M-CHW", f"{code}-M-ELEC"
        w.add(
            StreamInfo(chw, chw, "chilledwater", "kWh_th", bid, "Building_Chilled_Water_Meter"),
            r.building_chw_w[:, b] / 1000.0,
            "meter",
            relative=True,
            decimals=1,
        )
        # Each AHU meter is read from the building meter's own reading (its relative error
        # included), so the AHU meters and the communications load add up to the building meter
        # to rounding. An independent error on each would break that sum.
        reading = 1.0 + _noise(campus.seed, chw, w.size, NOISE["meter"])
        for ahu in building.ahus:
            meter = ahu_meter_id(ahu.id)
            w.add(
                StreamInfo(meter, meter, "chilledwater", "kWh_th", bid, "Chilled_Water_Meter"),
                r.unit_delivered_w[:, layout.unit_index(ahu.id)] / 1000.0 * reading,
                decimals=1,
            )
        w.add(
            StreamInfo(elec, elec, "electricity", "kWh", bid, "Building_Electrical_Meter"),
            r.building_elec_w[:, b] / 1000.0,
            "meter",
            relative=True,
            decimals=1,
        )
        w.add(
            StreamInfo(
                f"{ets}.CHWS_T",
                ets,
                "chw_supply_temp",
                "degC",
                bid,
                "Chilled_Water_Supply_Temperature_Sensor",
            ),
            r.ets_supply_c[:, b],
            "ets_temp",
        )
        w.add(
            StreamInfo(
                f"{ets}.CHWR_T",
                ets,
                "chw_return_temp",
                "degC",
                bid,
                "Chilled_Water_Return_Temperature_Sensor",
            ),
            r.ets_return_c[:, b],
            "ets_temp",
        )
        w.add(
            StreamInfo(f"{ets}.CHW_FLOW", ets, "chw_flow", "L/s", bid, "Chilled_Water_Flow_Sensor"),
            r.ets_flow_l_s[:, b],
            "flow",
            relative=True,
        )
        for ahu in building.ahus:
            sig = _ahu_signals(layout, weather, r, ahu_id=ahu.id, full_oa=ahu.outdoor_air == "full")
            on = sig["FAN_STATUS"] > 0.5
            w.add(
                StreamInfo(
                    f"{ahu.id}.SAT", ahu.id, "supply_air_temp", "degC", bid, "Supply_Air_Temperature_Sensor"
                ),
                sig["SAT"],
                "sat",
            )
            w.add(
                StreamInfo(
                    f"{ahu.id}.SAT_SP",
                    ahu.id,
                    "supply_air_temp_setpoint",
                    "degC",
                    bid,
                    "Supply_Air_Temperature_Setpoint",
                ),
                sig["SAT_SP"],
                decimals=1,
            )
            valve = sig["CHW_VLV"] + np.where(
                on, _noise(campus.seed, f"{ahu.id}.CHW_VLV", w.size, NOISE["valve"]), 0.0
            )
            w.add(
                StreamInfo(
                    f"{ahu.id}.CHW_VLV",
                    ahu.id,
                    "chw_valve",
                    "%",
                    bid,
                    "Valve_Position_Command",
                    "Chilled_Water_Coil",
                ),
                valve,
                decimals=1,
                bounds=(0.0, 100.0),
            )
            w.add(
                StreamInfo(
                    f"{ahu.id}.FAN_STATUS",
                    ahu.id,
                    "fan_status",
                    "on/off",
                    bid,
                    "Fan_On_Off_Status",
                    "Supply_Fan",
                ),
                sig["FAN_STATUS"],
                decimals=0,
            )
        for _, zone in building.zones():
            z = layout.zone_index(zone.id)
            w.add(
                StreamInfo(
                    f"{zone.id}.ZN_T", zone.id, "zone_air_temp", "degC", bid, "Zone_Air_Temperature_Sensor"
                ),
                r.zone_temp[:, z],
                "zone_temp",
            )
            w.add(
                StreamInfo(
                    f"{zone.id}.ZN_SP",
                    zone.id,
                    "zone_air_temp_setpoint",
                    "degC",
                    bid,
                    "Zone_Air_Temperature_Setpoint",
                ),
                r.controls.setpoint[:, z],
                decimals=1,
            )
    plant = campus.plant.id
    w.add(
        StreamInfo(
            f"{plant}-M-CHW", f"{plant}-M-CHW", "chilledwater", "kWh_th", plant, "Chilled_Water_Meter"
        ),
        r.plant_chw_w / 1000.0,
        "meter",
        relative=True,
        decimals=1,
    )
    w.add(
        StreamInfo(f"{plant}-M-ELEC", f"{plant}-M-ELEC", "electricity", "kWh", plant, "Electrical_Meter"),
        r.plant_elec_w / 1000.0,
        "meter",
        relative=True,
        decimals=1,
    )
    return w


def simulate(
    campus: CampusScenario,
    weather: Weather,
    *,
    counterfactuals: bool = True,
    sizing: Sizing | None = None,
) -> SimulationResult:
    """Simulate the campus over the weather index with every planted scenario active.

    With ``counterfactuals``, also re-run with each scenario switched off in turn, and each
    intervention withheld (the fault it repairs, if any, carrying on), so every exact energy
    impact is known.

    Equipment is autosized over the design period of this run unless ``sizing`` installs it:
    a building keeps its equipment when only the weather changes (:mod:`barid.twin.placebo`).
    """
    expected = pd.date_range(
        pd.Timestamp(campus.start, tz=campus.site.tz),
        pd.Timestamp(campus.end, tz=campus.site.tz) + pd.Timedelta(hours=23),
        freq="h",
    )
    if not weather.index.equals(expected):
        msg = "weather index must cover every local hour of the scenario period"
        raise ValueError(msg)
    rng = np.random.default_rng(campus.seed)
    layout = build_layout(campus)
    days = tuple(day_calendar(campus))
    courses = tuple(generate_courses(campus, rng))
    occ = build_occupancy(campus, layout, days, courses, weather.index, rng=rng)
    if sizing is None:
        sizing_run = run(campus, layout, occ, weather, active=frozenset(), sizing=None)
        sizing = size_equipment(layout, sizing_run, occ.day_mask(campus.start, campus.design_end))
    elif sizing.unit_capacity_w.shape != (layout.n_units,):
        msg = f"the sizing is for {len(sizing.unit_capacity_w)} units; the campus has {layout.n_units}"
        raise ValueError(msg)
    everything = frozenset(s.id for s in campus.scenarios) | frozenset(i.id for i in campus.interventions)
    actual = run(campus, layout, occ, weather, active=everything, sizing=sizing)
    alternatives: dict[str, Run] = {}
    if counterfactuals:
        for scenario in campus.scenarios:
            alternatives[scenario.id] = run(
                campus, layout, occ, weather, active=everything - {scenario.id}, sizing=sizing
            )
        for fix in campus.interventions:
            alternatives[fix.id] = run(
                campus,
                layout,
                occ,
                weather,
                active=everything - {fix.id},
                sizing=sizing,
                extended=frozenset({fix.fixes} if fix.fixes else ()),
            )
    streams = _streams(campus, layout, weather, actual)
    return SimulationResult(
        campus=campus,
        layout=layout,
        weather=weather,
        days=days,
        courses=courses,
        sizing=sizing,
        actual=actual,
        counterfactuals=alternatives,
        streams=streams.values,
        stream_info=streams.info,
    )


def window_hours(result: SimulationResult, start: dt.date, end: dt.date) -> BoolArray:
    """Hours of the result whose local date falls in ``start``..``end``."""
    dates = result.index.date
    return (dates >= start) & (dates <= end)
