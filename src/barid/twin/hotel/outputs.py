"""Files the hotel twin publishes: its streams, ground truth and calibration (all simulated).

The stream files use the campus's long form (:func:`barid.twin.outputs.long_frame`), one file
per sampling so a reader never mixes them by accident: ``meters.parquet`` and
``points.parquet`` hourly over the whole period, ``rooms.parquet`` hourly guest-room trends
and ``room_events.parquet`` change-of-value rows on the 10-minute GRMS clock, both over the
trend window. ``streams.csv`` lists every stream with its file and interval.

Ground truth comes from counterfactual runs, one planted fault switched off at a time, read
at the building meter and at the branch meters where its fix acts; the evidence a detector
should find is computed from the published streams and the GRMS clock. A work order's true
saving comes from a run with it withheld, over its M&V reporting period. Calibration sets the
hotel's annual intensities next to published hotel benchmarks, on three bases, because a
district-cooled hotel buys chilled water while most benchmarked hotels make their own.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from barid.twin.hotel.grms import room_faults, room_steps
from barid.twin.hotel.scenario import EIGHTY_DEGF_C, FOUR_DEGF_K, HotelIntervention, HotelScenario
from barid.twin.hotel.series import HotelSeries
from barid.twin.hotel.simulate import HotelResult, MeterLoads
from barid.twin.outputs import long_frame, weather_stream_info, write_parquet
from barid.twin.scenario import Scenario
from barid.twin.simulate import TR_KW, ahu_meter_id

__all__ = [
    "AIR_COOLED_KWH_PER_TR_H",
    "REFERENCES",
    "hotel_calibration",
    "hotel_ground_truth",
    "meter_watts",
    "write_hotel_timeseries",
]

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]

AIR_COOLED_KWH_PER_TR_H = 1.7
"""Electricity of on-site air-cooled chillers per TR-hour (KAHRAMAA district cooling workshop,
2014), the plant most benchmarked hotels run; district cooling is 0.9 (same source)."""

REFERENCES: dict[str, dict[str, Any]] = {
    "chsb_doha_5star_eui": {
        "metric": "kWh per m2 per year",
        "median": 310,
        "low": 224,
        "high": 589,
        "band": "lower to upper quartile, n = 16",
        "source": "Cornell Hotel Sustainability Benchmarking Index 2024 (calendar year 2022), Doha, "
        "five-star non-resort hotels, sheet M6 (Cornell eCommons, CC BY 4.0)",
    },
    "chsb_doha_5star_per_occupied_room": {
        "metric": "kWh per occupied room-night",
        "median": 271,
        "low": 122,
        "high": 487,
        "band": "lower to upper quartile, n = 16",
        "source": "Cornell Hotel Sustainability Benchmarking Index 2024, Doha, five-star non-resort "
        "hotels, sheet M5",
    },
    "emiratesgbc_uae_hotels_eui": {
        "metric": "kWh per m2 per year",
        "median": 283,
        "low": 104,
        "high": 721,
        "band": "full range, 46 hotels (9 on district cooling), 2013-2015",
        "source": "Emirates Green Building Council, Energy and Water Benchmarking for UAE Hotels (2016)",
    },
    "cooling_share": {
        "metric": "percent of hotel energy",
        "low": 35,
        "high": 50,
        "band": "hotels in hot and humid climates",
        "source": "Emirates Green Building Council (2016), quoting the IIEC and TFG hotel guides",
    },
    "guest_rooms_share": {
        "metric": "percent of hotel energy",
        "low": 40,
        "high": 80,
        "band": "depending on size, location, type and equipment",
        "source": "PNNL for the US Department of Energy (2012), guest-room occupancy-based controls report",
    },
}
"""Published ranges the calibration compares against (each opened and read when chosen)."""


# --------------------------------------------------------------------------- files


def write_hotel_timeseries(series: HotelSeries, out_dir: Path, station: str) -> dict[str, int]:
    """Write the four stream files and ``streams.csv``; return bytes per file.

    ``weather.parquet`` (the ERA5 drivers) is written by the builder: it is an input.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    meters = {k: v for k, v in series.hourly.items() if series.streams[k].file == "meters.parquet"}
    points = {k: v for k, v in series.hourly.items() if k not in meters}
    sizes = {
        "meters.parquet": write_parquet(long_frame(series.index, meters), out_dir / "meters.parquet"),
        "points.parquet": write_parquet(long_frame(series.index, points), out_dir / "points.parquet"),
        "rooms.parquet": write_parquet(
            long_frame(series.trend_index, series.trends), out_dir / "rooms.parquet"
        ),
        "room_events.parquet": write_parquet(series.events, out_dir / "room_events.parquet"),
    }
    rows = [{**asdict(s.info), "file": s.file, "interval": s.interval} for s in series.streams.values()]
    rows += [
        {**asdict(i), "file": "weather.parquet", "interval": "PT1H"} for i in weather_stream_info(station)
    ]
    table = pd.DataFrame(sorted(rows, key=lambda r: r["stream_id"]))
    table.to_csv(out_dir / "streams.csv", index=False)
    sizes["streams.csv"] = (out_dir / "streams.csv").stat().st_size
    return sizes


# --------------------------------------------------------------------------- ground truth


def meter_watts(hotel: HotelScenario, risers: tuple[str, ...], meters: MeterLoads) -> dict[str, FloatArray]:
    """What each published meter measures in a run (W, no sensor noise), by meter id."""
    b = hotel.building
    out = {b.chw_meter_id: meters.building_chw_w, b.elec_meter_id: meters.building_elec_w}
    out |= {b.unit_meter_id(r): meters.riser_w[:, i] for i, r in enumerate(risers)}
    out |= {ahu_meter_id(a.id): meters.ahu_w[:, i] for i, a in enumerate(b.ahus)}
    out |= {b.unit_meter_id(m.id): meters.mau_w[:, i] for i, m in enumerate(b.maus)}
    return out


def _kwh(power_w: FloatArray) -> float:
    return float(power_w.sum() / 1000.0)


def _window(index: pd.DatetimeIndex, start: dt.date, end: dt.date) -> BoolArray:
    dates = index.date
    return (dates >= start) & (dates <= end)


def _impact(result: HotelResult, s: Scenario | HotelIntervention, mask: BoolArray) -> dict[str, Any]:
    hotel, layout = result.hotel, result.layout
    act = meter_watts(hotel, layout.risers, result.actual.meters)
    alt = meter_watts(hotel, layout.risers, result.counterfactuals[s.id])
    b = hotel.building
    chw = _kwh(act[b.chw_meter_id][mask]) - _kwh(alt[b.chw_meter_id][mask])
    base = _kwh(alt[b.chw_meter_id][mask])
    elec = _kwh(act[b.elec_meter_id][mask]) - _kwh(alt[b.elec_meter_id][mask])
    plant = chw * hotel.district_plant.electricity_kwh_per_tr_h / TR_KW
    branch = [m for m in s.entities.get("meters", ()) if m not in {b.chw_meter_id, b.elec_meter_id}]
    return {
        "chw_kwh_th": round(chw, 1),
        "chw_pct_of_counterfactual": round(100.0 * chw / base, 2) if base else 0.0,
        "building_elec_kwh": round(elec, 1),
        "plant_elec_kwh": round(plant, 1),
        "total_elec_kwh": round(elec + plant, 1),
        "branch_meters_kwh_th": {m: round(_kwh(act[m][mask]) - _kwh(alt[m][mask]), 1) for m in branch},
    }


def _since(flag: BoolArray) -> npt.NDArray[np.int64]:
    index = np.arange(len(flag))
    return index - np.maximum.accumulate(np.where(flag, index, -(10**9)))


def _guest_signature(result: HotelResult, s: Scenario) -> dict[str, float]:
    """Room-level evidence of a GRMS fault, on the 10-minute clock the published events use."""
    hotel, occupants = result.hotel, result.occupants
    clock = occupants.clock
    first = clock.at(clock.day_of(s.start), 0)
    last = clock.at(clock.day_of(s.end) + 1, 0)
    hit = {r.number for r in hotel.rooms_of(s)}
    step_h = clock.step_minutes / 60.0
    late = on_time = 0
    long_vacant_h = 0.0
    for r, (room, use) in enumerate(zip(hotel.guest_rooms, occupants.rooms, strict=True)):
        if room.number not in hit:
            continue
        steps = room_steps(hotel, clock, use, room_faults(hotel, clock, r, hotel.scenarios))
        occupied, sp = steps.occupied[first:last], steps.setpoint[first:last]
        if s.kind == "pms_link_down":
            vacant_16h = (_since(steps.occupied)[first:last] > 16 * clock.steps_per_hour) & ~occupied
            long_vacant_h += float((vacant_16h & (sp < EIGHTY_DEGF_C)).sum()) * step_h
        else:
            rented = np.zeros(clock.n_steps, dtype=bool)
            for stay in use.stays:
                if stay.status == "rented":
                    rented[stay.check_in : stay.check_out] = True
            leaves = np.flatnonzero(occupied[:-3] & ~occupied[1:-2] & ~occupied[2:-1] & ~occupied[3:]) + 1
            for k in leaves:
                if rented[first + k]:
                    raised = sp[k + 2] >= sp[k - 1] + FOUR_DEGF_K
                    on_time, late = on_time + raised, late + (not raised)
    if s.kind == "pms_link_down":
        return {"rooms": float(len(hit)), "vacant_over_16h_below_80f_room_hours": round(long_vacant_h, 1)}
    return {
        "rooms": float(len(hit)),
        "absences_over_20_min": float(late + on_time),
        "absences_not_set_back_within_20_min": float(late),
    }


def _hourly_vacant(result: HotelResult, rooms: list[int], window: BoolArray) -> BoolArray:
    """Hours (in ``window``) each room in ``rooms`` was empty for most of the hour."""
    hotel, occupants = result.hotel, result.occupants
    clock = occupants.clock
    out = np.zeros((int(window.sum()), len(rooms)), dtype=bool)
    for j, r in enumerate(rooms):
        steps = room_steps(hotel, clock, occupants.rooms[r], room_faults(hotel, clock, r, hotel.scenarios))
        hourly = steps.occupied.reshape(-1, clock.steps_per_hour).mean(axis=1)
        out[:, j] = hourly[window] <= 0.5
    return out


def _humidity_signature(result: HotelResult, series: HotelSeries, s: Scenario) -> dict[str, float]:
    hotel = result.hotel
    alarm = hotel.grms.humidity.alarm_pct
    window = _window(result.index, s.start, s.end)
    trend = _window(series.trend_index, s.start, s.end)
    hit = {r.number for r in hotel.rooms_of(s)}
    out: dict[str, float] = {}
    for label, rooms in (
        ("affected", [i for i, r in enumerate(hotel.guest_rooms) if r.number in hit]),
        ("other", [i for i, r in enumerate(hotel.guest_rooms) if r.number not in hit]),
    ):
        vacant = _hourly_vacant(result, rooms, window)
        rh = np.stack([series.trends[f"{hotel.guest_rooms[r].zone_id}.ZN_RH"][trend] for r in rooms], axis=1)
        humid = (rh > alarm) & vacant
        out[f"{label}_rooms"] = float(len(rooms))
        out[f"{label}_vacant_hours_above_alarm_share"] = round(float(humid.sum() / max(vacant.sum(), 1)), 4)
        out[f"{label}_vacant_room_hours_above_alarm"] = float(humid.sum())
    return out


def _door_signature(result: HotelResult, s: Scenario) -> dict[str, float]:
    """Hours a balcony door stood open all hour while the room's fan coil kept cooling."""
    hotel, layout, run = result.hotel, result.layout, result.actual
    window = _window(result.index, s.start, s.end)
    hit = {r.number for r in hotel.rooms_of(s)}
    out: dict[str, float] = {}
    for label, keep in (("affected", True), ("other_balcony", False)):
        rooms = [i for i, r in enumerate(hotel.guest_rooms) if r.balcony and (r.number in hit) == keep]
        hours = 0.0
        for r in rooms:
            opened = _door_open_all_hour(result, r)[window]
            cooling = run.unit_load_w[window, layout.zone_unit[r]] > 0.0
            hours += float((opened & cooling).sum())
        out[f"{label}_rooms"] = float(len(rooms))
        out[f"{label}_door_open_hours_with_fan_coil_cooling"] = hours
    return out


def _door_open_all_hour(result: HotelResult, r: int) -> BoolArray:
    clock = result.occupants.clock
    marks = np.zeros(clock.n_steps, dtype=bool)
    for start, end in result.occupants.rooms[r].door:
        marks[start:end] = True
    return marks.reshape(-1, clock.steps_per_hour).all(axis=1)


def _plant_signature(result: HotelResult, series: HotelSeries, s: Scenario) -> dict[str, float]:
    streams, index = series.hourly, result.index
    mask = _window(index, s.start, s.end)
    if s.kind == "ballroom_schedule_override":
        ahu = s.entities["equipment"][0]
        fan = streams[f"{ahu}.FAN_STATUS"] > 0.5
        days = max(float(mask.sum()) / 24.0, 1.0)
        other = max(float((~mask).sum()) / 24.0, 1.0)
        return {
            "fan_on_hours_per_day": round(float((fan & mask).sum()) / days, 2),
            "fan_on_hours_per_day_outside": round(float((fan & ~mask).sum()) / other, 2),
        }
    if s.kind == "stuck_heating_valve":
        ahu = s.entities["equipment"][0]
        on = streams[f"{ahu}.FAN_STATUS"] > 0.5
        hw = streams[f"{ahu}.HW_VLV"]
        excess = streams[f"{ahu}.SAT"] - streams[f"{ahu}.SAT_SP"]
        return {
            "mean_hw_valve_pct": round(float(hw[mask & on].mean()), 1),
            "mean_hw_valve_pct_outside": round(float(hw[~mask & on].mean()), 1),
            "mean_sat_above_setpoint_k": round(float(excess[mask & on].mean()), 2),
            "mean_sat_above_setpoint_k_outside": round(float(excess[~mask & on].mean()), 2),
        }
    if s.kind == "night_air_reduction_lost":
        mau = s.entities["equipment"][0]
        hour = index.hour.to_numpy()
        night = (hour >= 1) & (hour < 5)
        speed = streams[f"{mau}.FAN_SPD"]
        return {
            "mean_night_fan_speed_pct": round(float(speed[mask & night].mean()), 1),
            "mean_night_fan_speed_pct_outside": round(float(speed[~mask & night].mean()), 1),
        }
    ets = s.entities["equipment"][0]
    loaded = result.actual.meters.building_chw_w > 0.25 * result.sizing.building_design_w
    delta = streams[f"{ets}.CHWR_T"] - streams[f"{ets}.CHWS_T"]
    return {
        "median_loaded_delta_t_k": round(float(np.median(delta[mask & loaded])), 2),
        "median_loaded_delta_t_outside_k": round(float(np.median(delta[~mask & loaded])), 2),
    }


def _signature(result: HotelResult, series: HotelSeries, s: Scenario) -> dict[str, float]:
    if s.kind in {"pms_link_down", "rented_setback_delay"}:
        return _guest_signature(result, s)
    if s.kind == "dehumidify_disabled":
        return _humidity_signature(result, series, s)
    if s.kind == "door_interlock_failed":
        return _door_signature(result, s)
    return _plant_signature(result, series, s)


def hotel_ground_truth(result: HotelResult, series: HotelSeries) -> dict[str, Any]:
    """Exact impact of every planted fault (simulated), and the evidence its detector should find."""
    hotel = result.hotel
    scenarios = [
        {
            "id": s.id,
            "kind": s.kind,
            "title": s.title,
            "building": s.building,
            "start": s.start.isoformat(),
            "end": s.end.isoformat(),
            "entities": {k: list(v) for k, v in s.entities.items()},
            "impact": _impact(result, s, _window(result.index, s.start, s.end)),
            "signature": _signature(result, series, s),
        }
        for s in hotel.scenarios
    ]
    return {
        "simulated": True,
        "store": hotel.id,
        "scenario_version": hotel.version,
        "note": "Simulated ground truth: counterfactual runs with one planted fault switched off at a "
        "time, over each fault's dates, and with each work order withheld, over its M&V reporting "
        "period. Plant electricity converts chilled water at the district plant's "
        f"{hotel.district_plant.electricity_kwh_per_tr_h} kWh per TR-hour. Values exclude sensor noise.",
        "scenarios": scenarios,
        "interventions": [_intervention_truth(result, fix) for fix in hotel.interventions],
    }


def _intervention_truth(result: HotelResult, fix: HotelIntervention) -> dict[str, Any]:
    """A work order's true saving at the building meter and at the branch meters it acts on."""
    first, last = fix.reporting
    mask = _window(result.index, first, last)
    saved = {
        k: {m: -v for m, v in value.items()} if isinstance(value, dict) else -value
        for k, value in _impact(result, fix, mask).items()
    }
    chw = result.hotel.building.chw_meter_id
    act = meter_watts(result.hotel, result.layout.risers, result.actual.meters)[chw]
    alt = meter_watts(result.hotel, result.layout.risers, result.counterfactuals[fix.id])[chw]
    frame = pd.DataFrame({"actual": act, "counterfactual": alt}, index=result.index)
    monthly = frame.loc[mask].resample("MS").sum() / 1000.0
    return {
        "id": fix.id,
        "kind": fix.kind,
        "fixes": fix.fixes,
        "title": fix.title,
        "building": fix.building,
        "date": fix.date.isoformat(),
        "meter": fix.mv.get("meter"),
        "reporting": [first.isoformat(), last.isoformat()],
        "counterfactual": f"{fix.id} withheld: the hotel carries on as before {fix.date.isoformat()}",
        "savings": saved,
        "monthly_chw_savings_kwh_th": {
            stamp.strftime("%Y-%m"): round(float(row.counterfactual - row.actual), 1)
            for stamp, row in monthly.iterrows()
            if isinstance(stamp, pd.Timestamp)
        },
    }


# --------------------------------------------------------------------------- calibration


def _check(metric: str, value: float, reference: str) -> dict[str, Any]:
    ref = REFERENCES[reference]
    return {
        "metric": metric,
        "value": value,
        "reference": reference,
        "range": [ref["low"], ref["high"]],
        "inside": bool(ref["low"] <= value <= ref["high"]),
    }


def _occupancy(result: HotelResult, design: BoolArray) -> dict[str, Any]:
    """Rented room-nights over the design period, against the scenario's monthly targets."""
    hotel = result.hotel
    n_days = (hotel.design_end - hotel.start).days + 1
    rented = np.zeros(n_days)
    for stay in result.occupants.stays:
        if stay.status == "rented":
            first, last = (stay.arrive - hotel.start).days, (stay.depart - hotel.start).days
            rented[max(first, 0) : min(last, n_days)] += 1.0
    months = np.array([(hotel.start + dt.timedelta(days=i)).month for i in range(n_days)])
    keys = hotel.building.keys
    years = float(design.sum()) / 8760.0
    return {
        "realised_pct": round(100.0 * float(rented.sum()) / (keys * n_days), 1),
        "target_mean_pct": round(100.0 * float(np.mean(hotel.occupancy.monthly)), 1),
        "occupied_room_nights_per_yr": round(float(rented.sum()) / years),
        "realised_by_month_pct": {
            month: round(100.0 * float(rented[months == month].mean()) / keys, 1)
            for month in sorted({int(m) for m in months})
        },
        "target_by_month_pct": {i + 1: round(100.0 * v, 1) for i, v in enumerate(hotel.occupancy.monthly)},
    }


def hotel_calibration(result: HotelResult) -> dict[str, Any]:
    """Annual intensities of the simulated hotel over its design period, next to the benchmarks."""
    hotel, layout, m = result.hotel, result.layout, result.actual.meters
    design = result.index.date <= hotel.design_end
    years = float(design.sum()) / 8760.0
    gross = float(hotel.building.gross_floor_area_m2)
    chw = _kwh(m.building_chw_w[design]) / years
    elec = _kwh(m.building_elec_w[design]) / years
    guest_chw = _kwh(m.riser_w[design]) / years
    guest_elec = _kwh(m.guest_elec_w[design]) / years
    occupancy = _occupancy(result, design)
    nights = occupancy["occupied_room_nights_per_yr"]
    bases = {
        "district_cooling": hotel.district_plant.electricity_kwh_per_tr_h / TR_KW,
        "own_air_cooled_plant": AIR_COOLED_KWH_PER_TR_H / TR_KW,
        "delivered": 1.0,
    }
    intensity: dict[str, dict[str, float]] = {}
    for name, factor in bases.items():
        total = elec + chw * factor
        intensity[name] = {
            "kwh_per_chw_kwh_th": round(factor, 4),
            "eui_kwh_per_m2_yr": round(total / gross, 1),
            "kwh_per_occupied_room_night": round(total / nights, 1),
            "cooling_share_pct": round(100.0 * chw * factor / total, 1),
            "guest_rooms_share_pct": round(100.0 * (guest_elec + guest_chw * factor) / total, 1),
        }
    own, district = intensity["own_air_cooled_plant"], intensity["district_cooling"]
    rh = result.actual.balance.guest_rh[design]
    design_w = result.sizing.building_design_w
    return {
        "simulated": True,
        "store": hotel.id,
        "period": [hotel.start.isoformat(), hotel.design_end.isoformat()],
        "note": "Simulated hotel, not measured. Chilled water bought from the district plant is counted "
        "three ways: at the district plant's electricity, as if the hotel ran its own air-cooled "
        "chillers (the plant most benchmarked hotels have), and as delivered thermal energy.",
        "building": {
            "gross_floor_area_m2": gross,
            "keys": hotel.building.keys,
            "m2_per_key": round(gross / hotel.building.keys, 1),
            "guest_room_area_m2": round(float(layout.zone_area[: layout.n_guest].sum()), 1),
            "chw_kwh_th_per_m2_yr": round(chw / gross, 1),
            "elec_kwh_per_m2_yr": round(elec / gross, 1),
            "peak_chw_w_per_m2": round(float(m.building_chw_w[design].max()) / gross, 1),
            "design_load_tr": round(design_w / 1000.0 / TR_KW, 1),
            "m2_per_design_tr": round(gross / (design_w / 1000.0 / TR_KW), 1),
            "ets_contracted_tr": hotel.building.ets.contracted_tr,
            "guest_risers_share_of_chw_pct": round(100.0 * guest_chw / chw, 1),
        },
        "intensity": intensity,
        "occupancy": occupancy,
        "guest_room_humidity": {
            "mean_rh_pct": round(float(rh.mean()), 1),
            "room_hours_above_cap_pct": round(100.0 * float((rh > hotel.grms.humidity.cap_pct).mean()), 2),
            "room_hours_above_alarm_pct": round(
                100.0 * float((rh > hotel.grms.humidity.alarm_pct).mean()), 2
            ),
        },
        "checks": [
            _check("EUI, own-plant basis", own["eui_kwh_per_m2_yr"], "chsb_doha_5star_eui"),
            _check("EUI, district-cooling basis", district["eui_kwh_per_m2_yr"], "chsb_doha_5star_eui"),
            _check("EUI, own-plant basis", own["eui_kwh_per_m2_yr"], "emiratesgbc_uae_hotels_eui"),
            _check(
                "kWh per occupied room-night, own-plant basis",
                own["kwh_per_occupied_room_night"],
                "chsb_doha_5star_per_occupied_room",
            ),
            _check("Cooling share, own-plant basis", own["cooling_share_pct"], "cooling_share"),
            _check("Guest rooms' share, own-plant basis", own["guest_rooms_share_pct"], "guest_rooms_share"),
        ],
        "references": REFERENCES,
    }
