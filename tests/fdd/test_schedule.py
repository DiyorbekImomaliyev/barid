"""Schedule-aware calendar rules: day types from graph events, hours from the unit's schedule."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from typing import cast

import pandas as pd
import pytest

from barid.catalog import Catalog
from barid.fdd.binding import QUERIES
from barid.fdd.config import FddConfig
from barid.fdd.engine import FaultRecord
from barid.fdd.episodes import FaultCase, find_episodes
from barid.fdd.rules import RuleInput, rules_for
from barid.fdd.schedule import DAY_TYPES, read_schedule, read_versions, site_calendar, version_in_force
from barid.fdd.writer import fault_note
from barid.schema import Label
from barid.store import merge_nodes, open_store
from barid.twin.campus import DAY_TYPE_PRECEDENCE, campus_events
from barid.twin.scenario import load_scenario
from barid.twin.timetable import day_calendar

Frame = Callable[..., pd.DataFrame]
CONFIG = FddConfig()
STEP = cast(pd.Timedelta, pd.Timedelta(minutes=1))


def _schedule(name: str, hours: Mapping[str, tuple[list[int], list[int]]]) -> dict[str, object]:
    row: dict[str, object] = {"id": f"QA-DOH-B:SCHEDULE:{name}", "name": name, "precedence": list(DAY_TYPES)}
    for day_type in DAY_TYPES:
        starts, ends = hours.get(day_type, ([], []))
        row[f"{day_type}_start_min"], row[f"{day_type}_end_min"] = starts, ends
    return row


def _follows(schedule: Mapping[str, object], start: str | None = None, until: str | None = None) -> object:
    """One FOLLOWS_SCHEDULE edge as the binding queries return it: bounds as dates, or null."""
    return {
        "from": dt.date.fromisoformat(start) if start else None,
        "until": dt.date.fromisoformat(until) if until else None,
        "schedule": schedule,
    }


OFFICE = _schedule("office", {"term": ([390], [960]), "break": ([390], [960]), "ramadan": ([540], [840])})
LIBRARY = _schedule(
    "library", {"term": ([420], [1380]), "ramadan": ([540], [840]), "saturday": ([540], [1020])}
)
CALENDAR: dict[str, object] = {
    "tz": "Asia/Qatar",
    "terms": [{"start": "2026-01-11T00:00:00+03:00", "end": "2026-05-22T00:00:00+03:00", "kind": "regular"}],
    "ramadan": [
        {
            "start": "2026-02-18T00:00:00+03:00",
            "end": "2026-03-20T00:00:00+03:00",
            "work_start_min": 540,
            "work_end_min": 840,
        }
    ],
    "closures": [
        {
            "start": "2026-02-10T00:00:00+03:00",
            "end": "2026-02-11T00:00:00+03:00",
            "name": "Campus closed: National Sports Day",
        }
    ],
}


def _case(rule_id: str, frame: pd.DataFrame, params: Mapping[str, object]) -> FaultCase | None:
    (rule,) = rules_for([rule_id])
    roles = pd.DataFrame(frame[[c for c in rule.roles if c in frame.columns]])
    verdict = rule.condition(RuleInput(roles, params, CONFIG, STEP))
    episodes = find_episodes(verdict.condition, verdict.excess, STEP, CONFIG.apar.persistence_min)
    return FaultCase(tuple(episodes)) if episodes else None


def _note(rule_id: str, case: FaultCase, params: Mapping[str, object]) -> str:
    (rule,) = rules_for([rule_id])
    assert rule.explain is not None
    return rule.explain(params, CONFIG, case)


def test_day_types_from_graph_events_match_the_twin_calendar() -> None:
    """The rules resolve every scenario day exactly as the twin that ran the schedules did."""
    campus = load_scenario()
    events = campus_events(campus)

    def of(*kinds: str) -> list[Mapping[str, object]]:
        return [
            {"start": e["start"], "end": e["end"], "name": e["props"]["name"]}
            for e in events
            if e["props"]["kind"] in kinds
        ]

    calendar = site_calendar(
        closures=of("public_holiday", "holiday", "eid"),
        terms=of("academic_term"),
        ramadan=of("ramadan"),
        tz=campus.site.tz,
    )
    days = day_calendar(campus)
    assert len(days) > 365
    assert [d.day for d in days if calendar.day_type(d.day) != d.day_type] == []
    assert DAY_TYPES == DAY_TYPE_PRECEDENCE


def test_schedules_are_read_or_refused() -> None:
    assert read_schedule(None) is None
    library = read_schedule(LIBRARY)
    assert library is not None and library.hours("saturday") == ((540, 1020),)
    assert library.hours("closed") == ()
    with pytest.raises(ValueError, match="precedence"):
        read_schedule({**LIBRARY, "precedence": list(reversed(DAY_TYPES))})


def test_a_ramadan_saturday_keeps_its_saturday_hours(frame_factory: Frame) -> None:
    """The 16 S5 false alarms: the library's term Saturdays in Ramadan run 09:00-17:00."""
    saturday = frame_factory(start="2026-02-21 09:00", hours=8)
    fallback = {**CALENDAR, "weekend_dows": [5]}
    assert _case("ahu_cooling_ramadan_offhours", saturday, fallback) is not None
    assert (
        _case("ahu_cooling_ramadan_offhours", saturday, {**fallback, "schedules": [_follows(LIBRARY)]})
        is None
    )
    assert _case("ahu_cooling_on_weekend", saturday, {**fallback, "schedules": [_follows(LIBRARY)]}) is None


def test_ramadan_overrun_is_judged_and_described_by_the_schedule(frame_factory: Frame) -> None:
    monday = frame_factory(start="2026-02-23 06:00", hours=11)
    params = {**CALENDAR, "schedules": [_follows(OFFICE)]}
    case = _case("ahu_cooling_ramadan_offhours", monday, params)
    assert case is not None and [e.start.hour for e in case.episodes] == [6, 14]
    note = _note("ahu_cooling_ramadan_offhours", case, params)
    assert "office operating schedule (QA-DOH-B:SCHEDULE:office, in force on every date)" in note
    assert "running 3 h past its Ramadan schedule end of 14:00" in note
    assert "starting 3 h before its Ramadan schedule start of 09:00" in note
    fallback = _note("ahu_cooling_ramadan_offhours", case, CALENDAR)
    assert fallback.startswith("No operating schedule is linked")
    assert "past its Ramadan working-hours end of 14:00" in fallback


def test_weekend_rule_judges_the_days_a_schedule_keeps_closed(frame_factory: Frame) -> None:
    term_saturday = frame_factory(start="2026-01-17 08:00", hours=6)
    office = {**CALENDAR, "schedules": [_follows(OFFICE)]}
    case = _case("ahu_cooling_on_weekend", term_saturday, office)
    assert case is not None
    note = _note("ahu_cooling_on_weekend", case, office)
    assert (
        "keeps no hours on Fridays, holidays, campus closures and Saturdays out of term or term Saturdays"
        in note
    )
    assert "2026-01-17 (term Saturday)" in note
    assert (
        _case("ahu_cooling_on_weekend", term_saturday, {**CALENDAR, "schedules": [_follows(LIBRARY)]}) is None
    )

    sports_day = frame_factory(start="2026-02-10 08:00", hours=6)
    closed = _case("ahu_cooling_on_weekend", sports_day, {**CALENDAR, "schedules": [_follows(LIBRARY)]})
    assert closed is not None
    assert "2026-02-10 (Campus closed: National Sports Day)" in _note(
        "ahu_cooling_on_weekend", closed, office
    )

    fallback = _note("ahu_cooling_on_weekend", case, CALENDAR)
    assert fallback == (
        "No operating schedule is linked to this unit in the graph, so the fallback applied: "
        "the site weekend (Friday, Saturday) and the holiday and closure calendar."
    )


def test_the_note_carries_the_context(frame_factory: Frame) -> None:
    params = {**CALENDAR, "schedules": [_follows(OFFICE)]}
    case = _case("ahu_cooling_ramadan_offhours", frame_factory(start="2026-02-23 13:00", hours=3), params)
    assert case is not None
    (rule,) = rules_for(["ahu_cooling_ramadan_offhours"])
    context = _note("ahu_cooling_ramadan_offhours", case, params)
    record = FaultRecord(rule, "ADM-AHU-1", case, 0.4, "medium", "resolved", context=context)
    note = fault_note(record, ["ADM-L0-Z1"])
    assert f"{case.last_seen:%Y-%m-%d %H:%M}. {context} Likely causes:" in note
    assert "running 2 h past its Ramadan schedule end of 14:00" in note


TEACHING = _schedule(
    "teaching", {"term": ([420], [1080]), "break": ([420], [900]), "ramadan": ([540], [840])}
)
STANDBY = _schedule("teaching_break_standby", {"term": ([420], [1080]), "ramadan": ([540], [840])})
WORK_ORDER = [_follows(TEACHING, until="2026-01-03"), _follows(STANDBY, start="2026-01-04")]
"""I2's shape: a lecture hall stops keeping break hours from 2026-01-04."""


def _break_days(frame_factory: Frame) -> pd.DataFrame:
    """Running 08:00-14:00 on Thursday 2026-01-01 and Sunday 2026-01-04, two break days."""
    frame = frame_factory(start="2026-01-01 00:00", hours=96)
    index = pd.DatetimeIndex(frame.index)
    on = ((index.day == 1) | (index.day == 4)) & (index.hour >= 8) & (index.hour < 14)
    frame["fan"] = on.astype(float)
    return frame


def test_versions_are_read_latest_first_and_resolved_per_date() -> None:
    versions = read_versions(list(reversed(WORK_ORDER)))
    assert [v.schedule.name for v in versions] == ["teaching_break_standby", "teaching"]
    assert [v.label for v in versions] == [
        "QA-DOH-B:SCHEDULE:teaching_break_standby, in force from 2026-01-04",
        "QA-DOH-B:SCHEDULE:teaching, in force until 2026-01-03",
    ]
    teaching = version_in_force(versions, dt.date(2026, 1, 3))
    standby = version_in_force(versions, dt.date(2026, 1, 4))
    assert teaching is not None and teaching.schedule.name == "teaching"
    assert standby is not None and standby.schedule.name == "teaching_break_standby"
    bounded = read_versions([_follows(OFFICE, start="2026-02-01", until="2026-02-28")])
    assert bounded[0].label == "QA-DOH-B:SCHEDULE:office, in force 2026-02-01 to 2026-02-28"
    assert version_in_force(bounded, dt.date(2026, 3, 1)) is None
    assert read_versions(None) == () and read_versions([]) == ()


def test_overlapping_versions_resolve_to_the_later_start_whatever_the_order() -> None:
    """The store check forbids overlaps, but a rule must still not depend on row order."""
    edges = [_follows(OFFICE), _follows(LIBRARY, start="2026-02-01")]
    for order in (edges, list(reversed(edges))):
        versions = read_versions(order)
        early, late = (
            version_in_force(versions, dt.date(2026, 1, 31)),
            version_in_force(versions, dt.date(2026, 2, 1)),
        )
        assert early is not None and early.schedule.name == "office"
        assert late is not None and late.schedule.name == "library"


def test_the_weekend_rule_judges_each_date_by_the_version_in_force(frame_factory: Frame) -> None:
    frame = _break_days(frame_factory)
    assert _case("ahu_cooling_on_weekend", frame, {**CALENDAR, "schedules": [_follows(TEACHING)]}) is None
    params = {**CALENDAR, "schedules": WORK_ORDER}
    case = _case("ahu_cooling_on_weekend", frame, params)
    assert case is not None
    assert {e.start.date() for e in case.episodes} == {dt.date(2026, 1, 4)}
    assert _note("ahu_cooling_on_weekend", case, params) == (
        "Judged against its teaching_break_standby operating schedule "
        "(QA-DOH-B:SCHEDULE:teaching_break_standby, in force from 2026-01-04), read from the graph: "
        "it keeps no hours on Fridays, holidays, campus closures and Saturdays out of term or term Saturdays "
        "or break days. The unit cooled on 1 such day(s): 2026-01-04 (Sunday, break)."
    )


def test_a_ramadan_date_outside_every_version_falls_back(frame_factory: Frame) -> None:
    monday = frame_factory(start="2026-02-23 14:00", hours=3)
    late = _schedule("office_late", {"term": ([390], [960]), "ramadan": ([540], [1020])})
    switched = {
        **CALENDAR,
        "schedules": [_follows(OFFICE, until="2026-02-22"), _follows(late, start="2026-02-23")],
    }
    assert _case("ahu_cooling_ramadan_offhours", monday, switched) is None
    lapsed = {**CALENDAR, "schedules": [_follows(OFFICE, until="2026-02-20")]}
    case = _case("ahu_cooling_ramadan_offhours", monday, lapsed)
    assert case is not None
    note = _note("ahu_cooling_ramadan_offhours", case, lapsed)
    assert note.startswith("No operating schedule was in force on 2026-02-23, so the fallback applied")
    assert "running 3 h past its Ramadan working-hours end of 14:00" in note


def test_the_store_check_finds_overlapping_and_inverted_versions() -> None:
    check = Catalog.load(QUERIES).get("check_schedule_versions").statement
    db = open_store(":memory:")
    merge_nodes(db, Label.AHU, [{"id": "LH-AHU-1"}, {"id": "LH-AHU-2"}])
    merge_nodes(db, Label.OPERATING_SCHEDULE, [{**s, "building": "QA-DOH-B"} for s in (TEACHING, STANDBY)])
    follows = (
        "MATCH (u:AHU {id: $unit}), (s:OperatingSchedule {id: $schedule}) "
        "CREATE (u)-[:FOLLOWS_SCHEDULE {from: $start, until: $until}]->(s)"
    )

    def link(unit: str, schedule: Mapping[str, object], start: str | None, until: str | None) -> None:
        bounds = [dt.date.fromisoformat(d) if d else None for d in (start, until)]
        db.execute(
            follows, {"unit": unit, "schedule": schedule["id"], "start": bounds[0], "until": bounds[1]}
        ).consume()

    link("LH-AHU-1", TEACHING, None, "2026-01-03")
    link("LH-AHU-1", STANDBY, "2026-01-04", None)
    link("LH-AHU-2", TEACHING, None, None)
    assert db.execute(check).fetchall() == []
    link("LH-AHU-2", STANDBY, "2026-01-04", "2026-01-03")
    link("LH-AHU-1", TEACHING, "2026-01-03", "2026-01-03")
    problems = sorted((r["unit"], r["problem"]) for r in db.execute(check).fetchall())
    assert problems == [
        ("LH-AHU-1", "two schedules in force on a common date"),
        ("LH-AHU-2", "from 2026-01-04 is after until 2026-01-03"),
    ]
