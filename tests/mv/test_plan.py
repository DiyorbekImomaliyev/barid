"""The M&V plan: where a fix acts, when it acts, and freezing it on the work order."""

from __future__ import annotations

import dataclasses
import datetime as dt
from collections.abc import Iterator
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
import relate
import yaml

from barid.mv.cli import PlanSource
from barid.mv.hooks import RECORDED_PLAN_STORES, plan_source
from barid.mv.plan import (
    BUILDING,
    CANDIDATES,
    HOTEL_CANDIDATES,
    PLACEBO_CONFORMAL,
    UNIT,
    Hours,
    MVPlan,
    PlanChangedError,
    PlanError,
    Window,
    calibration_key,
    campus_day_types,
    derive_plan,
    freeze_plan,
    frozen_plan,
    span_mask,
)
from barid.paths import BuildContext
from barid.store import open_store

REPO = Path(__file__).resolve().parents[2]
DOHA = ZoneInfo("Asia/Qatar")
TERM, BREAK = Hours("term", 360, 1230), Hours("break", 420, 900)

# A building with two air-handling units on one ETS. AHU-1 serves Z1 and Z2 through VAV boxes,
# AHU-2 serves Z3. Both follow "teaching" until 2025-12-31 and "teaching_setback" (the same hours,
# a break-day setback) from 2026-01-01.
_GRAPH = """
CREATE (b:Building {id: 'B1'}), (s:Site {id: 'S1'}), (w:WeatherStation {id: 'WS'}),
       (e:ETS {id: 'ETS-B1'}), (a1:AHU {id: 'AHU-1'}), (a2:AHU {id: 'AHU-2'}),
       (v1:VAV {id: 'Z1-VAV'}), (v2:VAV {id: 'Z2-VAV'}), (v3:VAV {id: 'Z3-VAV'}),
       (z1:Zone {id: 'Z1'}), (z2:Zone {id: 'Z2'}), (z3:Zone {id: 'Z3'}), (r1:Room {id: 'R1'}),
       (mb:Meter {id: 'B1-M-CHW', kind: 'chilledwater', unit: 'kWh_th'}),
       (me:Meter {id: 'B1-M-ELEC', kind: 'electricity', unit: 'kWh'}),
       (m1:Meter {id: 'AHU-1-M-CHW', kind: 'chilledwater', unit: 'kWh_th'}),
       (m2:Meter {id: 'AHU-2-M-CHW', kind: 'chilledwater', unit: 'kWh_th'}),
       (old:OperatingSchedule {id: 'B1:teaching', name: 'teaching', building: 'B1', precedence: [],
         term_start_min: [360],
         term_end_min: [1230], break_start_min: [420], break_end_min: [900], closed_start_min: [],
         closed_end_min: [], saturday_start_min: [], saturday_end_min: [], ramadan_start_min: [],
         ramadan_end_min: []}),
       (new:OperatingSchedule {id: 'B1:teaching_setback', name: 'teaching_setback', building: 'B1',
         precedence: [],
         term_start_min: [360], term_end_min: [1230], break_start_min: [420], break_end_min: [900],
         break_setback_c: 28.0, closed_start_min: [], closed_end_min: [], saturday_start_min: [],
         saturday_end_min: [], ramadan_start_min: [], ramadan_end_min: []}),
       (b)-[:LOCATED_AT]->(s), (s)-[:NEAREST_STATION]->(w), (e)-[:SERVES_BUILDING]->(b),
       (e)-[:CHW_SUPPLIES]->(a1), (e)-[:CHW_SUPPLIES]->(a2),
       (a1)-[:FEEDS]->(v1), (a1)-[:FEEDS]->(v2), (a2)-[:FEEDS]->(v3),
       (v1)-[:SERVES]->(z1), (v2)-[:SERVES]->(z2), (v3)-[:SERVES]->(z3), (z1)-[:HAS_ROOM]->(r1),
       (mb)-[:METERS]->(b), (me)-[:METERS]->(b), (m1)-[:METERS]->(a1), (m2)-[:METERS]->(a2),
       (a1)-[:FOLLOWS_SCHEDULE {until: date('2025-12-31')}]->(old),
       (a2)-[:FOLLOWS_SCHEDULE {until: date('2025-12-31')}]->(old),
       (a1)-[:FOLLOWS_SCHEDULE {from: date('2026-01-01')}]->(new),
       (a2)-[:FOLLOWS_SCHEDULE {from: date('2026-01-01')}]->(new)
"""


def _work_order(db: relate.Connection, wid: str, start: str, applied: list[str], **params: str) -> None:
    db.execute(
        "CREATE (i:Intervention {id: $id, action: 'fix', status: 'approved', building: 'B1', "
        "start: date($start), mv_baseline_start: '2024-01-01', mv_baseline_end: '2024-12-31', "
        "mv_reporting_start: $start, mv_reporting_end: '2026-10-31'}) "
        "SET i += $params "
        "WITH i UNWIND $applied AS target MATCH (x {id: target}) CREATE (i)-[:APPLIED_TO]->(x)",
        {"id": wid, "start": start, "applied": applied, "params": params},
    ).consume()


@pytest.fixture
def graph() -> Iterator[relate.Connection]:
    db = open_store(":memory:")
    db.execute(_GRAPH).consume()
    _work_order(db, "ZONE", "2025-01-12", ["Z1", "R1"])
    _work_order(db, "BOX", "2025-01-12", ["Z1-VAV", "Z2"])
    _work_order(db, "BOTH", "2025-01-12", ["Z1", "Z3"])
    _work_order(
        db,
        "SETBACK",
        "2026-01-01",
        ["AHU-1", "AHU-2", "Z1"],
        param_schedule="teaching_setback",
        param_replaces="teaching",
    )
    db.execute("CREATE (:Intervention {id: 'NOPERIOD', action: 'fix', status: 'proposed'})").consume()
    yield db
    db.close()


def test_a_fix_on_one_units_zones_is_measured_on_that_units_meter(graph: relate.Connection) -> None:
    for wid in ("ZONE", "BOX"):
        plan = derive_plan(graph, wid)
        assert (plan.meter, plan.option, plan.role) == ("AHU-1-M-CHW", "B", UNIT)
        assert plan.building_meter == "B1-M-CHW"
        assert plan.temperature == "WS.OAT" and plan.humidity == "WS.OA_RH"
        assert plan.interval_method == PLACEBO_CONFORMAL
        assert plan.window == Window((BREAK, TERM))  # while the unit runs: every day type with hours
        assert plan.reporting == (dt.date(2025, 1, 12), dt.date(2026, 10, 31))


def test_a_fix_on_two_units_is_measured_on_the_building(graph: relate.Connection) -> None:
    plan = derive_plan(graph, "BOTH")
    assert (plan.meter, plan.option, plan.role, plan.building_meter) == ("B1-M-CHW", "C", BUILDING, "")


def test_a_schedule_change_acts_where_its_new_version_differs(graph: relate.Connection) -> None:
    plan = derive_plan(graph, "SETBACK")
    assert plan.meter == "B1-M-CHW"
    assert plan.window == Window((BREAK,))
    assert plan.window.key == "break 07:00-15:00"
    assert plan.window.day_types == ("break",)


def test_a_hotel_plan_declares_the_hotels_candidates_and_has_no_calendar_window(
    graph: relate.Connection,
) -> None:
    graph.execute("MATCH ()-[r:FOLLOWS_SCHEDULE]->() DELETE r").consume()
    plan = derive_plan(graph, "ZONE", twin="hotel")
    assert (plan.meter, plan.option, plan.role, plan.twin) == ("AHU-1-M-CHW", "B", UNIT, "hotel")
    assert plan.candidates == tuple(c.name for c in HOTEL_CANDIDATES)
    assert plan.window == Window() and plan.calibration_key == "every hour, every day"
    assert plan.calibration == (
        "hotel air_unit placebo units, every hour, every day, its own weather years left out"
    )
    assert plan.features == ("outdoor dry-bulb temperature", "outdoor humidity ratio")
    assert derive_plan(graph, "ZONE").candidates == tuple(c.name for c in CANDIDATES)
    with pytest.raises(PlanError, match="no placebo twin"):
        derive_plan(graph, "ZONE", twin="ship")


def test_a_work_order_without_periods_has_no_plan(graph: relate.Connection) -> None:
    with pytest.raises(PlanError, match="no baseline or reporting period"):
        derive_plan(graph, "NOPERIOD")
    with pytest.raises(LookupError):
        derive_plan(graph, "MISSING")


def test_the_window_keeps_the_hours_a_day_type_acts_in() -> None:
    index = pd.date_range("2025-03-02", periods=48, freq="h", tz=DOHA)
    types = np.array(["break"] * 24 + ["term"] * 24, dtype=object)
    inside = Window((BREAK,)).mask(index, types)
    assert [t.hour for t in index[inside]] == list(range(7, 15))
    both = Window((BREAK, Hours("term", 360, 1230))).mask(index, types)
    assert int(both.sum()) == 8 + 15  # 06:00-20:30 overlaps the hours 06 to 20
    assert Window().mask(index, types).all()
    with pytest.raises(PlanError, match="saturday"):
        Window((Hours("saturday", 0, 60),)).mask(index, types)


def test_day_types_rank_ramadan_above_term_and_break() -> None:
    scenario = yaml.safe_load((REPO / "src/barid/twin/scenarios/doha_campus.yaml").read_text())
    index = pd.date_range("2025-01-01", "2025-12-31 23:00", freq="h", tz=DOHA)
    types = dict(zip(index, campus_day_types(index, scenario).tolist(), strict=True))
    assert set(types.values()) == {"closed", "ramadan", "term", "break"}
    assert types[pd.Timestamp("2025-03-10 10:00", tz=DOHA)] == "ramadan"  # Ramadan 1446, a Monday
    assert types[pd.Timestamp("2025-01-03 10:00", tz=DOHA)] == "closed"  # a Friday


def test_a_reporting_period_is_laid_on_a_placebo_year_by_month_and_day() -> None:
    index = pd.date_range("2025-01-01", "2025-12-31", freq="D", tz=DOHA)
    inside = span_mask(index, (dt.date(2026, 1, 4), dt.date(2026, 10, 31)))
    days = [t.date() for t in index[inside]]
    assert (days[0], days[-1]) == (dt.date(2025, 1, 4), dt.date(2025, 10, 31))
    wrapped = span_mask(index, (dt.date(2025, 11, 1), dt.date(2026, 2, 28)))
    assert int(wrapped.sum()) == 30 + 31 + 31 + 28
    assert span_mask(index, (dt.date(2025, 1, 12), dt.date(2026, 1, 11))).all()
    assert calibration_key(Window((BREAK,)), (dt.date(2026, 1, 4), dt.date(2026, 10, 31))) == (
        "break 07:00-15:00, days 01-04..10-31"
    )


def test_a_plan_survives_its_json(graph: relate.Connection) -> None:
    plan = dataclasses.replace(derive_plan(graph, "ZONE"), mds_kwh=1234.56)
    again = MVPlan.from_json(plan.as_json())
    assert again == dataclasses.replace(plan, mds_kwh=1234.6)
    assert again.digest == plan.digest
    assert "outdoor humidity ratio" in plan.features
    assert plan.model.startswith("lowest baseline CV(RMSE)")


def _frozen_props(db: relate.Connection, wid: str) -> dict[str, object]:
    rows = db.execute(
        "MATCH (i:Intervention {id: $id}) OPTIONAL MATCH (i)-[:BOUNDED_BY]->(m:Meter) "
        "RETURN i.mv_option AS option, i.acts_on AS acts_on, i.mv_plan_version AS version, "
        "toString(i.plan_frozen_at) AS at, collect(m.id) AS meters",
        {"id": wid},
    ).fetchall()
    return dict(rows[0])


def test_a_frozen_plan_cannot_be_changed_only_succeeded(graph: relate.Connection) -> None:
    plan = derive_plan(graph, "ZONE")
    approved = dt.datetime(2025, 1, 12, tzinfo=DOHA)
    first = freeze_plan(graph, plan, at=approved)
    assert first.version == 1 and first.history == ()
    assert _frozen_props(graph, "ZONE") == {
        "option": "B",
        "acts_on": ["break", "term"],
        "version": 1,
        "at": "2025-01-12T00:00:00+03:00",
        "meters": ["AHU-1-M-CHW"],
    }
    assert freeze_plan(graph, plan, at=approved + dt.timedelta(days=300)) == first  # the same plan: no change

    tuned = dataclasses.replace(plan, meter="B1-M-CHW", option="C", role=BUILDING, building_meter="")
    with pytest.raises(PlanChangedError, match="version 1"):
        freeze_plan(graph, tuned, at=approved + dt.timedelta(days=300))
    stored = frozen_plan(graph, "ZONE")
    assert stored is not None and stored.plan == plan  # the refusal left the frozen plan as it was

    later = dt.datetime(2025, 11, 1, tzinfo=DOHA)
    second = freeze_plan(graph, tuned, at=later, new_version=True)
    assert (second.version, second.history) == (2, (plan.digest,))
    props = _frozen_props(graph, "ZONE")
    assert props["meters"] == ["B1-M-CHW"] and props["at"] == "2025-11-01T00:00:00+03:00"


def test_freezing_keeps_the_approval_time(graph: relate.Connection) -> None:
    graph.execute(
        "MATCH (i:Intervention {id: 'BOTH'}) SET i.plan_frozen_at = datetime('2025-01-05T09:30:00+03:00')"
    ).consume()
    frozen = freeze_plan(graph, derive_plan(graph, "BOTH"), at=dt.datetime(2025, 1, 12, tzinfo=DOHA))
    assert frozen.frozen_at == "2025-01-05T09:30:00+03:00"
    with pytest.raises(ValueError, match="offset"):
        freeze_plan(graph, derive_plan(graph, "BOTH"), at=dt.datetime(2025, 1, 12))


def test_the_recorded_snapshot_keeps_its_scenario_plan(tmp_path: Path) -> None:
    """The six recorded sessions read the 2025 snapshot's Outcome; it stays on the plan they saw."""

    def ctx(store_id: str, **params: str) -> BuildContext:
        return BuildContext(store_id, tmp_path, tmp_path / "w", tmp_path / "d", params)

    assert "qa-doh-campus-2025" in RECORDED_PLAN_STORES
    assert plan_source(ctx("qa-doh-campus-2025")) is PlanSource.SCENARIO
    assert plan_source(ctx("qa-doh-campus")) is PlanSource.GRAPH
    assert plan_source(ctx("qa-doh-campus-2025", mv_plan="graph")) is PlanSource.GRAPH
