"""The M&V plan: where, when and how a fix's saving is measured, fixed when the fix is approved.

IPMVP and ASHRAE Guideline 14 ask for the plan before the result, so a measurement cannot be
tuned once the reporting period is seen. A plan (:class:`MVPlan`) names:

the boundary
    the smallest meter that contains everything the fix touches: an air-handling unit's own
    chilled-water meter when every touched zone, box or unit hangs off one unit (IPMVP Option B),
    else the building's chilled-water meter (Option C). A unit's plan also names its building's
    meter, whose result is reported beside it.
the periods
    the baseline and reporting periods of the work order.
the window
    the day types and hours the fix acts in (:class:`Window`), read from the operating schedules
    the graph holds: a schedule change acts where its new version differs from the one it
    replaces; any other fix acts while its unit's schedule runs. The baseline is still fitted on
    every baseline hour; only the saving is summed over the window.
the model
    the declared candidate baselines and their features (weather, the operating calendar) and the
    rule that picks one from baseline data alone: the lowest baseline CV(RMSE).
the interval method
    ``placebo_conformal``: the interval calibrated on no-fix placebo units of the same twin and
    meter role, scored over the same window (:mod:`barid.mv.calibrate`), or ``g14_fsu``, the
    Guideline 14 interval of the plans written before calibration existed.

:func:`derive_plan` reads all of it from the graph; :func:`freeze_plan` writes it on the
Intervention (the work order) with ``BOUNDED_BY`` to the meter. A plan is frozen once: a
different plan later is refused (:class:`PlanChangedError`) unless it is recorded as a new
version, and every Outcome names the plan version it was measured on.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import relate
import yaml

from barid.features.calendar import QATAR, calendar_frame, hijri_date, islamic_year
from barid.features.psychro import humidity_ratio
from barid.mv.impact import MeterKind
from barid.schema import Label, Rel

__all__ = [
    "BUILDING",
    "CALENDAR_DAY_TYPES",
    "CANDIDATES",
    "DAY_TYPES",
    "G14_FSU",
    "HOTEL_CANDIDATES",
    "HOTEL_SENSITIVITY",
    "MODE_PERIODS",
    "PLACEBO_CONFORMAL",
    "PLAN_RULES",
    "SENSITIVITY",
    "TWIN_CANDIDATES",
    "TWIN_SENSITIVITY",
    "UNIT",
    "Candidate",
    "FrozenPlan",
    "Hours",
    "MVPlan",
    "PlanChangedError",
    "PlanError",
    "Window",
    "calibration_key",
    "campus_day_types",
    "campus_modes",
    "derive_plan",
    "driver_stream",
    "freeze_plan",
    "frozen_plan",
    "meter_kind_for",
    "model_frame",
    "plan_from_scenario",
    "span_mask",
]

PLAN_RULES = "barid-mv-plan/1"
"""Version of the rules :func:`derive_plan` applies; a change of rule is a new plan, never an edit."""
G14_FSU, PLACEBO_CONFORMAL = "g14_fsu", "placebo_conformal"
BUILDING, UNIT = "building", "air_unit"
"""Meter roles, as the placebo units name them: a building's own meter, an air-handling unit's."""


# --- The model: declared candidates and the operating calendar ---------------------------------


@dataclass(frozen=True, slots=True)
class Candidate:
    """One pre-declared baseline model: an operating calendar and covariates, or neither."""

    name: str
    calendar: bool = False
    humidity: bool = False
    driver: str = ""
    """Weather stream suffix used in place of dry-bulb temperature (``OA_WBT``), or empty."""
    selectable: bool = True
    """False for sensitivity variants: reported beside the result, never recorded."""
    floor: bool = True
    """Predictions floored at zero (energy is non-negative); False only to show the difference."""

    @property
    def features(self) -> tuple[str, ...]:
        weather = (
            "outdoor wet-bulb temperature" if self.driver == "OA_WBT" else "outdoor dry-bulb temperature"
        )
        return (
            weather,
            *(("outdoor humidity ratio",) if self.humidity else ()),
            *(("operating calendar: terms, breaks, Ramadan, holidays",) if self.calendar else ()),
        )

    @property
    def method(self) -> str:
        parts = ["TOWT (LBNL)"]
        if self.driver == "OA_WBT":
            parts.append("wet-bulb temperature in place of dry-bulb")
        if self.calendar:
            parts.append("one TOWT per operating mode from the academic and Qatar public calendars")
        if self.humidity:
            parts.append("outdoor humidity ratio as a covariate")
        parts.append(
            "least squares on predictions floored at zero"
            if self.floor
            else "no zero floor (plain least squares)"
        )
        return "; ".join(parts) + "; savings uncertainty per ASHRAE Guideline 14-2014 Annex B"


CANDIDATES = (
    Candidate("Time-of-week TOWT"),
    Candidate("Calendar-aware TOWT", calendar=True),
    Candidate("Calendar-aware TOWT + humidity", calendar=True, humidity=True),
)
"""The one recorded is the candidate with the lowest baseline CV(RMSE) (n - p), the Guideline 14
fitness statistic, so the choice never sees the reporting period or the truth. The list itself
was not fixed blind: the humidity candidate was added after the dry-bulb candidates overstated
the simulated I1 saving."""

SENSITIVITY = (
    Candidate("Time-of-week TOWT + humidity", humidity=True, selectable=False),
    Candidate("Calendar-aware TOWT on wet-bulb", calendar=True, driver="OA_WBT", selectable=False),
    Candidate(
        "Calendar-aware TOWT + humidity, no zero floor",
        calendar=True,
        humidity=True,
        floor=False,
        selectable=False,
    ),
)
"""Other reasonable ways to bring humidity in, reported to show how much the answer depends on
that choice; never recorded."""

HOTEL_CANDIDATES = (
    Candidate("Time-of-week TOWT"),
    Candidate("Time-of-week TOWT + humidity", humidity=True),
)
"""The hotel has no academic calendar, so its candidates are time-of-week TOWT with and without
humidity. A hotel plan would add room-nights as a covariate; the placebo runs cannot, because
their calendar (and so their room-nights) is the same in both years of a unit."""

HOTEL_SENSITIVITY = (
    Candidate("Time-of-week TOWT on wet-bulb", driver="OA_WBT", selectable=False),
    Candidate("Time-of-week TOWT + humidity, no zero floor", humidity=True, floor=False, selectable=False),
)
"""The campus's sensitivity variants without the calendar: reported, never recorded."""

TWIN_CANDIDATES: dict[str, tuple[Candidate, ...]] = {
    "campus": CANDIDATES,
    "hotel": HOTEL_CANDIDATES,
}
"""The candidates a plan on each twin declares: the ones its placebo units were scored with."""
TWIN_SENSITIVITY: dict[str, tuple[Candidate, ...]] = {"campus": SENSITIVITY, "hotel": HOTEL_SENSITIVITY}

MODE_PERIODS = {"closed": 24, "break": 24}
"""Modes without a weekly pattern use hour-of-day bins; teaching modes keep hour-of-week."""


def driver_stream(temperature: str, candidate: Candidate) -> str:
    """The weather column a candidate regresses on: the dry-bulb stream or a sibling of it."""
    if not candidate.driver:
        return temperature
    return f"{temperature.rsplit('.', 1)[0]}.{candidate.driver}"


def model_frame(
    series: pd.DataFrame, meter: str, temperature: str, humidity: str, candidate: Candidate
) -> pd.DataFrame:
    """The columns a candidate fits on: ``temperature_c``, ``load_kwh`` and its covariates."""
    driver = driver_stream(temperature, candidate)
    for column in (meter, temperature, driver, *((humidity,) if candidate.humidity else ())):
        if column not in series.columns:
            msg = f"series has no column {column!r}"
            raise KeyError(msg)
    frame = pd.DataFrame({"temperature_c": series[driver], "load_kwh": series[meter]})
    if candidate.humidity:
        ratio = humidity_ratio(series[temperature], series[humidity])
        frame["x_humidity_ratio_g_per_kg"] = 1000.0 * np.asarray(ratio, dtype=float)
    return frame


def _date(value: object) -> dt.date:
    return value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value))


def campus_modes(
    index: pd.DatetimeIndex, scenario: Mapping[str, Any]
) -> np.ndarray[Any, np.dtype[np.object_]]:
    """Operating mode of each hour: ``closed``, ``break``, ``regular_term``, ``summer_term`` or
    ``ramadan_term``, from the academic terms and Eid closures the scenario publishes and the
    Qatar calendar (weekend, public holidays, Ramadan). No timetable or occupancy data is used."""
    calendar = calendar_frame(index, QATAR)
    days = np.array(pd.DatetimeIndex(index).tz_convert(QATAR.tz).date if index.tz else index.date)
    closed = ~calendar["is_workday"].to_numpy(dtype=bool)
    offsets = scenario.get("eid_closure_offsets", {})
    first, last = days.min(), days.max()
    for year in range(hijri_date(first)[0] - 1, hijri_date(last)[0] + 1):
        islamic = islamic_year(year)
        for which, start in (("eid_al_fitr", islamic.eid_al_fitr), ("eid_al_adha", islamic.eid_al_adha)):
            low, high = offsets.get(which, [0, -1])
            span = (start + dt.timedelta(days=int(low)), start + dt.timedelta(days=int(high)))
            closed |= (days >= span[0]) & (days <= span[1])
    term = np.full(days.size, "", dtype=object)
    for t in scenario.get("academic_terms", []):
        inside = (days >= _date(t["start"])) & (days <= _date(t["end"]))
        term[inside] = "summer_term" if t.get("kind") == "summer" else "regular_term"
    ramadan = calendar["is_ramadan"].to_numpy(dtype=bool)
    modes = np.where(term == "", "break", term).astype(object)
    modes[(term != "") & ramadan] = "ramadan_term"
    modes[closed] = "closed"
    return modes


DAY_TYPES = ("closed", "saturday", "ramadan", "term", "break")
"""Day types in the operating schedules' own words, in the schedules' order of precedence."""
CALENDAR_DAY_TYPES = ("closed", "ramadan", "term", "break")
"""The day types :func:`campus_day_types` gives (the campus works no Saturday)."""


def campus_day_types(
    index: pd.DatetimeIndex, scenario: Mapping[str, Any]
) -> np.ndarray[Any, np.dtype[np.object_]]:
    """The schedule day type of each hour: closed, ramadan, term or break (precedence as listed).

    Built from :func:`campus_modes` and the Ramadan flag, so a Ramadan day outside term is
    ``ramadan``, as the schedules rank it. The campus works no Saturday, so Saturdays are
    ``closed`` here; a window that needs ``saturday`` hours is refused by :meth:`Window.mask`.
    """
    modes = campus_modes(index, scenario)
    ramadan = calendar_frame(index, QATAR)["is_ramadan"].to_numpy(dtype=bool)
    term = np.isin(modes, ["regular_term", "summer_term", "ramadan_term"])
    return np.select([modes == "closed", ramadan, term], ["closed", "ramadan", "term"], "break").astype(
        object
    )


# --- The window: the days and hours a fix acts in ----------------------------------------------


@dataclass(frozen=True, slots=True, order=True)
class Hours:
    """One span of a day type, in minutes after local midnight, end exclusive."""

    day_type: str
    start_min: int
    end_min: int

    def __str__(self) -> str:
        def hhmm(minutes: int) -> str:
            return f"{minutes // 60:02d}:{minutes % 60:02d}"

        return f"{self.day_type} {hhmm(self.start_min)}-{hhmm(self.end_min)}"


@dataclass(frozen=True, slots=True)
class Window:
    """The day types and hours a fix acts in; no spans means every hour of every day."""

    hours: tuple[Hours, ...] = ()

    @property
    def key(self) -> str:
        return ", ".join(map(str, self.hours)) if self.hours else "every hour"

    @property
    def day_types(self) -> tuple[str, ...]:
        if not self.hours:
            return DAY_TYPES
        return tuple(dict.fromkeys(h.day_type for h in self.hours))

    def mask(
        self, index: pd.DatetimeIndex, day_types: np.ndarray[Any, np.dtype[np.object_]]
    ) -> np.ndarray[Any, np.dtype[np.bool_]]:
        """Hours inside the window: the hour's day type has a span that overlaps the hour."""
        if not self.hours:
            return np.ones(len(index), dtype=bool)
        unknown = {h.day_type for h in self.hours} - set(CALENDAR_DAY_TYPES)
        if unknown:
            msg = f"the calendar has no day type {sorted(unknown)}"
            raise PlanError(msg)
        minute = 60 * pd.DatetimeIndex(index).hour.to_numpy()
        inside = np.zeros(len(index), dtype=bool)
        for h in self.hours:
            inside |= (day_types == h.day_type) & (minute < h.end_min) & (minute + 60 > h.start_min)
        return inside


def span_mask(
    index: pd.DatetimeIndex, reporting: tuple[dt.date, dt.date]
) -> np.ndarray[Any, np.dtype[np.bool_]]:
    """Days of ``index`` whose month and day fall in the reporting period's (a year or more: every day).

    Placebo units run one calendar year, so a subject's window is laid on them by month and day.
    """
    if (reporting[1] - reporting[0]).days >= 364:
        return np.ones(len(index), dtype=bool)
    local = pd.DatetimeIndex(index)
    md = local.month.to_numpy() * 100 + local.day.to_numpy()
    lo = reporting[0].month * 100 + reporting[0].day
    hi = reporting[1].month * 100 + reporting[1].day
    return (md >= lo) & (md <= hi) if lo <= hi else (md >= lo) | (md <= hi)


def calibration_key(window: Window, reporting: tuple[dt.date, dt.date]) -> str:
    """The placebo window of a plan: its window, laid on its reporting days by month and day."""
    if (reporting[1] - reporting[0]).days >= 364:
        return f"{window.key}, every day"
    return f"{window.key}, days {reporting[0]:%m-%d}..{reporting[1]:%m-%d}"


# --- The plan -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MVPlan:
    """Everything a measurement needs to know, fixed before the reporting period is seen."""

    intervention: str
    title: str
    building: str
    meter: str
    temperature: str
    baseline: tuple[dt.date, dt.date]
    reporting: tuple[dt.date, dt.date]
    humidity: str = ""
    """Outdoor relative-humidity stream (%), for the humidity-ratio covariate."""
    meter_kind: str = ""
    """``chilledwater`` or ``electricity`` (Meter.kind); empty when unknown."""
    window: Window = field(default_factory=Window)
    option: str = "C"
    """IPMVP option: ``B`` on an air-handling unit's meter, ``C`` on the whole building's."""
    role: str = BUILDING
    twin: str = "campus"
    """The placebo twin whose units of the same role calibrate the interval."""
    building_meter: str = ""
    """The building's meter, measured beside a unit's on the same window; empty for Option C."""
    candidates: tuple[str, ...] = tuple(c.name for c in CANDIDATES)
    interval_method: str = G14_FSU
    confidence: float = 0.90
    mds_kwh: float | None = None
    """Minimum detectable saving on this meter and window, from baseline data (a power check)."""
    rules: str = PLAN_RULES

    @property
    def calibration_key(self) -> str:
        """The placebo window this plan is calibrated on: its window laid on its reporting days."""
        return calibration_key(self.window, self.reporting)

    @property
    def weather_pair(self) -> str:
        """The weather years of the fix itself, as a placebo unit names them: ``fit-predict``."""
        return f"{self.baseline[0].year}-{self.reporting[0].year}"

    @property
    def calibration(self) -> str:
        return (
            f"{self.twin} {self.role} placebo units, {self.calibration_key}, its own weather years left out"
        )

    @property
    def features(self) -> tuple[str, ...]:
        named = {c.name: c for c in (*SENSITIVITY, *HOTEL_CANDIDATES, *CANDIDATES)}
        return tuple(dict.fromkeys(f for name in self.candidates for f in named[name].features))

    @property
    def model(self) -> str:
        return "lowest baseline CV(RMSE) (n - p) of: " + "; ".join(self.candidates)

    def as_json(self) -> str:
        """The plan as canonical JSON (sorted keys, ISO dates): what is frozen and digested."""
        data = asdict(self)
        data["baseline"] = [d.isoformat() for d in self.baseline]
        data["reporting"] = [d.isoformat() for d in self.reporting]
        data["window"] = [[h.day_type, h.start_min, h.end_min] for h in self.window.hours]
        data["mds_kwh"] = None if self.mds_kwh is None else round(self.mds_kwh, 1)
        return json.dumps(data, sort_keys=True, separators=(",", ":"))

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.as_json().encode()).hexdigest()[:16]

    @classmethod
    def from_json(cls, text: str) -> MVPlan:
        data: dict[str, Any] = json.loads(text)
        data["baseline"] = tuple(_date(d) for d in data["baseline"])
        data["reporting"] = tuple(_date(d) for d in data["reporting"])
        data["window"] = Window(tuple(Hours(str(t), int(a), int(b)) for t, a, b in data["window"]))
        data["candidates"] = tuple(data["candidates"])
        return cls(**data)


_KIND_SUFFIXES = {"-M-CHW": MeterKind.CHILLED_WATER, "-M-ELEC": MeterKind.ELECTRICITY}


def meter_kind_for(meter: str, declared: object = None) -> str:
    """The plan's meter kind: as declared in the scenario, else by the campus naming convention.

    The twin names meters ``<building>-M-CHW`` and ``<building>-M-ELEC``; any other id with no
    declared kind is left unknown (empty) rather than guessed.
    """
    if declared:
        return str(MeterKind(str(declared)))
    return next((str(kind) for suffix, kind in _KIND_SUFFIXES.items() if meter.endswith(suffix)), "")


def plan_from_scenario(path: Path, intervention: str) -> MVPlan:
    """The scenario's own plan for one intervention: its named meter, every hour, Guideline 14 interval.

    This is the plan the campus measured on before plans were frozen in the graph; the graph's
    plan (:func:`derive_plan`) replaces it wherever a store holds the intervention.
    """
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    for item in raw.get("interventions", []):
        if item.get("id") == intervention:
            mv = item["mv"]
            return MVPlan(
                intervention=intervention,
                title=str(item.get("title", intervention)),
                building=str(item.get("building", "")),
                meter=str(mv["meter"]),
                temperature=f"{raw['weather_station']['id']}.OAT",
                humidity=f"{raw['weather_station']['id']}.OA_RH",
                baseline=(_date(mv["baseline"][0]), _date(mv["baseline"][1])),
                reporting=(_date(mv["reporting"][0]), _date(mv["reporting"][1])),
                meter_kind=meter_kind_for(str(mv["meter"]), mv.get("meter_kind")),
            )
    msg = f"{path}: no intervention {intervention!r}"
    raise LookupError(msg)


# --- Deriving the plan from the graph -----------------------------------------------------------


class PlanError(ValueError):
    """The graph does not hold what a plan needs (a period, a meter, a schedule)."""


class PlanChangedError(Exception):
    """A frozen plan would change; record a new plan version instead of editing the old one."""


_WORK_ORDER = (
    f"MATCH (i:{Label.INTERVENTION} {{id: $id}}) "
    "RETURN i.title AS title, i.building AS building, i.start AS start, "
    "i.param_schedule AS schedule, i.param_replaces AS replaces, "
    "i.mv_baseline_start AS baseline_start, i.mv_baseline_end AS baseline_end, "
    "i.mv_reporting_start AS reporting_start, i.mv_reporting_end AS reporting_end"
)
_TOUCHED = (
    f"MATCH (i:{Label.INTERVENTION} {{id: $id}})-[:{Rel.APPLIED_TO}]->(x) "
    f"OPTIONAL MATCH (x)<-[:{Rel.HAS_ROOM}]-(room_zone:{Label.ZONE}) "
    "WITH x, coalesce(room_zone, x) AS z "
    f"OPTIONAL MATCH (z)<-[:{Rel.SERVES}]-(:{Label.VAV})<-[:{Rel.FEEDS}]-(by_zone:{Label.AHU}) "
    f"OPTIONAL MATCH (x)<-[:{Rel.FEEDS}]-(by_box:{Label.AHU}) "
    f"OPTIONAL MATCH (x)<-[:{Rel.FOLLOWS_SCHEDULE}]-(by_schedule:{Label.AHU}) "
    "WITH x, collect(DISTINCT by_zone.id) + collect(DISTINCT by_box.id) "
    "+ collect(DISTINCT by_schedule.id) AS fed "
    f"RETURN x.id AS entity, CASE WHEN x:{Label.AHU} THEN [x.id] ELSE fed END AS units "
    "ORDER BY entity LIMIT 1000"
)
_UNIT_METERS = (
    f"MATCH (m:{Label.METER} {{kind: $kind}})-[:{Rel.METERS}]->(a:{Label.AHU}) WHERE a.id IN $units "
    f"OPTIONAL MATCH (e:{Label.ETS})-[:{Rel.CHW_SUPPLIES}]->(a) "
    f"OPTIONAL MATCH (e)-[:{Rel.SERVES_BUILDING}]->(b:{Label.BUILDING}) "
    "RETURN a.id AS unit, m.id AS meter, b.id AS building ORDER BY unit, meter LIMIT 1000"
)
_BUILDING_METER = (
    f"MATCH (m:{Label.METER} {{kind: $kind}})-[:{Rel.METERS}]->(:{Label.BUILDING} {{id: $building}}) "
    "RETURN m.id AS meter ORDER BY meter LIMIT 2"
)
_SCHEDULES = (
    f"MATCH (a:{Label.AHU})-[r:{Rel.FOLLOWS_SCHEDULE}]->(s:{Label.OPERATING_SCHEDULE}) WHERE a.id IN $units "
    "RETURN a.id AS unit, properties(r) AS valid, s.name AS name, properties(s) AS props "
    "ORDER BY unit, name LIMIT 1000"
)
_STATION = (
    f"MATCH (:{Label.BUILDING} {{id: $building}})-[:{Rel.LOCATED_AT}]->()-[:{Rel.NEAREST_STATION}]->"
    f"(w:{Label.WEATHER_STATION}) RETURN w.id AS station LIMIT 1"
)


def _rows(db: relate.Connection, statement: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute(statement, params).fetchall()]


def _hours(props: Mapping[str, Any], day_type: str) -> tuple[Hours, ...]:
    starts = props.get(f"{day_type}_start_min") or []
    ends = props.get(f"{day_type}_end_min") or []
    return tuple(Hours(day_type, int(a), int(b)) for a, b in zip(starts, ends, strict=True))


def _differs(new: Mapping[str, Any], old: Mapping[str, Any], day_type: str) -> bool:
    keys = {k for k in (*new, *old) if k.startswith(f"{day_type}_")}
    return any(new.get(k) != old.get(k) for k in keys)


def _in_force(rows: Sequence[Mapping[str, Any]], day: dt.date) -> list[Mapping[str, Any]]:
    """Schedules followed on ``day``: ``FOLLOWS_SCHEDULE`` carries ``from`` and ``until`` dates."""
    return [
        r
        for r in rows
        if (r["valid"].get("from") is None or _date(r["valid"]["from"]) <= day)
        and (r["valid"].get("until") is None or _date(r["valid"]["until"]) >= day)
    ]


def _window(
    schedules: Sequence[Mapping[str, Any]], start: dt.date, new: str | None, replaces: str | None
) -> Window:
    """A schedule change acts where its new version differs from the old; else while the unit runs."""
    by_name = {str(r["name"]): dict(r["props"]) for r in schedules}
    if new and replaces and new in by_name and replaces in by_name:
        after, before = by_name[new], by_name[replaces]
        spans = [h for t in DAY_TYPES if _differs(after, before, t) for h in _hours(after, t)]
        return Window(tuple(sorted(set(spans))))
    running = _in_force(schedules, start)
    if not running:
        return Window()
    names = {str(r["name"]) for r in running}
    if len(names) > 1:
        msg = f"the units follow different schedules on {start}: {sorted(names)}"
        raise PlanError(msg)
    props = dict(running[0]["props"])
    return Window(tuple(sorted({h for t in DAY_TYPES for h in _hours(props, t)})))


def derive_plan(db: relate.Connection, intervention: str, *, twin: str = "campus") -> MVPlan:
    """The plan :data:`PLAN_RULES` gives ``intervention`` from the graph (see the module docstring).

    Reads the work order's periods, what it is applied to, the meters on those units and their
    building, and the units' operating schedules. Raises :class:`PlanError` when a period, a
    chilled-water meter or the weather station is missing. ``twin`` names the placebo twin
    whose units calibrate the interval, and so the candidates the plan declares.
    """
    if twin not in TWIN_CANDIDATES:
        msg = f"no placebo twin {twin!r}; known: {sorted(TWIN_CANDIDATES)}"
        raise PlanError(msg)
    order = _rows(db, _WORK_ORDER, id=intervention)
    if not order:
        msg = f"no intervention {intervention!r} in the store"
        raise LookupError(msg)
    work = order[0]
    periods = [work[k] for k in ("baseline_start", "baseline_end", "reporting_start", "reporting_end")]
    if any(p is None for p in periods):
        msg = f"{intervention}: the work order has no baseline or reporting period"
        raise PlanError(msg)
    kind = str(MeterKind.CHILLED_WATER)
    touched = _rows(db, _TOUCHED, id=intervention)
    units = sorted({u for r in touched for u in r["units"]})
    whole_unit = bool(touched) and all(r["units"] for r in touched)
    unit_meters = _rows(db, _UNIT_METERS, kind=kind, units=units) if units else []
    building = str(work["building"] or next((r["building"] for r in unit_meters if r["building"]), ""))
    building_meters = _rows(db, _BUILDING_METER, kind=kind, building=building)
    if len(building_meters) != 1:
        msg = f"{intervention}: building {building!r} needs exactly one chilled-water meter"
        raise PlanError(msg)
    building_meter = str(building_meters[0]["meter"])
    unit_meter = [str(r["meter"]) for r in unit_meters] if whole_unit and len(units) == 1 else []
    station = _rows(db, _STATION, building=building)
    if not station:
        msg = f"{intervention}: building {building!r} has no nearest weather station"
        raise PlanError(msg)
    start = _date(work["start"] or periods[2])
    window = _window(
        _rows(db, _SCHEDULES, units=units) if units else [], start, work["schedule"], work["replaces"]
    )
    meter = unit_meter[0] if len(unit_meter) == 1 else building_meter
    return MVPlan(
        intervention=intervention,
        title=str(work["title"] or intervention),
        building=building,
        meter=meter,
        temperature=f"{station[0]['station']}.OAT",
        humidity=f"{station[0]['station']}.OA_RH",
        baseline=(_date(periods[0]), _date(periods[1])),
        reporting=(_date(periods[2]), _date(periods[3])),
        meter_kind=kind,
        window=window,
        option="B" if meter != building_meter else "C",
        role=UNIT if meter != building_meter else BUILDING,
        twin=twin,
        candidates=tuple(c.name for c in TWIN_CANDIDATES[twin]),
        building_meter=building_meter if meter != building_meter else "",
        interval_method=PLACEBO_CONFORMAL,
    )


# --- Freezing it on the work order ---------------------------------------------------------------

_FROZEN = (
    f"MATCH (i:{Label.INTERVENTION} {{id: $id}}) "
    "RETURN i.mv_plan AS plan, i.mv_plan_version AS version, i.mv_plan_history AS history, "
    "toString(i.plan_frozen_at) AS frozen_at"
)
_FREEZE = (
    f"MATCH (i:{Label.INTERVENTION} {{id: $id}}) "
    f"OPTIONAL MATCH (i)-[old:{Rel.BOUNDED_BY}]->(:{Label.METER}) "
    "DELETE old "
    "WITH DISTINCT i "
    "SET i.plan_frozen_at = CASE WHEN $version = 1 THEN coalesce(i.plan_frozen_at, datetime($at)) "
    "ELSE datetime($at) END, "
    "i.mv_plan = $plan, i.mv_plan_digest = $digest, i.mv_plan_version = $version, "
    "i.mv_plan_history = $history, i.mv_plan_rules = $rules, i.mv_option = $option, i.acts_on = $acts_on, "
    "i.mv_window = $window, i.mv_model = $model, i.mv_features = $features, "
    "i.mv_interval_method = $method, i.mv_calibration = $calibration, i.mds_kwh = $mds "
    "WITH i "
    f"OPTIONAL MATCH (m:{Label.METER} {{id: $meter}}) "
    f"FOREACH (x IN CASE WHEN m IS NULL THEN [] ELSE [m] END | MERGE (i)-[:{Rel.BOUNDED_BY}]->(x)) "
    "RETURN i.mv_plan_version AS version, toString(i.plan_frozen_at) AS frozen_at"
)


@dataclass(frozen=True, slots=True)
class FrozenPlan:
    """A plan as the work order holds it: the plan, its version, and when it was frozen."""

    plan: MVPlan
    version: int
    frozen_at: str
    history: tuple[str, ...] = ()
    """Digests of the earlier versions, oldest first."""


def frozen_plan(db: relate.Connection, intervention: str) -> FrozenPlan | None:
    """The plan frozen on ``intervention``, or None when none is."""
    rows = _rows(db, _FROZEN, id=intervention)
    if not rows or rows[0]["plan"] is None:
        return None
    row = rows[0]
    return FrozenPlan(
        MVPlan.from_json(str(row["plan"])),
        int(row["version"]),
        str(row["frozen_at"]),
        tuple(str(d) for d in row["history"] or ()),
    )


def freeze_plan(
    db: relate.Connection, plan: MVPlan, *, at: dt.datetime, new_version: bool = False
) -> FrozenPlan:
    """Freeze ``plan`` on its work order and return what the work order holds.

    The first freeze keeps an approval's ``plan_frozen_at`` (or sets ``at``). Freezing the same
    plan again changes nothing. A different plan raises :class:`PlanChangedError`, unless
    ``new_version``: then it is recorded as the next version, frozen at ``at``, and the old
    version's digest is kept in ``mv_plan_history``.
    """
    if at.tzinfo is None:
        msg = "freeze time must carry its offset"
        raise ValueError(msg)
    current = frozen_plan(db, plan.intervention)
    if current is not None and current.plan.digest == plan.digest:
        return current
    if current is not None and not new_version:
        msg = (
            f"{plan.intervention}: plan {current.plan.digest} (version {current.version}) was frozen at "
            f"{current.frozen_at}; {plan.digest} differs. Record it as a new version or keep the frozen plan."
        )
        raise PlanChangedError(msg)
    version = 1 if current is None else current.version + 1
    history = [] if current is None else [*current.history, current.plan.digest]
    rows = _rows(
        db,
        _FREEZE,
        id=plan.intervention,
        at=at.isoformat(),
        plan=plan.as_json(),
        digest=plan.digest,
        version=version,
        history=history,
        rules=plan.rules,
        option=plan.option,
        acts_on=list(plan.window.day_types),
        window=plan.window.key,
        model=plan.model,
        features=list(plan.features),
        method=plan.interval_method,
        calibration=plan.calibration,
        mds=None if plan.mds_kwh is None else round(plan.mds_kwh, 1),
        meter=plan.meter,
    )
    if not rows:
        msg = f"no intervention {plan.intervention!r} in the store"
        raise LookupError(msg)
    return FrozenPlan(plan, int(rows[0]["version"]), str(rows[0]["frozen_at"]), tuple(history))
