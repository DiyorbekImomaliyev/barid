"""Campus calendar and teaching timetable: what kind of day it is, and who sits where.

Two things drive a campus cooling load more than anything except weather: whether the
campus is open, and how many people are in each room. This module turns the scenario
file into both, deterministically:

* :func:`day_calendar` classifies every day as ``term``, ``break``, ``ramadan``,
  ``saturday`` or ``closed``, from the academic terms, the Friday-Saturday weekend, Qatar
  public holidays and the Eid closures. Hijri dates and holidays come from
  :mod:`barid.features.calendar`, which prefers announced Qatari dates over Umm al-Qura.
* :func:`generate_courses` fills the timetabled rooms with course sections on the
  Sunday-Tuesday-Thursday and Monday-Wednesday patterns, with a compressed Ramadan
  timetable for each meeting.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd

from barid.features.calendar import QATAR, hijri_date, islamic_year, public_holidays
from barid.twin.scenario import BuildingSpec, CampusScenario, DayType, EidName, RoomSpec

__all__ = [
    "Course",
    "DayInfo",
    "Meeting",
    "Regime",
    "campus_closures",
    "classify_day",
    "day_calendar",
    "generate_courses",
    "iso_dow",
]

Regime = Literal["regular", "ramadan"]

# Course titles are generic on purpose: the campus is fictional.
_SUBJECTS: dict[str, tuple[tuple[str, str], ...]] = {
    "LH": (
        ("MATH", "Calculus"),
        ("PHYS", "General Physics"),
        ("ENGL", "Academic Writing"),
        ("ECON", "Principles of Economics"),
        ("STAT", "Introductory Statistics"),
        ("ARAB", "Arabic Literature"),
        ("HIST", "History of the Gulf"),
        ("CHEM", "General Chemistry"),
        ("BIOL", "Cell Biology"),
        ("PSYC", "Introduction to Psychology"),
    ),
    "ENG": (
        ("MECH", "Thermodynamics"),
        ("MECH", "Fluid Mechanics"),
        ("ELEC", "Circuit Analysis"),
        ("ELEC", "Power Systems"),
        ("CIVL", "Structural Analysis"),
        ("CHEN", "Process Engineering"),
        ("MATS", "Materials Science"),
        ("COMP", "Programming for Engineers"),
        ("ENGR", "Engineering Design"),
        ("ENGR", "HVAC Systems"),
    ),
}
_LEVELS = (100, 200, 300, 400)


@dataclass(frozen=True, slots=True)
class Meeting:
    """One weekly class meeting: ``SCHEDULED_IN`` edge properties."""

    dow: int
    """ISO weekday, Monday 1 ... Sunday 7."""
    start_min: int
    end_min: int
    regime: Regime


@dataclass(frozen=True, slots=True)
class Course:
    """A course section taught in one room."""

    id: str
    code: str
    title: str
    building: str
    room: str
    enrolment: int
    summer: bool
    """Also runs in the summer session (only a share of courses do)."""
    meetings: tuple[Meeting, ...]


@dataclass(frozen=True, slots=True)
class DayInfo:
    """How the campus treats one day."""

    day: dt.date
    day_type: DayType
    term_id: str | None
    term_kind: Literal["regular", "summer"] | None
    is_ramadan: bool
    closure: str | None
    """Why the campus is closed (weekend, holiday name, Eid closure), or None."""

    @property
    def teaching(self) -> bool:
        return self.term_kind is not None and self.day_type in {"term", "ramadan"}

    @property
    def regime(self) -> Regime:
        return "ramadan" if self.is_ramadan else "regular"


def iso_dow(day: dt.date) -> int:
    """ISO weekday (Monday 1 ... Sunday 7), the convention used by Cypher's ``dayOfWeek``."""
    return day.isoweekday()


def campus_closures(campus: CampusScenario) -> dict[dt.date, str]:
    """Days the whole campus is closed, with the reason (public holidays and Eid closures)."""
    years = range(campus.start.year, campus.end.year + 1)
    closures = dict(public_holidays(QATAR, years))
    first_hijri = hijri_date(campus.start)[0]
    last_hijri = hijri_date(campus.end)[0]
    for hijri_year in range(first_hijri, last_hijri + 1):
        year = islamic_year(hijri_year)
        eids: tuple[tuple[EidName, dt.date], ...] = (
            ("eid_al_fitr", year.eid_al_fitr),
            ("eid_al_adha", year.eid_al_adha),
        )
        for name, first in eids:
            before, after = campus.eid_closure_offsets[name]
            label = f"{'Eid al-Fitr' if name == 'eid_al_fitr' else 'Eid al-Adha'} closure"
            for offset in range(before, after + 1):
                closures.setdefault(first + dt.timedelta(days=offset), label)
    return closures


def _ramadan_days(campus: CampusScenario) -> set[dt.date]:
    days: set[dt.date] = set()
    for hijri_year in range(hijri_date(campus.start)[0], hijri_date(campus.end)[0] + 1):
        days |= {d.date() for d in islamic_year(hijri_year).ramadan_days()}
    return days


def classify_day(dow: int, *, closed: bool, in_term: bool, in_ramadan: bool) -> DayType:
    """The day type of one date, from its ISO weekday and three calendar facts.

    This is the one statement of the precedence the operating schedules declare (closed,
    saturday, ramadan, term, break): the scenario calendar below resolves days through it,
    and so do the fault rules, which read the same facts back from the graph's events.
    """
    if closed or dow == 5 or (dow == 6 and not in_term):
        return "closed"
    if dow == 6:
        return "saturday"
    if in_ramadan:
        return "ramadan"
    return "term" if in_term else "break"


def day_calendar(campus: CampusScenario) -> list[DayInfo]:
    """Classify every day of the scenario period."""
    closures = campus_closures(campus)
    ramadan = _ramadan_days(campus)
    out: list[DayInfo] = []
    for stamp in pd.date_range(campus.start, campus.end, freq="D"):
        day = stamp.date()
        term = next((t for t in campus.academic_terms if t.start <= day <= t.end), None)
        dow = iso_dow(day)
        closure = closures.get(day)
        day_type = classify_day(
            dow, closed=closure is not None, in_term=term is not None, in_ramadan=day in ramadan
        )
        if day_type == "closed":
            closure = closure or ("Friday" if dow == 5 else "Saturday")
        out.append(
            DayInfo(
                day=day,
                day_type=day_type,
                term_id=term.id if term else None,
                term_kind=term.kind if term else None,
                is_ramadan=day in ramadan,
                closure=closure,
            )
        )
    return out


def _pattern_uses(room: RoomSpec) -> tuple[str, ...]:
    return ("LAB",) if room.use == "laboratory" else ("STT", "MW")


def _utilisation_key(room: RoomSpec) -> str:
    return {"auditorium": "auditorium", "laboratory": "laboratory"}.get(room.use, "classroom")


def generate_courses(campus: CampusScenario, rng: np.random.Generator) -> list[Course]:
    """Course sections for every timetabled room, reproducible for a given generator state."""
    spec = campus.timetable
    courses: list[Course] = []
    for building in campus.buildings:
        subjects = _SUBJECTS.get(building.code, _SUBJECTS["LH"])
        for room in _timetabled_rooms(building):
            share = spec.utilisation[_utilisation_key(room)]
            for name in _pattern_uses(room):
                pattern = spec.patterns[name]
                ramadan = spec.ramadan[name]
                day_groups = [(d,) for d in pattern.days] if pattern.weekly else [pattern.days]
                for days in day_groups:
                    for index, start in enumerate(pattern.slots):
                        if rng.random() >= share:
                            continue
                        prefix, title = subjects[int(rng.integers(len(subjects)))]
                        level = _LEVELS[int(rng.integers(len(_LEVELS)))] + int(rng.integers(1, 60))
                        r_start = ramadan.first + index * ramadan.step_minutes
                        meetings = tuple(
                            Meeting(dow, start, start + pattern.minutes, "regular") for dow in days
                        ) + tuple(Meeting(dow, r_start, r_start + ramadan.minutes, "ramadan") for dow in days)
                        tag = f"{name}{days[0]}{index}" if pattern.weekly else f"{name}{index}"
                        courses.append(
                            Course(
                                id=f"CRS-{room.id}-{tag}",
                                code=f"{prefix} {level}",
                                title=title,
                                building=building.id,
                                room=room.id,
                                enrolment=max(1, round(room.capacity * float(rng.uniform(0.55, 0.95)))),
                                summer=bool(rng.random() < spec.summer_share),
                                meetings=meetings,
                            )
                        )
    return courses


def _timetabled_rooms(building: BuildingSpec) -> list[RoomSpec]:
    return [room for _, zone in building.zones() for room in zone.rooms if room.timetabled]
