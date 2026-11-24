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
