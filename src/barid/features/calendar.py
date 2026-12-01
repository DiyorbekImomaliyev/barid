"""Calendar features for cooling-load models, with the Gulf calendar as the default.

Cooling load in Doha follows the Islamic calendar as much as the Gregorian one. Ramadan
shortens office hours and moves residential peaks into the night, Eid closes offices for
days, the weekend is Friday-Saturday, and every summer outdoor work stops at midday. A
model that only knows Monday-to-Friday and Christmas will read all of that as noise.

The same functions serve non-Gulf sites (the BDG2 federation clients are in the US) through
a :class:`Region`: the weekend and the public-holiday country change, and the Islamic
features are switched off rather than applied where they mean nothing.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from typing import Any, Literal

import holidays
import numpy as np
import pandas as pd
import yaml
from hijridate import Gregorian, Hijri

__all__ = [
    "EID_DAYS",
    "QATAR",
    "WORK_BAN",
    "DayType",
    "IslamicYear",
    "Region",
    "calendar_frame",
    "classify_day",
    "hijri_date",
    "islamic_year",
    "outdoor_work_ban",
    "public_holidays",
    "us_region",
]

EID_DAYS = 3
"""Days counted as Eid for each festival: 1-3 Shawwal and 10-12 Dhu al-Hijjah, as in the
``holidays`` package for Qatar. Government closures are often longer and set by decree."""


@dataclass(frozen=True, slots=True)
class WorkBanRule:
    """Qatar's summer midday outdoor-work ban (Ministerial Decision 17 of 2021).

    The decision replaced a shorter 2007 window that is not modelled here, so flags for years
    before 2021 describe today's rule rather than the one then in force.
    """

    first_day: tuple[int, int] = (6, 1)
    last_day: tuple[int, int] = (9, 15)
    start: dt.time = dt.time(10, 0)
    end: dt.time = dt.time(15, 30)


WORK_BAN = WorkBanRule()


@dataclass(frozen=True, slots=True)
class Region:
    """Where a building is, as far as its calendar is concerned."""

    country: str
    """ISO 3166 code understood by the ``holidays`` package."""
    tz: str
    weekend: frozenset[int]
    """Python weekday numbers (Monday is 0)."""
    islamic: bool = False
    """Add Hijri dates, Ramadan and Eid, with Eid as public holidays."""
    work_ban: bool = False
    """Add Qatar's summer midday outdoor-work ban."""
    subdivision: str | None = None


QATAR = Region(country="QA", tz="Asia/Qatar", weekend=frozenset({4, 5}), islamic=True, work_ban=True)


def us_region(tz: str, state: str | None = None) -> Region:
    """A US site: Saturday-Sunday weekend and federal (optionally state) holidays."""
    return Region(country="US", tz=tz, weekend=frozenset({5, 6}), subdivision=state)


@dataclass(frozen=True, slots=True)
class IslamicYear:
    """Ramadan and the two Eids of one Hijri year, as observed in Qatar."""

    hijri_year: int
    ramadan_start: dt.date
    eid_al_fitr: dt.date
    """1 Shawwal; Ramadan ends the day before."""
    eid_al_adha: dt.date
    """10 Dhu al-Hijjah."""
    confirmed: frozenset[str] = field(default_factory=frozenset[str])
    """Names of the fields above taken from a published announcement rather than computed."""

    def ramadan_days(self) -> pd.DatetimeIndex:
        return pd.date_range(self.ramadan_start, self.eid_al_fitr - dt.timedelta(days=1), freq="D")

    def eid_days(self, which: str) -> pd.DatetimeIndex:
        first = self.eid_al_fitr if which == "fitr" else self.eid_al_adha
        return pd.date_range(first, periods=EID_DAYS, freq="D")


@cache
def _overrides() -> dict[int, dict[str, Any]]:
    text = resources.files(__package__).joinpath("calendar_overrides.yaml").read_text(encoding="utf-8")
    loaded: dict[int, dict[str, Any]] = yaml.safe_load(text) or {}
    return loaded


_ISLAMIC_FIELDS = ("ramadan_start", "eid_al_fitr", "eid_al_adha")


@cache
def islamic_year(hijri_year: int) -> IslamicYear:
    """Ramadan and Eid dates for ``hijri_year``: confirmed where known, else Umm al-Qura.

    Raises ``OverflowError`` outside the Umm al-Qura table (1343-1500 AH, 1924-2077 CE).
    """
    computed = {
        "ramadan_start": Hijri(hijri_year, 9, 1).to_gregorian(),
        "eid_al_fitr": Hijri(hijri_year, 10, 1).to_gregorian(),
        "eid_al_adha": Hijri(hijri_year, 12, 10).to_gregorian(),
    }
    override = _overrides().get(hijri_year, {})
    dates = {name: override.get(name, computed[name]) for name in _ISLAMIC_FIELDS}
    return IslamicYear(
        hijri_year=hijri_year,
        ramadan_start=dt.date.fromisoformat(str(dates["ramadan_start"])),
        eid_al_fitr=dt.date.fromisoformat(str(dates["eid_al_fitr"])),
        eid_al_adha=dt.date.fromisoformat(str(dates["eid_al_adha"])),
        confirmed=frozenset(name for name in _ISLAMIC_FIELDS if name in override),
    )


def hijri_date(day: dt.date) -> tuple[int, int, int]:
    """The Umm al-Qura (Saudi civil) Hijri date of a Gregorian day, as (year, month, day)."""
    year, month, dom = Gregorian(day.year, day.month, day.day).to_hijri().datetuple()
    return int(year), int(month), int(dom)


def _islamic_years(first: dt.date, last: dt.date) -> list[IslamicYear]:
    return [islamic_year(y) for y in range(hijri_date(first)[0], hijri_date(last)[0] + 1)]


def public_holidays(region: Region, years: range | list[int]) -> dict[dt.date, str]:
    """Public holidays of ``region``.

    For Islamic regions, the ``holidays`` package's Eid entries are replaced by the
    override-aware dates from :func:`islamic_year`, so a confirmed moon sighting moves the
    holiday with it instead of leaving two calendars that disagree.
    """
    years = list(years)
    table = holidays.country_holidays(
        region.country, subdiv=region.subdivision, years=years, language="en_US"
    )
    found = {day: str(name) for day, name in table.items()}
    if not region.islamic or not years:
        return found
    found = {day: name for day, name in found.items() if "Eid" not in name}
    for year in _islamic_years(dt.date(min(years), 1, 1), dt.date(max(years), 12, 31)):
        for which, name in (("fitr", "Eid al-Fitr"), ("adha", "Eid al-Adha")):
            for day in year.eid_days(which):
                if day.year in years:
                    found[day.date()] = name
    return found


def outdoor_work_ban(index: pd.DatetimeIndex, rule: WorkBanRule = WORK_BAN) -> np.ndarray:
    """Boolean mask: is the midday outdoor-work ban in force at each (local) timestamp?"""
    month_day = index.month * 100 + index.day
    in_season = (month_day >= rule.first_day[0] * 100 + rule.first_day[1]) & (
        month_day <= rule.last_day[0] * 100 + rule.last_day[1]
    )
    minutes = index.hour * 60 + index.minute
    in_hours = (minutes >= rule.start.hour * 60 + rule.start.minute) & (
        minutes < rule.end.hour * 60 + rule.end.minute
    )
    return np.asarray(in_season & in_hours, dtype=bool)


def _local(index: pd.DatetimeIndex, tz: str) -> pd.DatetimeIndex:
    """Wall-clock time at the site: tz-aware input is converted, naive input is taken as local."""
    return index.tz_convert(tz).tz_localize(None) if index.tz is not None else index


def calendar_frame(index: pd.DatetimeIndex, region: Region = QATAR) -> pd.DataFrame:
    """Calendar features for each timestamp, in the site's local time.

    Always present: ``hour``, ``dow``, ``is_weekend``, ``is_holiday``, ``is_workday``.
    Islamic regions add ``hijri_year``, ``hijri_month``, ``hijri_day`` (Umm al-Qura),
    ``is_ramadan``, ``is_eid_al_fitr``, ``is_eid_al_adha`` and ``islamic_dates_confirmed``
    (whether that year's Ramadan and Eid flags rest on announced dates). Regions with the
    work ban add ``outdoor_work_ban``.
    """
    local = _local(index, region.tz)
    days = local.normalize()
    frame = pd.DataFrame(index=index)
    frame["hour"] = local.hour.to_numpy()
    frame["dow"] = local.day_of_week.to_numpy()
    frame["is_weekend"] = np.isin(frame["dow"].to_numpy(), sorted(region.weekend))
    if len(local) == 0:
        frame["is_holiday"] = np.zeros(0, dtype=bool)
        frame["is_workday"] = np.zeros(0, dtype=bool)
        return frame
    calendar_years = local.year.to_numpy()
    years = range(int(calendar_years.min()), int(calendar_years.max()) + 1)
    holiday_days = pd.DatetimeIndex(list(public_holidays(region, years)))
    frame["is_holiday"] = days.isin(holiday_days)
    frame["is_workday"] = ~(frame["is_weekend"] | frame["is_holiday"])
    if region.islamic:
        _add_islamic(frame, days)
    if region.work_ban:
        frame["outdoor_work_ban"] = outdoor_work_ban(local)
    return frame


def _add_islamic(frame: pd.DataFrame, days: pd.DatetimeIndex) -> None:
    unique_days = days.unique()
    hijri = pd.DataFrame(
        [hijri_date(day.date()) for day in unique_days],
        index=unique_days,
        columns=["hijri_year", "hijri_month", "hijri_day"],
    )
    for column in hijri.columns:
        frame[column] = hijri[column].reindex(days).to_numpy()
    calendar_days: list[dt.datetime] = list(unique_days.to_pydatetime())
    years = _islamic_years(min(calendar_days).date(), max(calendar_days).date())
    ramadan = pd.DatetimeIndex(np.concatenate([y.ramadan_days().to_numpy() for y in years]))
    fitr = pd.DatetimeIndex(np.concatenate([y.eid_days("fitr").to_numpy() for y in years]))
    adha = pd.DatetimeIndex(np.concatenate([y.eid_days("adha").to_numpy() for y in years]))
    confirmed = {y.hijri_year for y in years if y.confirmed == frozenset(_ISLAMIC_FIELDS)}
    frame["is_ramadan"] = days.isin(ramadan)
    frame["is_eid_al_fitr"] = days.isin(fitr)
    frame["is_eid_al_adha"] = days.isin(adha)
    frame["islamic_dates_confirmed"] = frame["hijri_year"].isin(sorted(confirmed)).to_numpy()


DayType = Literal["term", "break", "ramadan", "saturday", "closed"]
"""What kind of day a date is for a campus; operating schedules give their hours per day type."""


def classify_day(dow: int, *, closed: bool, in_term: bool, in_ramadan: bool) -> DayType:
    """The day type of one date, from its ISO weekday and three calendar facts.

    This is the one statement of the precedence the operating schedules declare (closed,
    saturday, ramadan, term, break): the campus twin's calendar resolves days through it,
    and so do the fault rules, which read the same facts back from the graph's events.
    """
    if closed or dow == 5 or (dow == 6 and not in_term):
        return "closed"
    if dow == 6:
        return "saturday"
    if in_ramadan:
        return "ramadan"
    return "term" if in_term else "break"
