"""Prayer times (Qatar calculation method) and the meal windows they define in Ramadan.

During Ramadan, demand in homes and restaurants jumps at iftar (sunset, Maghrib) and again
before dawn (suhoor, before Fajr), while offices close early. These times move by about an
hour across the year, so a fixed clock hour cannot stand in for them.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from adhanpy.calculation.CalculationMethod import CalculationMethod
from adhanpy.PrayerTimes import PrayerTimes as _AdhanPrayerTimes

__all__ = ["DOHA", "Location", "PrayerTimes", "prayer_frame", "prayer_times"]


@dataclass(frozen=True, slots=True)
class Location:
    latitude: float
    longitude: float
    tz: str


DOHA = Location(latitude=25.2854, longitude=51.5310, tz="Asia/Qatar")


@dataclass(frozen=True, slots=True)
class PrayerTimes:
    """The five prayers plus sunrise for one day, as tz-aware local datetimes."""

    fajr: dt.datetime
    sunrise: dt.datetime
    dhuhr: dt.datetime
    asr: dt.datetime
    maghrib: dt.datetime
    isha: dt.datetime


def prayer_times(day: dt.date, location: Location = DOHA) -> PrayerTimes:
    """Prayer times for ``day`` with the Qatar method (Fajr 18 degrees, Isha 90 min after Maghrib)."""
    times = _AdhanPrayerTimes(
        (location.latitude, location.longitude),
        dt.datetime(day.year, day.month, day.day),
        CalculationMethod.QATAR,
        time_zone=ZoneInfo(location.tz),
    )
    return PrayerTimes(
        fajr=times.fajr,
        sunrise=times.sunrise,
        dhuhr=times.dhuhr,
        asr=times.asr,
        maghrib=times.maghrib,
        isha=times.isha,
    )


def _hours(moment: dt.datetime) -> float:
    return moment.hour + moment.minute / 60 + moment.second / 3600


def prayer_frame(
    index: pd.DatetimeIndex,
    location: Location = DOHA,
    *,
    window: dt.timedelta = dt.timedelta(hours=2),
) -> pd.DataFrame:
    """Per-timestamp prayer features in local wall-clock time.

    ``fajr_h`` and ``maghrib_h`` are decimal local hours of that day's Fajr and Maghrib.
    ``is_iftar_window`` covers [Maghrib, Maghrib + window) and ``is_suhoor_window``
    [Fajr - window, Fajr). Combine them with ``is_ramadan`` from the calendar features; they
    are deliberately not Ramadan-only so the caller decides.
    """
    local = index.tz_convert(location.tz).tz_localize(None) if index.tz is not None else index
    days = local.normalize()
    unique_days = days.unique()
    table = pd.DataFrame(
        [
            (_hours(t.fajr), _hours(t.maghrib))
            for t in (prayer_times(day.date(), location) for day in unique_days)
        ],
        index=unique_days,
        columns=["fajr_h", "maghrib_h"],
    )
    fajr = table["fajr_h"].reindex(days).to_numpy()
    maghrib = table["maghrib_h"].reindex(days).to_numpy()
    clock = np.asarray(local.hour + local.minute / 60 + local.second / 3600, dtype=float)
    span = window.total_seconds() / 3600
    frame = pd.DataFrame(index=index)
    frame["fajr_h"] = fajr
    frame["maghrib_h"] = maghrib
    frame["is_iftar_window"] = (clock >= maghrib) & (clock < maghrib + span)
    frame["is_suhoor_window"] = (clock >= fajr - span) & (clock < fajr)
    return frame
