"""Day classification, the timetable and occupancy follow the Gulf calendar."""

from __future__ import annotations

import datetime as dt

import numpy as np

from barid.twin.occupancy import hour_coverage, hours_on
from barid.twin.scenario import CampusScenario
from barid.twin.simulate import SimulationResult
from barid.twin.timetable import day_calendar


def _days(campus: CampusScenario) -> dict[dt.date, str]:
    return {d.day: d.day_type for d in day_calendar(campus)}


def test_weekend_is_friday_and_saturday(campus: CampusScenario) -> None:
    days = _days(campus)
    assert days[dt.date(2024, 2, 2)] == "closed"  # Friday
    assert days[dt.date(2024, 2, 3)] == "saturday"  # Saturday in the spring term
    assert days[dt.date(2024, 8, 3)] == "closed"  # Saturday outside term
    assert days[dt.date(2024, 2, 4)] == "term"  # Sunday


def test_ramadan_and_eid_closures(campus: CampusScenario) -> None:
    days = _days(campus)
    assert days[dt.date(2025, 3, 2)] == "ramadan"  # Sunday, Ramadan 1446 began 1 March 2025
    assert days[dt.date(2025, 3, 30)] == "closed"  # Eid al-Fitr 1446
    assert days[dt.date(2024, 12, 18)] == "closed"  # Qatar National Day


def test_hour_coverage_counts_partial_hours() -> None:
    cover = hour_coverage([(8 * 60 + 30, 10 * 60)])
    assert cover[8] == 0.5 and cover[9] == 1.0 and cover[10] == 0.0
    assert hours_on([(8 * 60 + 31, 9 * 60)]).sum() == 0


def test_courses_meet_inside_their_schedules(result: SimulationResult) -> None:
    assert result.courses
    for course in result.courses:
        for meeting in course.meetings:
            assert 1 <= meeting.dow <= 7 and meeting.dow not in {5, 6}
            assert 8 * 60 <= meeting.start_min < meeting.end_min <= 21 * 60
            if meeting.regime == "ramadan":
                assert meeting.start_min >= 9 * 60 and meeting.end_min <= 14 * 60


def test_only_the_server_room_is_cooled_on_fridays_without_faults(result: SimulationResult) -> None:
    friday_2025 = np.asarray((result.index.day_of_week == 4) & (result.index.year == 2025))
    conditioned = result.actual.controls.on[friday_2025].any(axis=0)
    assert {result.layout.zone_ids[z] for z in np.flatnonzero(conditioned)} == {"LIB-L0-Z3"}


def test_lecture_halls_are_conditioned_for_morning_classes(result: SimulationResult) -> None:
    lecture = result.layout.zone_index("LH-L0-Z1")
    tuesday_ten = np.asarray((result.index.day_of_week == 1) & (result.index.hour == 10))
    february = np.asarray((result.index.month == 2) & (result.index.year == 2024))
    sports_day = result.index.date == dt.date(2024, 2, 13)  # second Tuesday of February: a holiday
    assert result.actual.controls.on[tuesday_ten & february & ~sports_day, lecture].all()
    assert not result.actual.controls.on[tuesday_ten & sports_day, lecture].any()
