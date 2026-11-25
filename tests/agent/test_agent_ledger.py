"""The judgment ledger on an in-memory store: write, approve, grade, and the two queries."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
import relate

from barid.agent.diagnosis import Diagnosis, Evidence, Finding
from barid.agent.guard import READ_CYPHER
from barid.agent.ledger import approve, clear_agent_ledger, grade, judgment_id, write_judgments
from barid.agent.savings import SavingEstimate
from barid.agent.session import SessionRecord, ToolCall, Usage
from barid.catalog import Catalog

FAULT = "zone_overcooled_unscheduled:Z1:1"


def _saving() -> SavingEstimate:
    return SavingEstimate(
        estimate_id="EST-1",
        measure="zone_standby",
        fault_ids=[FAULT],
        building="B",
        kwh=144000.0,
        kwh_low=103000.0,
        kwh_high=185000.0,
        period="per year",
        method="m",
        inputs={"zones": [{"zone": "Z1", "fault": FAULT, "unscheduled_area_m2": 120.0}]},
        assumptions=[],
        simulated=True,
    )


def _finding(
    claim: str, *, entity_ids: list[str], saving: SavingEstimate | None, call: int | None
) -> Finding:
    return Finding(
        claim=claim,
        fault_ids=[FAULT],
        entity_ids=entity_ids,
        evidence=[
            Evidence(
                query_id="agent_zone_occupancy",
                params={"building": "B", "limit": 5},
                call=call,
                row_count=None if call is None else 4,
                digest=None if call is None else "sha256:d",
            )
        ],
        recommended_action="Put Z1 into standby when no class is scheduled.",
        confidence=0.8,
        severity=0.7,
        severity_level="high",
        saving=saving,
        outcomes=[],
        path=["Z1"],
        unknown_ids=[i for i in entity_ids if i == "GHOST"],
        issues=[],
    )


def _record() -> SessionRecord:
    findings = [
        _finding("Z1 is cooled while empty.", entity_ids=["Z1", "GHOST", "I1"], saving=_saving(), call=2),
        _finding("A1 serves it.", entity_ids=["A1"], saving=None, call=None),
        _finding("Watch Z1 every week.", entity_ids=["Z1"], saving=_saving(), call=2),
    ]
    return SessionRecord(
        id="s1",
        question_id="s1",
        question="Why is Z1 cold?",
        model="claude-opus-5-5",
        prompt_hash="sha256:p",
        store="mem",
        explore=False,
        created_at="2026-01-02T03:04:05+00:00",
        sdk_version="0",
        tool_calls=[
            ToolCall(n=1, tool=READ_CYPHER, input={}, decision="deny", reason="r"),
            ToolCall(
                n=2,
                tool=READ_CYPHER,
                input={},
                decision="allow",
                reason="ok",
                query_id="agent_zone_occupancy",
                params={"building": "B", "limit": 5},
                row_count=4,
                digest="sha256:d",
            ),
        ],
        estimates=[_saving()],
        report=None,
        diagnosis=Diagnosis(
            question="Why is Z1 cold?",
            model="claude-opus-5-5",
            building="B",
            summary="s",
            findings=findings,
            open_questions=[],
            issues=[],
        ),
        usage=Usage(),
    )


def _one(db: relate.Connection, statement: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    rows = db.execute(statement, params or {}).fetchall()
    assert len(rows) == 1, rows
    return dict(rows[0])


def test_writing_a_session_creates_the_ledger_and_is_idempotent(ledger_db: relate.Connection) -> None:
    record = _record()
    ids = write_judgments(ledger_db, record)
    assert ids == [
        judgment_id("s1", 0, "Z1 is cooled while empty."),
        judgment_id("s1", 1, "A1 serves it."),
        judgment_id("s1", 2, "Watch Z1 every week."),
    ]
    assert write_judgments(ledger_db, record) == ids
    first = _one(ledger_db, "MATCH (j:Judgment {id: $id}) RETURN properties(j) AS p", {"id": ids[0]})["p"]
    assert (
        first["status"] == "proposed"
        and first["model"] == "claude-opus-5-5"
        and first["prompt_hash"] == "sha256:p"
    )
    assert first["estimated_kwh"] == 144000.0 and first["severity"] == 0.7 and first["backed"]
    assert first["saving_status"] == "quantified" and first["saving_note"].startswith("EST-1 zone_standby")
    about = ledger_db.execute(
        "MATCH (:Judgment {id: $id})-[:ABOUT]->(x) RETURN x.id AS id ORDER BY id", {"id": ids[0]}
    )
    assert [r["id"] for r in about.fetchall()] == ["I1", "Z1", FAULT]  # GHOST does not exist
    run = _one(
        ledger_db,
        "MATCH (:Judgment {id: $id})-[:EVIDENCED_BY]->(q:QueryRun) RETURN properties(q) AS p",
        {"id": ids[0]},
    )["p"]
    assert (
        run["id"] == "QR-s1-2"
        and run["query_id"] == "agent_zone_occupancy"
        and run["rows_hash"] == "sha256:d"
    )
    assert run["params_json"] == '{"building":"B","limit":5}' and run["row_count"] == 4
    assert (
        _one(
            ledger_db, "MATCH (:Judgment {id: $id})-[:EVIDENCED_BY]->(q) RETURN count(q) AS n", {"id": ids[1]}
        )["n"]
        == 0
    )
    plan = _one(
        ledger_db,
        "MATCH (:Judgment {id: $id})-[:RECOMMENDS]->(i) RETURN properties(i) AS p,"
        " COLLECT { MATCH (i)-[:APPLIED_TO]->(t) RETURN t.id } AS targets",
        {"id": ids[0]},
    )
    assert (
        plan["p"]["status"] == "proposed"
        and plan["p"]["measure"] == "zone_standby"
        and plan["p"]["saving_status"] == "quantified"
        and plan["targets"] == ["Z1"]  # a measure applies to equipment and spaces, not to I1
    )
    counts = _one(
        ledger_db, "MATCH (j:Judgment) WITH count(j) AS j MATCH (q:QueryRun) RETURN j, count(q) AS q"
    )
    assert counts == {"j": 3, "q": 1}


def test_only_a_finding_that_carries_an_estimate_proposes_a_measure(ledger_db: relate.Connection) -> None:
    first, advice, repeat = write_judgments(ledger_db, _record())
    proposals = ledger_db.execute(
        "MATCH (j:Judgment)-[:RECOMMENDS]->(i:Intervention) RETURN j.id AS j, i.proposed_by AS by"
    ).fetchall()
    assert [(r["j"], r["by"]) for r in proposals] == [(first, first)]
    again = _one(ledger_db, "MATCH (j:Judgment {id: $id}) RETURN properties(j) AS p", {"id": repeat})["p"]
    assert again["estimate_id"] == "EST-1" and again["saving_status"] == "repeat"
    assert "estimated_kwh" not in again and "finding 1" in again["saving_note"]
    plain = _one(ledger_db, "MATCH (j:Judgment {id: $id}) RETURN properties(j) AS p", {"id": advice})["p"]
    assert "saving_status" not in plain and "estimate_id" not in plain
    with pytest.raises(LookupError, match="recommends nothing"):
        approve(ledger_db, advice, by="fm")


def test_approving_under_an_existing_work_order_folds_the_proposal_into_it(
    ledger_db: relate.Connection,
) -> None:
    jid = write_judgments(ledger_db, _record())[0]
    assert approve(ledger_db, jid, by="facility-manager", work_order="I1") == "I1"
    linked = _one(
        ledger_db,
        "MATCH (:Judgment {id: $id})-[:RECOMMENDS]->(i) RETURN i.id AS id, i.status AS s,"
        " i.proposal AS p, i.approved_by AS by",
        {"id": jid},
    )
    assert linked == {
        "id": "I1",
        "s": "approved",
        "p": "INT-" + jid.removeprefix("J-"),
        "by": "facility-manager",
    }
    assert _one(ledger_db, "MATCH (i:Intervention) RETURN count(i) AS n")["n"] == 1  # the proposal folded
    status = _one(
        ledger_db, "MATCH (j:Judgment {id: $id}) RETURN j.status AS s, j.approved_by AS by", {"id": jid}
    )
    assert status == {"s": "approved", "by": "facility-manager"}


def test_approving_under_a_new_work_order_renames_the_proposal(ledger_db: relate.Connection) -> None:
    jid = write_judgments(ledger_db, _record())[0]
    assert approve(ledger_db, jid, by="fm", applied_on=dt.date(2025, 2, 1), work_order="WO-7") == "WO-7"
    row = _one(
        ledger_db,
        "MATCH (i:Intervention {id: 'WO-7'}) RETURN i.status AS s, toString(i.applied_on) AS d,"
        " i.proposal AS p",
    )
    assert row == {"s": "approved", "d": "2025-02-01", "p": "INT-" + jid.removeprefix("J-")}
    assert approve(ledger_db, jid, by="someone-else") == "WO-7"  # approving again keeps the first approver
    assert _one(ledger_db, "MATCH (i:Intervention {id: 'WO-7'}) RETURN i.approved_by AS by")["by"] == "fm"


def test_approving_an_unknown_judgment_fails(ledger_db: relate.Connection) -> None:
    with pytest.raises(LookupError, match="not found"):
        approve(ledger_db, "J-nope", by="fm")


def test_grading_copies_the_mv_verdict(ledger_db: relate.Connection, catalog: Catalog) -> None:
    first, second, _ = write_judgments(ledger_db, _record())
    approve(ledger_db, first, by="fm", work_order="I1")
    (graded,) = grade(ledger_db)
    assert (graded.judgment, graded.intervention, graded.verdict) == (
        first,
        "I1",
        "verified_not_g14_compliant",
    )
    assert graded.measured_kwh == 174561.0 and graded.unit == "kWh_th" and "Guideline 14" in graded.reason
    row = _one(ledger_db, "MATCH (j:Judgment {id: $id}) RETURN properties(j) AS p", {"id": first})["p"]
    assert row["status"] == "verified" and row["outcome_verdict"] == "verified_not_g14_compliant"
    assert row["measured_kwh"] == 174561.0 and row["grade_basis"].startswith("The 90 % interval")

    accuracy = _one(ledger_db, catalog.get("agent_ledger_accuracy").statement, {"model": None})
    assert accuracy == {
        "model": "claude-opus-5-5",
        "judgments": 3,
        "approved": 1,
        "graded": 1,
        "verified": 1,
        "verified_g14": 0,
        "inconclusive": 0,
        "refuted": 0,
        "accuracy": 1.0,
        "estimated_kwh": 144000.0,
        "measured_kwh": 174561.0,
    }
    trace = _one(ledger_db, catalog.get("agent_judgment_trace").statement, {"judgment": first})
    assert trace["intervention"]["id"] == "I1" and trace["outcome"]["verdict"] == "verified_not_g14_compliant"
    assert trace["judgment"]["saving_status"] == "quantified"
    assert [e["query_id"] for e in trace["evidence"]] == ["agent_zone_occupancy"]
    assert {a["id"] for a in trace["about"]} == {"I1", "Z1", FAULT}
    assert trace["applied_to"] == ["Z1"]
    assert (
        _one(ledger_db, catalog.get("agent_judgment_trace").statement, {"judgment": second})["outcome"]
        is None
    )


def test_an_outcome_without_a_verdict_is_not_graded(ledger_db: relate.Connection) -> None:
    jid = write_judgments(ledger_db, _record())[0]
    approve(ledger_db, jid, by="fm", work_order="I1")
    ledger_db.execute("MATCH (o:Outcome) REMOVE o.verdict").consume()
    (graded,) = grade(ledger_db)
    assert graded.verdict is None and "no M&V verdict" in graded.reason
    assert (
        _one(ledger_db, "MATCH (j:Judgment {id: $id}) RETURN j.status AS s", {"id": jid})["s"] == "approved"
    )


def test_clearing_the_agent_ledger_keeps_the_scenario_and_mv(ledger_db: relate.Connection) -> None:
    first, *_ = write_judgments(ledger_db, _record())
    approve(ledger_db, first, by="fm", work_order="I1")
    assert clear_agent_ledger(ledger_db) == 3
    left = _one(
        ledger_db,
        "OPTIONAL MATCH (j:Judgment) WITH count(j) AS j OPTIONAL MATCH (q:QueryRun) "
        "WITH j, count(q) AS q MATCH (i:Intervention) RETURN j, q, collect(i.id) AS i, "
        "collect(i.proposal) AS p",
    )
    assert left == {"j": 0, "q": 0, "i": ["I1"], "p": []}
    assert (
        _one(ledger_db, "MATCH (:Intervention {id: 'I1'})-[:VERIFIED_BY]->(o) RETURN o.id AS o")["o"]
        == "I1-outcome"
    )
    assert clear_agent_ledger(ledger_db) == 0
