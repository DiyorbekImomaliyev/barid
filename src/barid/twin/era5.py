"""Doha ERA5 weather prepared as simulation drivers.

The simulation steps through local hours, each value covering ``[t, t + 1 h)``. ERA5 via
Open-Meteo labels instantaneous variables (temperature, humidity, pressure) at the hour and
radiation as the mean of the *preceding* hour, labelled at its end (research note D005,
issue 1). So for the interval starting at ``t``:

* temperature, dew point and pressure are the mean of the samples at ``t`` and ``t + 1 h``;
* global horizontal irradiance is the value labelled ``t + 1 h``.

Moisture and wet-bulb temperature come from psychrolib (via :mod:`barid.features.psychro`),
not from the ERA5 relative-humidity field, so that humidity ratio, enthalpy and wet bulb are
mutually consistent.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pandas as pd

from barid.features.psychro import (
    humidity_ratio,
    moist_air_enthalpy_kj_per_kg,
    relative_humidity_from_dew_point,
)
from barid.features.psychro import wet_bulb_c as _wet_bulb

__all__ = ["ERA5_FILE", "Weather", "load_weather", "weather_from_frame"]

ERA5_FILE = "D005_doha_weather/doha_hourly_era5_2023_2025.csv"
"""Path of the Open-Meteo ERA5 extract below ``data/raw``."""

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class Weather:
    """Hourly outdoor conditions on the simulation's local index (interval-beginning)."""

    index: pd.DatetimeIndex
    t_out: FloatArray
    """Dry-bulb temperature, degC."""
    t_dew: FloatArray
    rh: FloatArray
    """Relative humidity, percent."""
    ghi: FloatArray
    """Global horizontal irradiance, W/m2."""
    pressure_pa: FloatArray
    w_out: FloatArray
    """Humidity ratio, kg/kg dry air."""
    h_out: FloatArray
    """Moist-air enthalpy, kJ/kg dry air."""
    t_wb: FloatArray
    """Thermodynamic wet-bulb temperature, degC."""

    def frame(self) -> pd.DataFrame:
        """The drivers as a frame (what ``weather.parquet`` stores)."""
        return pd.DataFrame(
            {
                "t_out_c": self.t_out,
                "t_dew_c": self.t_dew,
                "rh_pct": self.rh,
                "ghi_w_m2": self.ghi,
                "pressure_pa": self.pressure_pa,
                "t_wb_c": self.t_wb,
                "h_out_kj_kg": self.h_out,
            },
            index=pd.Index(self.index, name="timestamp"),
        )


def weather_from_frame(
    index: pd.DatetimeIndex,
    t_out: FloatArray,
    t_dew: FloatArray,
    ghi: FloatArray,
    pressure_pa: FloatArray,
) -> Weather:
    """Derive the psychrometric drivers from dry bulb, dew point, irradiance and pressure."""
    t_dew = np.minimum(t_dew, t_out)
    rh = relative_humidity_from_dew_point(t_out, t_dew)
    w_out = humidity_ratio(t_out, rh, pressure_pa)
    return Weather(
        index=index,
        t_out=t_out,
        t_dew=t_dew,
        rh=rh,
        ghi=np.maximum(ghi, 0.0),
        pressure_pa=pressure_pa,
        w_out=w_out,
        h_out=moist_air_enthalpy_kj_per_kg(t_out, w_out),
        t_wb=_wet_bulb(t_out, rh, pressure_pa),
    )


def load_weather(path: str | Path, start: dt.date, end: dt.date, tz: str = "Asia/Qatar") -> Weather:
    """Read the ERA5 CSV and return drivers for every local hour of ``start``..``end``."""
    raw = pd.read_csv(path)
    raw.index = pd.DatetimeIndex(pd.to_datetime(raw["timestamp_utc"], utc=True))
    index = pd.date_range(
        pd.Timestamp(start, tz=tz), pd.Timestamp(end, tz=tz) + pd.Timedelta(hours=23), freq="h"
    )
    hours = index.tz_convert("UTC")
    nxt = hours + pd.Timedelta(hours=1)
    needed = hours.union(nxt)
    missing = needed.difference(raw.index)
    if len(missing):
        msg = f"{path}: weather does not cover {missing.min()} .. {missing.max()}"
        raise ValueError(msg)

    def mid(column: str) -> FloatArray:
        series = raw[column].astype(float)
        return 0.5 * (series.reindex(hours).to_numpy() + series.reindex(nxt).to_numpy())

    return weather_from_frame(
        index=index,
        t_out=mid("temperature_2m"),
        t_dew=mid("dew_point_2m"),
        ghi=raw["shortwave_radiation"].astype(float).reindex(nxt).to_numpy(),
        pressure_pa=mid("surface_pressure") * 100.0,
    )
