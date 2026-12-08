"""The record of one agent session, and how a tool result is reduced to a checkable fact.

A session is saved as JSON: the question, the model, the hash of the prompt, every tool
call in order (what the model asked for, what the guard decided, what ran, and a digest of
what came back), the model's report and the Diagnosis. Replay re-runs each call and
compares digests, so a recording is a claim about the graph that anyone can check without
an API key.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field

from barid.agent.diagnosis import AgentReport, Diagnosis
from barid.agent.digest import (
    GROWING_LABELS,
    LEDGER_LABELS,
    PROVENANCE_LABELS,
    digest,
    ledger_free,
    rows_digest,
    schema_digest,
    twin_schema_digest,
)
from barid.agent.guard import ENHANCED_SCHEMA, GET_SCHEMA, LIST_QUERIES, READ_CYPHER, SEARCH
from barid.agent.savings import SavingEstimate

__all__ = [
    "CUT_BY_CLI",
    "FORMAT",
    "MODEL_ROWS_CHARS",
    "TWIN_KINDS",
    "ResultFacts",
    "SessionRecord",
    "ToolCall",
    "Usage",
    "carried_by",
    "content_text",
    "enhanced_schema_view",
    "fit_rows",
    "load_session",
    "result_facts",
    "save_session",
]

FORMAT = 2
"""Version of the record. Format 2 sessions were shown the typed ``list_queries`` listing (see
:mod:`barid.agent.tools`); format 1 recordings replay against the listing they saw."""


class ToolCall(BaseModel):
    """One tool call: the request, the guard's decision and a digest of the result."""

    model_config = ConfigDict(extra="forbid")

    n: int
    tool: str
    input: dict[str, Any] = Field(description="The arguments as the model sent them.")
    decision: Literal["allow", "deny"]
    reason: str
    query_id: str | None = None
    params: dict[str, Any] | None = None
    fingerprint: str | None = Field(default=None, description="Catalogue fingerprint of the statement run.")
    statement: str | None = Field(default=None, description="Free statement (explore mode only).")
    explore: bool = False
    row_count: int | None = None
    digest: str | None = None
    ledger_free_digest: str | None = Field(
        default=None,
        description="For rows that name ledger events (a card's memory): the digest of the rows with "
        "those references masked (barid.agent.digest.ledger_free), which replay compares; None otherwise.",
    )
    listing: list[str] | None = Field(
        default=None, description="For list_queries: the ids of the entries the model was shown."
    )
    hits: list[str] | None = Field(
        default=None,
        description="For search: the building things among the hits, as kind:id (equipment, findings, "
        "rooms, rules); ledger_free_digest is the digest of what the search said of them.",
    )
    error: str | None = None
    ms: float | None = Field(
        default=None,
        description="Wall time from the guard's decision to the result, in ms; a denied call's is the "
        "guard's own time. Not compared by replay.",
    )
    cost_usd: float | None = Field(
        default=None,
        description="The cost of the model turn that asked for this call, at list prices, shared "
        "equally among the calls that turn made (barid.agent.cost). Not compared by replay.",
    )


class Usage(BaseModel):
    """What the session cost, as the SDK reports it."""

    model_config = ConfigDict(extra="forbid")

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    cost_usd: float | None = None
    duration_ms: int = 0
    duration_api_ms: int = 0
    num_turns: int = 0
    first_turn_cache_read: int | None = None
    """Tokens the session's first API turn read from the prompt cache: the shared prefix when an
    earlier session with the same prompt wrote it within the hour. None in older records."""
    first_turn_cache_write: int | None = None


class SessionRecord(BaseModel):
    """A complete, replayable session."""

    model_config = ConfigDict(extra="forbid")

    format: int = FORMAT
    id: str
    question_id: str | None
    question: str
    model: str
    prompt_hash: str
    store: str
    site: str | None = None
    """The id of the Site the store holds when recorded; a store carries the session's judgments only
    when it holds the same site (:func:`carried_by`). None in recordings made before it was kept."""
    explore: bool
    listing_shape: int | None = None
    """The ``list_queries`` shape the session was shown (:data:`barid.agent.tools.LISTING`); None in
    records made before it was kept, which saw the shape of their format."""
    created_at: str
    as_of: str | None = None
    """The store's last day of data when recorded (ISO date): "today" for the agent, and the date
    its judgments are as of. ``created_at`` is when the recording was made."""
    sdk_version: str
    tool_calls: list[ToolCall]
    estimates: list[SavingEstimate]
    report: AgentReport | None
    report_error: str | None = None
    diagnosis: Diagnosis
    usage: Usage
    stop_reason: str | None = None


@dataclass(frozen=True, slots=True)
class ResultFacts:
    """What a tool result says, reduced to what replay can compare."""

    row_count: int | None
    digest: str | None
    error: str | None
    model_text: str | None
    """A compact text for the model, or None to pass the result through unchanged."""
    listing: list[str] | None = None
    """For ``list_queries``: the ids listed, in order."""
    ledger_free_digest: str | None = None
    """For rows that name ledger events: their digest with those references masked. For a search:
    the digest of its hits on the building (:func:`search_view`)."""
    hits: list[str] | None = None
    """For a search: its hits on the building, as ``kind:id``."""


def content_text(content: Any) -> str:
    """The text of an MCP result, whether given as blocks, a CallToolResult dict or a string."""
    if isinstance(content, str):
        return content
    if isinstance(content, dict) and "content" in content:
        return content_text(content["content"])
    if isinstance(content, list):
        return "".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
    return str(content)


def listing_digest(entries: Any, only: Collection[str] | None = None) -> str:
    """Digest of a ``list_queries`` payload without each entry's ``statement``.

    Ids, titles, descriptions, parameters and order stay in, so a listing that gains, loses,
    rewords or reorders an entry changes the digest, while an edit to a statement's text does
    not. With ``only``, the digest covers just the entries with those ids: the listing a session
    was shown still matches after the catalogue has gained entries, and no longer matches once
    one of its own entries is removed or reworded.
    """
    if isinstance(entries, list):
        kept: list[Any] = [
            e
            for e in cast("list[Any]", entries)
            if only is None or (isinstance(e, dict) and e.get("id") in only)
        ]
        entries = [
            {k: v for k, v in e.items() if k != "statement"} if isinstance(e, dict) else e for e in kept
        ]
    return digest(entries)


def listing_ids(entries: Any) -> list[str] | None:
    """The ids of a ``list_queries`` payload, in its order; None when it is not a listing."""
    if not isinstance(entries, list):
        return None
    return [str(e["id"]) for e in cast("list[Any]", entries) if isinstance(e, dict) and "id" in e]


def shown_listing(content: Any, shown: Collection[str]) -> tuple[str, list[str]]:
    """Re-read a listing as a session saw it: the digest of the ``shown`` entries, and the ids added since."""
    data: Any = json.loads(content_text(content))
    return listing_digest(data, only=shown), [i for i in listing_ids(data) or [] if i not in shown]


CUT_BY_CLI = "the result reached Barid cut by the CLI, not as Relate returned it"
"""The error a Relate call is recorded with when its result is not Relate's JSON. The Claude Code
CLI replaces an MCP result over its size limit with a note (``<persisted-output>``) before the hooks
see it, so the digest would be of that note and replay could never match it. The runner lifts the
limit (:data:`barid.agent.runner.MCP_RESULT_TOKENS`); this marks any result cut all the same."""


def result_facts(tool: str, content: Any) -> ResultFacts:
    """Digest a tool result. For ``read_cypher`` only columns and rows count (not timings)."""
    text = content_text(content)
    try:
        data: Any = json.loads(text)
    except json.JSONDecodeError:
        error = f"{CUT_BY_CLI}: {' '.join(text.split())[:160]}" if tool in (READ_CYPHER, GET_SCHEMA) else None
        return ResultFacts(row_count=None, digest=digest(text), error=error, model_text=None)
    if tool == READ_CYPHER and isinstance(data, dict):
        error = data.get("error")
        columns = [str(c) for c in data.get("columns") or []]
        rows: list[Any] = list(data.get("rows") or [])
        masked = ledger_free(rows)
        return ResultFacts(
            row_count=len(rows),
            digest=rows_digest(columns, rows),
            error=str(error) if error else None,
            model_text=_model_rows(columns, rows, error),
            ledger_free_digest=rows_digest(columns, masked) if masked != rows else None,
        )
    if tool == SEARCH and isinstance(data, dict) and isinstance(data.get("hits"), list):
        hits, view = search_view(data["hits"])
        return ResultFacts(
            row_count=len(data["hits"]),
            digest=digest(data),
            error=None,
            model_text=None,
            ledger_free_digest=view,
            hits=hits,
        )
    if tool == ENHANCED_SCHEMA and isinstance(data, dict):
        return ResultFacts(
            row_count=1,
            digest=digest(data),
            error=None,
            model_text=None,
            ledger_free_digest=digest(enhanced_schema_view(cast("dict[str, Any]", data))),
        )
    if tool == GET_SCHEMA and isinstance(data, dict):
        schema = cast("dict[str, Any]", data)
        return ResultFacts(
            row_count=len(schema),
            digest=schema_digest(schema),
            error=None,
            model_text=None,
            ledger_free_digest=twin_schema_digest(schema),
        )
    error = data.get("error") if isinstance(data, dict) else None
    count = len(data) if isinstance(data, list) else 1
    return ResultFacts(
        row_count=None if error else count,
        digest=listing_digest(data) if tool == LIST_QUERIES else digest(data),
        error=str(error) if error else None,
        model_text=None,
        listing=listing_ids(data) if tool == LIST_QUERIES and not error else None,
    )


def enhanced_schema_view(data: dict[str, Any]) -> dict[str, Any]:
    """What replay compares of ``get_enhanced_schema``: the stored values of the twin's labels and
    the ids of the catalogue examples.

    The values of the ledger's and the inbox's labels (a card's state, an intervention's status)
    change as sessions and people add to the store, and an example's title and statement change
    with the catalogue's text, which replay checks on the calls that run it.
    """
    skip = LEDGER_LABELS | GROWING_LABELS | PROVENANCE_LABELS
    values = [v for v in data.get("values") or [] if isinstance(v, dict) and v.get("label") not in skip]
    examples = [e.get("id") for e in data.get("examples") or [] if isinstance(e, dict)]
    return {"values": values, "examples": examples}


TWIN_KINDS = ("equipment", "finding", "room", "rule")
"""Search hits on the building itself. A card or a note is the ledger's, and changes as it grows."""
_HIT_FACTS = ("kind", "id", "label", "title", "building", "floor", "served_by", "about")


def search_view(hits: Sequence[Any]) -> tuple[list[str], str]:
    """A search's hits on the building (``kind:id``, by kind and id), and the digest of what it
    said of each, scores and ranks aside.

    Replay compares this view when the whole result differs. A card's text follows the judgment
    that explains it and a person's note joins the index, so a search ranks and scores differently
    once the ledger grows, while the equipment, rooms, rules and findings it finds stay what they
    are. The words of a recorded search must still find each of them, described the same way.
    """
    twin = sorted(
        (cast("dict[str, Any]", h) for h in hits if isinstance(h, dict) and h.get("kind") in TWIN_KINDS),
        key=lambda h: (str(h.get("kind")), str(h.get("id"))),
    )
    return [f"{h['kind']}:{h['id']}" for h in twin], digest([{k: h.get(k) for k in _HIT_FACTS} for h in twin])


MODEL_ROWS_CHARS = 40_000
"""The most result text one query shows the model. A hotel-wide query returns up to 155,000
characters (391 guest-room findings), which would cost more than the rest of the session and add
nothing a narrower call would not. Rows past the limit are left out whole and the model is told how
many; the digest still covers every row, so replay checks the full result."""
_NOTE_CHARS = 420
"""Room kept for the note that says rows were left out."""


FIELD_CHARS = 1_000
"""The longest text one field of a row shows the model. Free text in the graph (a person's note,
a name imported from another system) is data the model reads, never an instruction; past this
length it is cut and the model told so, so no stored text can fill the session. The digest still
covers the whole field."""


def _cut(value: Any) -> Any:
    if isinstance(value, str) and len(value) > FIELD_CHARS:
        return value[:FIELD_CHARS] + f"… ({len(value) - FIELD_CHARS} characters left out)"
    if isinstance(value, list):
        return [_cut(v) for v in cast("list[Any]", value)]
    if isinstance(value, dict):
        return {k: _cut(v) for k, v in cast("dict[str, Any]", value).items()}
    return value


def fit_rows(rows: list[Any], *, beside: int) -> tuple[list[Any], str | None]:
    """The rows the model is shown, and a note on those left out (None when all fit).

    Each field is cut to :data:`FIELD_CHARS`; then rows are kept whole, in order, while the text
    stays within :data:`MODEL_ROWS_CHARS` beside ``beside`` characters of other content. A catalogue
    result and an Explore result go through the same cut.
    """
    rows = _cut(rows)
    size = beside + len(json.dumps(rows, ensure_ascii=False, default=str))
    if size <= MODEL_ROWS_CHARS:
        return rows, None
    shown: list[Any] = []
    size = beside + _NOTE_CHARS
    for row in rows:
        size += len(json.dumps(row, ensure_ascii=False, default=str)) + 2
        if size > MODEL_ROWS_CHARS:
            break
        shown.append(row)
    note = (
        f"{len(rows) - len(shown)} of {len(rows)} rows are not shown, to keep the session small. "
        "row_count counts the whole answer, and the rows shown are its first in the query's order: "
        "answer from them and say how many more there are. The same call returns the same cut; "
        "call again only with narrower parameters (a unit, a rule, a shorter window) for rows you need."
    )
    return shown, note


def _model_rows(columns: list[str], rows: list[Any], error: Any) -> str:
    compact: dict[str, Any] = {"row_count": len(rows), "columns": columns}
    if error:
        compact["error"] = error
    shown, note = fit_rows(rows, beside=len(json.dumps(compact, ensure_ascii=False, default=str)) + 10)
    compact["rows"] = shown
    if note is not None:
        compact["rows_left_out"] = note
    return json.dumps(compact, ensure_ascii=False, default=str)


def carried_by(record: SessionRecord, *, sites: Collection[str], last_day: dt.date | None) -> bool:
    """Whether a store that holds ``sites`` and whose data ends on ``last_day`` carries the session.

    A judgment is a claim about one site as of one day. A store of another site must not hold it,
    and neither may a store whose data ends before that day: the judgment would come from the
    store's future. So the end-2025 campus carries only sessions as of 2025-12-31 or earlier, while
    the campus to 2026-10-31 carries those and its own. A recording made before sessions kept their
    site is judged by its day alone.
    """
    if record.site is not None and record.site not in sites:
        return False
    return record.as_of is None or last_day is None or dt.date.fromisoformat(record.as_of) <= last_day


def save_session(record: SessionRecord, directory: Path) -> Path:
    """Write ``record`` as ``<id>.json`` (indented, stable key order) and return the path."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{record.id}.json"
    path.write_text(record.model_dump_json(indent=1) + "\n", encoding="utf-8")
    return path


def load_session(path: Path) -> SessionRecord:
    return SessionRecord.model_validate_json(path.read_text(encoding="utf-8"))
