"""Barid's own tools for the agent: the catalogue listing and the saving estimator.

They run in this process, beside the Relate MCP server. Neither reads the twin for the
model: ``list_queries`` describes the catalogue, and ``estimate_saving`` is deterministic
code over the harness's own connection, so its numbers are facts the model can quote but
not produce (ADR-005). The same :class:`Toolbox` serves a live session (through the SDK)
and a replay (called directly).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import relate

from barid.agent.guard import ESTIMATE_SAVING, LIST_QUERIES, Guard
from barid.agent.savings import EstimateError, SavingEstimate, estimate

__all__ = ["ESTIMATE_INPUT", "LIST_INPUT", "Toolbox"]

LIST_INPUT: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}
ESTIMATE_INPUT: dict[str, Any] = {
    "type": "object",
    "properties": {
        "fault_ids": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": 40,
            "description": "Fault ids that one measure in one building would fix.",
        }
    },
    "required": ["fault_ids"],
    "additionalProperties": False,
}

LIST_DESCRIPTION = (
    "List the catalogue queries read_cypher accepts: id, title, description, declared parameters "
    "and statement. Pass an id as read_cypher's statement."
)
ESTIMATE_DESCRIPTION = (
    "Barid's deterministic saving estimate for fixing the given faults (one measure, one building). "
    "Returns an estimate_id to cite, the kWh thermal with a range, the method and its assumptions, "
    "or the reason no estimate exists. Never compute savings yourself."
)


@dataclass(slots=True)
class Toolbox:
    """The in-process tools of one session, and the estimates they produced."""

    db: relate.Connection
    guard: Guard
    estimates: dict[str, SavingEstimate] = field(default_factory=dict[str, SavingEstimate])

    def list_queries(self) -> list[dict[str, Any]]:
        return [
            {
                "id": q.id,
                "title": q.title,
                "description": q.description,
                "params": q.params,
                "statement": q.statement,
            }
            for q in sorted(self.guard.queries.values(), key=lambda q: q.id)
        ]

    def estimate_saving(self, fault_ids: list[str]) -> dict[str, Any]:
        result = estimate(self.db, self.guard.catalog, fault_ids)
        self.estimates[result.estimate_id] = result
        return result.model_dump()

    def call(self, tool: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """Run one tool by its full name; returns the JSON text and whether it is an error."""
        try:
            if tool == LIST_QUERIES:
                payload: Any = self.list_queries()
            elif tool == ESTIMATE_SAVING:
                payload = self.estimate_saving([str(i) for i in arguments.get("fault_ids") or []])
            else:
                payload = {"error": f"unknown tool {tool}"}
        except EstimateError as exc:
            return json.dumps({"error": str(exc)}), True
        return json.dumps(payload, ensure_ascii=False, default=str), isinstance(
            payload, dict
        ) and "error" in payload
