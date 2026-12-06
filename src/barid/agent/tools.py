"""Barid's own tools for the agent: the catalogue listing, saving estimator, search and enhanced schema.

They run in this process, beside the Relate MCP server. None reads the twin for the model
in free form: ``list_queries`` describes the catalogue, ``estimate_saving`` is deterministic
code over the harness's own connection, so its numbers are facts the model can quote but
not produce (ADR-005), ``search`` runs the catalogue's hybrid search in the store, and
``get_enhanced_schema`` adds example values and similar catalogue entries to ``get_schema``
for Explore. ``whatif_preview`` gives the twin's preview of a fix through the :class:`Previewer`
seam, so the agent asks the twin without importing it. The same :class:`Toolbox` serves a live
session (through the SDK) and a replay (called directly).

**Versions.** The listing a recorded session saw must replay unchanged, so its shape is
versioned (:data:`LISTING`, kept on the record as ``listing_shape``; older records give their
format): shape 1 shows each parameter's description, shape 2 also the type it accepts and the
columns each entry returns, and shape 3 is shape 2 without the Cypher text of each entry. The
model runs a query by its id and the guard refuses any other statement, so the text was half the
listing (27,954 of 53,061 characters) and nothing the model could use.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import relate

from barid.agent.guard import ENHANCED_SCHEMA, ESTIMATE_SAVING, LIST_QUERIES, SEARCH, WHATIF_PREVIEW, Guard
from barid.agent.savings import EstimateError, SavingEstimate, estimate
from barid.agent.search import KINDS, content_words, search, similarity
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
    "WHATIF_DESCRIPTION",
    "WHATIF_INPUT",
    "Previewer",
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
SEARCH_KINDS = KINDS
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
            "description": "Only these kinds of hit; leave out for all six.",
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
    "The catalogue: Barid's prewritten, tested Cypher queries (Neo4j's narrow tools for frequent "
    "questions) that read_cypher runs by id, each with what it answers, its parameters with the type "
    "each accepts, and the columns it returns.\n"
    "Use it first, to choose a query; not to read data: it reads nothing from the graph."
)
ESTIMATE_DESCRIPTION = (
    "Barid's deterministic estimate of what fixing the given faults would save (one measure, one "
    "building): kWh thermal (kWh_th) of chilled water with a range, the method and its assumptions, or "
    "why no estimate exists, with an estimate_id to cite.\n"
    "Use it whenever an answer says what a fix would save; not for savings already measured (M&V "
    "Outcomes: mv_outcomes), and never compute a saving yourself."
)
SEARCH_DESCRIPTION = (
    "Hybrid search run in the graph database (Relate's full-text and vector search in one Cypher "
    "statement, fused by reciprocal rank) over the cooling graph: equipment (district cooling plant, "
    "thermal storage, ETS, AHU, FCU, VAV, fresh-air unit, chilled-water riser), rooms and guest rooms, "
    "findings (faults), rules, inbox cards and notes. Each hit shows its rank and score in the words list "
    "(BM25) and in the vector list, and where it is: building, floor and the units that serve it. Quotes "
    "and parentheses carry no meaning.\n"
    "Use it to turn a person's words ('ballroom air handler', 'room 1204', 'low delta-T') into graph ids; "
    "not for counts, energy or anything a catalogue query answers."
)
ENHANCED_SCHEMA_DESCRIPTION = (
    "Neo4j's enhanced schema for text-to-Cypher, in Explore only: the values the store holds for "
    "enum-like properties (rule ids, room uses, finding and card states, event kinds, day types, M&V "
    "verdicts) and up to three catalogue queries most like the question, with their Cypher as examples.\n"
    "Use it after get_schema and before writing a free read-only statement; not when a catalogue query "
    "answers the question."
)

WHATIF_TARGET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_:.+-]{1,119}")
"""A card (``C-...``), work order (``WO-...``, ``INT-...``) or intervention (``I1``) id."""
WHATIF_INPUT: dict[str, Any] = {
    "type": "object",
    "properties": {
        "target": {
            "type": "string",
            "minLength": 2,
            "maxLength": 120,
            "pattern": f"^{WHATIF_TARGET.pattern}$",
            "description": "The card, work order or intervention id whose fix to preview.",
        }
    },
    "required": ["target"],
    "additionalProperties": False,
}
WHATIF_DESCRIPTION = (
    "Barid's twin preview of a fix before it is approved: the twin run over a stated window with and "
    "without the card's fix, on the same weather, occupancy and calendar. Gives the electricity it would "
    "avoid (kWh, with the range the year's weather moves it over), the hours each room in its scope leaves "
    "the comfort band, and the comfort guard's verdict, which refuses a fix that saves energy by leaving "
    "occupied rooms uncomfortable and names them.\n"
    "Use it when asked what a fix would do or whether it is safe for comfort. It is a simulation: quote it "
    "as a twin preview, never as a measured saving (M&V Outcomes: mv_outcomes)."
)
WHATIF_QUERY = "agent_whatif_preview"


class Previewer(Protocol):
    """The what-if seam: previews a fix on the twin (:class:`barid.live.whatif.StorePreviewer`).

    The agent never imports the simulator; the composition layer hands one in. Without one, the
    tool reads the previews the store build wrote (``agent_whatif_preview``).
    """

    def preview(self, target: str, *, site: str | None = None) -> list[dict[str, Any]]: ...


EXAMPLE_THRESHOLD = 0.2
"""Least hash-384 cosine similarity, over content words, between a question and a catalogue entry's title and
description for the entry to be shown as an Explore example. Set on the twelve golden questions
(tests/agent/test_explore.py): at 0.20, 9 of 12 are shown an entry that answers them; it barely moves
from 0.15 to 0.22 and falls to 6 of 12 at 0.25."""
EXAMPLES = 3

SCHEMA_EXAMPLES = "agent_schema_examples"


def _entry_text(query: Query) -> str:
    return content_words(f"{query.title}. {query.description}")


def similar_queries(queries: dict[str, Query], question: str) -> list[tuple[Query, float]]:
    """Up to three catalogue entries most like ``question``, each at or above :data:`EXAMPLE_THRESHOLD`,
    best first (ties by id)."""
    words = content_words(question)
    scored = sorted(
        ((similarity(words, _entry_text(q)), q.id) for q in queries.values()), key=lambda s: (-s[0], s[1])
    )
    return [(queries[key], score) for score, key in scored if score >= EXAMPLE_THRESHOLD][:EXAMPLES]


LISTING = 3
"""The ``list_queries`` shape a new session is shown."""


@dataclass(slots=True)
class Toolbox:
    """The in-process tools of one session, and the estimates they produced.

    ``listing`` is the ``list_queries`` shape to give (see the module's Versions).
    """

    db: relate.Connection
    guard: Guard
    estimates: dict[str, SavingEstimate] = field(default_factory=dict[str, SavingEstimate])
    listing: int = 3
    whatif: Previewer | None = None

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
        listed = [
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
        if self.listing >= LISTING:
            for entry in listed:
                del entry["statement"]
        return listed

    def estimate_saving(self, fault_ids: list[str]) -> dict[str, Any]:
        result = estimate(self.db, self.guard.catalog, fault_ids)
        self.estimates[result.estimate_id] = result
        return result.model_dump()

    def search(self, text: str, kinds: list[str] | None = None, limit: int = 10) -> dict[str, Any]:
        """The hybrid search as the store runs it (``agent_search``), with each list's rank and score
        beside each hit so the ranking can be checked."""
        unknown = sorted(set(kinds or []) - set(SEARCH_KINDS))
        if unknown or not text.strip() or not 1 <= limit <= 50:
            return {
                "error": f"search takes text, kinds from {', '.join(SEARCH_KINDS)} (got {unknown}) and a "
                "limit "
                "from 1 to 50."
            }
        return {"text": text, "hits": search(self.db, self.guard.catalog, text, kinds, limit)}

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

    def whatif_preview(self, target: str) -> dict[str, Any]:
        """The twin preview of ``target``'s fix: simulated now if a previewer is wired in, else as
        the store build wrote it. Labelled a twin preview, never a saving."""
        if not WHATIF_TARGET.fullmatch(target):
            return {"error": "whatif_preview takes one card, work order or intervention id."}
        if self.whatif is not None:
            try:
                previews = self.whatif.preview(target)
            except LookupError as exc:
                return {"error": str(exc)}
        else:
            rows = run(self.db, self.guard.catalog.get(WHATIF_QUERY), {"id": target, "limit": 20})
            previews = [dict(r) for r in rows]
        if not previews:
            return {"error": f"no twin preview of {target} in this store."}
        return {"kind": "twin preview", "simulated": True, "target": target, "previews": previews}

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
            elif tool == WHATIF_PREVIEW:
                payload = self.whatif_preview(str(arguments.get("target") or ""))
            else:
                payload = {"error": f"unknown tool {tool}"}
        except EstimateError as exc:
            return json.dumps({"error": str(exc)}), True
        return json.dumps(payload, ensure_ascii=False, default=str), isinstance(
            payload, dict
        ) and "error" in payload
