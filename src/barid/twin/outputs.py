"""Files the campus twin publishes: long-form Parquet streams and the twin's reports.

Streams live outside the graph (ADR-002). Every Parquet file under
``stores/timeseries/qa-doh-campus/`` has the same three columns, ``timestamp`` (Asia/Qatar,
interval-beginning), ``stream_id`` and ``value`` (float32), which is the layout
:class:`barid.fdd.series.ParquetSource` reads. ``streams.csv`` describes each stream; the
graph's Point and Meter nodes carry the same facts.

``weather.parquet`` holds the ERA5 drivers themselves (CC BY 4.0, attributed in
``stores/README.md``), so the simulation, and therefore the whole store, can be rebuilt
from the repository without downloading anything.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from barid.twin.era5 import Weather, weather_from_frame
from barid.twin.simulate import TR_KW, Run, SimulationResult, StreamInfo, window_hours

__all__ = [
    "STREAM_FILES",
    "WEATHER_STREAMS",
    "bdg2_reference",
    "calibration",
    "cut_weather",
    "ground_truth",
    "read_weather",
    "weather_stream_info",
    "write_report",
    "write_timeseries",
    "write_weather",
]

FloatArray = npt.NDArray[np.float64]

STREAM_FILES = ("meters.parquet", "points.parquet", "weather.parquet")


@dataclass(frozen=True)
class _WeatherStream:
    suffix: str
    field: str
    kind: str
    unit: str
    brick_class: str
    decimals: int
    driver: bool
    """The simulation is driven from this stream; the others are derived for convenience."""


WEATHER_STREAMS = (
    _WeatherStream("OAT", "t_out", "outdoor_air_temp", "degC", "Outside_Air_Temperature_Sensor", 2, True),
    _WeatherStream(
        "OA_DEWPT", "t_dew", "outdoor_air_dew_point", "degC", "Outside_Air_Dewpoint_Sensor", 2, True
    ),
    _WeatherStream("GHI", "ghi", "global_horizontal_irradiance", "W/m2", "Solar_Irradiance_Sensor", 1, True),
    _WeatherStream("OA_P", "pressure_pa", "outdoor_air_pressure", "Pa", "Air_Pressure_Sensor", 0, True),
    _WeatherStream("OA_RH", "rh", "outdoor_air_humidity", "%", "Outside_Air_Humidity_Sensor", 2, False),
    _WeatherStream(
        "OA_WBT", "t_wb", "outdoor_air_wet_bulb", "degC", "Outside_Air_Wet_Bulb_Temperature_Sensor", 2, False
    ),
)


def weather_stream_info(station: str) -> list[StreamInfo]:
    """Metadata of the weather station's streams (ERA5 reanalysis, not a physical sensor)."""
    return [
        StreamInfo(f"{station}.{w.suffix}", station, w.kind, w.unit, station, w.brick_class)
        for w in WEATHER_STREAMS
    ]


def _long(index: pd.DatetimeIndex, streams: dict[str, FloatArray]) -> pd.DataFrame:
    ids = sorted(streams)
    utc = index.tz_convert("UTC").tz_localize(None).to_numpy()
    stamps = pd.DatetimeIndex(np.tile(utc, len(ids))).tz_localize("UTC").tz_convert(index.tz)
    return pd.DataFrame(
        {
            "timestamp": stamps,
            "stream_id": pd.Categorical(np.repeat(ids, len(index)), categories=ids),
            "value": np.concatenate([streams[s] for s in ids]).astype(np.float32),
        }
    )


def _write_parquet(frame: pd.DataFrame, path: Path) -> int:
    frame.to_parquet(path, index=False, compression="zstd", compression_level=12)
    return path.stat().st_size


def write_timeseries(result: SimulationResult, out_dir: Path) -> dict[str, int]:
    """Write meters, points and the stream table (weather included); return bytes per file.

    The weather streams themselves are written by :func:`write_weather`: they are an input.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    meter_kinds = {"chilledwater", "electricity"}
    meters = {k: v for k, v in result.streams.items() if result.stream_info[k].kind in meter_kinds}
    points = {k: v for k, v in result.streams.items() if k not in meters}
    sizes = {
        "meters.parquet": _write_parquet(_long(result.index, meters), out_dir / "meters.parquet"),
        "points.parquet": _write_parquet(_long(result.index, points), out_dir / "points.parquet"),
    }
    infos = [*result.stream_info.values(), *weather_stream_info(result.campus.weather_station.id)]
    table = pd.DataFrame([asdict(i) for i in sorted(infos, key=lambda i: i.stream_id)])
    table.to_csv(out_dir / "streams.csv", index=False)
    sizes["streams.csv"] = (out_dir / "streams.csv").stat().st_size
    return sizes


def write_weather(station: str, weather: Weather, path: Path) -> int:
    """Write the weather streams, rounded as stored, so every rebuild reads exactly these values."""
    path.parent.mkdir(parents=True, exist_ok=True)
    streams = {
        f"{station}.{w.suffix}": np.round(getattr(weather, w.field), w.decimals) for w in WEATHER_STREAMS
    }
    return _write_parquet(_long(weather.index, streams), path)


def cut_weather(source: Path, target: Path, horizon: dt.date) -> int:
    """Copy the rows of ``weather.parquet`` through local day ``horizon`` to ``target``.

    The rows are copied, not rebuilt: re-deriving the stored humidity and wet bulb from the
    rounded drivers would round a few of them differently from the file they were cut from.
    """
    frame = pd.read_parquet(source)
    stamps = pd.DatetimeIndex(frame["timestamp"])
    target.parent.mkdir(parents=True, exist_ok=True)
    kept = frame.loc[stamps.date <= horizon].reset_index(drop=True)
    return _write_parquet(pd.DataFrame(kept), target)


def read_weather(path: Path, station: str) -> Weather:
    """Rebuild the simulation drivers from ``weather.parquet``."""
    frame = pd.read_parquet(path)
    wide = frame.pivot_table(
        index="timestamp", columns="stream_id", values="value", aggfunc="first", observed=True
    )
    drivers = {f"{station}.{w.suffix}": w.field for w in WEATHER_STREAMS if w.driver}
    missing = sorted(set(drivers) - set(wide.columns))
    if missing:
        msg = f"{path}: missing weather streams {', '.join(missing)}"
        raise ValueError(msg)
    values = {field: wide[stream].to_numpy(dtype=np.float64) for stream, field in drivers.items()}
    return weather_from_frame(index=pd.DatetimeIndex(wide.index), **values)


# --------------------------------------------------------------------------- reports


def _kwh(power_w: FloatArray) -> float:
    return float(power_w.sum() / 1000.0)


def _impact(
    result: SimulationResult, alt: Run, building: int, mask: npt.NDArray[np.bool_]
) -> dict[str, float]:
    act = result.actual
    chw = _kwh(act.building_chw_w[mask, building]) - _kwh(alt.building_chw_w[mask, building])
    base = _kwh(alt.building_chw_w[mask, building])
    elec = _kwh(act.building_elec_w[mask, building]) - _kwh(alt.building_elec_w[mask, building])
    plant = _kwh(act.plant_elec_w[mask]) - _kwh(alt.plant_elec_w[mask])
    return {
        "chw_kwh_th": round(chw, 1),
        "chw_pct_of_counterfactual": round(100.0 * chw / base, 2) if base else 0.0,
        "building_elec_kwh": round(elec, 1),
        "plant_elec_kwh": round(plant, 1),
        "total_elec_kwh": round(elec + plant, 1),
    }


def _signatures(result: SimulationResult) -> dict[str, dict[str, float]]:
    """Per-scenario evidence a detector should find, computed from the published streams."""
    out: dict[str, dict[str, float]] = {}
    streams, campus = result.streams, result.campus
    for s in campus.scenarios:
        mask = window_hours(result, s.start, s.end)
        if s.kind == "ahu_cooling_capacity_fault":
            ahu = s.entities["equipment"][0]
            on = streams[f"{ahu}.FAN_STATUS"] > 0.5
            excess = streams[f"{ahu}.SAT"] - streams[f"{ahu}.SAT_SP"]
            valve = streams[f"{ahu}.CHW_VLV"]
            out[s.id] = {
                "mean_sat_above_setpoint_k": round(float(excess[mask & on].mean()), 2),
                "valve_saturated_share": round(float((valve[mask & on] >= 95.0).mean()), 3),
                "valve_saturated_share_outside": round(float((valve[~mask & on] >= 95.0).mean()), 3),
            }
        elif s.kind == "low_delta_t":
            ets = s.entities["points"][0].split(".")[0]
            b = [x.ets.id for x in campus.buildings].index(ets)
            loaded = result.actual.building_chw_w[:, b] > 0.25 * result.sizing.building_design_w[b]
            delta = streams[f"{ets}.CHWR_T"] - streams[f"{ets}.CHWS_T"]
            out[s.id] = {
                "median_loaded_delta_t_k": round(float(np.median(delta[mask & loaded])), 2),
                "median_loaded_delta_t_outside_k": round(float(np.median(delta[~mask & loaded])), 2),
            }
        elif s.kind == "overcooling_unscheduled_rooms":
            zone = s.entities["zones"][0]
            on = result.actual.controls.on[:, result.layout.zone_index(zone)]
            out[s.id] = {
                "mean_zone_temp_conditioned_c": round(float(streams[f"{zone}.ZN_T"][mask & on].mean()), 2)
            }
        elif s.kind == "ahu_after_hours_operation":
            fan = streams[f"{s.entities['equipment'][0]}.FAN_STATUS"] > 0.5
            weekend = np.isin(result.index.day_of_week.to_numpy() + 1, s.integers("days"))
            out[s.id] = {"fan_on_hours_on_fault_days": float((fan & mask & weekend).sum())}
        elif s.kind == "ramadan_schedule_not_updated":
            fan = streams[f"{s.entities['equipment'][0]}.FAN_STATUS"] > 0.5
            hour = result.index.hour.to_numpy()
            outside = (hour < 9) | (hour >= 14)  # Qatar's Ramadan working day is 09:00-14:00
            out[s.id] = {"fan_on_hours_outside_ramadan_hours": float((fan & mask & outside).sum())}
    return out


def ground_truth(result: SimulationResult) -> dict[str, Any]:
    """Exact energy impact of every planted scenario, and of each intervention over its M&V
    reporting window, the window M&V counts its saving over (simulated)."""
    campus, layout = result.campus, result.layout
    signatures = _signatures(result)
    scenarios: list[dict[str, Any]] = []
    for s in campus.scenarios:
        alt = result.counterfactuals[s.id]
        mask = window_hours(result, s.start, s.end)
        scenarios.append(
            {
                "id": s.id,
                "kind": s.kind,
                "title": s.title,
                "building": s.building,
                "start": s.start.isoformat(),
                "end": s.end.isoformat(),
                "entities": {k: list(v) for k, v in s.entities.items()},
                "impact": _impact(result, alt, layout.building_ids.index(s.building), mask),
                "signature": signatures.get(s.id, {}),
            }
        )
    interventions: list[dict[str, Any]] = []
    for fix in campus.interventions:
        b = layout.building_ids.index(fix.building)
        alt = result.counterfactuals[fix.id]
        first, last = fix.reporting
        mask = window_hours(result, first, last)
        monthly = (
            pd.DataFrame(
                {"actual": result.actual.building_chw_w[:, b], "counterfactual": alt.building_chw_w[:, b]},
                index=result.index,
            )
            .loc[mask]
            .resample("MS")
            .sum()
            / 1000.0
        )
        saved = _impact(result, alt, b, mask)
        interventions.append(
            {
                "id": fix.id,
                "kind": fix.kind,
                "fixes": fix.fixes,
                "building": fix.building,
                "date": fix.date.isoformat(),
                "meter": fix.mv.get("meter"),
                "reporting": [first.isoformat(), last.isoformat()],
                "counterfactual": (
                    f"{fix.fixes} carries on to {campus.end.isoformat()}"
                    if fix.fixes
                    else f"{fix.id} withheld: the campus carries on as before {fix.date.isoformat()}"
                ),
                "savings": {k: -v for k, v in saved.items()},
                "monthly_chw_savings_kwh_th": {
                    stamp.strftime("%Y-%m"): round(float(row.counterfactual - row.actual), 1)
                    for stamp, row in monthly.iterrows()
                    if isinstance(stamp, pd.Timestamp)
                },
            }
        )
    return {
        "simulated": True,
        "store": campus.id,
        "scenario_version": campus.version,
        "note": "Simulated ground truth: counterfactual runs with one scenario switched off at a time "
        "(and the intervention withheld, its fault carrying on). Values exclude sensor noise.",
        "scenarios": scenarios,
        "interventions": interventions,
    }


def calibration(result: SimulationResult, reference: dict[str, Any] | None) -> dict[str, Any]:
    """Annual intensities of the simulated campus next to the BDG2 hot-site reference."""
    layout, act = result.layout, result.actual
    years = len(result.index) / 8760.0
    buildings: list[dict[str, Any]] = []
    for b, building in enumerate(result.campus.buildings):
        gross = float(layout.building_gross_m2[b])
        buildings.append(
            {
                "id": building.id,
                "use_type": building.use_type,
                "gross_floor_area_m2": gross,
                "chw_kwh_th_per_m2_yr": round(_kwh(act.building_chw_w[:, b]) / years / gross, 1),
                "elec_kwh_per_m2_yr": round(_kwh(act.building_elec_w[:, b]) / years / gross, 1),
                "peak_chw_w_per_m2": round(float(act.building_chw_w[:, b].max()) / gross, 1),
                "design_load_tr": round(float(result.sizing.building_design_w[b]) / 1000.0 / TR_KW, 1),
                "ets_contracted_tr": building.ets.contracted_tr,
            }
        )
    gross_total = float(layout.building_gross_m2.sum())
    plant_chw, plant_elec = _kwh(act.plant_chw_w), _kwh(act.plant_elec_w)
    building_elec = _kwh(act.building_elec_w)
    return {
        "simulated": True,
        "store": result.campus.id,
        "period": [result.campus.start.isoformat(), result.campus.end.isoformat()],
        "campus": {
            "gross_floor_area_m2": gross_total,
            "chw_kwh_th_per_m2_yr": round(_kwh(act.building_chw_w) / years / gross_total, 1),
            "building_elec_kwh_per_m2_yr": round(building_elec / years / gross_total, 1),
            "site_eui_kwh_per_m2_yr": round((building_elec + plant_elec) / years / gross_total, 1),
            "plant_seasonal_cop": round(plant_chw / plant_elec, 2),
            "plant_peak_tr": round(float(act.plant_chw_w.max()) / 1000.0 / TR_KW, 1),
            "plant_capacity_tr": result.campus.plant.capacity_tr,
        },
        "buildings": buildings,
        "reference": reference,
    }


def bdg2_reference(data_dir: Path) -> dict[str, Any] | None:
    """Education-building intensities at BDG2's hot sites (2017), when D001 is present.

    Electricity is in kWh. Chilled-water units differ between BDG2 sites (research note
    03-datasets, issue 1), so its medians are reported as published, with that caveat.
    """
    root = data_dir / "D001_bdg2"
    meta_path = root / "metadata" / "metadata.csv"
    if not meta_path.exists():
        return None
    sites = ("Bull", "Fox", "Panther")
    meta = pd.read_csv(meta_path).set_index("building_id")
    weather = pd.read_csv(root / "weather" / "weather.csv", parse_dates=["timestamp"])
    weather = weather[weather["site_id"].isin(sites) & (weather["timestamp"].dt.year == 2017)]
    cdd = {
        str(site): round(float(np.clip(g["airTemperature"] - 18.3, 0, None).sum() / 24 * 8760 / len(g)))
        for site, g in weather.groupby("site_id")
    }
    out: dict[str, Any] = {"source": "BDG2 (Miller et al. 2020), CC BY 4.0", "year": 2017, "cdd_18_3": cdd}
    for meter in ("electricity", "chilledwater"):
        frame = pd.read_csv(root / "meters" / "cleaned" / f"{meter}_cleaned.csv", index_col="timestamp")
        frame = frame.loc[frame.index.str.startswith("2017")]
        columns = [
            c
            for c in frame.columns
            if c in meta.index
            and meta.at[c, "site_id"] in sites
            and meta.at[c, "primaryspaceusage"] == "Education"
        ]
        sub = frame[columns]
        sub = sub.loc[:, sub.notna().mean() >= 0.9]
        eui = sub.mean() * 8760 / meta.loc[sub.columns, "sqm"]
        eui = eui[(eui > 5) & (eui < 2000)]
        out[meter] = {
            str(site): {
                "buildings": len(group),
                "p25": round(float(group.quantile(0.25)), 1),
                "median": round(float(group.median()), 1),
                "p75": round(float(group.quantile(0.75)), 1),
            }
            for site, group in eui.groupby(meta.loc[eui.index, "site_id"])
        }
    return out


def write_report(payload: dict[str, Any], json_path: Path, markdown: str) -> None:
    """Write a report as JSON plus a Markdown summary next to it."""
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(payload, indent=2, default=str) + "\n")
    json_path.with_suffix(".md").write_text(markdown)
