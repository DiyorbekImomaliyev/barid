"""The campus scenario file: typed, validated access to ``scenarios/doha_campus.yaml``.

The YAML is the single source of truth for the Doha campus: topology, schedules, the
academic calendar and the planted ground truth. Parsing it into frozen Pydantic models
catches a typo in an id or a time window when the file is loaded, not halfway through a
two-year simulation, and gives every other stage the same ids to test against.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from functools import cached_property
from importlib import resources
from pathlib import Path
from typing import Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from barid.features.calendar import DayType

__all__ = [
    "DEFAULT_SCENARIO",
    "AhuSpec",
    "BuildingSpec",
    "CampusScenario",
    "EidName",
    "FloorSpec",
    "Intervention",
    "InterventionKind",
    "RoomSpec",
    "RoomUse",
    "Scenario",
    "Window",
    "ZoneSpec",
    "load_scenario",
    "minutes",
]

DEFAULT_SCENARIO = "doha_campus.yaml"

RoomUse = Literal[
    "auditorium",
    "classroom",
    "laboratory",
    "computer_lab",
    "lobby",
    "office",
    "open_office",
    "conference_room",
    "library",
    "study_room",
    "archive",
    "server_room",
]
EidName = Literal["eid_al_fitr", "eid_al_adha"]
Window = tuple[int, int]
"""A daily window in minutes after local midnight, ``[start, end)``; ``end`` may be 1440."""


def minutes(clock: str) -> int:
    """``"HH:MM"`` to minutes after midnight; ``"24:00"`` is 1440."""
    hours, mins = clock.split(":")
    value = int(hours) * 60 + int(mins)
    if not 0 <= value <= 1440 or not 0 <= int(mins) < 60:
        msg = f"invalid clock time {clock!r}"
        raise ValueError(msg)
    return value


def _windows(raw: list[list[str]]) -> tuple[Window, ...]:
    out: list[Window] = []
    for pair in raw:
        if len(pair) != 2:
            msg = f"a window needs [start, end], got {pair!r}"
            raise ValueError(msg)
        start, end = minutes(pair[0]), minutes(pair[1])
        if end <= start:
            msg = f"window {pair!r} ends before it starts"
            raise ValueError(msg)
        out.append((start, end))
    return tuple(out)


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Schedule(_Model):
    """BMS occupied windows by day type; a missing day type means the unit is off."""

    term: tuple[Window, ...] = ()
    break_: tuple[Window, ...] = Field(default=(), alias="break")
    ramadan: tuple[Window, ...] = ()
    saturday: tuple[Window, ...] = ()
    closed: tuple[Window, ...] = ()
    setback: tuple[DayType, ...] = ()
    """Day types on which, within the windows, a zone nobody occupies that day is held at the
    unoccupied setpoint rather than the occupied one (a setback, not an hours change)."""

    @field_validator("term", "break_", "ramadan", "saturday", "closed", mode="before")
    @classmethod
    def _parse(cls, value: list[list[str]]) -> tuple[Window, ...]:
        return _windows(value)

    def windows(self, day_type: DayType) -> tuple[Window, ...]:
        return self.break_ if day_type == "break" else getattr(self, day_type)

    @model_validator(mode="after")
    def _setback_has_hours(self) -> Schedule:
        idle = [t for t in self.setback if not self.windows(t)]
        if idle:
            msg = f"a setback needs hours to apply in; none on {', '.join(idle)}"
            raise ValueError(msg)
        return self


class RoomSpec(_Model):
    id: str
    name: str
    use: RoomUse
    area_m2: float = Field(gt=0)
    capacity: int = Field(ge=0)
    timetabled: bool = False


class ZoneSpec(_Model):
    id: str
    served_by: str
    """An AHU id (the zone gets a VAV box fed by that AHU) or ``"FCU"`` (its own fan-coil unit)."""
    schedule: str | None = None
    """Schedule name for FCU zones; AHU zones follow their AHU's schedule."""
    rooms: tuple[RoomSpec, ...]

    @property
    def area_m2(self) -> float:
        return sum(room.area_m2 for room in self.rooms)

    @property
    def capacity(self) -> int:
        return sum(room.capacity for room in self.rooms)

    @property
    def is_fcu(self) -> bool:
        return self.served_by == "FCU"

    @property
    def terminal_id(self) -> str:
        """Id of the VAV box or FCU that serves this zone."""
        return f"{self.id}-{'FCU' if self.is_fcu else 'VAV'}"


class FloorSpec(_Model):
    id: str
    level: int
    zones: tuple[ZoneSpec, ...]


class AhuSpec(_Model):
    id: str
    name: str
    schedule: str
    outdoor_air: Literal["mixed", "full"]


class Envelope(_Model):
    ua_w_per_m2k: float = Field(gt=0)
    """Envelope conductance plus infiltration per m2 of net floor area, W/(m2 K)."""
    solar_aperture: float = Field(gt=0)
    """Effective solar aperture per m2 of floor (glazing ratio x SHGC x shading), m2/m2."""
    capacitance_kj_per_m2k: float = Field(gt=0)
    """Effective internal heat capacity per m2 of floor, kJ/(m2 K); ISO 13790:2008 Table 12 classes
    are 165 (medium), 260 (heavy) and 370 (very heavy)."""


class EtsSpec(_Model):
    id: str
    contracted_tr: float = Field(gt=0)


class BuildingSpec(_Model):
    id: str
    code: str
    name: str
    use_type: str
    lat: float
    lon: float
    year_built: int
    envelope: Envelope
    ets: EtsSpec
    ahus: tuple[AhuSpec, ...]
    floors: tuple[FloorSpec, ...]

    def zones(self) -> Iterator[tuple[FloorSpec, ZoneSpec]]:
        for floor in self.floors:
            for zone in floor.zones:
                yield floor, zone

    @property
    def net_area_m2(self) -> float:
        return sum(zone.area_m2 for _, zone in self.zones())

    @property
    def top_level(self) -> int:
        return max(floor.level for floor in self.floors)


class Storage(_Model):
    id: str
    capacity_kwh_th: float = Field(gt=0)
    discharge_hours: tuple[int, int]
    charge_hours: tuple[int, int]
    max_rate_kw_th: float = Field(gt=0)

    @field_validator("discharge_hours", "charge_hours", mode="before")
    @classmethod
    def _hours(cls, value: list[str]) -> tuple[int, int]:
        start, end = (minutes(v) // 60 for v in value)
        return start, end


class Plant(_Model):
    id: str
    name: str
    lat: float
    lon: float
    capacity_tr: float = Field(gt=0)
    storage: Storage


class Place(_Model):
    id: str
    name: str
    lat: float
    lon: float
    tz: str = "Asia/Qatar"


class Term(_Model):
    id: str
    name: str
    start: dt.date
    end: dt.date
    kind: Literal["regular", "summer"]


class Pattern(_Model):
    days: tuple[int, ...]
    """ISO weekdays (Monday 1 ... Sunday 7), as returned by Cypher's ``date.dayOfWeek``."""
    slots: tuple[int, ...]
    minutes: int = Field(gt=0)
    weekly: bool = False
    """True: a course meets once a week, on one of ``days``; False: on every day listed."""

    @field_validator("slots", mode="before")
    @classmethod
    def _slots(cls, value: list[str]) -> tuple[int, ...]:
        return tuple(minutes(v) for v in value)


class RamadanPattern(_Model):
    first: int
    step_minutes: int = Field(gt=0)
    minutes: int = Field(gt=0)

    @field_validator("first", mode="before")
    @classmethod
    def _first(cls, value: str) -> int:
        return minutes(value)


class TimetableSpec(_Model):
    patterns: dict[str, Pattern]
    ramadan: dict[str, RamadanPattern]
    utilisation: dict[str, float]
    summer_share: float = Field(ge=0, le=1)
    attendance: tuple[float, float]

    @model_validator(mode="after")
    def _ramadan_for_every_pattern(self) -> TimetableSpec:
        missing = set(self.patterns) - set(self.ramadan)
        if missing:
            msg = f"timetable.ramadan has no entry for patterns {sorted(missing)}"
            raise ValueError(msg)
        return self


class Setpoints(_Model):
    occupied_c: float
    unoccupied_c: float


class Scenario(_Model):
    """One planted fault: what, where (entity ids) and when (inclusive dates)."""

    id: str
    kind: str
    title: str
    description: str
    building: str
    entities: dict[str, tuple[str, ...]]
    start: dt.date
    end: dt.date
    params: dict[str, float | str | list[int] | list[str] | list[list[str]]]
    evidence: str

    def active(self, day: dt.date) -> bool:
        return self.start <= day <= self.end

    def number(self, name: str) -> float:
        value = self.params[name]
        if isinstance(value, int | float):
            return float(value)
        msg = f"{self.id}: parameter {name!r} must be a number"
        raise TypeError(msg)

    def integers(self, name: str) -> tuple[int, ...]:
        value = self.params[name]
        if isinstance(value, list) and all(isinstance(v, int) for v in value):
            return tuple(int(v) for v in value)  # pyright: ignore[reportArgumentType]
        msg = f"{self.id}: parameter {name!r} must be a list of integers"
        raise TypeError(msg)

    def windows(self, name: str) -> tuple[Window, ...]:
        """A clock window ``["HH:MM", "HH:MM"]`` or a list of them, in minutes."""
        value = self.params[name]
        if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
            return _windows([[str(v) for v in value]])
        if isinstance(value, list) and all(isinstance(v, list) for v in value):
            return _windows([[str(x) for x in v] for v in value])  # pyright: ignore[reportGeneralTypeIssues]
        msg = f"{self.id}: parameter {name!r} must be a clock window or a list of windows"
        raise TypeError(msg)


InterventionKind = Literal["zone_standby", "schedule_change"]


class Intervention(_Model):
    """A fix applied on ``date``; M&V compares the baseline and reporting windows.

    ``zone_standby`` raises the setpoint of ``entities.zones`` (and may close their outdoor air)
    whenever they run. ``schedule_change`` moves the units in ``entities.equipment`` onto the
    operating schedule ``params.schedule``, so it changes when their zones run at all.
    """

    id: str
    kind: InterventionKind
    fixes: str | None = None
    """The planted scenario it repairs, if any; a fix for a design weakness repairs none."""
    title: str
    action: str
    building: str
    date: dt.date
    entities: dict[str, tuple[str, ...]]
    params: dict[str, float | bool | str]
    mv: dict[str, tuple[dt.date, dt.date] | str]

    def text(self, name: str) -> str:
        value = self.params[name]
        if isinstance(value, str):
            return value
        msg = f"{self.id}: parameter {name!r} must be a string"
        raise TypeError(msg)

    @property
    def reporting(self) -> tuple[dt.date, dt.date]:
        """The M&V reporting window: the period the saving is counted over."""
        window = self.mv["reporting"]
        if isinstance(window, str):
            msg = f"{self.id}: mv.reporting must be [start, end]"
            raise TypeError(msg)
        return window


class CampusScenario(_Model):
    """The whole campus definition."""

    id: str
    version: int
    seed: int
    period: dict[Literal["start", "end"], dt.date]
    design_period: dict[Literal["start", "end"], dt.date]
    """The period equipment is sized over and whose random draws come from ``seed`` alone.

    Days after it draw from their own ``(seed, year)`` streams, so extending ``period`` adds
    days without changing a single value of the design period.
    """
    site: Place
    weather_station: Place
    plant: Plant
    schedules: dict[str, Schedule]
    setpoints: Setpoints
    academic_terms: tuple[Term, ...]
    eid_closure_offsets: dict[EidName, tuple[int, int]]
    timetable: TimetableSpec
    buildings: tuple[BuildingSpec, ...]
    scenarios: tuple[Scenario, ...]
    interventions: tuple[Intervention, ...]

    @property
    def start(self) -> dt.date:
        return self.period["start"]

    @property
    def end(self) -> dt.date:
        return self.period["end"]

    @property
    def design_end(self) -> dt.date:
        return self.design_period["end"]

    def until(self, horizon: dt.date) -> CampusScenario:
        """The campus as known on ``horizon``: the period ends there, and later terms,
        planted faults and interventions are not yet part of it."""
        if not self.start <= horizon <= self.end:
            msg = f"horizon {horizon} is outside the scenario period {self.start} .. {self.end}"
            raise ValueError(msg)
        return self.model_copy(
            update={
                "period": {"start": self.start, "end": horizon},
                "design_period": {"start": self.start, "end": min(self.design_end, horizon)},
                "academic_terms": tuple(t for t in self.academic_terms if t.start <= horizon),
                "scenarios": tuple(s for s in self.scenarios if s.start <= horizon),
                "interventions": tuple(i for i in self.interventions if i.date <= horizon),
            }
        )

    @cached_property
    def entity_ids(self) -> frozenset[str]:
        """Every id the topology defines (equipment, spaces, points and meters)."""
        ids: set[str] = {self.site.id, self.weather_station.id, self.plant.id, self.plant.storage.id}
        ids |= {f"{self.plant.id}-M-CHW", f"{self.plant.id}-M-ELEC"}
        for building in self.buildings:
            ids |= {building.id, building.ets.id, f"{building.code}-M-CHW", f"{building.code}-M-ELEC"}
            ids |= {f"{building.ets.id}.{p}" for p in ("CHWS_T", "CHWR_T", "CHW_FLOW")}
            for ahu in building.ahus:
                ids |= {ahu.id, f"{ahu.id}-M-CHW"}
                ids |= {f"{ahu.id}.{p}" for p in ("SAT", "SAT_SP", "CHW_VLV", "FAN_STATUS")}
            for floor, zone in building.zones():
                ids |= {floor.id, zone.id, zone.terminal_id, f"{zone.id}.ZN_T", f"{zone.id}.ZN_SP"}
                ids |= {room.id for room in zone.rooms}
        return frozenset(ids)

    def building(self, building_id: str) -> BuildingSpec:
        for building in self.buildings:
            if building.id == building_id:
                return building
        msg = f"unknown building {building_id!r}"
        raise KeyError(msg)

    def scenario(self, scenario_id: str) -> Scenario:
        for scenario in self.scenarios:
            if scenario.id == scenario_id:
                return scenario
        msg = f"unknown scenario {scenario_id!r}"
        raise KeyError(msg)

    def _schedule_change_problems(self, item: Intervention) -> list[str]:
        """A schedule change names known schedules, says truly what it changes (``change``:
        hours, setpoint or both) and lists exactly the zones its units serve."""
        problems: list[str] = []
        new, old = (
            self.schedules.get(str(item.params.get("schedule"))),
            self.schedules.get(str(item.params.get("replaces"))),
        )
        if new is None or old is None:
            problems.append(f"{item.id}: schedule and replaces must both name known schedules")
        else:
            hours = any(new.windows(t) != old.windows(t) for t in get_args(DayType))
            setpoint = new.setback != old.setback
            change = {(True, False): "hours", (False, True): "setpoint", (True, True): "hours_and_setpoint"}
            expected = change.get((hours, setpoint))
            if item.params.get("change") != expected:
                problems.append(f"{item.id}: change must be {expected!r} for these schedules")
        units = item.entities.get("equipment", ())
        if set(item.entities.get("zones", ())) != _served_zones(self, units):
            problems.append(f"{item.id}: entities.zones must be exactly the zones {list(units)} serve")
        return problems

    def _topology_problems(self) -> list[str]:
        problems: list[str] = []
        for building in self.buildings:
            ahus = {ahu.id for ahu in building.ahus}
            for ahu in building.ahus:
                if ahu.schedule not in self.schedules:
                    problems.append(f"{ahu.id}: unknown schedule {ahu.schedule!r}")
            for _, zone in building.zones():
                if zone.is_fcu and zone.schedule not in self.schedules:
                    problems.append(f"{zone.id}: FCU zones need a known schedule")
                if not zone.is_fcu and zone.served_by not in ahus:
                    problems.append(f"{zone.id}: served by unknown AHU {zone.served_by!r}")
        return problems

    @model_validator(mode="after")
    def _references_resolve(self) -> CampusScenario:
        problems = self._topology_problems()
        if self.design_period["start"] != self.start or not self.start <= self.design_end <= self.end:
            problems.append("design_period must start with the period and end inside it")
        for item in self.interventions:
            if item.fixes is not None and item.fixes not in {s.id for s in self.scenarios}:
                problems.append(f"{item.id}: fixes unknown scenario {item.fixes!r}")
            if item.kind == "schedule_change":
                problems += self._schedule_change_problems(item)
        known = self.entity_ids
        for item in (*self.scenarios, *self.interventions):
            if item.building not in {b.id for b in self.buildings}:
                problems.append(f"{item.id}: unknown building {item.building!r}")
            problems += [
                f"{item.id}: unknown {role} id {entity!r}"
                for role, entities in item.entities.items()
                for entity in entities
                if entity not in known
            ]
        if problems:
            raise ValueError("; ".join(problems))
        return self


def _served_zones(campus: CampusScenario, units: tuple[str, ...]) -> set[str]:
    return {zone.id for b in campus.buildings for _, zone in b.zones() if zone.served_by in units}


def load_scenario(path: str | Path | None = None) -> CampusScenario:
    """Load and validate a campus scenario (the packaged Doha campus by default)."""
    if path is None:
        text = (
            resources.files(__package__).joinpath("scenarios", DEFAULT_SCENARIO).read_text(encoding="utf-8")
        )
    else:
        text = Path(path).read_text(encoding="utf-8")
    return CampusScenario.model_validate(yaml.safe_load(text))
