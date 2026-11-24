"""Turn the model's report into a Diagnosis, using code for every fact (ADR-005).

* Evidence: each cited query must match a call the session made (same id and parameters;
  a citation may leave out parameters that were null). The match supplies the row count
  and digest; a citation without one is kept but flagged.
* Severity: the highest severity of the cited Fault nodes, read from the graph.
* Saving: copied from the estimate the session produced under that id.
* Measured outcome: for any cited intervention with an M&V Outcome, the Outcome's verdict,
  interval and impact assumptions, copied as recorded.
* Existence: every cited id is looked up; the ones that are not in the graph are listed,
  which is what the hallucinated-entity rate counts.
* Path: the supply path from the plant to the most severe cited fault's equipment.

The resolver reads the store through harness-only catalogue queries, so a replay against
the same store resolves to the same Diagnosis.
"""

from __future__ import annotations

from typing import Any

import relate

from barid.agent.diagnosis import (
    AgentReport,
    Diagnosis,
    Evidence,
    EvidenceRef,
    Finding,
    MeasuredOutcome,
    ProposedFinding,
)
from barid.agent.digest import canonical
from barid.agent.savings import SavingEstimate
from barid.agent.session import ToolCall
from barid.catalog import Catalog

__all__ = ["cited_ids", "resolve"]


def cited_ids(report: AgentReport) -> list[str]:
    """Every graph id the report names: the building, fault ids and entity ids, once each."""
    seen: dict[str, None] = {report.building: None}
    for finding in report.findings:
        for item in (*finding.fault_ids, *finding.entity_ids):
            seen[item] = None
    return list(seen)


def resolve(
    report: AgentReport | None,
    calls: list[ToolCall],
    estimates: dict[str, SavingEstimate],
    db: relate.Connection,
    catalog: Catalog,
    *,
    question: str,
    model: str,
    report_error: str | None = None,
) -> Diagnosis:
    if report is None:
        return Diagnosis(
            question=question,
            model=model,
            building=None,
            summary="",
            findings=[],
            open_questions=[],
            issues=[report_error or "the model returned no report"],
        )
    exists = _existing(db, catalog, cited_ids(report))
    faults = _severities(db, catalog, sorted({f for x in report.findings for f in x.fault_ids}))
    outcomes = _outcomes(db, catalog, sorted({e for x in report.findings for e in x.entity_ids}))
    findings = [
        _finding(
            x,
            calls=calls,
            estimates=estimates,
            exists=exists,
            faults=faults,
            outcomes=outcomes,
            db=db,
            catalog=catalog,
        )
        for x in report.findings
    ]
    issues = [] if exists.get(report.building) else [f"building {report.building!r} is not in the graph"]
    return Diagnosis(
        question=question,
        model=model,
        building=report.building,
        summary=report.summary,
        findings=findings,
        open_questions=report.open_questions,
        issues=issues,
    )


def _finding(
    proposed: ProposedFinding,
    *,
    calls: list[ToolCall],
    estimates: dict[str, SavingEstimate],
    exists: dict[str, bool],
    faults: dict[str, dict[str, Any]],
    outcomes: dict[str, MeasuredOutcome],
    db: relate.Connection,
    catalog: Catalog,
) -> Finding:
    issues: list[str] = []
    evidence = [_evidence(ref, calls) for ref in proposed.evidence]
    issues += [
        f"{e.query_id} was not run with {canonical(e.params)} in this session"
        for e in evidence
        if e.call is None
    ]
    cited = [faults[f] for f in proposed.fault_ids if f in faults]
    worst = max(cited, key=lambda f: float(f["severity"] or 0.0), default=None)
    saving = estimates.get(proposed.estimate_id) if proposed.estimate_id else None
    if proposed.estimate_id and saving is None:
        issues.append(f"estimate {proposed.estimate_id} was not produced in this session")
    unknown = [i for i in dict.fromkeys((*proposed.fault_ids, *proposed.entity_ids)) if not exists.get(i)]
    return Finding(
        claim=proposed.claim,
        fault_ids=proposed.fault_ids,
        entity_ids=proposed.entity_ids,
        evidence=evidence,
        recommended_action=proposed.recommended_action,
        confidence=proposed.confidence,
        severity=None if worst is None else worst["severity"],
        severity_level=None if worst is None else worst["severity_level"],
        saving=saving,
        outcomes=[outcomes[e] for e in dict.fromkeys(proposed.entity_ids) if e in outcomes],
        path=[] if worst is None else _path(db, catalog, str(worst["fault"])),
        unknown_ids=unknown,
        issues=issues,
    )


def _evidence(ref: EvidenceRef, calls: list[ToolCall]) -> Evidence:
    for call in calls:
        if call.decision != "allow" or call.error or call.query_id != ref.query_id or call.params is None:
            continue
        if _same_params(ref.params, call.params):
            return Evidence(
                query_id=ref.query_id,
                params=call.params,
                call=call.n,
                row_count=call.row_count,
                digest=call.digest,
            )
    return Evidence(query_id=ref.query_id, params=ref.params, call=None, row_count=None, digest=None)


def _same_params(cited: dict[str, Any], ran: dict[str, Any]) -> bool:
    """Equal, allowing a citation to omit parameters that were run as null."""
    if set(cited) - set(ran):
        return False
    return all(canonical(cited.get(k)) == canonical(v) for k, v in ran.items() if k in cited or v is not None)


def _existing(db: relate.Connection, catalog: Catalog, ids: list[str]) -> dict[str, bool]:
    rows = db.execute(catalog.get("agent_entity_lookup").statement, {"ids": ids}).fetchall()
    return {str(r["id"]): bool(r["exists"]) for r in rows}


def _severities(db: relate.Connection, catalog: Catalog, ids: list[str]) -> dict[str, dict[str, Any]]:
    if not ids:
        return {}
    rows = db.execute(catalog.get("agent_fault_severity").statement, {"ids": ids}).fetchall()
    return {str(r["fault"]): dict(r) for r in rows}


def _outcomes(db: relate.Connection, catalog: Catalog, ids: list[str]) -> dict[str, MeasuredOutcome]:
    if not ids:
        return {}
    rows = db.execute(catalog.get("agent_outcome_lookup").statement, {"ids": ids}).fetchall()
    return {str(r["intervention"]): MeasuredOutcome.model_validate(dict(r)) for r in rows}


def _path(db: relate.Connection, catalog: Catalog, fault_id: str) -> list[str]:
    rows = db.execute(catalog.get("agent_fault_detail").statement, {"fault": fault_id}).fetchall()
    return [str(i) for i in rows[0]["supply_path"] or []] if rows else []
