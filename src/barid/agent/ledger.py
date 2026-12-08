"""The judgment ledger: the agent's claims as graph nodes, graded later by measurement.

After a session the harness (never the agent) writes, for each finding of the Diagnosis::

    (Judgment)-[:ABOUT]->(cited entities and faults)
    (Judgment)-[:EVIDENCED_BY]->(QueryRun)        one per backing query call
    (Judgment)-[:RECOMMENDS]->(Intervention)      status 'proposed', for a measure only
    (Intervention)-[:APPLIED_TO]->(cited equipment, spaces and schedules)

A finding proposes an Intervention only when it carries a Barid saving estimate
(:mod:`barid.agent.scope`): the model asked ``estimate_saving`` to size a fix for the faults
the finding cites, and the estimate covers them, as a number, as not quantified or as not
estimable. That is a measure Barid sized. A finding that only reports, monitors or advises
cites no estimate, or repeats an estimate an earlier finding carries, and stays a Judgment
with no proposal. The rule reads recorded facts, never the wording of the recommendation,
so it decides what Barid proposes, not what a person may act on (below). A judgment states
how its estimate reads (``saving_status``
and ``saving_note``) and holds kWh only where the estimate is quantified for it, so one
estimate is never stored as two savings.

A judgment is ``as_of`` the last day of the store the session was recorded against: what
"today" was for the agent, distinct from ``created_at``, when the recording was made.

A person then approves a recommendation (``barid agent approve``), optionally under the work
order it was carried out as, and M&V records the Outcome of that work order. Whether a
finding is work to do is the person's decision, so any judgment can be approved: one with
no proposal is approved under the work order the person names, an existing one or a new one
whose action they state, and M&V grades it like any other. ``barid agent
grade`` copies the Outcome's verdict onto each judgment that recommended it. A store build
applies the committed approvals (:mod:`barid.agent.approvals`) with the times they state, so
a rebuilt store is the same store. The grade is
M&V's verdict as recorded (:data:`barid.mv.outcome.OUTCOME_CONTRACT`); the ledger never
derives one from the interval, so an Outcome without a verdict is not graded.

Ids are deterministic (hashes of the session and the claim), so writing a session twice
changes nothing. Ledger writes need a writable folder store; a ``.rl`` bundle is read-only.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

import relate

from barid.agent.digest import canonical, digest
from barid.agent.scope import saving_views
from barid.agent.session import SessionRecord
from barid.schema import Label, Rel
from barid.store import transaction

__all__ = ["Grade", "approve", "clear_agent_ledger", "grade", "judgment_id", "write_judgments"]

_JUDGMENT = (
    f"MERGE (j:{Label.JUDGMENT} {{id: $id}}) "
    "SET j += $props, j.created_at = datetime($created_at), j.as_of = date($as_of) "
    "WITH j "
    "UNWIND $about AS target "
    f"MATCH (x:{Label.ADDRESSABLE} {{id: target}}) "
    f"WHERE NOT x:{Label.JUDGMENT} AND NOT x:{Label.QUERY_RUN} "
    f"MERGE (j)-[:{Rel.ABOUT}]->(x)"
)
_EVIDENCE = (
    f"MATCH (j:{Label.JUDGMENT} {{id: $judgment}}) "
    "UNWIND $runs AS run "
    f"MERGE (q:{Label.QUERY_RUN} {{id: run.id}}) "
    "SET q.query_id = run.query_id, q.params_json = run.params_json, q.rows_hash = run.rows_hash, "
    "q.row_count = run.row_count, q.session = run.session, q.at = datetime(run.at) "
    f"MERGE (j)-[:{Rel.EVIDENCED_BY}]->(q)"
)
_TARGETS = [
    Label.SITE,
    Label.BUILDING,
    Label.FLOOR,
    Label.ZONE,
    Label.ROOM,
    Label.COOLING_PLANT,
    Label.ETS,
    Label.CHILLER,
    Label.THERMAL_STORAGE,
    Label.AHU,
    Label.VAV,
    Label.FCU,
    Label.EQUIPMENT,
    Label.LOCATION,
    Label.OPERATING_SCHEDULE,
]
"""What a measure can be applied to: equipment, spaces and operating schedules (not meters,
faults, other interventions or ledger nodes)."""
_RECOMMENDS = (
    f"MATCH (j:{Label.JUDGMENT} {{id: $judgment}}) "
    f"MERGE (i:{Label.INTERVENTION} {{id: $id}}) "
    "ON CREATE SET i.status = 'proposed' "
    "SET i += $props "
    f"MERGE (j)-[:{Rel.RECOMMENDS}]->(i) "
    "WITH i "
    "UNWIND $targets AS target "
    f"MATCH (x:{Label.ADDRESSABLE} {{id: target}}) "
    "WHERE any(label IN labels(x) WHERE label IN $kinds) "
    f"MERGE (i)-[:{Rel.APPLIED_TO}]->(x)"
)


def judgment_id(session: str, index: int, claim: str) -> str:
    return "J-" + digest({"session": session, "finding": index, "claim": claim}).removeprefix("sha256:")[:12]


def write_judgments(db: relate.Connection, record: SessionRecord) -> list[str]:
    """Write one Judgment per finding of ``record`` (idempotent); returns the judgment ids."""
    calls = {c.n: c for c in record.tool_calls}
    findings = record.diagnosis.findings
    ids: list[str] = []
    with transaction(db):
        for index, (finding, view) in enumerate(zip(findings, saving_views(findings), strict=True)):
            jid = judgment_id(record.id, index, finding.claim)
            saving = None if view is None else view.estimate
            quantified = None if view is None or view.status != "quantified" else saving
            about = [
                i
                for i in dict.fromkeys((*finding.fault_ids, *finding.entity_ids))
                if i not in finding.unknown_ids
            ]
            props: dict[str, Any] = {
                "model": record.model,
                "claim": finding.claim,
                "recommended_action": finding.recommended_action,
                "confidence": finding.confidence,
                "status": "proposed",
                "prompt_hash": record.prompt_hash,
                "session": record.id,
                "question": record.question,
                "severity": finding.severity,
                "severity_level": finding.severity_level,
                "backed": finding.backed,
                "estimate_id": None if saving is None else saving.estimate_id,
                "saving_status": None if view is None else view.status,
                "saving_note": None if view is None else view.describe(),
                "estimated_kwh": None if quantified is None else quantified.kwh,
                "estimated_kwh_low": None if quantified is None else quantified.kwh_low,
                "estimated_kwh_high": None if quantified is None else quantified.kwh_high,
                "simulated": None if saving is None else saving.simulated,
            }
            db.execute(
                _JUDGMENT,
                {
                    "id": jid,
                    "props": _defined(props),
                    "created_at": record.created_at,
                    "as_of": record.as_of,
                    "about": about,
                },
            ).consume()
            runs = [
                {
                    "id": f"QR-{record.id}-{e.call}",
                    "query_id": e.query_id,
                    "params_json": canonical(e.params),
                    "rows_hash": e.digest,
                    "row_count": e.row_count,
                    "session": record.id,
                    "at": record.created_at,
                }
                for e in finding.evidence
                if e.call is not None and e.call in calls
            ]
            if runs:
                db.execute(_EVIDENCE, {"judgment": jid, "runs": runs}).consume()
            ids.append(jid)
            if view is None or saving is None or not view.carried:
                continue
            intervention = {
                "action": finding.recommended_action,
                "measure": saving.measure,
                "estimate_id": saving.estimate_id,
                "saving_status": view.status,
                "estimated_kwh": None if quantified is None else quantified.kwh,
                "proposed_by": jid,
            }
            targets = [i for i in dict.fromkeys(finding.entity_ids) if i not in finding.unknown_ids]
            db.execute(
                _RECOMMENDS,
                {
                    "judgment": jid,
                    "id": "INT-" + jid.removeprefix("J-"),
                    "props": _defined(intervention),
                    "targets": targets,
                    "kinds": _TARGETS,
                },
            ).consume()
    return ids


def clear_agent_ledger(db: relate.Connection) -> int:
    """Remove every Judgment and QueryRun and the agent's unverified proposals; returns judgments removed.

    Interventions that M&V verified, and the scenario's own (which no judgment proposed), stay.
    """
    with transaction(db):
        removed = db.execute(f"MATCH (j:{Label.JUDGMENT}) RETURN count(j) AS n").fetchall()[0]["n"]
        db.execute(
            f"MATCH (i:{Label.INTERVENTION}) WHERE i.proposed_by IS NOT NULL "
            f"AND NOT (i)-[:{Rel.VERIFIED_BY}]->() DETACH DELETE i"
        ).consume()
        db.execute(f"MATCH (q:{Label.QUERY_RUN}) DETACH DELETE q").consume()
        db.execute(f"MATCH (j:{Label.JUDGMENT}) DETACH DELETE j").consume()
        db.execute(f"MATCH (i:{Label.INTERVENTION}) WHERE i.proposal IS NOT NULL REMOVE i.proposal").consume()
    return int(removed)


def approve(
    db: relate.Connection,
    judgment: str,
    *,
    by: str,
    applied_on: dt.date | None = None,
    work_order: str | None = None,
    action: str | None = None,
    at: dt.datetime | None = None,
) -> str:
    """Record a person's approval of ``judgment``'s recommendation; returns the intervention id.

    ``work_order`` is the id the work was carried out (and will be verified) under. If an
    Intervention with that id already exists, the judgment is linked to it and the proposal
    is folded into it; otherwise the proposal is renamed. The proposal's id is kept as
    ``proposal`` either way. ``at`` is when it was approved (default: now).

    A judgment with no proposal needs a ``work_order``, since nothing is there to approve as
    it stands. It is linked to that work order if the store has it. Otherwise the approval
    opens it, carrying out ``action`` on the equipment, spaces and schedules the judgment is
    about; the person states the action, because such a finding may offer several.
    """
    rows = db.execute(
        f"MATCH (j:{Label.JUDGMENT} {{id: $j}}) "
        f"OPTIONAL MATCH (j)-[:{Rel.RECOMMENDS}]->(i:{Label.INTERVENTION}) "
        "RETURN i.id AS id LIMIT 1",
        {"j": judgment},
    ).fetchall()
    if not rows:
        msg = f"judgment {judgment!r} not found"
        raise LookupError(msg)
    proposal = None if rows[0]["id"] is None else str(rows[0]["id"])
    target = work_order or proposal
    if target is None:
        msg = f"judgment {judgment!r} proposes no sized measure; name the work order it is carried out as"
        raise ValueError(msg)
    opens = proposal is None and not _exists(db, target)
    if opens and not (action and action.strip()):
        msg = f"work order {target!r} is new; state the action it carries out"
        raise ValueError(msg)
    now = _when(at)
    with transaction(db):
        if proposal is None:
            db.execute(
                _OPEN if opens else _LINK,
                {"j": judgment, "w": target, "action": action, "kinds": _TARGETS},
            ).consume()
        elif target != proposal:
            _adopt(db, judgment, proposal, target)
        db.execute(
            f"MATCH (i:{Label.INTERVENTION} {{id: $id}}) "
            "SET i.status = CASE WHEN i.status = 'proposed' THEN 'approved' ELSE i.status END, "
            "i.approved_by = coalesce(i.approved_by, $by), "
            "i.approved_at = coalesce(i.approved_at, datetime($now)), "
            "i.applied_on = coalesce(date($applied_on), i.applied_on)",
            {
                "id": target,
                "by": by,
                "now": now,
                "applied_on": None if applied_on is None else applied_on.isoformat(),
            },
        ).consume()
        db.execute(
            f"MATCH (j:{Label.JUDGMENT} {{id: $j}}) "
            "SET j.status = CASE WHEN j.status = 'proposed' THEN 'approved' ELSE j.status END, "
            "j.approved_by = $by, j.approved_at = datetime($now)",
            {"j": judgment, "by": by, "now": now},
        ).consume()
    return target


_LINK = (
    f"MATCH (j:{Label.JUDGMENT} {{id: $j}}), (w:{Label.INTERVENTION} {{id: $w}}) "
    f"MERGE (j)-[:{Rel.RECOMMENDS}]->(w)"
)
"""A judgment with no proposal, approved as a work order the store already has."""
_OPEN = (
    f"MATCH (j:{Label.JUDGMENT} {{id: $j}}) "
    f"MERGE (w:{Label.INTERVENTION} {{id: $w}}) "
    "ON CREATE SET w.status = 'proposed', w.action = $action, w.proposed_by = $j "
    f"MERGE (j)-[:{Rel.RECOMMENDS}]->(w) "
    "WITH j, w "
    f"MATCH (j)-[:{Rel.ABOUT}]->(x) "
    "WHERE any(label IN labels(x) WHERE label IN $kinds) "
    f"MERGE (w)-[:{Rel.APPLIED_TO}]->(x)"
)
"""A judgment with no proposal, approved as a new work order: applied to what it is about."""


def _exists(db: relate.Connection, intervention: str) -> bool:
    rows = db.execute(
        f"MATCH (w:{Label.INTERVENTION} {{id: $id}}) RETURN count(w) AS n LIMIT 1", {"id": intervention}
    ).fetchall()
    return bool(int(rows[0]["n"]))


def _adopt(db: relate.Connection, judgment: str, proposal: str, target: str) -> None:
    if _exists(db, target):
        db.execute(
            f"MATCH (j:{Label.JUDGMENT} {{id: $j}}), (w:{Label.INTERVENTION} {{id: $w}}) "
            f"MERGE (j)-[:{Rel.RECOMMENDS}]->(w) "
            "SET w.proposal = coalesce(w.proposal, $p)",
            {"j": judgment, "w": target, "p": proposal},
        ).consume()
        db.execute(
            f"MATCH (j:{Label.JUDGMENT} {{id: $j}})-[:{Rel.RECOMMENDS}]->(p:{Label.INTERVENTION} {{id: $p}}) "
            f"WHERE NOT (p)-[:{Rel.VERIFIED_BY}]->() AND NOT EXISTS {{ "
            f"MATCH (other:{Label.JUDGMENT})-[:{Rel.RECOMMENDS}]->(p) WHERE other.id <> $j }} "
            "DETACH DELETE p",
            {"j": judgment, "p": proposal},
        ).consume()
    else:
        db.execute(
            f"MATCH (p:{Label.INTERVENTION} {{id: $p}}) SET p.id = $w, p.proposal = $p",
            {"p": proposal, "w": target},
        ).consume()


@dataclass(frozen=True, slots=True)
class Grade:
    """One judgment graded by the Outcome of the intervention it recommended."""

    judgment: str
    intervention: str
    verdict: str | None
    measured_kwh: float | None
    unit: str | None
    reason: str


_STATUS = {
    "verified": "verified",
    "verified_not_g14_compliant": "verified",
    "inconclusive": "inconclusive",
    "increased": "refuted",
}
"""Judgment status for each M&V verdict. The verdict itself is copied as ``outcome_verdict``."""


def grade(db: relate.Connection, *, at: dt.datetime | None = None) -> list[Grade]:
    """Copy each Outcome's verdict onto the judgments that recommended its intervention.

    ``at`` is when the grade is recorded (default: now).
    """
    rows = db.execute(
        f"MATCH (j:{Label.JUDGMENT})-[:{Rel.RECOMMENDS}]->(i:{Label.INTERVENTION})-[:{Rel.VERIFIED_BY}]->"
        f"(o:{Label.OUTCOME}) "
        "RETURN j.id AS judgment, i.id AS intervention, o.id AS outcome, o.verdict AS verdict, "
        "o.verdict_reason AS reason, o.saved_kwh AS saved_kwh, o.unit AS unit, o.simulated AS simulated "
        "ORDER BY judgment, intervention LIMIT 10000"
    ).fetchall()
    grades: list[Grade] = []
    now = _when(at)
    with transaction(db):
        for row in rows:
            verdict = row["verdict"]
            if verdict not in _STATUS:
                grades.append(
                    Grade(
                        str(row["judgment"]),
                        str(row["intervention"]),
                        None,
                        None,
                        None,
                        f"Outcome {row['outcome']} has no M&V verdict; re-run `barid mv verify`",
                    )
                )
                continue
            db.execute(
                f"MATCH (j:{Label.JUDGMENT} {{id: $j}}) "
                "SET j.status = $status, j.outcome = $outcome, j.outcome_verdict = $verdict, "
                "j.grade_basis = $reason, j.measured_kwh = $saved, j.measured_unit = $unit, "
                "j.simulated = $simulated, j.graded_at = datetime($now)",
                {
                    "j": row["judgment"],
                    "status": _STATUS[str(verdict)],
                    "outcome": row["outcome"],
                    "verdict": verdict,
                    "reason": row["reason"],
                    "saved": row["saved_kwh"],
                    "unit": row["unit"],
                    "simulated": row["simulated"],
                    "now": now,
                },
            ).consume()
            grades.append(
                Grade(
                    str(row["judgment"]),
                    str(row["intervention"]),
                    str(verdict),
                    None if row["saved_kwh"] is None else float(row["saved_kwh"]),
                    None if row["unit"] is None else str(row["unit"]),
                    str(row["reason"] or ""),
                )
            )
    return grades


def _when(at: dt.datetime | None) -> str:
    return (at or dt.datetime.now(dt.UTC)).isoformat(timespec="seconds")


def _defined(props: dict[str, Any]) -> dict[str, Any]:
    """Drop None values, so a missing fact is an absent property rather than a null one."""
    return {k: v for k, v in props.items() if v is not None}
