"""Schedule-aware calendar rules: day types from graph events, hours from the unit's schedule."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import cast

import pandas as pd
import pytest

from barid.fdd.config import FddConfig
from barid.fdd.engine import FaultRecord
from barid.fdd.episodes import FaultCase, find_episodes
from barid.fdd.rules import RuleInput, rules_for
from barid.fdd.schedule import DAY_TYPES, read_schedule, site_calendar
from barid.fdd.writer import fault_note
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
    assert _case("ahu_cooling_ramadan_offhours", saturday, {**fallback, "schedule": LIBRARY}) is None
    assert _case("ahu_cooling_on_weekend", saturday, {**fallback, "schedule": LIBRARY}) is None


def test_ramadan_overrun_is_judged_and_described_by_the_schedule(frame_factory: Frame) -> None:
    monday = frame_factory(start="2026-02-23 06:00", hours=11)
    params = {**CALENDAR, "schedule": OFFICE}
    case = _case("ahu_cooling_ramadan_offhours", monday, params)
    assert case is not None and [e.start.hour for e in case.episodes] == [6, 14]
    note = _note("ahu_cooling_ramadan_offhours", case, params)
    assert "office operating schedule (QA-DOH-B:SCHEDULE:office)" in note
    assert "running 3 h past its Ramadan schedule end of 14:00" in note
    assert "starting 3 h before its Ramadan schedule start of 09:00" in note
    fallback = _note("ahu_cooling_ramadan_offhours", case, CALENDAR)
    assert fallback.startswith("No operating schedule is linked")
    assert "past its Ramadan working-hours end of 14:00" in fallback


def test_weekend_rule_judges_the_days_a_schedule_keeps_closed(frame_factory: Frame) -> None:
    term_saturday = frame_factory(start="2026-01-17 08:00", hours=6)
    office = {**CALENDAR, "schedule": OFFICE}
    case = _case("ahu_cooling_on_weekend", term_saturday, office)
    assert case is not None
    note = _note("ahu_cooling_on_weekend", case, office)
    assert (
        "keeps no hours on Fridays, holidays, campus closures and Saturdays out of term or term Saturdays"
        in note
    )
    assert "2026-01-17 (term Saturday)" in note
    assert _case("ahu_cooling_on_weekend", term_saturday, {**CALENDAR, "schedule": LIBRARY}) is None

    sports_day = frame_factory(start="2026-02-10 08:00", hours=6)
    closed = _case("ahu_cooling_on_weekend", sports_day, {**CALENDAR, "schedule": LIBRARY})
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
    params = {**CALENDAR, "schedule": OFFICE}
    case = _case("ahu_cooling_ramadan_offhours", frame_factory(start="2026-02-23 13:00", hours=3), params)
    assert case is not None
    (rule,) = rules_for(["ahu_cooling_ramadan_offhours"])
    context = _note("ahu_cooling_ramadan_offhours", case, params)
    record = FaultRecord(rule, "ADM-AHU-1", case, 0.4, "medium", "resolved", context=context)
    note = fault_note(record, ["ADM-L0-Z1"])
    assert f"{case.last_seen:%Y-%m-%d %H:%M}. {context} Likely causes:" in note
    assert "running 2 h past its Ramadan schedule end of 14:00" in note
