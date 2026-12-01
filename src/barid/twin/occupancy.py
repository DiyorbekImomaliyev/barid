"""Hourly occupancy and BMS schedules for every zone of the campus.

People and the BMS follow different clocks, and the planted faults live in the gap between
them. Occupancy comes from the teaching timetable (timetabled rooms) and from presence
during each space's *nominal* opening hours (everything else). The BMS schedule decides
when a zone is conditioned; the faults in :mod:`barid.twin.simulate` change only the BMS,
so an empty classroom kept cold, or Ramadan staff hours under a normal BMS schedule,
appear exactly as they would in a real building.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import pandas as pd

from barid.features.calendar import DayType
from barid.twin.layout import USES, Layout
from barid.twin.scenario import CampusScenario, Window, ZoneSpec
from barid.twin.timetable import Course, DayInfo, iso_dow

__all__ = ["HOURS", "DrawBlock", "Occupancy", "build_occupancy", "draw_blocks", "hour_coverage", "hours_on"]

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]
IntArray = npt.NDArray[np.int64]

HOURS = 24
PRESENCE_INSET_MIN = 30
"""People arrive half an hour after the BMS starts a zone and leave half an hour before it stops."""
BREAK_PRESENCE = {"lobby": 0.3, "library": 0.3, "study_room": 0.2}
"""Presence outside teaching terms relative to term time; other uses are unchanged."""


def hour_coverage(windows: Sequence[Window]) -> FloatArray:
    """Fraction of each local hour (0-23) covered by the daily windows."""
    covered = np.zeros(HOURS * 60, dtype=bool)
    for start, end in windows:
        covered[start:end] = True
    return covered.reshape(HOURS, 60).mean(axis=1)


def hours_on(windows: Sequence[Window]) -> BoolArray:
    """Hours a BMS window switches equipment on: at least half the hour is inside a window."""
    return hour_coverage(windows) >= 0.5


@dataclass(frozen=True)
class Occupancy:
    """Hourly matrices on the simulation index, shape (hours, zones)."""

    index: pd.DatetimeIndex
    days: tuple[DayInfo, ...]
    day_of_hour: IntArray
    """Index into ``days`` for every hour."""
    people: FloatArray
    on: BoolArray
    """Nominal BMS schedule (no faults)."""

    def day_mask(self, start: dt.date, end: dt.date) -> BoolArray:
        """Hours whose local date falls in ``start``..``end``."""
        dates = np.array([d.day for d in self.days])
        return ((dates >= start) & (dates <= end))[self.day_of_hour]


def _day_type_matrix(
    campus: CampusScenario, days: Sequence[DayInfo], schedule: str, inset: int
) -> FloatArray:
    """Per-day hourly coverage of one named schedule, windows shrunk by ``inset`` minutes: (days, 24)."""
    rows: list[FloatArray] = []
    table = campus.schedules[schedule]
    cache: dict[DayType, FloatArray] = {}
    for info in days:
        if info.day_type not in cache:
            windows = [(s + inset, e - inset) for s, e in table.windows(info.day_type) if e - s > 2 * inset]
            cache[info.day_type] = hour_coverage(windows)
        rows.append(cache[info.day_type])
    return np.vstack(rows)


DrawBlock = tuple[IntArray, np.random.Generator]


def draw_blocks(campus: CampusScenario, days: Sequence[DayInfo], rng: np.random.Generator) -> list[DrawBlock]:
    """The days each random generator draws for: the design period from ``rng``, each later year
    from its own ``(seed, year)`` generator.

    Every generator draws its days in order, so a longer period appends draws to new
    generators and leaves those of the design period exactly as they were.
    """
    index = np.arange(len(days))
    design = np.array([d.day <= campus.design_end for d in days], dtype=bool)
    blocks: list[DrawBlock] = [(index[design], rng)]
    for year in sorted({d.day.year for d in days if d.day > campus.design_end}):
        later = np.array([d.day > campus.design_end and d.day.year == year for d in days], dtype=bool)
        blocks.append((index[later], np.random.default_rng([campus.seed, year])))
    return blocks


def _teaching_people(
    campus: CampusScenario,
    layout: Layout,
    days: Sequence[DayInfo],
    courses: Sequence[Course],
    blocks: Sequence[DrawBlock],
) -> FloatArray:
    """People in timetabled rooms, summed per zone: (days, 24, zones)."""
    room_zone = {
        room.id: layout.zone_index(zone.id)
        for b in campus.buildings
        for _, zone in b.zones()
        for room in zone.rooms
    }
    # Enrolled person-hours per (regime, summer-only, ISO weekday): (24, zones) each.
    base: dict[tuple[str, bool, int], FloatArray] = {}
    for regime in ("regular", "ramadan"):
        for summer in (False, True):
            for dow in range(1, 8):
                grid = np.zeros((HOURS, layout.n_zones))
                for course in courses:
                    if summer and not course.summer:
                        continue
                    for meeting in course.meetings:
                        if meeting.regime == regime and meeting.dow == dow:
                            grid[:, room_zone[course.room]] += course.enrolment * hour_coverage(
                                [(meeting.start_min, meeting.end_min)]
                            )
                base[(regime, summer, dow)] = grid
    low, high = campus.timetable.attendance
    out = np.zeros((len(days), HOURS, layout.n_zones))
    for selection, rng in blocks:
        for d in selection:
            info = days[d]
            if not info.teaching:
                continue
            grid = base[(info.regime, info.term_kind == "summer", iso_dow(info.day))]
            out[d] = grid * rng.uniform(low, high, size=layout.n_zones)
    return out


def build_occupancy(
    campus: CampusScenario,
    layout: Layout,
    days: Sequence[DayInfo],
    courses: Sequence[Course],
    index: pd.DatetimeIndex,
    *,
    rng: np.random.Generator,
) -> Occupancy:
    """People per zone and the nominal BMS schedule for every hour of ``index``.

    ``rng`` draws the design period's randomness (see :func:`draw_blocks`).
    """
    if len(index) != len(days) * HOURS:
        msg = f"index has {len(index)} hours, expected {len(days) * HOURS} for {len(days)} days"
        raise ValueError(msg)
    n_days = len(days)
    on = np.zeros((n_days, HOURS, layout.n_zones), dtype=bool)
    presence = np.zeros((n_days, HOURS, layout.n_zones))
    zones = {z.id: z for b in campus.buildings for _, z in b.zones()}
    blocks = draw_blocks(campus, days, rng)
    for z, zone_id in enumerate(layout.zone_ids):
        schedule = layout.zone_schedule[z]
        on[:, :, z] = _day_type_matrix(campus, days, schedule, 0) >= 0.5
        open_hours = _day_type_matrix(campus, days, schedule, PRESENCE_INSET_MIN)
        zone = zones[zone_id]
        people = sum(USES[room.use].presence * room.capacity for room in zone.rooms)
        break_scale = BREAK_PRESENCE.get(_dominant_use(zone), 1.0)
        term_scale = np.array([break_scale if d.day_type == "break" else 1.0 for d in days])
        daily = np.empty(n_days)
        for selection, generator in blocks:
            daily[selection] = np.clip(generator.normal(1.0, 0.08, size=len(selection)), 0.6, 1.3)
        presence[:, :, z] = open_hours * (people * term_scale * daily)[:, None]
    teaching = _teaching_people(campus, layout, days, courses, blocks)
    total = presence + teaching
    return Occupancy(
        index=index,
        days=tuple(days),
        day_of_hour=np.repeat(np.arange(n_days), HOURS),
        people=total.reshape(n_days * HOURS, layout.n_zones),
        on=on.reshape(n_days * HOURS, layout.n_zones),
    )


def _dominant_use(zone: ZoneSpec) -> str:
    return max(zone.rooms, key=lambda r: r.area_m2).use
