"""The hotel's published streams: what its meters, BMS and GRMS would have recorded.

Three kinds, all in the campus's long form (``timestamp``, ``stream_id``, ``value``):

* **Hourly over the whole period**: the building's chilled-water and electricity meters, a
  chilled-water meter on each guest riser, AHU and MAU branch (where the fixes for the
  planted faults act), the ETS, the AHUs and MAUs, and the podium and corridor zones.
* **Hourly guest-room trends** over the GRMS's trend window (``grms.trend_from`` to the
  end): each room's temperature and humidity and its fan coil's valve. A GRMS keeps months
  of room trends, not years; three months of 300 rooms is what the store can carry.
* **Change of value on the 10-minute GRMS clock**, over the same window: key-card occupancy,
  set point, fresh-air damper, dehumidify command and balcony door. One row per change (and
  one at the start of the window), so a rule can time the 20-minute setback to the step.

Every stream's sensor noise is seeded by the stream's own name, meters included: each meter
is its own instrument, so the branch meters do not add up to the building meter exactly, as
separate physical meters never do. Discrete signals and set points carry no noise.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt
import pandas as pd

from barid.twin.hotel.grms import room_faults, room_steps
from barid.twin.hotel.scenario import HotelAhu
from barid.twin.hotel.simulate import HotelResult
from barid.twin.layout import AIR_DENSITY_KG_M3
from barid.twin.simulate import (
    CP_AIR_J_KG_K,
    NOISE,
    SAT_DESIGN_C,
    SAT_RESET_BELOW_C,
    SAT_RESET_C,
    VAV_MIN_FLOW,
    StreamInfo,
    ahu_meter_id,
)

__all__ = [
    "HOURLY",
    "ROOM_EVENTS",
    "ROOM_TRENDS",
    "HotelSeries",
    "HotelStream",
    "hotel_meter_series",
    "hotel_series",
    "stream_noise",
]

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]

HOURLY = "PT1H"
ROOM_TRENDS = "PT1H"
ROOM_EVENTS = "COV"
"""Change of value on the GRMS clock: a row whenever the value changes."""
HUMIDITY_NOISE_PCT = 1.0


@dataclass(frozen=True, slots=True)
class HotelStream:
    """A stream's metadata and where it is published."""

    info: StreamInfo
    file: str
    interval: str


@dataclass
class HotelSeries:
    """Every published stream of the hotel, before it is written to Parquet."""

    index: pd.DatetimeIndex
    hourly: dict[str, FloatArray] = field(default_factory=dict[str, FloatArray])
    trend_index: pd.DatetimeIndex = field(default_factory=lambda: pd.DatetimeIndex([]))
    trends: dict[str, FloatArray] = field(default_factory=dict[str, FloatArray])
    events: pd.DataFrame = field(default_factory=pd.DataFrame)
    streams: dict[str, HotelStream] = field(default_factory=dict[str, HotelStream])


def stream_noise(seed: int, stream: str, size: int, scale: float) -> FloatArray:
    """Sensor noise seeded by the stream's own name, so no stream's noise depends on another's."""
    rng = np.random.default_rng([seed, zlib.crc32(stream.encode())])
    return rng.normal(0.0, scale, size)


class _Writer:
    def __init__(self, result: HotelResult) -> None:
        self.seed = result.hotel.seed
        self.building = result.hotel.building.id
        self.series = HotelSeries(index=result.index)

    def hourly(
        self,
        info: StreamInfo,
        values: FloatArray,
        *,
        file: str,
        noise: float = 0.0,
        relative: bool = False,
        decimals: int = 2,
        bounds: tuple[float, float] | None = None,
    ) -> None:
        self.series.hourly[info.stream_id] = _finish(
            self.seed,
            info.stream_id,
            values,
            noise=noise,
            relative=relative,
            decimals=decimals,
            bounds=bounds,
        )
        self.series.streams[info.stream_id] = HotelStream(info, file, HOURLY)

    def trend(
        self,
        info: StreamInfo,
        values: FloatArray,
        *,
        noise: float,
        decimals: int,
        bounds: tuple[float, float],
    ) -> None:
        self.series.trends[info.stream_id] = _finish(
            self.seed, info.stream_id, values, noise=noise, relative=False, decimals=decimals, bounds=bounds
        )
        self.series.streams[info.stream_id] = HotelStream(info, "rooms.parquet", ROOM_TRENDS)


def _finish(
    seed: int,
    stream: str,
    values: FloatArray,
    *,
    noise: float,
    relative: bool,
    decimals: int,
    bounds: tuple[float, float] | None,
) -> FloatArray:
    if noise:
        jitter = stream_noise(seed, stream, len(values), noise)
        values = values * (1.0 + jitter) if relative else values + jitter
    if bounds is not None:
        values = np.clip(values, *bounds)
    return np.round(values, decimals)


def _meters(w: _Writer, result: HotelResult) -> None:
    b, m, layout = result.hotel.building, result.actual.meters, result.layout
    rows = [
        (b.chw_meter_id, b.id, "chilledwater", "kWh_th", "Building_Chilled_Water_Meter", m.building_chw_w),
        (b.elec_meter_id, b.id, "electricity", "kWh", "Building_Electrical_Meter", m.building_elec_w),
    ]
    rows += [
        (b.unit_meter_id(r), r, "chilledwater", "kWh_th", "Chilled_Water_Meter", m.riser_w[:, i])
        for i, r in enumerate(layout.risers)
    ]
    rows += [
        (ahu_meter_id(a.id), a.id, "chilledwater", "kWh_th", "Chilled_Water_Meter", m.ahu_w[:, i])
        for i, a in enumerate(b.ahus)
    ]
    rows += [
        (b.unit_meter_id(u.id), u.id, "chilledwater", "kWh_th", "Chilled_Water_Meter", m.mau_w[:, i])
        for i, u in enumerate(b.maus)
    ]
    for stream, entity, kind, unit, brick, watts in rows:
        w.hourly(
            StreamInfo(stream, entity, kind, unit, w.building, brick),
            watts / 1000.0,
            file="meters.parquet",
            noise=NOISE["meter"],
            relative=True,
            decimals=1,
        )


def _ets(w: _Writer, result: HotelResult) -> None:
    ets, run = result.hotel.building.ets.id, result.actual
    for suffix, kind, unit, brick, values, noise, relative in (
        (
            "CHWS_T",
            "chw_supply_temp",
            "degC",
            "Chilled_Water_Supply_Temperature_Sensor",
            run.ets_supply_c,
            NOISE["ets_temp"],
            False,
        ),
        (
            "CHWR_T",
            "chw_return_temp",
            "degC",
            "Chilled_Water_Return_Temperature_Sensor",
            run.ets_return_c,
            NOISE["ets_temp"],
            False,
        ),
        ("CHW_FLOW", "chw_flow", "L/s", "Chilled_Water_Flow_Sensor", run.ets_flow_l_s, NOISE["flow"], True),
    ):
        w.hourly(
            StreamInfo(f"{ets}.{suffix}", ets, kind, unit, w.building, brick),
            values,
            file="points.parquet",
            noise=noise,
            relative=relative,
        )


def _ahu(w: _Writer, result: HotelResult, ahu: HotelAhu) -> None:
    """SAT (after any heating coil), its set point, the coil valves and fan status of one AHU."""
    layout, run, t_out = result.layout, result.actual, result.weather.t_out
    u, zones = layout.unit(ahu.id), layout.zones_of_unit(ahu.id)
    area = layout.zone_area[zones]
    t_return = (run.balance.zone_temp[:, zones] * area).sum(axis=1) / area.sum()
    fan_on = run.on[:, zones].any(axis=1)
    design_mass = result.sizing.unit_design_flow_m3_s[u] * AIR_DENSITY_KG_M3
    supply_mass = np.maximum(
        run.balance.sensible_w[:, u] / (CP_AIR_J_KG_K * (24.0 - SAT_DESIGN_C)), VAV_MIN_FLOW * design_mass
    )
    oa_frac = np.clip(layout.zone_oa_kg_s[zones].sum() / supply_mass, 0.0, 1.0)
    t_mix = t_return + oa_frac * (t_out - t_return)
    coil_sp = np.where(t_out >= SAT_RESET_BELOW_C, SAT_DESIGN_C, SAT_RESET_C)
    reheat = run.reheat_w[:, zones].sum(axis=1)
    # The pool unit reheats by design: its set point is the discharge after that reheat.
    design_rise = (
        float(np.median(reheat[fan_on])) / (design_mass * CP_AIR_J_KG_K) if ahu.reheat_by_design else 0.0
    )
    leaving = coil_sp + (1.0 - run.balance.fraction[:, u]) * np.maximum(t_mix - coil_sp, 0.0)
    sat = np.where(fan_on, leaving + reheat / (supply_mass * CP_AIR_J_KG_K), t_return)
    sat_sp = coil_sp + design_rise
    load = np.clip(run.unit_load_w[:, u] / run.unit_capacity_w[u], 0.0, 1.0)
    valve = np.where(
        fan_on, 100.0 * load**0.8 + stream_noise(w.seed, f"{ahu.id}.CHW_VLV", len(load), NOISE["valve"]), 0.0
    )
    w.hourly(
        StreamInfo(
            f"{ahu.id}.SAT", ahu.id, "supply_air_temp", "degC", w.building, "Supply_Air_Temperature_Sensor"
        ),
        sat,
        file="points.parquet",
        noise=NOISE["sat"],
    )
    w.hourly(
        StreamInfo(
            f"{ahu.id}.SAT_SP",
            ahu.id,
            "supply_air_temp_setpoint",
            "degC",
            w.building,
            "Supply_Air_Temperature_Setpoint",
        ),
        sat_sp,
        file="points.parquet",
        decimals=1,
    )
    w.hourly(
        StreamInfo(
            f"{ahu.id}.CHW_VLV",
            ahu.id,
            "chw_valve",
            "%",
            w.building,
            "Valve_Position_Command",
            "Chilled_Water_Coil",
        ),
        valve,
        file="points.parquet",
        decimals=1,
        bounds=(0.0, 100.0),
    )
    w.hourly(
        StreamInfo(
            f"{ahu.id}.FAN_STATUS",
            ahu.id,
            "fan_status",
            "on/off",
            w.building,
            "Fan_On_Off_Status",
            "Supply_Fan",
        ),
        fan_on.astype(np.float64),
        file="points.parquet",
        decimals=0,
    )
    if ahu.heating_kw:
        w.hourly(
            StreamInfo(
                f"{ahu.id}.HW_VLV",
                ahu.id,
                "hw_valve",
                "%",
                w.building,
                "Valve_Position_Command",
                "Hot_Water_Coil",
            ),
            100.0 * reheat / (ahu.heating_kw * 1000.0),
            file="points.parquet",
            decimals=1,
            bounds=(0.0, 100.0),
        )


def _maus(w: _Writer, result: HotelResult) -> None:
    run, t_out = result.actual, result.weather.t_out
    for m, mau in enumerate(result.hotel.building.maus):
        on = run.mau_fraction[:, m] > 0.0
        load = np.clip(run.meters.mau_w[:, m] / max(result.sizing.mau_capacity_w[m], 1.0), 0.0, 1.0)
        jitter = stream_noise(w.seed, f"{mau.id}.CHW_VLV", len(load), NOISE["valve"])
        for suffix, kind, unit, brick, part, values, noise, decimals, bounds in (
            (
                "SAT",
                "supply_air_temp",
                "degC",
                "Supply_Air_Temperature_Sensor",
                "",
                np.where(on, run.mau_supply_c[:, m], t_out),
                NOISE["sat"],
                2,
                None,
            ),
            (
                "CHW_VLV",
                "chw_valve",
                "%",
                "Valve_Position_Command",
                "Chilled_Water_Coil",
                np.where(on, 100.0 * load**0.8 + jitter, 0.0),
                0.0,
                1,
                (0.0, 100.0),
            ),
            (
                "FAN_STATUS",
                "fan_status",
                "on/off",
                "Fan_On_Off_Status",
                "Supply_Fan",
                on.astype(np.float64),
                0.0,
                0,
                None,
            ),
            (
                "FAN_SPD",
                "fan_speed",
                "%",
                "Fan_Speed_Command",
                "Supply_Fan",
                100.0 * run.mau_fraction[:, m],
                0.0,
                1,
                (0.0, 100.0),
            ),
        ):
            w.hourly(
                StreamInfo(f"{mau.id}.{suffix}", mau.id, kind, unit, w.building, brick, part),
                values,
                file="points.parquet",
                noise=noise,
                decimals=decimals,
                bounds=bounds,
            )


def _zones(w: _Writer, result: HotelResult) -> None:
    """Podium zones' temperature and set point; corridors' temperature."""
    layout, run = result.layout, result.actual
    for z in range(layout.n_guest, layout.n_zones):
        zone = layout.zone_ids[z]
        w.hourly(
            StreamInfo(
                f"{zone}.ZN_T", zone, "zone_air_temp", "degC", w.building, "Zone_Air_Temperature_Sensor"
            ),
            run.balance.zone_temp[:, z].astype(np.float64),
            file="points.parquet",
            noise=NOISE["zone_temp"],
        )
        if layout.zone_use[z] != "corridor":
            w.hourly(
                StreamInfo(
                    f"{zone}.ZN_SP",
                    zone,
                    "zone_air_temp_setpoint",
                    "degC",
                    w.building,
                    "Zone_Air_Temperature_Setpoint",
                ),
                run.setpoint[:, z].astype(np.float64),
                file="points.parquet",
                decimals=1,
            )


def _guest_trends(w: _Writer, result: HotelResult, window: BoolArray) -> None:
    """Each guest room's hourly temperature, humidity and fan-coil valve over the trend window."""
    hotel, layout, run = result.hotel, result.layout, result.actual
    for r, room in enumerate(hotel.guest_rooms):
        u = layout.zone_unit[r]
        load = np.clip(run.unit_load_w[window, u] / run.unit_capacity_w[u], 0.0, 1.0).astype(np.float64)
        valve_id = f"{room.fcu_id}.CHW_VLV"
        jitter = stream_noise(w.seed, valve_id, len(load), NOISE["valve"])
        w.trend(
            StreamInfo(
                f"{room.zone_id}.ZN_T",
                room.zone_id,
                "zone_air_temp",
                "degC",
                w.building,
                "Zone_Air_Temperature_Sensor",
            ),
            run.balance.zone_temp[window, r].astype(np.float64),
            noise=NOISE["zone_temp"],
            decimals=2,
            bounds=(-50.0, 80.0),
        )
        w.trend(
            StreamInfo(
                f"{room.zone_id}.ZN_RH",
                room.zone_id,
                "zone_air_humidity",
                "%",
                w.building,
                "Zone_Air_Humidity_Sensor",
            ),
            run.balance.guest_rh[window, r].astype(np.float64),
            noise=HUMIDITY_NOISE_PCT,
            decimals=1,
            bounds=(0.0, 100.0),
        )
        w.trend(
            StreamInfo(
                valve_id,
                room.fcu_id,
                "chw_valve",
                "%",
                w.building,
                "Valve_Position_Command",
                "Chilled_Water_Coil",
            ),
            np.where(load > 0.0, 100.0 * load**0.8 + jitter, 0.0),
            noise=0.0,
            decimals=1,
            bounds=(0.0, 100.0),
        )


def _changes(values: FloatArray) -> npt.NDArray[np.int64]:
    """The steps where ``values`` changes, and the first step."""
    return np.concatenate([[0], np.flatnonzero(np.diff(values) != 0.0) + 1]).astype(np.int64)


def _guest_events(w: _Writer, result: HotelResult, window: BoolArray) -> None:
    """Change-of-value rows of every room's discrete signals on the 10-minute GRMS clock."""
    hotel, occupants, run = result.hotel, result.occupants, result.actual
    clock = occupants.clock
    first = clock.at(clock.day_of(hotel.grms.trend_from), 0)
    per_hour = clock.steps_per_hour
    start_ns = pd.Timestamp(hotel.grms.trend_from, tz=hotel.site.tz).value
    step_ns = clock.step_minutes * 60 * 1_000_000_000
    stamps: list[npt.NDArray[np.int64]] = []
    ids: list[npt.NDArray[np.str_]] = []
    values: list[FloatArray] = []
    for r, (room, use) in enumerate(zip(hotel.guest_rooms, occupants.rooms, strict=True)):
        steps = room_steps(hotel, clock, use, room_faults(hotel, clock, r, hotel.scenarios))
        dehumidify = np.repeat(run.balance.dehumidify[window, r], per_hour)
        signals = [
            (
                f"{room.room_id}.OCC",
                room.room_id,
                "occupancy",
                "on/off",
                "Occupancy_Status",
                "",
                steps.occupied,
            ),
            (
                f"{room.zone_id}.ZN_SP",
                room.zone_id,
                "zone_air_temp_setpoint",
                "degC",
                "Zone_Air_Temperature_Setpoint",
                "",
                steps.setpoint,
            ),
            (
                f"{room.fcu_id}.OA_DMPR",
                room.fcu_id,
                "oa_damper",
                "open/closed",
                "Damper_Position_Command",
                "Outside_Air_Damper",
                steps.fresh_air,
            ),
            (f"{room.fcu_id}.DEHUM", room.fcu_id, "dehumidify", "on/off", "Dehumidify_Command", "", None),
        ]
        if room.balcony:
            signals.append(
                (
                    f"{room.room_id}.DOOR",
                    room.room_id,
                    "door",
                    "open/closed",
                    "Open_Close_Status",
                    "",
                    steps.door,
                )
            )
        for stream, entity, kind, unit, brick, part, full in signals:
            series = (dehumidify if full is None else full[first:]).astype(np.float64)
            series = np.round(series, 1)
            at = _changes(series)
            stamps.append(start_ns + at * step_ns)
            ids.append(np.full(len(at), stream))
            values.append(series[at])
            w.series.streams[stream] = HotelStream(
                StreamInfo(stream, entity, kind, unit, w.building, brick, part),
                "room_events.parquet",
                ROOM_EVENTS,
            )
    names = sorted(w.series.streams[s].info.stream_id for s in {str(i[0]) for i in ids})
    frame = pd.DataFrame(
        {
            "timestamp": pd.DatetimeIndex(np.concatenate(stamps))
            .tz_localize("UTC")
            .tz_convert(hotel.site.tz),
            "stream_id": pd.Categorical(np.concatenate(ids), categories=names),
            "value": np.concatenate(values).astype(np.float32),
        }
    )
    w.series.events = frame.sort_values(["stream_id", "timestamp"], kind="stable").reset_index(drop=True)


def hotel_meter_series(result: HotelResult) -> HotelSeries:
    """The hotel's meters alone, read exactly as :func:`hotel_series` publishes them.

    A run that never reaches the GRMS trend window (a placebo year) has no room trends to publish.
    """
    w = _Writer(result)
    _meters(w, result)
    return w.series


def hotel_series(result: HotelResult) -> HotelSeries:
    """Every stream the hotel publishes, from the actual run (planted faults active)."""
    w = _Writer(result)
    _meters(w, result)
    _ets(w, result)
    for ahu in result.hotel.building.ahus:
        _ahu(w, result, ahu)
    _maus(w, result)
    _zones(w, result)
    window = result.index.date >= result.hotel.grms.trend_from
    w.series.trend_index = result.index[window]
    _guest_trends(w, result, window)
    _guest_events(w, result, window)
    return w.series
