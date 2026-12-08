"""The judgment ledger on an in-memory store: write, approve, grade, the approvals file and the queries."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pytest
import relate
from rich.console import Console

from barid.agent.approvals import (
    ApprovalError,
    Approvals,
    apply_approvals,
    claim_digest,
    judgment_for,
    load_approvals,
)
from barid.agent.diagnosis import Diagnosis, Evidence, Finding
from barid.agent.guard import READ_CYPHER
from barid.agent.ledger import approve, clear_agent_ledger, grade, judgment_id, write_judgments
from barid.agent.render import render_trail
from barid.agent.savings import SavingEstimate
from barid.agent.session import SessionRecord, ToolCall, Usage, load_session
from barid.agent.settings import APPROVALS, LEDGER_STORES, SESSIONS
from barid.catalog import Catalog
from barid.store import open_store

FAULT = "zone_overcooled_unscheduled:Z1:1"


def _saving(area: float = 120.0) -> SavingEstimate:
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
        inputs={"zones": [{"zone": "Z1", "fault": FAULT, "unscheduled_area_m2": area}]},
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


def _record(area: float = 120.0) -> SessionRecord:
    """Finding 1 carries the estimate (quantified, or not quantified with no unscheduled area)."""
    findings = [
        _finding("Z1 is cooled while empty.", entity_ids=["Z1", "GHOST", "I1"], saving=_saving(area), call=2),
        _finding("A1 serves it.", entity_ids=["A1"], saving=None, call=None),
        _finding("Watch Z1 every week.", entity_ids=["Z1"], saving=_saving(area), call=2),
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
        as_of="2025-01-01",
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
    assert first["as_of"] == dt.date(2025, 1, 1)  # the store's last day, not when it was recorded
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
    with pytest.raises(ValueError, match="proposes no sized measure; name the work order"):
        approve(ledger_db, advice, by="fm")


def test_a_finding_without_an_estimate_is_approved_under_an_existing_work_order(
    ledger_db: relate.Connection, catalog: Catalog
) -> None:
    """The person decides it is work to do; M&V alone grades it, and it counts as not quantified."""
    _, advice, _ = write_judgments(ledger_db, _record())
    assert approve(ledger_db, advice, by="facility-manager", work_order="I1") == "I1"
    grade(ledger_db)
    trace = _one(ledger_db, catalog.get("agent_judgment_trace").statement, {"judgment": advice})
    judgment, work = trace["judgment"], trace["intervention"]
    assert (judgment["status"], judgment["approved_by"]) == ("verified", "facility-manager")
    assert judgment["saving_status"] is None and judgment["estimated_kwh"] is None
    assert judgment["measured_kwh"] == 174561.0
    assert (work["id"], work["action"], work["proposal"]) == ("I1", "standby", None)
    accuracy = _one(ledger_db, catalog.get("agent_ledger_accuracy").statement, {"model": None})
    assert (accuracy["approved"], accuracy["graded"]) == (1, 1)
    assert (accuracy["quantified"], accuracy["not_quantified"]) == (0, 1)


def test_a_finding_without_an_estimate_opens_a_new_work_order_with_the_action_the_person_states(
    ledger_db: relate.Connection,
) -> None:
    _, advice, _ = write_judgments(ledger_db, _record())
    for blank in (None, "  "):
        with pytest.raises(ValueError, match="work order 'WO-9' is new; state the action"):
            approve(ledger_db, advice, by="fm", work_order="WO-9", action=blank)
    assert _one(ledger_db, "MATCH (i:Intervention) RETURN count(i) AS n")["n"] == 2  # I1 and the proposal
    day = dt.date(2025, 2, 1)
    assert (
        approve(ledger_db, advice, by="fm", work_order="WO-9", action="Rebalance A1.", applied_on=day)
        == "WO-9"
    )
    row = _one(
        ledger_db,
        "MATCH (:Judgment {id: $id})-[:RECOMMENDS]->(i:Intervention) "
        "RETURN i.id AS id, i.status AS s, i.action AS a, i.proposed_by AS j, toString(i.applied_on) AS d, "
        "COLLECT { MATCH (i)-[:APPLIED_TO]->(x) RETURN x.id ORDER BY x.id } AS on",
        {"id": advice},
    )
    assert row == {
        "id": "WO-9",
        "s": "approved",
        "a": "Rebalance A1.",
        "j": advice,
        "d": "2025-02-01",
        "on": ["A1"],
    }
    assert approve(ledger_db, advice, by="someone-else") == "WO-9"  # approving again changes nothing
    assert _one(ledger_db, "MATCH (i:Intervention {id: 'WO-9'}) RETURN i.approved_by AS by")["by"] == "fm"
    assert clear_agent_ledger(ledger_db) == 3
    assert _one(ledger_db, "MATCH (i:Intervention) RETURN collect(i.id) AS ids")["ids"] == ["I1"]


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
        "quantified": 1,
        "not_quantified": 0,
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


def test_a_graded_judgment_without_a_number_counts_as_not_quantified(
    ledger_db: relate.Connection, catalog: Catalog
) -> None:
    first, *_ = write_judgments(ledger_db, _record(area=0.0))
    approve(ledger_db, first, by="fm", work_order="I1")
    grade(ledger_db)
    accuracy = _one(ledger_db, catalog.get("agent_ledger_accuracy").statement, {"model": None})
    assert accuracy["graded"] == 1 and accuracy["quantified"] == 0 and accuracy["not_quantified"] == 1
    assert accuracy["estimated_kwh"] is None and accuracy["measured_kwh"] == 174561.0


def test_the_grade_is_read_along_the_path_to_the_outcome(
    ledger_db: relate.Connection, catalog: Catalog
) -> None:
    """Accuracy and the trail follow Judgment -RECOMMENDS-> Intervention -VERIFIED_BY-> Outcome: when M&V
    revises its verdict, both read the revision, whatever the judgment's copy of the first grade says."""
    first, *_ = write_judgments(ledger_db, _record())
    approve(ledger_db, first, by="fm", work_order="I1")
    grade(ledger_db)
    ledger_db.execute(
        "MATCH (:Intervention {id: 'I1'})-[:VERIFIED_BY]->(o:Outcome) "
        "SET o.verdict = 'inconclusive', o.verdict_reason = 'The interval includes zero.', "
        "o.saved_kwh = 9000.0"
    ).consume()
    copy = _one(ledger_db, "MATCH (j:Judgment {id: $id}) RETURN j.outcome_verdict AS v", {"id": first})
    assert copy["v"] == "verified_not_g14_compliant"
    accuracy = _one(ledger_db, catalog.get("agent_ledger_accuracy").statement, {"model": None})
    assert (accuracy["graded"], accuracy["verified"], accuracy["inconclusive"]) == (1, 0, 1)
    assert (accuracy["accuracy"], accuracy["measured_kwh"]) == (0.0, 9000.0)
    judgment = _one(ledger_db, catalog.get("agent_judgment_trace").statement, {"judgment": first})["judgment"]
    assert (judgment["outcome_verdict"], judgment["grade_basis"], judgment["measured_kwh"]) == (
        "inconclusive",
        "The interval includes zero.",
        9000.0,
    )
    ledger_db.execute("MATCH (:Judgment {id: $id})-[r:RECOMMENDS]->() DELETE r", {"id": first}).consume()
    accuracy = _one(ledger_db, catalog.get("agent_ledger_accuracy").statement, {"model": None})
    assert (accuracy["graded"], accuracy["measured_kwh"]) == (0, None)


def test_approval_and_grade_times_can_be_given(ledger_db: relate.Connection) -> None:
    first, *_ = write_judgments(ledger_db, _record())
    approved = dt.datetime(2025, 1, 5, 10, tzinfo=dt.timezone(dt.timedelta(hours=3)))
    approve(ledger_db, first, by="fm", work_order="I1", at=approved)
    grade(ledger_db, at=approved + dt.timedelta(days=400))
    row = _one(
        ledger_db,
        "MATCH (j:Judgment {id: $id})-[:RECOMMENDS]->(i) RETURN toString(j.approved_at) AS j,"
        " toString(i.approved_at) AS i, toString(j.graded_at) AS g",
        {"id": first},
    )
    assert row == {
        "j": "2025-01-05T10:00:00+03:00",
        "i": "2025-01-05T10:00:00+03:00",
        "g": "2026-02-09T10:00:00+03:00",
    }


def _approvals(**change: Any) -> Approvals:
    entry = {
        "session": "s1",
        "finding": 1,
        "claim": claim_digest("Z1 is cooled while empty."),
        "work_order": "I1",
        "by": "facility-manager",
        "approved_at": "2025-01-05T10:00:00+03:00",
        "applied_on": "2025-01-12",
    } | change
    return Approvals.model_validate({"graded_at": "2026-01-01T09:00:00+03:00", "approvals": [entry]})


def _ledger_after_approvals(graph: str) -> list[dict[str, Any]]:
    db = open_store(":memory:")
    db.execute(graph).consume()
    write_judgments(db, _record())
    counts = apply_approvals(db, _approvals(), {"s1": _record()}, horizon=dt.date(2025, 12, 31))
    assert counts == {"agent_approvals": 1, "agent_approvals_pending": 0, "agent_graded": 1}
    rows = db.execute(
        "MATCH (n) WHERE n:Judgment OR n:Intervention RETURN labels(n)[0] AS label, properties(n) AS p "
        "ORDER BY n.id"
    ).fetchall()
    db.close()
    return [dict(r) for r in rows]


def test_approvals_apply_with_the_times_they_state_so_a_rebuild_is_identical(ledger_graph: str) -> None:
    first = _ledger_after_approvals(ledger_graph)
    assert first == _ledger_after_approvals(ledger_graph)
    judgment = next(r["p"] for r in first if r["p"].get("claim") == "Z1 is cooled while empty.")
    assert judgment["status"] == "verified" and judgment["approved_by"] == "facility-manager"
    assert judgment["approved_at"].isoformat() == "2025-01-05T10:00:00+03:00"
    assert judgment["graded_at"].isoformat() == "2026-01-01T09:00:00+03:00"
    work_order = next(r["p"] for r in first if r["p"]["id"] == "I1")
    assert work_order["applied_on"] == dt.date(2025, 1, 12)


def test_the_trail_of_an_approved_finding_reads_from_claim_to_grade(
    ledger_db: relate.Connection, catalog: Catalog
) -> None:
    first, *_ = write_judgments(ledger_db, _record(area=0.0))
    apply_approvals(ledger_db, _approvals(), {"s1": _record(area=0.0)}, horizon=dt.date(2025, 12, 31))
    trace = _one(ledger_db, catalog.get("agent_judgment_trace").statement, {"judgment": first})
    console = Console(record=True, width=200)
    render_trail(console, 1, trace, "stores/campus.rl")
    text = console.export_text()
    assert f"{first}, as of 2025-01-01: Z1 is cooled while empty." in text
    assert "Approved by facility-manager at 2025-01-05T10:00:00+03:00 as work order I1" in text
    assert "applied 2025-01-12" in text
    assert "not quantified" in text and "M&V I1-outcome: verified_not_g14_compliant, 174,561 kWh_th" in text
    assert "Graded 2026-01-01T09:00:00+03:00 in stores/campus.rl." in text


def test_an_approval_waits_for_its_session_and_its_date(ledger_db: relate.Connection) -> None:
    write_judgments(ledger_db, _record())
    before = apply_approvals(ledger_db, _approvals(), {"s1": _record()}, horizon=dt.date(2025, 1, 11))
    stale = apply_approvals(ledger_db, _approvals(), {}, horizon=dt.date(2025, 12, 31))
    for counts in (before, stale):
        assert counts == {"agent_approvals": 0, "agent_approvals_pending": 1, "agent_graded": 0}
    assert _one(ledger_db, "MATCH (j:Judgment {status: 'proposed'}) RETURN count(j) AS n")["n"] == 3


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"claim": "0" * 12}, "re-key the approval"),
        ({"finding": 4}, "the session has 3 findings"),
        ({"work_order": "I9"}, "work order I9 is not in the store"),
        ({"approved_at": "2024-12-31T10:00:00+03:00"}, "approved before the judgment's date 2025-01-01"),
    ],
)
def test_an_approval_that_does_not_match_fails_loudly(
    ledger_db: relate.Connection, change: dict[str, Any], match: str
) -> None:
    write_judgments(ledger_db, _record())
    with pytest.raises(ApprovalError, match=match):
        apply_approvals(ledger_db, _approvals(**change), {"s1": _record()}, horizon=dt.date(2025, 12, 31))


def test_the_approvals_file_can_approve_a_finding_without_an_estimate(ledger_db: relate.Connection) -> None:
    _, advice, _ = write_judgments(ledger_db, _record())
    plan = _approvals(finding=2, claim=claim_digest("A1 serves it."))
    counts = apply_approvals(ledger_db, plan, {"s1": _record()}, horizon=dt.date(2025, 12, 31))
    assert counts == {"agent_approvals": 1, "agent_approvals_pending": 0, "agent_graded": 1}
    row = _one(
        ledger_db,
        "MATCH (j:Judgment {id: $id})-[:RECOMMENDS]->(i:Intervention) "
        "RETURN i.id AS work, j.status AS s, j.outcome_verdict AS v",
        {"id": advice},
    )
    assert row == {"work": "I1", "s": "verified", "v": "verified_not_g14_compliant"}


def test_a_finding_that_recommends_no_action_cannot_be_approved() -> None:
    record = _record()
    silent = record.diagnosis.findings[1].model_copy(update={"recommended_action": " "})
    record.diagnosis.findings[1] = silent
    plan = _approvals(finding=2, claim=claim_digest(silent.claim))
    with pytest.raises(ApprovalError, match="recommends no action to approve"):
        judgment_for(plan.approvals[0], record)


def test_the_approvals_file_is_ordered_in_time(tmp_path: Path) -> None:
    path = tmp_path / "approvals.yaml"
    path.write_text(
        "graded_at: 2025-01-10T09:00:00+03:00\napprovals:\n"
        "  - {session: s1, finding: 1, claim: 0123456789ab, work_order: I1, by: fm,\n"
        "     approved_at: 2025-01-05T10:00:00+03:00, applied_on: 2025-01-12}\n",
        encoding="utf-8",
    )
    with pytest.raises(ApprovalError, match="out of order"):
        load_approvals(path)


def test_the_committed_approval_keys_a_recorded_finding_with_an_action() -> None:
    approvals = load_approvals(APPROVALS)
    for approval in approvals.approvals:
        record = load_session(SESSIONS / f"{approval.session}.json")
        jid = judgment_for(approval, record)
        finding = record.diagnosis.findings[approval.finding - 1]
        assert jid == judgment_id(record.id, approval.finding - 1, finding.claim)
        assert finding.recommended_action.strip()


_PEOPLE = """
MATCH (d:Decision {command_id: $id})-[:DECIDES]->(c:InboxItem)
OPTIONAL MATCH (d)-[:AUTHORISES]->(w:Intervention)
RETURN 'decision' AS kind, c.state AS state, w.id AS work_order, null AS closed
UNION ALL
MATCH (n:Feedback {id: 'F-' + $id})
RETURN 'note' AS kind, n.kind AS state, null AS work_order, n.closed_reason AS closed
"""


@pytest.mark.skipif(not all(s.exists() for s in LEDGER_STORES), reason="the committed stores are not built")
def test_the_shipped_stores_hold_what_people_did_before_any_recorded_answer() -> None:
    """The standing commands in the approvals file are in every store that holds their card and
    whose data reaches their time: an approval of a campus card whose work order M&V verified
    (the card ends verified), a note superseded by the same role's next and that one retracted,
    and on the hotel an approval and a confirmation. Each is in the hash-chained ledger."""
    standing = [f.command for f in load_approvals(APPROVALS).commands if f.session is None]
    kinds = {c.kind for c in standing}
    assert {"approve", "note", "retract", "confirm", "expect"} <= kinds
    found: dict[str, list[dict[str, Any]]] = {}
    for store in LEDGER_STORES:
        db = relate.connect(str(store), read_only=True)
        try:
            for command in standing:
                if command.kind == "retract":
                    continue
                rows = [dict(r) for r in db.execute(_PEOPLE, {"id": command.id}).fetchall()]
                events = db.execute(
                    "MATCH (e:LedgerEvent) WHERE e.subject IN [$d, $f] RETURN count(e) AS n",
                    {"d": f"D-{command.id}", "f": f"F-{command.id}"},
                ).fetchall()[0]["n"]
                assert len(rows) == min(events, 1), f"{store.name}: {command.id} in the graph and the ledger"
                found.setdefault(command.id, []).extend(rows)
        finally:
            db.close()
    measured = [c for c in standing if c.kind == "approve" and c.work_order == "I1"]
    assert measured, "an approval under the work order M&V measured"
    judged = 0
    for store in LEDGER_STORES:
        db = relate.connect(str(store), read_only=True)
        try:
            judged += int(db.execute("MATCH (j:Judgment) RETURN count(j) AS n").fetchall()[0]["n"])
        finally:
            db.close()
    for command in measured:  # in the end-2025 snapshot and the 2026 campus alike
        states = [r["state"] for r in found[command.id]]
        # Between the rebuild and the recordings the stores hold no judgment, so the card of this
        # ended finding does not exist yet and the approval waits for it (the build reports it).
        assert states == (["verified", "verified"] if judged else []), states
    assert [r["closed"] for r in found["note-lib-ahu1-coil-cleaning"]] == ["superseded"]
    assert [r["closed"] for r in found["note-lib-ahu1-cleaning-moved"]] == ["retracted"]
    assert [r["state"] for r in found["approve-htl-upper-setback"]] == ["approved"]
    assert [r["state"] for r in found["confirm-htl-humid-levels-8-9"]] == ["confirm"]


@pytest.mark.xfail(
    strict=True,
    reason="I2's approval is re-keyed to the re-recorded flagship with the corrected 2026 campus store",
)
def test_the_committed_approval_is_the_flagship_break_day_finding_as_i2() -> None:
    assert_flagship_is_i2(load_approvals(APPROVALS))


def assert_flagship_is_i2(approvals: Approvals) -> None:
    """The committed approval: the flagship's break-day finding, as work order I2 from 4 January 2026.

    tests/agent/test_recording_chain.py holds the stub recording's approvals to it too.
    """
    [i2] = approvals.approvals
    assert (i2.session, i2.finding, i2.work_order, i2.by) == ("flagship", 2, "I2", "facility-manager")
    assert i2.applied_on == dt.date(2026, 1, 4)
