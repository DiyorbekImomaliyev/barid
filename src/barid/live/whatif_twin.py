"""The twin side of the what-if preview: a fix stepped over a window, with and without it.

:mod:`barid.live.whatif` reads from the graph what to simulate (a card's scope, the problem it
describes, the remedy, the window and the date the preview is made on). This module steps the
campus or hotel twin over that window twice, once with the problem as it stands and once with
the fix, on the same occupancy, calendar and weather, and returns the difference on the meters
and the comfort of every zone in the scope.

Only the window and a fortnight's warm-up before it are simulated. The runs are causal and the
equipment is sized once, on the design period, so a run started two weeks early holds the store
run's states over the window (``tests/live/test_whatif.py`` checks it).

Weather. A preview uses only weather its date has seen. The central pair lays each window day's
own weather when the day is past, else the same day a year earlier. The range repeats the pair on
the mildest and on the hottest of each calendar month the record holds (by mean outdoor enthalpy,
which sets both the sensible and the latent load), so it says how far a year's weather moves the
figure. It is not a statistical interval.
"""

from __future__ import annotations

import calendar
import dataclasses
import datetime as dt
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import numpy as np
import numpy.typing as npt
import pandas as pd

from barid.fdd.config import ContextThresholds, ZoneThresholds
from barid.twin.era5 import Weather
from barid.twin.hotel.grms import GuestControls, guest_controls, room_faults, room_steps
from barid.twin.hotel.scenario import HotelIntervention, HotelScenario, load_hotel_scenario
from barid.twin.hotel.simulate import (
    Drivers,
    HotelLayout,
    HotelRun,
    HotelSizing,
    build_hotel_layout,
    hotel_drivers,
)
from barid.twin.hotel.simulate import run as hotel_run
from barid.twin.hotel.simulate import size_equipment as size_hotel
from barid.twin.hotel.stays import Booking, Occupants, draw_bookings, draw_occupants
from barid.twin.layout import Layout, build_layout
from barid.twin.occupancy import Occupancy, build_occupancy
from barid.twin.outputs import read_weather
from barid.twin.scenario import CampusScenario, Intervention, Scenario, load_scenario
from barid.twin.simulate import (
    PRESENT,
    Controls,
    Run,
    Sizing,
    ahu_meter_id,
    controls,
    run,
    run_controls,
    size_equipment,
)
from barid.twin.timetable import day_calendar, generate_courses

__all__ = [
    "WARMUP_DAYS",
    "CampusTwin",
    "Delta",
    "Fix",
    "HotelTwin",
    "NotModelledError",
    "TwinAnswer",
    "ZoneComfort",
    "comfort_band",
]

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]

WARMUP_DAYS = 14
"""Days simulated before the window so zone temperatures, humidity and storage settle."""
PRESTART_H = 2
"""Hours before people are due that a zone in standby is brought back (an optimum start)."""
DOOR_OPEN = 0.5
"""A guest room whose balcony door is open for most of an hour is not judged for comfort then."""

WeatherName = Literal["central", "mild", "hot"]
WEATHERS: tuple[WeatherName, ...] = ("central", "mild", "hot")


def comfort_band() -> tuple[float, float]:
    """Kelvin below and above the set point a zone may drift while occupied: the fault rules' own
    tolerances (``zone_too_cold`` below, ``eps_t`` above), so a preview judges comfort as the
    rules that raise cards do."""
    return ContextThresholds().overcool_band, ZoneThresholds().eps_t


class NotModelledError(ValueError):
    """The twin has no way to simulate this fix."""


@dataclass(frozen=True)
class Fix:
    """What a preview simulates: the problem a card describes, the remedy, the scope and the window."""

    window: tuple[dt.date, dt.date]
    as_of: dt.date
    """The day the preview is made on: weather after it is not known."""
    zones: tuple[str, ...]
    """Zones the fix acts on and comfort is judged in (twin zone ids)."""
    acts_on: frozenset[str]
    """Ids a planted deviation must name to be the card's problem: units, zones, floors, building."""
    kinds: frozenset[str] = frozenset()
    """The deviation kinds the card's rule describes."""
    carry_on: bool = False
    """The problem is still open: it carries on through the window unless fixed."""
    standby: bool = False
    """Campus: hold the zones at standby whenever nobody is due (the ``zone_standby`` measure)."""
    intervention: str | None = None
    """Preview one of the twin's own interventions instead: with it against without it."""
    meter: str | None = None
    """A meter to report the thermal difference on as well (the intervention's M&V meter)."""

    def as_json(self) -> dict[str, object]:
        return {
            "window": [self.window[0].isoformat(), self.window[1].isoformat()],
            "as_of": self.as_of.isoformat(),
            "zones": sorted(self.zones),
            "acts_on": sorted(self.acts_on),
            "kinds": sorted(self.kinds),
            "carry_on": self.carry_on,
            "standby": self.standby,
            "intervention": self.intervention,
            "meter": self.meter,
        }


@dataclass(frozen=True)
class Delta:
    """Energy the fix avoids over the window on one weather (baseline minus fix)."""

    weather: WeatherName
    chilled_water_kwh_th: float
    building_kwh: float
    """Electricity on the buildings' own meters: fans, pumps, lights."""
    meter_kwh_th: float | None = None


@dataclass(frozen=True)
class ZoneComfort:
    """One zone's hours outside its comfort band over the window, before and after the fix."""

    zone: str
    hours: int
    occupied_hours: int
    warm_before: int
    cold_before: int
    warm_after: int
    cold_after: int
    humid_before: int | None = None
    humid_after: int | None = None
    """Hotel guest rooms: hours above the GRMS humidity cap, occupied or not."""
    when: tuple[str, ...] = ()
    """When the hours the fix adds fall most often (weekday and hour), most first."""

    @property
    def out_before(self) -> int:
        return self.warm_before + self.cold_before

    @property
    def out_after(self) -> int:
        return self.warm_after + self.cold_after


@dataclass(frozen=True)
class TwinAnswer:
    """The twin's answer for one fix."""

    changed: bool
    """False when the fix changes nothing the twin controls in the window."""
    deltas: tuple[Delta, ...]
    comfort: tuple[ZoneComfort, ...]
    in_force: tuple[str, ...]
    """The twin's own interventions already acting on the scope in the window."""
    weather: dict[str, dict[str, int]]
    """For the mild and hot runs, the year each calendar month's weather was taken from."""
    runs: int
    humidity_cap_pct: float | None = None


# --------------------------------------------------------------------------- weather


def _days(first: dt.date, last: dt.date) -> list[dt.date]:
    return [first + dt.timedelta(days=i) for i in range((last - first).days + 1)]


def _year_back(day: dt.date) -> dt.date:
    year = day.year - 1
    return dt.date(year, day.month, min(day.day, calendar.monthrange(year, day.month)[1]))


def _months_known(record_start: dt.date, known_until: dt.date) -> list[tuple[int, int]]:
    """Calendar months the record holds whole by ``known_until``."""
    months: list[tuple[int, int]] = []
    year, month = record_start.year, record_start.month
    if record_start.day != 1:
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    while True:
        last = dt.date(year, month, calendar.monthrange(year, month)[1])
        if last > known_until:
            return months
        months.append((year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


class _WeatherBook:
    """The full weather record and the variants a preview lays on its window."""

    def __init__(self, weather: Weather, start: dt.date) -> None:
        hours = len(weather.index)
        if hours % 24:
            msg = "the weather record must hold whole local days"
            raise ValueError(msg)
        self.weather = weather
        self.start = start
        self.last = start + dt.timedelta(days=hours // 24 - 1)

    def _day(self, day: dt.date) -> int:
        return (day - self.start).days

    def variant(
        self, name: WeatherName, days: Sequence[dt.date], as_of: dt.date
    ) -> tuple[Weather, dict[str, int]]:
        """The weather on ``days`` for one of the three runs, and the source year of each month."""
        known = min(as_of, self.last)
        if days[0] < self.start or days[-1] > self.last:
            msg = f"the weather record covers {self.start} .. {self.last}, not {days[0]} .. {days[-1]}"
            raise NotModelledError(msg)
        sources: list[dt.date] = []
        picked: dict[str, int] = {}
        by_month: dict[int, list[int]] = {}
        if name != "central":
            for year, month in _months_known(self.start, known):
                by_month.setdefault(month, []).append(year)
        for day in days:
            years = by_month.get(day.month, [])
            if name == "central" or not years:
                source = day
                while source > known:
                    source = _year_back(source)
            else:
                year = (min if name == "mild" else max)(
                    years, key=lambda y: self._month_enthalpy(y, day.month)
                )
                picked[f"{day.year:04d}-{day.month:02d}"] = year
                source = dt.date(year, day.month, min(day.day, calendar.monthrange(year, day.month)[1]))
            sources.append(source)
        rows = (np.array([self._day(s) for s in sources])[:, None] * 24 + np.arange(24)[None, :]).ravel()
        first = self._day(days[0]) * 24
        index = self.weather.index[first : first + len(days) * 24]
        return _take_weather(self.weather, rows, index), picked

    def _month_enthalpy(self, year: int, month: int) -> float:
        first = self._day(dt.date(year, month, 1)) * 24
        last = (self._day(dt.date(year, month, calendar.monthrange(year, month)[1])) + 1) * 24
        return float(self.weather.h_out[first:last].mean())


def _take_weather(weather: Weather, rows: npt.NDArray[np.int64], index: object) -> Weather:
    changes: dict[str, object] = {"index": index}
    for f in dataclasses.fields(weather):
        value = getattr(weather, f.name)
        if f.name != "index" and isinstance(value, np.ndarray):
            changes[f.name] = value[rows]
    return dataclasses.replace(weather, **changes)  # pyright: ignore[reportArgumentType]


def _rows[D](record: D, hours: slice) -> D:
    """A dataclass of hourly arrays cut to ``hours`` (first axis)."""
    changes: dict[str, object] = {}
    for f in dataclasses.fields(record):  # pyright: ignore[reportArgumentType]
        value = getattr(record, f.name)
        if isinstance(value, np.ndarray):
            changes[f.name] = value[hours]
    return dataclasses.replace(record, **changes)  # pyright: ignore[reportArgumentType, reportUnknownVariableType]


# --------------------------------------------------------------------------- deviations


def _carried(s: Scenario, first: dt.date, last: dt.date) -> Scenario:
    """The deviation carrying on over ``first`` .. ``last`` as well as its own dates."""
    return s.model_copy(update={"start": min(s.start, first), "end": max(s.end, last)})


def _ended(s: Scenario, day: dt.date) -> Scenario | None:
    """The deviation repaired on ``day``: gone from then on (None when it would not have begun)."""
    if s.start >= day:
        return None
    return s.model_copy(update={"end": min(s.end, day - dt.timedelta(days=1))})


def _split(s: Scenario, acts_on: frozenset[str]) -> tuple[Scenario | None, Scenario | None]:
    """(the part of ``s`` on the scope, the part off it), splitting its entity lists."""
    named = [e for values in s.entities.values() for e in values]
    if s.building in acts_on and not named:
        return s, None
    inside = {k: tuple(e for e in v if e in acts_on) for k, v in s.entities.items()}
    outside = {k: tuple(e for e in v if e not in acts_on) for k, v in s.entities.items()}
    if not any(inside.values()):
        return (s, None) if s.kind == "low_delta_t" and s.building in acts_on else (None, s)
    if not any(outside.values()):
        return s, None
    scoped = s.model_copy(update={"id": f"{s.id}:scope", "entities": inside})
    return scoped, s.model_copy(update={"entities": outside})


def _variants(
    scenarios: Iterable[Scenario], fix: Fix, warm_start: dt.date
) -> tuple[list[Scenario], list[Scenario], list[str]]:
    """(baseline, with the fix, the deviations the fix repairs) for scope-split deviations."""
    base: list[Scenario] = []
    fixed: list[Scenario] = []
    repaired: list[str] = []
    for s in scenarios:
        inside, outside = _split(s, fix.acts_on) if s.kind in fix.kinds else (None, s)
        if outside is not None:
            base.append(outside)
            fixed.append(outside)
        if inside is not None:
            problem = _carried(inside, warm_start, fix.window[1]) if fix.carry_on else inside
            base.append(problem)
            after = _ended(problem, fix.window[0])
            if after is not None:
                fixed.append(after)
            repaired.append(s.id)
    return base, fixed, repaired


def _equal(a: object, b: object) -> bool:
    """Two dataclasses of arrays hold the same values."""
    for f in dataclasses.fields(a):  # pyright: ignore[reportArgumentType]
        x, y = getattr(a, f.name), getattr(b, f.name)
        if isinstance(x, np.ndarray) and not np.array_equal(x, y):  # pyright: ignore[reportUnknownArgumentType]
            return False
    return True


def _comfort(
    zone: str,
    occupied: BoolArray,
    setpoint: npt.NDArray[np.floating],
    temps: tuple[npt.NDArray[np.floating], npt.NDArray[np.floating]],
    *,
    index: pd.DatetimeIndex,
    humid: tuple[BoolArray, BoolArray] | None = None,
) -> ZoneComfort:
    """Occupied hours below and above the band around ``setpoint``, before and after the fix."""
    below, above = comfort_band()
    lo, hi = setpoint - below, setpoint + above
    before, after = temps
    added = occupied & ((after < lo) | (after > hi)) & ~((before < lo) | (before > hi))
    if humid is not None:
        added = added | (humid[1] & ~humid[0])
    stamps = Counter(index[added].strftime("%a %H:00"))
    return ZoneComfort(
        zone=zone,
        hours=len(occupied),
        occupied_hours=int(occupied.sum()),
        warm_before=int((occupied & (before > hi)).sum()),
        cold_before=int((occupied & (before < lo)).sum()),
        warm_after=int((occupied & (after > hi)).sum()),
        cold_after=int((occupied & (after < lo)).sum()),
        humid_before=None if humid is None else int(humid[0].sum()),
        humid_after=None if humid is None else int(humid[1].sum()),
        when=tuple(k for k, _ in sorted(stamps.items(), key=lambda kv: (-kv[1], kv[0]))[:3]),
    )


# --------------------------------------------------------------------------- campus


@dataclass(frozen=True)
class CampusTwin:
    """The campus twin as the store was built from it: occupancy, full weather and sizing."""

    campus: CampusScenario
    layout: Layout
    occ: Occupancy
    book: _WeatherBook
    sizing: Sizing

    @classmethod
    def load(cls, weather_path: Path) -> CampusTwin:
        """The packaged campus on the store's full-period weather (``weather.parquet``)."""
        campus = load_scenario()
        weather = read_weather(weather_path, campus.weather_station.id)
        rng = np.random.default_rng(campus.seed)
        layout = build_layout(campus)
        days = tuple(day_calendar(campus))
        courses = tuple(generate_courses(campus, rng))
        occ = build_occupancy(campus, layout, days, courses, weather.index, rng=rng)
        if len(occ.index) != 24 * len(occ.days):
            msg = "the campus calendar must have 24 hours a day"
            raise ValueError(msg)
        sizing_run = run(campus, layout, occ, weather, active=frozenset(), sizing=None)
        sizing = size_equipment(layout, sizing_run, occ.day_mask(campus.start, campus.design_end))
        return cls(campus, layout, occ, _WeatherBook(weather, campus.start), sizing)

    def window_occupancy(self, first: dt.date, last: dt.date) -> Occupancy:
        d0, d1 = (first - self.campus.start).days, (last - self.campus.start).days + 1
        hours = slice(d0 * 24, d1 * 24)
        occ = self.occ
        return Occupancy(
            index=occ.index[hours],
            days=occ.days[d0:d1],
            day_of_hour=occ.day_of_hour[hours] - d0,
            people=occ.people[hours],
            on=occ.on[hours],
        )

    def _zone_indices(self, ids: Iterable[str]) -> list[int]:
        out: set[int] = set()
        for entity in ids:
            if entity in self.layout.zone_ids:
                out.add(self.layout.zone_index(entity))
            elif entity in self.layout.unit_ids:
                out |= {int(z) for z in self.layout.zones_of_unit(entity)}
        return sorted(out)

    def _standby(self) -> Intervention:
        found = next((i for i in self.campus.interventions if i.kind == "zone_standby"), None)
        if found is None:
            msg = "the campus has no zone standby to copy its settings from"
            raise NotModelledError(msg)
        return found

    def answer(self, fix: Fix, *, weathers: Sequence[WeatherName] = WEATHERS) -> TwinAnswer:
        """Step the baseline and the fix over the window on each weather."""
        campus = self.campus
        warm_start = max(campus.start, fix.window[0] - dt.timedelta(days=WARMUP_DAYS))
        if fix.window[1] > campus.end or fix.window[0] < campus.start:
            msg = f"the window {fix.window[0]} .. {fix.window[1]} is outside the twin's period"
            raise NotModelledError(msg)
        occ = self.window_occupancy(warm_start, fix.window[1])
        interventions = tuple(i for i in campus.interventions if i.date <= fix.window[1])
        zones = self._zone_indices(fix.zones)
        acts_on = fix.acts_on | {self.layout.unit_ids[self.layout.zone_unit[z]] for z in zones}
        scoped = dataclasses.replace(fix, acts_on=acts_on)
        if fix.intervention is not None:
            target = next((i for i in interventions if i.id == fix.intervention), None)
            if target is None:
                msg = f"the twin has no intervention {fix.intervention} by {fix.window[1]}"
                raise NotModelledError(msg)
            everything = frozenset(s.id for s in campus.scenarios) | {i.id for i in interventions}
            whole = campus.model_copy(update={"interventions": interventions})
            base_c = controls(
                whole, self.layout, occ, everything - {target.id}, frozenset(filter(None, [target.fixes]))
            )
            fix_c = controls(whole, self.layout, occ, everything)
            zones = sorted(
                set(zones)
                | set(
                    self._zone_indices(
                        [*target.entities.get("zones", ()), *target.entities.get("equipment", ())]
                    )
                )
            )
        else:
            base_s, fix_s, _ = _variants(campus.scenarios, scoped, warm_start)
            active = (
                frozenset(s.id for s in base_s)
                | frozenset(s.id for s in fix_s)
                | {i.id for i in interventions}
            )
            base_c = controls(
                campus.model_copy(update={"scenarios": tuple(base_s), "interventions": interventions}),
                self.layout,
                occ,
                active,
            )
            fix_c = controls(
                campus.model_copy(update={"scenarios": tuple(fix_s), "interventions": interventions}),
                self.layout,
                occ,
                active,
            )
            if fix.standby:
                self._apply_standby(fix_c, occ, zones, fix.window[0])
        in_force = tuple(
            f"{i.id} from {i.date.isoformat()}"
            for i in interventions
            if i.id != fix.intervention
            and set(self._zone_indices([*i.entities.get("zones", ()), *i.entities.get("equipment", ())]))
            & set(zones)
        )
        if _equal(base_c, fix_c):
            return TwinAnswer(changed=False, deltas=(), comfort=(), in_force=in_force, weather={}, runs=0)
        window = slice((fix.window[0] - warm_start).days * 24, None)
        days = _days(warm_start, fix.window[1])
        deltas: list[Delta] = []
        picked: dict[str, dict[str, int]] = {}
        comfort: tuple[ZoneComfort, ...] = ()
        for name in weathers:
            weather, months = self.book.variant(name, days, fix.as_of)
            if name != "central":
                picked[name] = months
            before = run_controls(campus, self.layout, occ, weather, base_c, sizing=self.sizing)
            after = run_controls(campus, self.layout, occ, weather, fix_c, sizing=self.sizing)
            deltas.append(self._delta(name, before, after, window, fix.meter))
            if name == "central":
                comfort = self._comfort(occ, before, after, zones, window)
        return TwinAnswer(
            changed=True,
            deltas=tuple(deltas),
            comfort=comfort,
            in_force=in_force,
            weather=picked,
            runs=2 * len(weathers),
        )

    def _apply_standby(self, c: Controls, occ: Occupancy, zones: list[int], first: dt.date) -> None:
        standby = self._standby()
        setpoint = float(standby.params["standby_setpoint_c"])
        outdoor_air = bool(standby.params.get("outdoor_air", True))
        in_window = occ.day_mask(first, occ.days[-1].day)
        for z in zones:
            empty = occ.people[:, z] <= PRESENT
            due = np.zeros_like(empty)
            for ahead in range(1, PRESTART_H + 1):
                due[:-ahead] |= ~empty[ahead:]
            hours = in_window & c.on[:, z] & empty & ~due
            c.setpoint[hours, z] = np.maximum(c.setpoint[hours, z], setpoint)
            if not outdoor_air:
                c.oa[hours, z] = 0.0

    def _delta(self, name: WeatherName, before: Run, after: Run, window: slice, meter: str | None) -> Delta:
        metered: float | None = None
        if meter is not None:
            series = self._meter(meter)
            if series is not None:
                metered = float((series(before)[window] - series(after)[window]).sum()) / 1000.0
        return Delta(
            weather=name,
            chilled_water_kwh_th=float((before.building_chw_w[window] - after.building_chw_w[window]).sum())
            / 1000.0,
            building_kwh=float((before.building_elec_w[window] - after.building_elec_w[window]).sum())
            / 1000.0,
            meter_kwh_th=metered,
        )

    def _meter(self, meter: str) -> Callable[[Run], FloatArray] | None:
        """What a chilled-water meter reads in a run: an AHU's coil, or a building's ETS."""
        layout = self.layout
        for unit in layout.unit_ids:
            if ahu_meter_id(unit) == meter:
                u = layout.unit_index(unit)
                return lambda r: r.unit_delivered_w[:, u]
        for b, code in enumerate(layout.building_codes):
            if f"{code}-M-CHW" == meter:
                return lambda r: r.building_chw_w[:, b]
        return None

    def _comfort(
        self, occ: Occupancy, before: Run, after: Run, zones: list[int], window: slice
    ) -> tuple[ZoneComfort, ...]:
        occupied_c = self.campus.setpoints.occupied_c
        out: list[ZoneComfort] = []
        for z in zones:
            occupied = occ.people[window, z] > PRESENT
            out.append(
                _comfort(
                    self.layout.zone_ids[z],
                    occupied,
                    np.full(occupied.shape, occupied_c),
                    (before.zone_temp[window, z], after.zone_temp[window, z]),
                    index=occ.index[window],
                )
            )
        return tuple(out)


# --------------------------------------------------------------------------- hotel


def _hourly(values: npt.NDArray[np.generic], steps_per_hour: int) -> FloatArray:
    return values.reshape(-1, steps_per_hour).astype(np.float64).mean(axis=1)


@dataclass(frozen=True)
class HotelTwin:
    """The hotel twin as the store was built from it: guests, bookings, controls and sizing."""

    hotel: HotelScenario
    layout: HotelLayout
    book: _WeatherBook
    occupants: Occupants
    bookings: tuple[Booking, ...]
    controls: GuestControls
    sizing: HotelSizing

    @classmethod
    def load(cls, weather_path: Path) -> HotelTwin:
        """The packaged hotel on the store's weather (``weather.parquet``)."""
        hotel = load_hotel_scenario()
        weather = read_weather(weather_path, hotel.weather_station.id)
        layout = build_hotel_layout(hotel)
        occupants = draw_occupants(hotel)
        bookings = draw_bookings(hotel, ZoneInfo(hotel.site.tz))
        free = hotel_run(
            hotel,
            layout,
            weather,
            guest_controls(hotel, occupants, []),
            hotel_drivers(hotel, layout, weather.index, occupants=occupants, bookings=bookings, active=[]),
            sizing=None,
        )
        design = (weather.index.date >= hotel.start) & (weather.index.date <= hotel.design_end)
        return cls(
            hotel=hotel,
            layout=layout,
            book=_WeatherBook(weather, hotel.start),
            occupants=occupants,
            bookings=bookings,
            controls=guest_controls(hotel, occupants, list(hotel.scenarios)),
            sizing=size_hotel(free, design),
        )

    def _rooms(self, fix: Fix) -> list[int]:
        return [
            r
            for r, room in enumerate(self.hotel.guest_rooms)
            if room.zone_id in fix.zones or room.floor_id in fix.acts_on
        ]

    def _drivers(self, active: list[Scenario], hours: slice, fixes: Sequence[HotelIntervention]) -> Drivers:
        weather = self.book.weather
        d = hotel_drivers(
            self.hotel,
            self.layout,
            weather.index,
            occupants=self.occupants,
            bookings=self.bookings,
            active=active,
            fixes=fixes,
        )
        return _rows(d, hours)

    def _podium_zones(self, fix: Fix) -> list[int]:
        """Podium zones the fix acts in: named, holding a room it names, or served by its unit."""
        return [
            self.layout.zone(zone.id)
            for _, zone in self.hotel.building.podium_zones()
            if zone.id in fix.zones
            or zone.served_by in fix.acts_on
            or any(room.id in fix.acts_on for room in zone.rooms)
        ]

    def _meter(self, meter: str) -> Callable[[HotelRun], FloatArray] | None:
        """What a chilled-water meter reads in a run: an AHU's or MAU's branch, or the building's ETS."""
        b = self.hotel.building
        if meter == b.chw_meter_id:
            return lambda r: r.meters.building_chw_w
        for a, ahu in enumerate(b.ahus):
            if b.unit_meter_id(ahu.id) == meter:
                return lambda r: r.meters.ahu_w[:, a]
        for m, mau in enumerate(b.maus):
            if b.unit_meter_id(mau.id) == meter:
                return lambda r: r.meters.mau_w[:, m]
        return None

    def _guest(self, rooms: Iterable[int], active: list[Scenario], hours: slice) -> GuestControls:
        """The actual guest-room controls with ``rooms`` recomputed under ``active``."""
        clock = self.occupants.clock
        per_hour = clock.steps_per_hour
        c = _rows(self.controls, hours)
        arrays = {f.name: np.array(getattr(c, f.name), copy=True) for f in dataclasses.fields(c)}
        for r in rooms:
            steps = room_steps(
                self.hotel, clock, self.occupants.rooms[r], room_faults(self.hotel, clock, r, active)
            )
            hourly = {
                "setpoint": _hourly(steps.setpoint, per_hour),
                "people": _hourly(steps.people, per_hour),
                "occupied": _hourly(steps.occupied, per_hour),
                "door": _hourly(steps.door, per_hour),
                "cooling": _hourly(steps.cooling, per_hour),
                "fresh_air": _hourly(steps.fresh_air, per_hour),
            }
            for name, values in hourly.items():
                arrays[name][:, r] = values[hours]
            guard = _hourly(steps.humidity_guard, per_hour)[hours]
            arrays["dehumidify_allowed"][:, r] = (hourly["occupied"][hours] <= 0.5) & (guard >= 0.5)
        return GuestControls(**arrays)

    def answer(self, fix: Fix, *, weathers: Sequence[WeatherName] = WEATHERS) -> TwinAnswer:
        """Step the baseline and the fix over the window on each weather.

        Every run holds the hotel's work orders from their dates, as the store's run does. A card's
        baseline carries its fault on; the fix ends it. One of the twin's own work orders is
        previewed as the twin's counterfactual: the same run with that work order withheld.
        """
        hotel = self.hotel
        if fix.window[1] > hotel.end or fix.window[0] < hotel.start:
            msg = f"the window {fix.window[0]} .. {fix.window[1]} is outside the twin's period"
            raise NotModelledError(msg)
        warm_start = max(hotel.start, fix.window[0] - dt.timedelta(days=WARMUP_DAYS))
        d0, d1 = (warm_start - hotel.start).days, (fix.window[1] - hotel.start).days + 1
        hours = slice(d0 * 24, d1 * 24)
        works = list(hotel.interventions)
        if fix.intervention is not None:
            work = next((w for w in works if w.id == fix.intervention), None)
            if work is None:
                msg = f"the hotel twin holds no work order {fix.intervention}"
                raise NotModelledError(msg)
            active = list(hotel.scenarios)
            base_g = fix_g = _rows(self.controls, hours)
            base_d = self._drivers(active, hours, [w for w in works if w.id != work.id])
            fix_d = self._drivers(active, hours, works)
            zones = sorted({*self._rooms(fix), *self._podium_zones(fix)})
            meter = self._meter(fix.meter) if fix.meter else None
            if _equal(base_d, fix_d):
                return TwinAnswer(changed=False, deltas=(), comfort=(), in_force=(), weather={}, runs=0)
            return self._runs(
                fix,
                warm_start,
                ((base_g, base_d), (fix_g, fix_d)),
                zones=zones,
                meter=meter,
                weathers=weathers,
            )
        rooms = self._rooms(fix)
        base_s, fix_s, repaired = _variants(hotel.scenarios, fix, warm_start)
        guest_kinds = {s.kind for s in hotel.scenarios if hotel.rooms_of(s)}
        touched: set[int] = set()
        for s in hotel.scenarios:
            if s.id in repaired and s.kind in guest_kinds:
                numbers = {g.number for g in hotel.rooms_of(s)}
                touched |= {r for r in rooms if hotel.guest_rooms[r].number in numbers}
        if touched:
            base_g = self._guest(sorted(touched), base_s, hours)
            fix_g = self._guest(sorted(touched), fix_s, hours)
        else:
            base_g = fix_g = _rows(self.controls, hours)
        base_d = self._drivers(base_s, hours, works)
        fix_d = base_d if base_s == fix_s else self._drivers(fix_s, hours, works)
        if _equal(base_g, fix_g) and _equal(base_d, fix_d):
            return TwinAnswer(changed=False, deltas=(), comfort=(), in_force=(), weather={}, runs=0)
        zones = sorted({*rooms, *(self.layout.zone(z) for z in fix.zones if z in self.layout.zone_ids)})
        return self._runs(
            fix, warm_start, ((base_g, base_d), (fix_g, fix_d)), zones=zones, meter=None, weathers=weathers
        )

    def _runs(
        self,
        fix: Fix,
        warm_start: dt.date,
        inputs: tuple[tuple[GuestControls, Drivers], tuple[GuestControls, Drivers]],
        *,
        zones: list[int],
        meter: Callable[[HotelRun], FloatArray] | None,
        weathers: Sequence[WeatherName],
    ) -> TwinAnswer:
        """The baseline and the fix stepped on each weather, from the warm-up to the window's end."""
        hotel = self.hotel
        (base_g, base_d), (fix_g, fix_d) = inputs
        window = slice((fix.window[0] - warm_start).days * 24, None)
        days = _days(warm_start, fix.window[1])
        deltas: list[Delta] = []
        picked: dict[str, dict[str, int]] = {}
        comfort: tuple[ZoneComfort, ...] = ()
        for name in weathers:
            weather, months = self.book.variant(name, days, fix.as_of)
            if name != "central":
                picked[name] = months
            before = hotel_run(hotel, self.layout, weather, base_g, base_d, sizing=self.sizing)
            after = hotel_run(hotel, self.layout, weather, fix_g, fix_d, sizing=self.sizing)
            deltas.append(
                Delta(
                    weather=name,
                    chilled_water_kwh_th=float(
                        (before.meters.building_chw_w[window] - after.meters.building_chw_w[window]).sum()
                    )
                    / 1000.0,
                    building_kwh=float(
                        (before.meters.building_elec_w[window] - after.meters.building_elec_w[window]).sum()
                    )
                    / 1000.0,
                    meter_kwh_th=None
                    if meter is None
                    else float((meter(before)[window] - meter(after)[window]).sum()) / 1000.0,
                )
            )
            if name == "central":
                comfort = self._comfort((base_g, base_d), (before, after), zones, weather.index, window)
        return TwinAnswer(
            changed=True,
            deltas=tuple(deltas),
            comfort=comfort,
            in_force=(),
            weather=picked,
            runs=2 * len(weathers),
            humidity_cap_pct=hotel.grms.humidity.cap_pct,
        )

    def _comfort(
        self,
        inputs: tuple[GuestControls, Drivers],
        runs: tuple[HotelRun, HotelRun],
        zones: list[int],
        index: pd.DatetimeIndex,
        window: slice,
    ) -> tuple[ZoneComfort, ...]:
        """Guest rooms: occupied, door shut, against the guest's own set point, and humidity at
        every hour; podium zones: open and peopled, against their use's set point."""
        guest, d = inputs
        before, after = runs
        index = index[window]
        ng = self.layout.n_guest
        cap = self.hotel.grms.humidity.cap_pct
        out: list[ZoneComfort] = []
        for z in zones:
            humid: tuple[BoolArray, BoolArray] | None = None
            if z < ng:
                occupied = (guest.occupied[window, z] >= 0.5) & (guest.door[window, z] < DOOR_OPEN)
                setpoint = guest.setpoint[window, z]
                humid = (before.balance.guest_rh[window, z] > cap, after.balance.guest_rh[window, z] > cap)
            else:
                occupied = d.on[window, z] & (d.people[window, z] > PRESENT)
                setpoint = d.setpoint[window, z]
            temps = (before.balance.zone_temp[window, z], after.balance.zone_temp[window, z])
            out.append(_comfort(self.layout.zone_ids[z], occupied, setpoint, temps, index=index, humid=humid))
        return tuple(out)
