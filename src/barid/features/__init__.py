"""Feature engineering for cooling-load models: Gulf calendar, psychrometrics and weather.

Everything here is a pure function of timestamps and weather, never of past load, so the
same features serve M&V baselines, federated forecasting and the simulated Doha twin.
"""

from __future__ import annotations

from barid.features.calendar import (
    QATAR,
    WORK_BAN,
    IslamicYear,
    Region,
    calendar_frame,
    hijri_date,
    islamic_year,
    outdoor_work_ban,
    public_holidays,
    us_region,
)
from barid.features.prayer import DOHA, Location, PrayerTimes, prayer_frame, prayer_times
from barid.features.psychro import (
    dew_point_c,
    humidity_ratio,
    moist_air_enthalpy_kj_per_kg,
    relative_humidity_from_dew_point,
    wet_bulb_c,
)
from barid.features.weather import cooling_degree_hours, lagged_temperatures, thermal_memory

__all__ = [
    "DOHA",
    "QATAR",
    "WORK_BAN",
    "IslamicYear",
    "Location",
    "PrayerTimes",
    "Region",
    "calendar_frame",
    "cooling_degree_hours",
    "dew_point_c",
    "hijri_date",
    "humidity_ratio",
    "islamic_year",
    "lagged_temperatures",
    "moist_air_enthalpy_kj_per_kg",
    "outdoor_work_ban",
    "prayer_frame",
    "prayer_times",
    "public_holidays",
    "relative_humidity_from_dew_point",
    "thermal_memory",
    "us_region",
    "wet_bulb_c",
]
