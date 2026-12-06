"""The hotel scenario file: typed, validated access to ``scenarios/doha_hotel.yaml``.

As for the campus, the YAML is the single source of truth: topology, the guest-room control,
the occupancy and booking inputs and the planted ground truth. The guest tower is written as
a template (levels times room stacks), and :attr:`HotelScenario.guest_rooms` expands it into
the 300 rooms, each with the stable ids every other stage uses.

The guest-room control limits of ASHRAE 90.1-2019 addendum bk (section 6.4.3.3.5) are
enforced when the file is read: a scenario that sets a rented room back by less than 4 degF,
or later than 20 minutes, does not load.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from functools import cached_property
from importlib import resources
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from barid.twin.scenario import EtsSpec, Place, Scenario, Window, minutes
from barid.twin.simulate import ahu_meter_id

__all__ = [
    "DEFAULT_HOTEL_SCENARIO",
    "FOUR_DEGF_K",
    "GUEST_FAULTS",
    "HOTEL_FAULT_KINDS",
    "GuestRoomSpec",
    "HotelAhu",
    "HotelFixKind",
    "HotelIntervention",
    "HotelScenario",
    "HotelUse",
    "MauSpec",
    "PodiumZone",
    "load_hotel_scenario",
]

DEFAULT_HOTEL_SCENARIO = "doha_hotel.yaml"
FOUR_DEGF_K = 4.0 * 5.0 / 9.0
"""The 90.1 rented-unoccupied rise, 4 degF, in kelvin (2.22 K)."""
EIGHTY_DEGF_C = (80.0 - 32.0) * 5.0 / 9.0
"""The 90.1 unrented cooling set point, 80 degF, in degC (26.67 degC)."""

HotelUse = Literal[
    "guest_room",
    "corridor",
    "lobby",
    "restaurant",
    "kitchen",
    "office",
    "ballroom",
    "prefunction",
    "meeting_room",
    "pool_hall",
    "laundry",
]
Season = Literal["winter", "shoulder", "summer", "ramadan"]

HOTEL_FAULT_KINDS = frozenset(
    {
        "pms_link_down",
        "rented_setback_delay",
        "ballroom_schedule_override",
        "stuck_heating_valve",
        "night_air_reduction_lost",
        "low_delta_t",
        "dehumidify_disabled",
        "door_interlock_failed",
    }
)
GUEST_FAULTS = frozenset(
    {"pms_link_down", "rented_setback_delay", "dehumidify_disabled", "door_interlock_failed"}
)
"""Fault kinds that act on guest rooms: their evidence is in the room trends, so they must fall
inside the GRMS trend window."""
HotelFixKind = Literal["pool_cover"]


def _windows(raw: list[list[str]]) -> tuple[Window, ...]:
    out: list[Window] = []
    for pair in raw:
        if len(pair) != 2 or minutes(pair[1]) <= minutes(pair[0]):
            msg = f"a window is [start, end] with end after start, got {pair!r}"
            raise ValueError(msg)
        out.append((minutes(pair[0]), minutes(pair[1])))
    return tuple(out)


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class HotelEnvelope(_Model):
    ua_w_per_m2k: float = Field(gt=0)
    """Envelope conductance plus infiltration per m2 of zone floor, W/(m2 K)."""
    solar_aperture: float = Field(ge=0)
    """Effective solar aperture per m2 of floor (glazing x SHGC x shading); 0 for interior zones."""
    capacitance_kj_per_m2k: float = Field(gt=0)


class Services(_Model):
    base_electricity_w_m2: float = Field(ge=0)
    back_of_house_cooling_w_m2: float = Field(ge=0)
    dhw_kwh_th_per_room_night: float = Field(ge=0)
    heat_pump_cop: float = Field(gt=0)


class HotelAhu(_Model):
    id: str
    name: str
    outdoor_air: Literal["mixed", "full"]
    operation: Literal["always", "hours", "events"]
    """``always`` (24/7), ``hours`` (daily windows on ``days``) or ``events`` (function bookings)."""
    hours: tuple[Window, ...] = ()
    days: tuple[int, ...] = (1, 2, 3, 4, 5, 6, 7)
    heating_kw: float = Field(default=0.0, ge=0)
    """Hot-water coil capacity; 0 when the unit has none."""
    reheat_by_design: bool = False
    """The unit heats and cools at once by design (pool dehumidification); rule H4 skips it."""
    pool_evaporation_kg_h: float = Field(default=0.0, ge=0)

    @field_validator("hours", mode="before")
    @classmethod
    def _parse(cls, value: list[list[str]]) -> tuple[Window, ...]:
        return _windows(value)

    @model_validator(mode="after")
    def _hours_when_scheduled(self) -> HotelAhu:
        if (self.operation == "hours") != bool(self.hours):
            msg = f"{self.id}: hours are given exactly when operation is 'hours'"
            raise ValueError(msg)
        return self


class MauSpec(_Model):
    id: str
    name: str
    serves_role: Literal["corridor", "kitchen"]
    design_flow_m3_s: float = Field(gt=0)
    supply_c: float = Field(default=14.0, ge=10.0, le=26.0)
    """Off-coil temperature: 14 degC dries the guest tower's air; a kitchen unit only tempers its air."""
    hours: tuple[Window, ...] = ((0, 1440),)
    night: Window | None = None
    """A reduced-flow window inside ``hours`` (the corridor unit's night setback)."""
    night_fraction: float = Field(default=1.0, gt=0, le=1)

    @field_validator("hours", mode="before")
    @classmethod
    def _parse(cls, value: list[list[str]]) -> tuple[Window, ...]:
        return _windows(value)

    @field_validator("night", mode="before")
    @classmethod
    def _night(cls, value: list[str] | None) -> Window | None:
        return None if value is None else _windows([value])[0]


class HotelRoom(_Model):
    id: str
    name: str
    use: HotelUse
    area_m2: float = Field(gt=0)
    capacity: int = Field(ge=0)


class PodiumZone(_Model):
    id: str
    served_by: str
    """An AHU id (the zone gets a VAV box fed by it) or ``"FCU"`` (its own fan-coil unit)."""
    hours: tuple[Window, ...] = ()
    """Daily operating windows of a fan-coil zone; AHU zones follow their AHU."""
    mau: str | None = None
    """The make-up air unit that also supplies the zone, if any."""
    rooms: tuple[HotelRoom, ...]

    @field_validator("hours", mode="before")
    @classmethod
    def _parse(cls, value: list[list[str]]) -> tuple[Window, ...]:
        return _windows(value)

    @property
    def is_fcu(self) -> bool:
        return self.served_by == "FCU"

    @property
    def terminal_id(self) -> str:
        return f"{self.id}-{'FCU' if self.is_fcu else 'VAV'}"

    @property
    def area_m2(self) -> float:
        return sum(room.area_m2 for room in self.rooms)

    @property
    def capacity(self) -> int:
        return sum(room.capacity for room in self.rooms)


class PodiumFloor(_Model):
    id: str
    level: int
    zones: tuple[PodiumZone, ...]


class Stack(_Model):
    stack: str
    room_type: Literal["standard", "suite"]
    area_m2: float = Field(gt=0)
    beds: int = Field(gt=0)
    balcony: bool = False
    solar_factor: float = Field(gt=0)
    """Facade orientation relative to the average guest room (west-facing rooms take more sun)."""


class Riser(_Model):
    id: str
    name: str
    stacks: tuple[str, ...]


class GuestTower(_Model):
    levels: tuple[int, int]
    corridor_m2: float = Field(gt=0)
    corridor_mau: str
    stacks: tuple[Stack, ...]
    risers: tuple[Riser, ...]

    @model_validator(mode="after")
    def _risers_cover_every_stack_once(self) -> GuestTower:
        named = [s for riser in self.risers for s in riser.stacks]
        if sorted(named) != sorted(s.stack for s in self.stacks):
            msg = "guest_tower.risers must name every stack exactly once"
            raise ValueError(msg)
        if self.levels[0] > self.levels[1]:
            msg = "guest_tower.levels must be [first, last]"
            raise ValueError(msg)
        return self


class HotelBuilding(_Model):
    id: str
    code: str
    name: str
    use_type: Literal["hotel"]
    keys: int = Field(gt=0)
    stars: int = Field(ge=1, le=5)
    gross_floor_area_m2: float = Field(gt=0)
    year_built: int
    lat: float
    lon: float
    check_in: int
    check_out: int
    envelopes: dict[Literal["guest", "podium", "core"], HotelEnvelope]
    ets: EtsSpec
    services: Services
    ahus: tuple[HotelAhu, ...]
    maus: tuple[MauSpec, ...]
    podium: tuple[PodiumFloor, ...]
    guest_tower: GuestTower

    @field_validator("check_in", "check_out", mode="before")
    @classmethod
    def _clock(cls, value: str) -> int:
        return minutes(value)

    def ahu(self, ahu_id: str) -> HotelAhu:
        return next(a for a in self.ahus if a.id == ahu_id)

    def podium_zones(self) -> list[tuple[PodiumFloor, PodiumZone]]:
        return [(floor, zone) for floor in self.podium for zone in floor.zones]

    @property
    def guest_levels(self) -> range:
        first, last = self.guest_tower.levels
        return range(first, last + 1)

    def floor_id(self, level: int) -> str:
        return f"{self.code}-L{level:02d}"

    def corridor_zone_id(self, level: int) -> str:
        return f"{self.floor_id(level)}-CORR"

    def unit_meter_id(self, unit: str) -> str:
        """The chilled-water meter on a riser, AHU or MAU branch (named as the campus's AHU meters)."""
        return ahu_meter_id(unit)

    @property
    def chw_meter_id(self) -> str:
        return f"{self.code}-M-CHW"

    @property
    def elec_meter_id(self) -> str:
        return f"{self.code}-M-ELEC"


class GuestSetpoint(_Model):
    mean: float
    sd: float = Field(ge=0)
    low: float
    high: float


class RentedUnoccupied(_Model):
    rise_k: float = Field(ge=FOUR_DEGF_K)
    """At least 4 degF (90.1-2019 bk); a smaller rise does not load."""
    after_min: int = Field(gt=0, le=20)


class Unrented(_Model):
    setpoint_c: float = Field(ge=round(EIGHTY_DEGF_C, 1))
    """80 degF (26.7 degC) or higher."""
    after_min: int = Field(gt=0, le=20)
    fallback_after_h: float = Field(gt=0, le=16)


class Humidity(_Model):
    cap_pct: float
    alarm_pct: float
    release_pct: float

    @model_validator(mode="after")
    def _ordered(self) -> Humidity:
        if not self.release_pct < self.cap_pct < self.alarm_pct:
            msg = "humidity limits must satisfy release < cap < alarm"
            raise ValueError(msg)
        return self


class GrmsSpec(_Model):
    networked: bool
    step_minutes: int = Field(gt=0)
    trend_from: dt.date
    default_comfort_c: float
    guest_setpoint_c: GuestSetpoint
    rented_unoccupied: RentedUnoccupied
    unrented: Unrented
    pre_arrival_min: int = Field(ge=0, le=60)
    """Exception 1 of 90.1-2019 bk: set points may return up to 60 minutes early."""
    humidity: Humidity
    door_interlock: bool

    @model_validator(mode="after")
    def _times_on_the_clock(self) -> GrmsSpec:
        step = self.step_minutes
        times = (
            self.rented_unoccupied.after_min,
            self.unrented.after_min,
            self.pre_arrival_min,
            round(self.unrented.fallback_after_h * 60),
        )
        if 1440 % step or any(t % step for t in times):
            msg = f"every GRMS time must be a whole number of {step}-minute steps"
            raise ValueError(msg)
        return self


class ShareWindow(_Model):
    start: int
    end: int
    share: float = Field(ge=0, le=1)


class DayOut(_Model):
    morning: float = Field(ge=0, le=1)
    ramadan_morning: float = Field(ge=0, le=1)
    evening: float = Field(ge=0, le=1)


class Balcony(_Model):
    winter: float = Field(ge=0, le=1)
    shoulder: float = Field(ge=0, le=1)
    summer: float = Field(ge=0, le=1)
    open_min: tuple[int, int]
    left_open: float = Field(ge=0, le=1)


class OutOfOrder(_Model):
    levels: tuple[int, int]
    start: dt.date
    end: dt.date
    reason: str


class OccupancySpec(_Model):
    monthly: tuple[float, ...]
    ramadan: float = Field(gt=0, lt=1)
    stay_nights: dict[int, float]
    arrival: tuple[ShareWindow, ...]
    departure: tuple[ShareWindow, ...]
    day_out: DayOut
    housekeeping_min: tuple[int, int]
    balcony: Balcony
    out_of_order: tuple[OutOfOrder, ...] = ()

    @field_validator("arrival", "departure", mode="before")
    @classmethod
    def _shares(cls, value: list[list[str | float]]) -> tuple[ShareWindow, ...]:
        return tuple(
            ShareWindow(start=minutes(str(s)), end=minutes(str(e)), share=float(p)) for s, e, p in value
        )

    @model_validator(mode="after")
    def _distributions(self) -> OccupancySpec:
        if len(self.monthly) != 12 or not all(0 < m < 1 for m in self.monthly):
            msg = "occupancy.monthly needs 12 shares between 0 and 1"
            raise ValueError(msg)
        for name, total in (
            ("stay_nights", sum(self.stay_nights.values())),
            ("arrival", sum(w.share for w in self.arrival)),
            ("departure", sum(w.share for w in self.departure)),
        ):
            if abs(total - 1.0) > 1e-9:
                msg = f"occupancy.{name} probabilities must add up to 1, not {total}"
                raise ValueError(msg)
        return self

    @property
    def mean_stay_nights(self) -> float:
        return sum(n * p for n, p in self.stay_nights.items())


class EventKind(_Model):
    kind: Literal["wedding", "conference", "banquet"]
    name: str
    days: tuple[int, ...]
    start: tuple[int, int]
    """Earliest and latest start, minutes after midnight."""
    hours: tuple[float, float]
    attendance: tuple[int, int]
    per_week: dict[Season, float]

    @field_validator("start", mode="before")
    @classmethod
    def _start(cls, value: list[str]) -> tuple[int, int]:
        return minutes(value[0]), minutes(value[1])


class FunctionSpace(_Model):
    room: str
    precool_min: int = Field(ge=0)
    after_min: int = Field(ge=0)
    kinds: tuple[EventKind, ...]


class DistrictPlant(_Model):
    id: str
    name: str
    lat: float
    lon: float
    electricity_kwh_per_tr_h: float = Field(gt=0)


class HotelIntervention(_Model):
    """A work order carried out on ``date``, which M&V measures over its baseline and reporting periods.

    ``pool_cover`` covers the pool in the clock windows ``params.hours``: the evaporation the pool
    hall unit removes (and half reheats) falls by ``params.evaporation_cut`` in those hours, from
    ``date`` on. The unit named in ``entities.equipment`` keeps its schedule and set point.
    """

    id: str
    kind: HotelFixKind
    fixes: str | None = None
    """The planted fault it repairs, if any; a measure on the design itself repairs none."""
    title: str
    action: str
    building: str
    date: dt.date
    entities: dict[str, tuple[str, ...]]
    params: dict[str, float | list[list[str]]]
    mv: dict[str, tuple[dt.date, dt.date] | str]

    def number(self, name: str) -> float:
        value = self.params[name]
        if isinstance(value, int | float):
            return float(value)
        msg = f"{self.id}: parameter {name!r} must be a number"
        raise TypeError(msg)

    def windows(self, name: str) -> tuple[Window, ...]:
        value = self.params[name]
        if isinstance(value, list):
            return _windows(value)
        msg = f"{self.id}: parameter {name!r} must be a list of clock windows"
        raise TypeError(msg)

    def period(self, name: Literal["baseline", "reporting"]) -> tuple[dt.date, dt.date]:
        """An M&V period, inclusive on both ends."""
        window = self.mv[name]
        if isinstance(window, str):
            msg = f"{self.id}: mv.{name} must be [start, end]"
            raise TypeError(msg)
        return window

    @property
    def reporting(self) -> tuple[dt.date, dt.date]:
        return self.period("reporting")

    @property
    def meter(self) -> str:
        value = self.mv["meter"]
        if not isinstance(value, str):
            msg = f"{self.id}: mv.meter must be a meter id"
            raise TypeError(msg)
        return value


@dataclass(frozen=True, slots=True)
class GuestRoomSpec:
    """One guest room, expanded from the tower template, with every id that belongs to it."""

    number: str
    level: int
    stack: str
    room_type: str
    area_m2: float
    beds: int
    balcony: bool
    solar_factor: float
    riser: str
    room_id: str
    zone_id: str
    fcu_id: str
    floor_id: str


class HotelScenario(_Model):
    """The whole hotel definition."""

    id: str
    version: int
    seed: int
    period: dict[Literal["start", "end"], dt.date]
    design_period: dict[Literal["start", "end"], dt.date]
    site: Place
    weather_station: Place
    district_plant: DistrictPlant
    building: HotelBuilding
    grms: GrmsSpec
    occupancy: OccupancySpec
    function_space: FunctionSpace
    scenarios: tuple[Scenario, ...]
    interventions: tuple[HotelIntervention, ...] = ()

    @property
    def start(self) -> dt.date:
        return self.period["start"]

    @property
    def end(self) -> dt.date:
        return self.period["end"]

    @property
    def design_end(self) -> dt.date:
        return self.design_period["end"]

    @cached_property
    def guest_rooms(self) -> tuple[GuestRoomSpec, ...]:
        """Every guest room, level by level and stack by stack."""
        b = self.building
        riser_of = {s: r.id for r in b.guest_tower.risers for s in r.stacks}
        rooms: list[GuestRoomSpec] = []
        for level in b.guest_levels:
            for s in b.guest_tower.stacks:
                number = f"{level}{s.stack}"
                zone = f"{b.code}-Z{number}"
                rooms.append(
                    GuestRoomSpec(
                        number=number,
                        level=level,
                        stack=s.stack,
                        room_type=s.room_type,
                        area_m2=s.area_m2,
                        beds=s.beds,
                        balcony=s.balcony,
                        solar_factor=s.solar_factor,
                        riser=riser_of[s.stack],
                        room_id=f"{b.code}-R{number}",
                        zone_id=zone,
                        fcu_id=f"{zone}-FCU",
                        floor_id=b.floor_id(level),
                    )
                )
        return tuple(rooms)

    @cached_property
    def entity_ids(self) -> frozenset[str]:
        """Every id the topology defines (places, equipment, points and meters)."""
        b = self.building
        ids = {self.site.id, self.weather_station.id, self.district_plant.id, b.id, b.ets.id}
        ids |= {b.chw_meter_id, b.elec_meter_id}
        ids |= {f"{b.ets.id}.{p}" for p in ("CHWS_T", "CHWR_T", "CHW_FLOW")}
        for ahu in b.ahus:
            ids |= {ahu.id, ahu_meter_id(ahu.id)}
            ids |= {f"{ahu.id}.{p}" for p in ("SAT", "SAT_SP", "CHW_VLV", "FAN_STATUS")}
            if ahu.heating_kw:
                ids.add(f"{ahu.id}.HW_VLV")
        for mau in b.maus:
            ids |= {mau.id, b.unit_meter_id(mau.id)}
            ids |= {f"{mau.id}.{p}" for p in ("SAT", "CHW_VLV", "FAN_STATUS", "FAN_SPD")}
        for floor, zone in b.podium_zones():
            ids |= {floor.id, zone.id, zone.terminal_id} | {room.id for room in zone.rooms}
        for level in b.guest_levels:
            corridor = b.corridor_zone_id(level)
            ids |= {b.floor_id(level), corridor, f"{corridor}-FCU", f"{b.floor_id(level)}-CORRIDOR"}
        for riser in b.guest_tower.risers:
            ids |= {riser.id, b.unit_meter_id(riser.id)}
        for room in self.guest_rooms:
            ids |= {room.room_id, room.zone_id, room.fcu_id}
        return frozenset(ids)

    def scenario(self, scenario_id: str) -> Scenario:
        for scenario in self.scenarios:
            if scenario.id == scenario_id:
                return scenario
        msg = f"unknown scenario {scenario_id!r}"
        raise KeyError(msg)

    def rooms_of(self, scenario: Scenario) -> tuple[GuestRoomSpec, ...]:
        """The guest rooms a planted fault acts on: those of its ``floors`` (H8: with a balcony),
        or every guest room for a fault of the whole GRMS (H1)."""
        if scenario.kind not in GUEST_FAULTS:
            return ()
        floors = set(scenario.entities.get("floors", ()))
        rooms = [r for r in self.guest_rooms if not floors or r.floor_id in floors]
        if scenario.kind == "door_interlock_failed":
            rooms = [r for r in rooms if r.balcony]
        return tuple(rooms)

    def _topology_problems(self) -> list[str]:
        b = self.building
        problems: list[str] = []
        ahus, maus = {a.id for a in b.ahus}, {m.id for m in b.maus}
        for _, zone in b.podium_zones():
            if not zone.is_fcu and zone.served_by not in ahus:
                problems.append(f"{zone.id}: served by unknown AHU {zone.served_by!r}")
            if zone.is_fcu and not zone.hours:
                problems.append(f"{zone.id}: a fan-coil zone needs its hours")
            if zone.mau is not None and zone.mau not in maus:
                problems.append(f"{zone.id}: unknown MAU {zone.mau!r}")
        if b.guest_tower.corridor_mau not in maus:
            problems.append(f"guest_tower: unknown corridor MAU {b.guest_tower.corridor_mau!r}")
        if len(self.guest_rooms) != b.keys:
            problems.append(f"the tower has {len(self.guest_rooms)} guest rooms, but keys is {b.keys}")
        ballroom = next(
            (z for _, z in b.podium_zones() for r in z.rooms if r.id == self.function_space.room), None
        )
        if ballroom is None or ballroom.is_fcu or b.ahu(ballroom.served_by).operation != "events":
            problems.append("function_space.room must be in a zone whose AHU runs for events")
        return problems

    @model_validator(mode="after")
    def _references_resolve(self) -> HotelScenario:
        problems = self._topology_problems()
        if self.design_period["start"] != self.start or not self.start <= self.design_end <= self.end:
            problems.append("design_period must start with the period and end inside it")
        if not self.start <= self.grms.trend_from <= self.end:
            problems.append("grms.trend_from must fall inside the period")
        known = self.entity_ids
        for s in self.scenarios:
            if s.kind not in HOTEL_FAULT_KINDS:
                problems.append(f"{s.id}: unknown kind {s.kind!r}")
            if s.building != self.building.id:
                problems.append(f"{s.id}: unknown building {s.building!r}")
            if s.kind in GUEST_FAULTS and not self.grms.trend_from <= s.start <= s.end <= self.end:
                problems.append(f"{s.id}: a guest-room fault must fall inside the GRMS trend window")
            problems += [
                f"{s.id}: unknown {role} id {entity!r}"
                for role, entities in s.entities.items()
                for entity in entities
                if entity not in known
            ]
        problems += [p for fix in self.interventions for p in self._fix_problems(fix, known)]
        if problems:
            raise ValueError("; ".join(problems))
        return self

    def _fix_problems(self, fix: HotelIntervention, known: frozenset[str]) -> list[str]:
        """A work order must name known entities, sit in the period and be measurable before and after."""
        problems = [
            f"{fix.id}: unknown {role} id {entity!r}"
            for role, entities in fix.entities.items()
            for entity in entities
            if entity not in known
        ]
        if fix.id in {s.id for s in self.scenarios}:
            problems.append(f"{fix.id}: a work order and a planted fault share the id")
        if fix.building != self.building.id:
            problems.append(f"{fix.id}: unknown building {fix.building!r}")
        baseline, reporting = fix.period("baseline"), fix.period("reporting")
        if not self.start <= baseline[0] <= baseline[1] < fix.date:
            problems.append(f"{fix.id}: the baseline must fall in the period, before the work")
        if not reporting[0] == fix.date <= reporting[1] <= self.end:
            problems.append(
                f"{fix.id}: the reporting period must start on the work's date and end in the period"
            )
        if fix.meter not in known:
            problems.append(f"{fix.id}: unknown meter {fix.meter!r}")
        if fix.kind == "pool_cover":
            ahus = {a.id: a for a in self.building.ahus}
            units = [ahus[a] for a in fix.entities.get("equipment", ()) if a in ahus]
            if not units or not all(u.reheat_by_design and u.pool_evaporation_kg_h > 0 for u in units):
                problems.append(
                    f"{fix.id}: a pool cover acts on a pool hall unit (one that removes evaporation)"
                )
            if not 0.0 < fix.number("evaporation_cut") <= 1.0:
                problems.append(f"{fix.id}: evaporation_cut is a share, above 0 and at most 1")
            fix.windows("hours")
        return problems


def load_hotel_scenario(path: str | Path | None = None) -> HotelScenario:
    """Load and validate a hotel scenario (the packaged Doha hotel by default)."""
    if path is None:
        text = (
            resources.files("barid.twin")
            .joinpath("scenarios", DEFAULT_HOTEL_SCENARIO)
            .read_text(encoding="utf-8")
        )
    else:
        text = Path(path).read_text(encoding="utf-8")
    return HotelScenario.model_validate(yaml.safe_load(text))
