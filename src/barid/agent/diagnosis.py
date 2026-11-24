"""What the model answers, and the Diagnosis the harness builds from it.

Two models, on purpose. :class:`AgentReport` is the model's structured output: claims, the
fault and entity ids they rest on, the queries that back them and an estimate id. It has
no field for severity or for a saving amount, so the model cannot supply either.
:class:`Diagnosis` is what Barid shows and records. The harness fills it from the report
and from code: severity copied from the cited Fault nodes, the row count and digest of
every cited query run, the saving copied from the estimator, the M&V Outcome of any cited
intervention copied from the graph, and the ids that do not exist.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from barid.agent.savings import SavingEstimate

__all__ = [
    "AgentReport",
    "Diagnosis",
    "Evidence",
    "EvidenceRef",
    "Finding",
    "MeasuredOutcome",
    "ProposedFinding",
    "output_schema",
]


class EvidenceRef(BaseModel):
    """A query the model ran and cites."""

    model_config = ConfigDict(extra="forbid")

    query_id: str = Field(description="Catalogue id of a query you ran in this session, e.g. agent_faults.")
    params: dict[str, Any] = Field(description="The exact parameters you ran it with.")


class ProposedFinding(BaseModel):
    """One judgment, as the model states it."""

    model_config = ConfigDict(extra="forbid")

    claim: str = Field(description="One or two sentences: what is wrong, where, and why you think so.")
    fault_ids: list[str] = Field(
        description="Ids of Fault nodes this claim rests on, exactly as returned; [] when no rule fired."
    )
    entity_ids: list[str] = Field(
        description="Ids of the entities the claim is about (equipment, zones, rooms, meters), as returned."
    )
    evidence: list[EvidenceRef] = Field(
        min_length=1, description="The query runs whose rows support the claim."
    )
    recommended_action: str = Field(description="What the facility manager should do, concretely.")
    estimate_id: str | None = Field(
        description="estimate_id returned by estimate_saving for this action, or null. Never a number."
    )
    confidence: float = Field(ge=0.0, le=1.0, description="Your confidence in the claim, 0 to 1.")


class AgentReport(BaseModel):
    """The model's structured answer."""

    model_config = ConfigDict(extra="forbid")

    building: str = Field(
        description="Id of the building the answer is about, or the site id for the campus."
    )
    summary: str = Field(description="Two or three plain sentences for a facility manager.")
    findings: list[ProposedFinding] = Field(max_length=6, description="Most important first.")
    open_questions: list[str] = Field(description="What the data cannot settle and who could answer it.")


class Evidence(BaseModel):
    """A cited query, resolved against the session's tool calls."""

    model_config = ConfigDict(extra="forbid")

    query_id: str
    params: dict[str, Any]
    call: int | None = Field(description="Number of the backing tool call in the session, or None.")
    row_count: int | None
    digest: str | None


class MeasuredOutcome(BaseModel):
    """An M&V Outcome of a cited intervention, copied verbatim (barid.mv.outcome.OUTCOME_CONTRACT)."""

    model_config = ConfigDict(extra="forbid")

    intervention: str
    outcome: str
    verdict: str | None
    verdict_reason: str | None
    unit: str | None
    saved_kwh: float | None
    ci_low: float | None
    ci_high: float | None
    confidence: float | None
    simulated: bool | None
    impact_assumptions: str | None


class Finding(BaseModel):
    """One judgment with the facts code attached to it."""

    model_config = ConfigDict(extra="forbid")

    claim: str
    fault_ids: list[str]
    entity_ids: list[str]
    evidence: list[Evidence]
    recommended_action: str
    confidence: float
    severity: float | None = Field(description="Highest rule-derived severity of the cited faults.")
    severity_level: str | None
    saving: SavingEstimate | None
    outcomes: list[MeasuredOutcome] = Field(description="M&V Outcomes of cited interventions, verbatim.")
    path: list[str] = Field(description="Graph path from the cooling plant to the affected entity.")
    unknown_ids: list[str] = Field(description="Cited ids that do not exist in the graph.")
    issues: list[str]

    @property
    def backed(self) -> bool:
        """True when at least one cited query matches a query the session ran."""
        return any(e.call is not None for e in self.evidence)


class Diagnosis(BaseModel):
    """The answer to one question, as Barid records and renders it."""

    model_config = ConfigDict(extra="forbid")

    question: str
    model: str
    building: str | None
    summary: str
    findings: list[Finding]
    open_questions: list[str]
    issues: list[str]


def output_schema() -> dict[str, Any]:
    """JSON schema of :class:`AgentReport` with every ``$ref`` inlined, for structured output."""
    schema = AgentReport.model_json_schema()
    defs: dict[str, Any] = schema.pop("$defs", {})

    def inline(node: Any) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str):
                return inline(defs[ref.rsplit("/", 1)[-1]])
            return {k: inline(v) for k, v in node.items()}
        if isinstance(node, list):
            return [inline(v) for v in node]
        return node

    return inline(schema)
