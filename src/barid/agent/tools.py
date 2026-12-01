"""Barid's own tools for the agent: the catalogue listing, saving estimator, search and enhanced schema.

They run in this process, beside the Relate MCP server. None reads the twin for the model
in free form: ``list_queries`` describes the catalogue, ``estimate_saving`` is deterministic
code over the harness's own connection, so its numbers are facts the model can quote but
not produce (ADR-005), ``search`` ranks what one catalogue query reads, and
``get_enhanced_schema`` adds example values and similar catalogue entries to ``get_schema``
for Explore. The same :class:`Toolbox` serves a live session (through the SDK) and a replay
(called directly).

**Versions.** The listing a recorded session saw must replay unchanged, so its shape is
versioned with the session format: format 1 sessions see each parameter's description, and
format 2 sessions also see the type it accepts and the columns each entry returns.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import relate

from barid.agent.guard import ENHANCED_SCHEMA, ESTIMATE_SAVING, LIST_QUERIES, SEARCH, Guard
from barid.agent.savings import EstimateError, SavingEstimate, estimate
from barid.agent.search import Document, Index, content_words
from barid.catalog import Query
from barid.store import run

__all__ = [
    "ENHANCED_SCHEMA_DESCRIPTION",
    "ENHANCED_SCHEMA_INPUT",
    "ESTIMATE_DESCRIPTION",
    "ESTIMATE_INPUT",
    "EXAMPLE_THRESHOLD",
    "LIST_DESCRIPTION",
    "LIST_INPUT",
    "SEARCH_DESCRIPTION",
    "SEARCH_INPUT",
    "SEARCH_KINDS",
    "Toolbox",
    "similar_queries",
]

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
SEARCH_KINDS = ("equipment", "room", "finding", "rule", "card")
SEARCH_INPUT: dict[str, Any] = {
    "type": "object",
    "properties": {
        "text": {
            "type": "string",
            "minLength": 1,
            "maxLength": 200,
            "description": "Words a person would type.",
        },
        "kinds": {
            "type": "array",
            "items": {"enum": list(SEARCH_KINDS)},
            "description": "Only these kinds of entry; leave out for all five.",
        },
        "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Most hits returned (10)."},
    },
    "required": ["text"],
    "additionalProperties": False,
}
ENHANCED_SCHEMA_INPUT: dict[str, Any] = {
    "type": "object",
    "properties": {
        "question": {"type": "string", "minLength": 1, "description": "The question being explored."}
    },
    "required": ["question"],
    "additionalProperties": False,
}

LIST_DESCRIPTION = (
    "The catalogue of prewritten, tested Cypher queries that read_cypher runs (Neo4j's narrow tools for "
    "frequent questions): id, title, what each answers, every parameter with the type it accepts, and "
    "the columns it returns. Pass an id as read_cypher's statement. Use it first, to choose queries; it "
    "reads nothing from the graph."
)
ESTIMATE_DESCRIPTION = (
    "Barid's deterministic saving estimate for fixing the given faults (one measure, one building). "
    "Returns an estimate_id to cite, the kWh thermal with a range, the method and its assumptions, "
    "or the reason no estimate exists. Use it whenever an answer states what a fix would save; never "
    "compute savings yourself. Not for savings already achieved: those are M&V Outcomes (mv_outcomes)."
)
SEARCH_DESCRIPTION = (
    "Hybrid search over the building graph: equipment (plant, ETS, AHU, FCU, VAV, fresh-air unit, "
    "riser), rooms, findings (faults), rules and inbox cards. Two ranked lists, full-text words (BM25) "
    "and a vector of word pieces, are fused by reciprocal rank; each hit shows its rank in both. Use it "
    "to turn a person's words ('ballroom air handler', 'room 1204', 'low delta T') into graph ids; not "
    "for counts, energy or anything a catalogue query answers. Quotes and parentheses carry no meaning."
)
ENHANCED_SCHEMA_DESCRIPTION = (
    "Neo4j's enhanced schema, for Explore: the values the store holds for enum-like properties (rule "
    "ids, room uses, finding and card states, event kinds, day types) and up to three catalogue queries "
    "like the question, with their Cypher as examples. Use it after get_schema and before writing a "
    "free statement; not needed when a catalogue query answers the question."
)

EXAMPLE_THRESHOLD = 0.2
"""Least hash-384 cosine similarity, over content words, between a question and a catalogue entry's title and
description for the entry to be shown as an Explore example. Set on the twelve golden questions
(tests/agent/test_explore.py): at 0.20, 9 of 12 are shown an entry that answers them; it barely moves
from 0.15 to 0.22 and falls to 6 of 12 at 0.25."""
EXAMPLES = 3

CORPUS = "agent_search_corpus"
SCHEMA_EXAMPLES = "agent_schema_examples"


def _entry_text(query: Query) -> str:
    return content_words(f"{query.title}. {query.description}")


def similar_queries(queries: dict[str, Query], question: str) -> list[tuple[Query, float]]:
    """Up to three catalogue entries most like ``question``, each at or above :data:`EXAMPLE_THRESHOLD`."""
    index = Index([Document("query", q.id, "", q.title, _entry_text(q)) for q in queries.values()])
    ranked = [
        (queries[key], score)
        for key, score in index.similar(content_words(question))
        if score >= EXAMPLE_THRESHOLD
    ]
    return ranked[:EXAMPLES]


@dataclass(slots=True)
class Toolbox:
    """The in-process tools of one session, and the estimates they produced.

    ``listing`` is the session format whose ``list_queries`` shape to give (see the module's Versions).
    """

    db: relate.Connection
    guard: Guard
    estimates: dict[str, SavingEstimate] = field(default_factory=dict[str, SavingEstimate])
    listing: int = 2
    _index: Index | None = None

    def list_queries(self) -> list[dict[str, Any]]:
        entries = sorted(self.guard.queries.values(), key=lambda q: q.id)
        if self.listing == 1:
            return [
                {
                    "id": q.id,
                    "title": q.title,
                    "description": q.description,
                    "params": q.params,
                    "statement": q.statement,
                }
                for q in entries
            ]
        return [
            {
                "id": q.id,
                "title": q.title,
                "description": q.description,
                "params": {
                    name: text + (f" Accepts {q.types[name].summary()}." if name in q.types else "")
                    for name, text in q.params.items()
                },
                "returns": sorted(q.meta.get("returns") or {}, key=list(q.meta.get("returns") or {}).index),
                "statement": q.statement,
            }
            for q in entries
        ]

    def estimate_saving(self, fault_ids: list[str]) -> dict[str, Any]:
        result = estimate(self.db, self.guard.catalog, fault_ids)
        self.estimates[result.estimate_id] = result
        return result.model_dump()

    def search(self, text: str, kinds: list[str] | None = None, limit: int = 10) -> dict[str, Any]:
        """The hybrid search, with the lists' ranks beside each hit so the ranking can be checked."""
        unknown = sorted(set(kinds or []) - set(SEARCH_KINDS))
        if unknown or not text.strip() or not 1 <= limit <= 50:
            return {
                "error": f"search takes text, kinds from {', '.join(SEARCH_KINDS)} (got {unknown}) and a "
                "limit "
                "from 1 to 50."
            }
        hits = self.index().search(text, kinds, limit)
        return {
            "text": text,
            "hits": [
                {
                    "kind": h.kind,
                    "id": h.id,
                    "label": h.label,
                    "title": h.title,
                    "rrf": h.rrf,
                    "words_rank": h.words_rank,
                    "vector_rank": h.vector_rank,
                }
                for h in hits
            ],
        }

    def index(self) -> Index:
        """The search index over the store, read once per session through the corpus query."""
        if self._index is None:
            rows = run(self.db, self.guard.catalog.get(CORPUS), {})
            self._index = Index([Document.of(r) for r in rows])
        return self._index

    def enhanced_schema(self, question: str) -> dict[str, Any]:
        """Example values of enum-like properties, and the catalogue entries most like the question."""
        rows = run(self.db, self.guard.catalog.get(SCHEMA_EXAMPLES), {})
        return {
            "values": [
                {"label": r["label"], "property": r["property"], "values": list(r["values"])} for r in rows
            ],
            "examples": [
                {"id": q.id, "title": q.title, "similarity": round(score, 3), "statement": q.statement}
                for q, score in similar_queries(self.guard.queries, question)
            ],
        }

    def call(self, tool: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """Run one tool by its full name; returns the JSON text and whether it is an error."""
        try:
            if tool == LIST_QUERIES:
                payload: Any = self.list_queries()
            elif tool == ESTIMATE_SAVING:
                payload = self.estimate_saving([str(i) for i in arguments.get("fault_ids") or []])
            elif tool == SEARCH:
                kinds = arguments.get("kinds")
                payload = self.search(
                    str(arguments.get("text") or ""),
                    [str(k) for k in kinds] if isinstance(kinds, list) else None,
                    int(arguments.get("limit") or 10),
                )
            elif tool == ENHANCED_SCHEMA:
                payload = self.enhanced_schema(str(arguments.get("question") or ""))
            else:
                payload = {"error": f"unknown tool {tool}"}
        except EstimateError as exc:
            return json.dumps({"error": str(exc)}), True
        return json.dumps(payload, ensure_ascii=False, default=str), isinstance(
            payload, dict
        ) and "error" in payload
