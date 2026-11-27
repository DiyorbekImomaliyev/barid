"""The saving estimator and the resolver, on the committed campus bundle.

Fault ids come from the store, and the assertions check the documented formulas against the
estimate's own inputs rather than fixed numbers, so the tests survive a rebuild of the bundle.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
import relate

from barid.agent.diagnosis import AgentReport
from barid.agent.guard import READ_CYPHER
from barid.agent.resolve import cited_ids, resolve
from barid.agent.savings import STANDBY_FRACTION, STANDBY_RANGE, EstimateError, estimate
from barid.agent.session import ToolCall
from barid.catalog import Catalog
from barid.store import open_store


def test_zone_standby_is_area_share_times_fraction(
    bundle_db: relate.Connection, catalog: Catalog, fault_of: Callable[..., str]
) -> None:
    ids = [fault_of("zone_overcooled_unscheduled", z) for z in ("LH-L1-Z3", "LH-L1-Z4")]
    result = estimate(bundle_db, catalog, ids)
    assert result.measure == "zone_standby" and result.building == "QA-DOH-LH" and result.simulated
    zones = result.inputs["zones"]
    assert [z["zone"] for z in zones] == ["LH-L1-Z3", "LH-L1-Z4"]
    share = sum(z["building_kwh"] * z["unscheduled_area_m2"] / z["building_area_m2"] for z in zones)
    assert result.kwh == pytest.approx(share * STANDBY_FRACTION, rel=1e-4)
    assert result.kwh_low == pytest.approx(share * STANDBY_RANGE[0], rel=1e-4)
    assert result.kwh_high == pytest.approx(share * STANDBY_RANGE[1], rel=1e-4)
    assert result.label == "estimate" and any("screening assumption" in a for a in result.assumptions)
    assert estimate(bundle_db, catalog, list(reversed(ids))) == result  # order-free, deterministic id


def test_the_longest_episode_of_a_zone_sets_the_window(
    bundle_db: relate.Connection, catalog: Catalog, fault_of: Callable[..., str]
) -> None:
    rows = bundle_db.execute(
        "MATCH (f:Fault {rule_id: 'zone_overcooled_unscheduled'})-[:ON]->(:Zone {id: 'LH-L1-Z3'}) "
        "RETURN f.id AS id, f.active_minutes AS m ORDER BY m DESC LIMIT 10"
    ).fetchall()
    if len(rows) < 2:
        pytest.skip("one episode only")
    result = estimate(bundle_db, catalog, [str(r["id"]) for r in rows])
    assert result.inputs["zones"][0]["fault"] == rows[0]["id"]


def test_weekend_schedule_compares_closed_days(
    bundle_db: relate.Connection, catalog: Catalog, fault_of: Callable[..., str]
) -> None:
    result = estimate(bundle_db, catalog, [fault_of("ahu_cooling_on_weekend", "ENG-AHU-1")])
    assert result.measure == "weekend_schedule" and result.building == "QA-DOH-ENG"
    assert result.kwh is not None and result.kwh_low is not None and result.kwh_high is not None
    assert 0 < result.kwh_low <= result.kwh <= result.kwh_high <= result.inputs["inside_kwh"]
    assert result.inputs["affected_days"] > 0 and result.inputs["comparison_days"] > 0
    assert "closed days" in result.period


def test_ramadan_schedule_compares_ramadan_working_days(
    bundle_db: relate.Connection, catalog: Catalog, fault_of: Callable[..., str]
) -> None:
    result = estimate(bundle_db, catalog, [fault_of("ahu_cooling_ramadan_offhours", "ADM-AHU-1")])
    assert result.measure == "ramadan_schedule" and "Ramadan working days" in result.method
    assert result.kwh is not None and result.kwh >= 0


# Two AHUs in one building: A1 follows a schedule with Saturday hours, A2 one closed on
# Saturdays. Inside the March window are two closed days at 500 kWh and two term Saturdays at
# 900 kWh; outside it, five closed days at 100 kWh and five Saturdays at 800 kWh.
SCHEDULED_GRAPH = """
CREATE (s:Site {id: 'S', weekend_dows: [5, 6], simulated: true}), (b:Building {id: 'B'})-[:LOCATED_AT]->(s),
       (b)-[:HAS_FLOOR]->(:Floor {id: 'F'})-[:HAS_ZONE]->(z:Zone {id: 'Z'}),
       (m:Meter {id: 'M', kind: 'chilledwater', unit: 'kWh_th'})-[:METERS]->(b)
WITH z, b, m
UNWIND [['A1', [540], [1020]], ['A2', [], []]] AS unit
CREATE (a:AHU {id: unit[0]})-[:FEEDS]->(:VAV {id: unit[0] + '-V'})-[:SERVES]->(z),
       (f:Fault {id: 'ahu_cooling_on_weekend:' + unit[0], rule_id: 'ahu_cooling_on_weekend', status: 'open',
                 severity: 0.5, first_seen: localdatetime('2025-03-07T07:00'),
                 last_seen: localdatetime('2025-03-15T18:00')}),
       (f)-[:ON]->(a), (f)-[:SYMPTOM_IN]->(z),
       (a)-[:FOLLOWS_SCHEDULE]->(:OperatingSchedule {
         id: 'B:SCHEDULE:' + unit[0], name: unit[0], building: 'B',
         precedence: ['closed', 'saturday', 'ramadan', 'term', 'break'],
         closed_start_min: [], closed_end_min: [], saturday_start_min: unit[1], saturday_end_min: unit[2],
         ramadan_start_min: [540], ramadan_end_min: [840], term_start_min: [420], term_end_min: [1200],
         break_start_min: [450], break_end_min: [930]})
WITH DISTINCT m
UNWIND [['2025-03-07', 5, 'closed', 500.0], ['2025-03-14', 5, 'closed', 500.0],
        ['2025-03-08', 6, 'saturday', 900.0], ['2025-03-15', 6, 'saturday', 900.0],
        ['2025-01-03', 5, 'closed', 100.0], ['2025-01-10', 5, 'closed', 100.0],
        ['2025-01-17', 5, 'closed', 100.0], ['2025-01-24', 5, 'closed', 100.0],
        ['2025-01-31', 5, 'closed', 100.0],
        ['2025-01-04', 6, 'saturday', 800.0], ['2025-01-11', 6, 'saturday', 800.0],
        ['2025-01-18', 6, 'saturday', 800.0], ['2025-01-25', 6, 'saturday', 800.0],
        ['2025-02-01', 6, 'saturday', 800.0]] AS d
CREATE (m)-[:HAS_DAY]->(:DayProfile {id: 'M:' + d[0], day: date(d[0]), dow: d[1], day_type: d[2],
                                     season: 'cool', kwh: d[3],
                                     shape: vector([h IN range(1, 24) | 1.0 / 24], 24, FLOAT32)})
"""


def test_weekend_schedule_judges_the_days_the_units_schedule_keeps_closed(catalog: Catalog) -> None:
    db = open_store(":memory:")
    db.execute(SCHEDULED_GRAPH).consume()
    with_saturdays = estimate(db, catalog, ["ahu_cooling_on_weekend:A1"])
    assert with_saturdays.inputs["schedule"] == "B:SCHEDULE:A1"
    assert with_saturdays.inputs["affected_days"] == 2 and with_saturdays.inputs["comparison_days"] == 5
    assert with_saturdays.kwh == 2 * (500 - 100)
    assert any("keeps no hours for: closed." in a for a in with_saturdays.assumptions)

    closed_saturdays = estimate(db, catalog, ["ahu_cooling_on_weekend:A2"])
    assert closed_saturdays.inputs["affected_days"] == 4 and closed_saturdays.inputs["comparison_days"] == 10
    assert closed_saturdays.kwh == 2 * (500 - 450) + 2 * (900 - 450)  # median of 100s and 800s is 450
    with pytest.raises(EstimateError, match="different operating schedules"):
        estimate(db, catalog, ["ahu_cooling_on_weekend:A1", "ahu_cooling_on_weekend:A2"])

    db.execute("MATCH (:AHU)-[r:FOLLOWS_SCHEDULE]->() DELETE r").consume()
    fallback = estimate(db, catalog, ["ahu_cooling_on_weekend:A1"])
    assert fallback.inputs["schedule"] is None and fallback.kwh == closed_saturdays.kwh
    assert any("follows no operating schedule" in a for a in fallback.assumptions)


# A work order moves A1 from its schedule with Saturday hours to the building's schedule closed
# on Saturdays (A2's) from 2025-03-10: the Saturday of 03-08 is open, that of 03-15 closed.
VERSIONED = """
MATCH (a:AHU {id: 'A1'})-[old:FOLLOWS_SCHEDULE]->(:OperatingSchedule),
      (s2:OperatingSchedule {id: 'B:SCHEDULE:A2'})
SET old.until = date('2025-03-09')
CREATE (a)-[:FOLLOWS_SCHEDULE {from: date('2025-03-10')}]->(s2)
"""


def test_weekend_schedule_judges_each_day_by_the_version_in_force(catalog: Catalog) -> None:
    db = open_store(":memory:")
    db.execute(SCHEDULED_GRAPH).consume()
    db.execute(VERSIONED).consume()
    result = estimate(db, catalog, ["ahu_cooling_on_weekend:A1"])
    # inside: two closed days and the closed Saturday of 03-15; outside: January's closed days
    # (the old version keeps Saturday hours, so January's Saturdays are no comparison)
    assert result.inputs["affected_days"] == 3 and result.inputs["comparison_days"] == 5
    assert result.kwh == 2 * (500 - 100) + (900 - 100)
    assert result.inputs["schedule"] == (
        "B:SCHEDULE:A1, in force until 2025-03-09; B:SCHEDULE:A2, in force from 2025-03-10"
    )
    [closed] = [a for a in result.assumptions if a.startswith("Closed days are")]
    assert "B:SCHEDULE:A1, in force until 2025-03-09: closed;" in closed
    assert "B:SCHEDULE:A2, in force from 2025-03-10: closed, saturday)" in closed


def test_fault_detail_shows_the_schedule_the_unit_is_judged_by(
    catalog: Catalog, bundle_db: relate.Connection, fault_of: Callable[..., str]
) -> None:
    db = open_store(":memory:")
    db.execute(SCHEDULED_GRAPH).consume()
    detail = catalog.get("agent_fault_detail").statement
    [row] = db.execute(detail, {"fault": "ahu_cooling_on_weekend:A1"}).fetchall()
    [schedule] = row["schedules"]
    assert schedule["unit"] == "A1" and schedule["schedule"] == "B:SCHEDULE:A1"
    assert schedule["from"] is None and schedule["until"] is None  # unversioned: in force always
    hours = {h["day_type"]: h["hours"] for h in schedule["hours"]}
    assert [h["day_type"] for h in schedule["hours"]] == ["closed", "saturday", "ramadan", "term", "break"]
    assert hours["closed"] == [] and hours["saturday"] == ["09:00-17:00"]
    assert hours["break"] == ["07:30-15:30"]

    zone = fault_of("zone_overcooled_unscheduled", "LH-L1-Z3")
    serving = bundle_db.execute(
        "MATCH (u)-[:FEEDS|SERVES*1..2]->(:Zone {id: 'LH-L1-Z3'}) MATCH (u)-[:FOLLOWS_SCHEDULE]->() "
        "RETURN DISTINCT u.id AS id ORDER BY id"
    ).fetchall()
    [row] = bundle_db.execute(detail, {"fault": zone}).fetchall()
    assert [s["unit"] for s in row["schedules"]] == [r["id"] for r in serving]


def test_fault_detail_shows_the_schedule_versions_in_force_during_the_fault(catalog: Catalog) -> None:
    db = open_store(":memory:")
    db.execute(SCHEDULED_GRAPH).consume()
    db.execute(VERSIONED).consume()
    detail = catalog.get("agent_fault_detail").statement

    def shown() -> list[tuple[str, str | None, str | None]]:
        [row] = db.execute(detail, {"fault": "ahu_cooling_on_weekend:A1"}).fetchall()
        return [(s["schedule"], s["from"], s["until"]) for s in row["schedules"]]

    # the fault runs 2025-03-07 to 2025-03-15, across the change of 2025-03-10
    assert shown() == [("B:SCHEDULE:A1", None, "2025-03-09"), ("B:SCHEDULE:A2", "2025-03-10", None)]
    db.execute(
        "MATCH (:AHU {id: 'A1'})-[v:FOLLOWS_SCHEDULE]->(s) "
        "SET v.until = CASE WHEN v.until IS NULL THEN null ELSE date('2025-03-31') END, "
        "v.from = CASE WHEN v.from IS NULL THEN null ELSE date('2025-04-01') END"
    ).consume()
    assert shown() == [("B:SCHEDULE:A1", None, "2025-03-31")]  # a change after the fault is not shown


@pytest.mark.parametrize("rule", ["ets_low_delta_t", "ahu_sat_high_cooling_saturated"])
def test_capacity_faults_are_not_estimable(
    bundle_db: relate.Connection, catalog: Catalog, fault_of: Callable[..., str], rule: str
) -> None:
    result = estimate(bundle_db, catalog, [fault_of(rule)])
    assert result.kwh is None and result.measure is None and result.reason


def test_estimator_refuses_what_it_cannot_do(
    bundle_db: relate.Connection, catalog: Catalog, fault_of: Callable[..., str]
) -> None:
    with pytest.raises(EstimateError, match="at least one"):
        estimate(bundle_db, catalog, [])
    with pytest.raises(EstimateError, match="unknown fault ids"):
        estimate(bundle_db, catalog, ["no-such-fault"])
    weekend = fault_of("ahu_cooling_on_weekend")
    zone = fault_of("zone_overcooled_unscheduled", "LH-L1-Z3")
    with pytest.raises(EstimateError, match="different measures"):
        estimate(bundle_db, catalog, [weekend, zone])
    with pytest.raises(EstimateError, match="cannot be estimated"):
        estimate(bundle_db, catalog, [weekend, fault_of("ets_low_delta_t")])
    other = bundle_db.execute(
        "MATCH (f:Fault {rule_id: 'zone_overcooled_unscheduled'})-[:ON]->(z:Zone) "
        "WHERE NOT z.id STARTS WITH 'LH-' RETURN f.id AS id LIMIT 1"
    ).fetchall()
    if other:
        with pytest.raises(EstimateError, match="different buildings"):
            estimate(bundle_db, catalog, [zone, str(other[0]["id"])])


def _call(n: int, query_id: str, params: dict[str, Any], *, error: str | None = None) -> ToolCall:
    return ToolCall(
        n=n,
        tool=READ_CYPHER,
        input={"statement": query_id, "parameters": params},
        decision="allow",
        reason="",
        query_id=query_id,
        params=params,
        row_count=3,
        digest=f"sha256:{n}",
        error=error,
    )


def test_resolve_attaches_facts_from_code(
    bundle_db: relate.Connection, catalog: Catalog, fault_of: Callable[..., str]
) -> None:
    weekend = fault_of("ahu_cooling_on_weekend", "ENG-AHU-1")
    saving = estimate(bundle_db, catalog, [weekend])
    faults_params = {
        "building": "QA-DOH-ENG",
        "rule": None,
        "status": None,
        "since": None,
        "until": None,
        "limit": 9,
    }
    calls = [
        _call(1, "agent_faults", faults_params),
        _call(2, "agent_fault_detail", {"fault": weekend}, error="boom"),
        _call(3, "mv_outcomes", {"limit": 5}),
    ]
    report = AgentReport.model_validate(
        {
            "building": "QA-DOH-ENG",
            "summary": "s",
            "open_questions": ["q"],
            "findings": [
                {
                    "claim": "weekend cooling",
                    "fault_ids": [weekend],
                    "entity_ids": ["ENG-AHU-1", "ENG-AHU-9"],
                    "evidence": [
                        {"query_id": "agent_faults", "params": {"building": "QA-DOH-ENG", "limit": 9}},
                        {"query_id": "agent_fault_detail", "params": {"fault": weekend}},
                        {"query_id": "agent_calendar", "params": {}},
                    ],
                    "recommended_action": "fix the schedule",
                    "estimate_id": saving.estimate_id,
                    "confidence": 0.8,
                },
                {
                    "claim": "standby saved energy",
                    "fault_ids": [],
                    "entity_ids": ["I1"],
                    "evidence": [{"query_id": "mv_outcomes", "params": {"limit": 5}}],
                    "recommended_action": "keep it",
                    "estimate_id": "EST-missing",
                    "confidence": 0.9,
                },
            ],
        }
    )
    assert cited_ids(report)[:2] == ["QA-DOH-ENG", weekend]
    diagnosis = resolve(
        report, calls, {saving.estimate_id: saving}, bundle_db, catalog, question="q", model="m"
    )
    first, second = diagnosis.findings
    severity = bundle_db.execute("MATCH (f:Fault {id: $id}) RETURN f.severity AS s LIMIT 1", {"id": weekend})
    assert first.severity == severity.fetchall()[0]["s"] and first.severity_level
    assert [e.call for e in first.evidence] == [1, None, None]  # an errored call backs nothing
    assert first.evidence[0].params == faults_params and first.backed
    assert first.saving == saving and first.unknown_ids == ["ENG-AHU-9"]
    assert first.path[-1] == "ENG-AHU-1" and first.path[0] == "DCP-1"
    assert len(first.issues) == 2
    assert second.severity is None and second.saving is None and second.path == []
    assert "EST-missing was not produced" in second.issues[0]
    outcomes = bundle_db.execute(
        "MATCH (:Intervention {id: 'I1'})-[:VERIFIED_BY]->(o) RETURN o.id AS id"
    ).fetchall()
    assert [o.intervention for o in second.outcomes] == (["I1"] if outcomes else [])
    assert diagnosis.issues == []


def test_resolve_flags_an_unknown_building_and_a_missing_report(
    bundle_db: relate.Connection, catalog: Catalog, fault_of: Callable[..., str]
) -> None:
    report = AgentReport(building="NOWHERE", summary="s", findings=[], open_questions=[])
    assert resolve(report, [], {}, bundle_db, catalog, question="q", model="m").issues == [
        "building 'NOWHERE' is not in the graph"
    ]
    empty = resolve(None, [], {}, bundle_db, catalog, question="q", model="m", report_error="stopped")
    assert empty.issues == ["stopped"] and empty.findings == []
