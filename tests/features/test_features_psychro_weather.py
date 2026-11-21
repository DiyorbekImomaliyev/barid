"""Psychrometrics at a known point, weather-derived features and prayer times."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from barid.features import (
    cooling_degree_hours,
    dew_point_c,
    humidity_ratio,
    lagged_temperatures,
    moist_air_enthalpy_kj_per_kg,
    prayer_frame,
    prayer_times,
    relative_humidity_from_dew_point,
    thermal_memory,
    wet_bulb_c,
)


def test_known_doha_summer_point() -> None:
    # 41 degC dry-bulb, 45 % RH at sea level (ASHRAE Handbook equations via psychrolib).
    w = humidity_ratio(41.0, 45.0)
    assert wet_bulb_c(41.0, 45.0) == pytest.approx(29.9, abs=0.05)
    assert w * 1000 == pytest.approx(22.3, abs=0.05)
    assert moist_air_enthalpy_kj_per_kg(41.0, w) == pytest.approx(98.7, abs=0.1)


def test_saturated_air_has_equal_temperatures() -> None:
    assert wet_bulb_c(25.0, 100.0) == pytest.approx(25.0, abs=1e-3)
    assert dew_point_c(25.0, 100.0) == pytest.approx(25.0, abs=1e-3)


def test_dew_point_round_trip_and_nan_propagation() -> None:
    t = np.array([30.0, 35.0, np.nan])
    rh = relative_humidity_from_dew_point(t, [20.0, 36.0, 10.0])
    assert rh[1] == pytest.approx(100.0)  # dew point above dry-bulb is capped
    assert np.isnan(rh[2])
    assert dew_point_c(30.0, rh[0]) == pytest.approx(20.0, abs=1e-3)


def _hourly(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2016-07-01", periods=len(values), freq="h"))


def test_cooling_degree_hours() -> None:
    frame = cooling_degree_hours(_hourly([15.0, 20.0, 30.0]), bases=(18.0, 24.0))
    assert frame.columns.tolist() == ["cdh_18", "cdh_24"]
    assert frame["cdh_18"].tolist() == [0.0, 2.0, 12.0]
    assert frame["cdh_24"].tolist() == [0.0, 0.0, 6.0]


def test_lags_and_thermal_memory() -> None:
    series = _hourly([float(v) for v in range(30)])
    lags = lagged_temperatures(series, lags_h=(1, 24))
    assert np.isnan(lags["t_lag_24"].iloc[23])
    assert lags["t_lag_24"].iloc[24] == 0.0
    memory = thermal_memory(series, windows_h=(3,))
    assert memory["t_mean_3h"].iloc[0] == 0.0
    assert memory["t_mean_3h"].iloc[5] == pytest.approx(4.0)


def test_irregular_series_is_rejected() -> None:
    series = pd.Series(
        [1.0, 2.0, 3.0], index=pd.DatetimeIndex(["2016-01-01 00:00", "2016-01-01 01:00", "2016-01-01 05:00"])
    )
    with pytest.raises(ValueError, match="hourly"):
        lagged_temperatures(series)
    with pytest.raises(TypeError):
        thermal_memory(pd.Series([1.0, 2.0]))


def test_prayer_times_qatar_method() -> None:
    times = prayer_times(dt.date(2026, 6, 21))
    assert (times.fajr.hour, times.fajr.minute) == (3, 15)
    assert (times.maghrib.hour, times.maghrib.minute) == (18, 27)
    assert (times.isha - times.maghrib) == dt.timedelta(minutes=90)


def test_prayer_frame_windows() -> None:
    index = pd.date_range("2026-06-21", periods=24, freq="h")
    frame = prayer_frame(index)
    assert frame.loc[frame["is_iftar_window"]].index.hour.tolist() == [19, 20]
    assert frame.loc[frame["is_suhoor_window"]].index.hour.tolist() == [2, 3]
    aware = prayer_frame(index.tz_localize("Asia/Qatar").tz_convert("UTC"))
    assert aware["maghrib_h"].iloc[0] == pytest.approx(frame["maghrib_h"].iloc[0])
