"""Evaluate the agent on the planted scenarios of the simulated campus.

The scores are computed from replayed sessions, so they are reproducible without an API
key: replay first proves each recorded result still matches the store, then the replayed
Diagnosis is scored against the scenario file.

Metrics, per question:

precision
    Share of the entities the answer names (entity ids, plus the equipment of cited faults)
    that belong to the question's scenarios, their buildings or the site. Strict: a real
    fault the rules found that no scenario planted counts against it.
recall
    Share of the core scenario's equipment and zones (and interventions) the answer names.
catalogue compliance
    Share of the Cypher statements that reached the store that were catalogue entries. The
    guard makes this 100 % unless ``--explore`` was on; it is measured, not assumed.
first-try compliance
    Share of the model's read_cypher attempts the guard let through.
evidence completeness
    Share of findings backed by at least one query run of the session.
hallucinated-entity rate
    Share of the distinct ids the answer cites that do not exist in the graph (checked by
    the ``agent_entity_lookup`` query).
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import relate
import yaml
from pydantic import BaseModel, ConfigDict

from barid.agent.diagnosis import Diagnosis
from barid.agent.guard import READ_CYPHER
from barid.agent.session import SessionRecord, load_session
from barid.catalog import Catalog
from barid.twin.scenario import CampusScenario

__all__ = [
    "QUESTIONS",
    "Question",
    "Score",
    "Truth",
    "evaluate",
    "load_questions",
    "markdown",
    "score",
    "summarise",
    "truth",
    "write_report",
]

QUESTIONS = Path(__file__).with_name("questions.yaml")


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    question: str
    scenarios: list[str]
    core: list[str]
    interventions: list[str] = []


def load_questions(path: Path = QUESTIONS) -> list[Question]:
    data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [Question.model_validate(item) for item in data]


@dataclass(frozen=True, slots=True)
class Truth:
    correct: frozenset[str]
    core: frozenset[str]


def truth(question: Question, campus: CampusScenario) -> Truth:
    """The ids an answer may name, and the ones it should, from the scenario file."""
    correct: set[str] = {campus.site.id, *(b.id for b in campus.buildings)}
    core: set[str] = set()
    for scenario_id in question.scenarios:
        scenario = campus.scenario(scenario_id)
        correct |= {scenario.building, *(i for ids in scenario.entities.values() for i in ids)}
    for scenario_id in question.core:
        entities = campus.scenario(scenario_id).entities
        core |= {*entities.get("equipment", ()), *entities.get("zones", ())}
    for intervention in campus.interventions:
        if intervention.id in question.interventions:
            correct |= {intervention.id, *(i for ids in intervention.entities.values() for i in ids)}
            core.add(intervention.id)
    return Truth(frozenset(correct), frozenset(core))


@dataclass(slots=True)
class Score:
    """One question's scores. Ratios are None when their denominator is zero."""

    id: str
    replay_ok: bool
    findings: int
    precision: float | None
    recall: float | None
    compliance: float | None
    first_try_compliance: float | None
    evidence_completeness: float | None
    hallucination_rate: float | None
    tool_calls: int
    denied: int
    latency_s: float
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    named: list[str] = field(default_factory=list[str])
    false_positives: list[str] = field(default_factory=list[str])
    missed: list[str] = field(default_factory=list[str])
    unknown: list[str] = field(default_factory=list[str])
    estimates: list[str] = field(default_factory=list[str])


def _ratio(numerator: int, denominator: int) -> float | None:
    return None if denominator == 0 else round(numerator / denominator, 3)


def score(
    question: Question,
    record: SessionRecord,
    *,
    diagnosis: Diagnosis,
    expected: Truth,
    db: relate.Connection,
    catalog: Catalog,
    replay_ok: bool,
) -> Score:
    fault_ids = sorted({f for x in diagnosis.findings for f in x.fault_ids})
    equipment: set[str] = set()
    if fault_ids:
        rows = db.execute(catalog.get("agent_fault_severity").statement, {"ids": fault_ids}).fetchall()
        equipment = {str(r["equipment"]) for r in rows}
    named = {e for x in diagnosis.findings for e in x.entity_ids} | equipment
    cited = {*fault_ids, *named} | ({diagnosis.building} if diagnosis.building else set())
    unknown = {u for x in diagnosis.findings for u in x.unknown_ids}
    if any(i.startswith("building ") for i in diagnosis.issues) and diagnosis.building:
        unknown.add(diagnosis.building)
    attempts = [c for c in record.tool_calls if c.tool == READ_CYPHER]
    ran = [c for c in attempts if c.decision == "allow"]
    backed = sum(1 for x in diagnosis.findings if x.backed)
    return Score(
        id=question.id,
        replay_ok=replay_ok,
        findings=len(diagnosis.findings),
        precision=_ratio(len(named & expected.correct), len(named)),
        recall=_ratio(len(expected.core & named), len(expected.core)),
        compliance=_ratio(sum(1 for c in ran if c.query_id and not c.explore), len(ran)),
        first_try_compliance=_ratio(len(ran), len(attempts)),
        evidence_completeness=_ratio(backed, len(diagnosis.findings)),
        hallucination_rate=_ratio(len(unknown & cited), len(cited)),
        tool_calls=len(record.tool_calls),
        denied=sum(1 for c in record.tool_calls if c.decision == "deny"),
        latency_s=round(record.usage.duration_ms / 1000, 1),
        input_tokens=record.usage.input_tokens
        + record.usage.cache_read_tokens
        + record.usage.cache_creation_tokens,
        output_tokens=record.usage.output_tokens,
        cost_usd=record.usage.cost_usd,
        named=sorted(named),
        false_positives=sorted(named - expected.correct),
        missed=sorted(expected.core - named),
        unknown=sorted(unknown),
        estimates=list(
            {  # one line per estimate, however many findings cite it
                x.saving.estimate_id: f"{x.saving.estimate_id} {x.saving.measure}: {x.saving.kwh:,.0f} "
                f"{x.saving.unit} ({x.saving.kwh_low:,.0f}-{x.saving.kwh_high:,.0f})"
                for x in diagnosis.findings
                if x.saving is not None
                and x.saving.kwh is not None
                and x.saving.kwh_low is not None
                and x.saving.kwh_high is not None
            }.values()
        ),
    )


def summarise(scores: list[Score], *, model: str | None, store: str) -> dict[str, Any]:
    """Headline numbers over all questions, plus the per-question scores."""

    def mean(values: list[float | None]) -> float | None:
        present = [v for v in values if v is not None]
        return None if not present else round(sum(present) / len(present), 3)

    findings = sum(s.findings for s in scores)
    return {
        "mode": "replay",
        "model": model,
        "store": store,
        "simulated": True,
        "questions": len(scores),
        "replayed_ok": sum(1 for s in scores if s.replay_ok),
        "headline": {
            "precision": mean([s.precision for s in scores]),
            "recall": mean([s.recall for s in scores]),
            "compliance": mean([s.compliance for s in scores]),
            "first_try_compliance": mean([s.first_try_compliance for s in scores]),
            "evidence_completeness": _ratio(
                sum(round((s.evidence_completeness or 0) * s.findings) for s in scores), findings
            ),
            "hallucination_rate": mean([s.hallucination_rate for s in scores]),
            "findings": findings,
            "tool_calls_per_question": mean([float(s.tool_calls) for s in scores]),
            "latency_s_per_question": mean([s.latency_s for s in scores]),
            "tokens_per_question": mean([float(s.input_tokens + s.output_tokens) for s in scores]),
            "cost_usd_total": round(sum(s.cost_usd or 0.0 for s in scores), 4),
        },
        "scores": [asdict(s) for s in scores],
    }


Replayer = Callable[[SessionRecord], Awaitable[tuple[Diagnosis, bool]]]
"""Replays a session; returns the replayed Diagnosis and whether every check passed."""


async def evaluate(
    questions: list[Question],
    sessions: Path,
    *,
    campus: CampusScenario,
    db: relate.Connection,
    catalog: Catalog,
    replayer: Replayer,
) -> list[Score]:
    """Score every question that has a recorded session in ``sessions``."""
    scores: list[Score] = []
    for question in questions:
        path = sessions / f"{question.id}.json"
        if not path.exists():
            continue
        record = load_session(path)
        diagnosis, ok = await replayer(record)
        expected = truth(question, campus)
        scores.append(
            score(
                question, record, diagnosis=diagnosis, expected=expected, db=db, catalog=catalog, replay_ok=ok
            )
        )
    return scores


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{100 * value:.0f} %"


def markdown(summary: dict[str, Any]) -> str:
    """The evaluation as a short Markdown report."""
    head = summary["headline"]
    lines = [
        "# Agent evaluation",
        "",
        f"Replay of the recorded sessions against `{summary['store']}` (model `{summary['model']}`). "
        "The campus is **simulated**; ground truth is the planted scenarios of "
        "`src/barid/twin/scenarios/doha_campus.yaml`. Produced by `barid agent eval`.",
        "",
        f"- Questions: {summary['questions']} ({summary['replayed_ok']} replayed with every digest matching)",
        f"- Entity precision: {_pct(head['precision'])}; recall of core entities: {_pct(head['recall'])}",
        f"- Catalogue compliance: {_pct(head['compliance'])} of statements that reached the store; "
        f"first-try compliance {_pct(head['first_try_compliance'])} of the model's attempts",
        f"- Evidence completeness: {_pct(head['evidence_completeness'])} of {head['findings']} findings",
        f"- Hallucinated-entity rate: {_pct(head['hallucination_rate'])}",
        f"- Per question: {head['tool_calls_per_question']} tool calls, {head['latency_s_per_question']} s, "
        f"{head['tokens_per_question']:,.0f} tokens; total cost ${head['cost_usd_total']}",
        "",
        "| Question | Findings | Precision | Recall | Compliance | First try | Evidence | Hallucinated "
        "| Calls | Denied | Time (s) |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in summary["scores"]:
        lines.append(
            f"| {s['id']} | {s['findings']} | {_pct(s['precision'])} | {_pct(s['recall'])} "
            f"| {_pct(s['compliance'])} "
            f"| {_pct(s['first_try_compliance'])} | {_pct(s['evidence_completeness'])} "
            f"| {_pct(s['hallucination_rate'])} | {s['tool_calls']} | {s['denied']} | {s['latency_s']} |"
        )
    lines += ["", "## Per question", ""]
    for s in summary["scores"]:
        lines.append(f"**{s['id']}**: named {', '.join(s['named']) or 'nothing'}.")
        if s["missed"]:
            lines.append(f"Missed: {', '.join(s['missed'])}.")
        if s["false_positives"]:
            lines.append(f"Outside the planted scenarios: {', '.join(s['false_positives'])}.")
        if s["unknown"]:
            lines.append(f"Not in the graph: {', '.join(s['unknown'])}.")
        if s["estimates"]:
            lines.append(f"Saving estimates (Barid estimator, simulated data): {'; '.join(s['estimates'])}.")
        lines.append("")
    lines += [
        "Definitions are in `src/barid/agent/eval.py`. Precision is strict: an entity with a real, "
        "rule-detected fault that no scenario planted counts as a false positive.",
        "",
    ]
    return "\n".join(lines)


def write_report(summary: dict[str, Any], directory: Path) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    as_json = directory / "eval.json"
    as_md = directory / "eval.md"
    as_json.write_text(json.dumps(summary, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    as_md.write_text(markdown(summary), encoding="utf-8")
    return as_json, as_md
