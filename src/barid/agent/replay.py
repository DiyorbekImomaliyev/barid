"""Replay a recorded session against a store, with no model and no API key.

Each recorded call is checked again:

* a call the guard denied must still be denied;
* an allowed catalogue call is re-run through Relate's MCP server and must give the same digest
  of columns and rows. If the catalogue text changed since recording (a different fingerprint)
  but the digest still matches, the call passes and is listed as "text changed";
* ``get_schema`` must give the same schema (ledger excluded), and Barid's own tools the same
  payload; ``list_queries`` is given in the shape of the session's format, the one it was shown;
* an Explore session's free statements pass the explorer's guards again, in order.

The model's recorded report is then resolved again against the store, and the resulting
Diagnosis must equal the recorded one. Any difference means the graph, the catalogue or
Barid's code changed since the recording, and replay says which call broke.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import relate

from barid.agent.approvals import load_approvals
from barid.agent.diagnosis import Diagnosis
from barid.agent.digest import canonical, ledger_free, rows_digest
from barid.agent.explore import Explorer, planner
from barid.agent.guard import GET_SCHEMA, READ_CYPHER, Decision, Guard, short_name
from barid.agent.resolve import resolve
from barid.agent.session import (
    SessionRecord,
    ToolCall,
    content_text,
    result_facts,
    search_view,
    shown_listing,
)
from barid.agent.settings import APPROVALS, REPO_ROOT, SESSIONS
from barid.agent.tools import Toolbox
from barid.catalog import Catalog

if TYPE_CHECKING:
    from barid.agent.mcp import Executor

__all__ = ["CallCheck", "ReplayResult", "replay", "resolve_session", "resolve_store"]


@dataclass(frozen=True, slots=True)
class CallCheck:
    """The outcome of re-running one recorded call."""

    n: int
    tool: str
    ok: bool
    note: str
    expected: str | None = None
    actual: str | None = None
    text_changed: bool = False


@dataclass(frozen=True, slots=True)
class ReplayResult:
    record: SessionRecord
    checks: list[CallCheck]
    diagnosis: Diagnosis

    @property
    def diagnosis_matches(self) -> bool:
        return canonical(self.diagnosis.model_dump()) == canonical(self.record.diagnosis.model_dump())

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks) and self.diagnosis_matches

    @property
    def text_changed(self) -> list[CallCheck]:
        """Calls that passed although the catalogue statement's text changed since recording."""
        return [c for c in self.checks if c.text_changed]

    @property
    def failures(self) -> list[CallCheck]:
        return [c for c in self.checks if not c.ok]


def resolve_session(name: str | Path) -> Path:
    """A session by path, or by id among the packaged recordings."""
    path = Path(name)
    if path.suffix == ".json" and path.exists():
        return path
    packaged = SESSIONS / f"{name}.json"
    if packaged.exists():
        return packaged
    msg = f"no session {name!r} (looked for a file and for {packaged})"
    raise FileNotFoundError(msg)


def resolve_store(record: SessionRecord, store: Path | None) -> Path:
    """The store to replay against: the one given, else the one the session recorded."""
    if store is not None:
        return store
    recorded = Path(record.store)
    return recorded if recorded.is_absolute() else REPO_ROOT / recorded


async def replay(
    record: SessionRecord,
    *,
    db: relate.Connection,
    catalog: Catalog,
    executor: Executor,
    store: Path | None = None,
) -> ReplayResult:
    """Re-run every call of ``record`` and re-resolve its Diagnosis.

    Explore's free statements are planned on a read-only connection to ``store`` (by default the
    store the session recorded), never on ``db``.
    """
    guard = Guard(catalog, explore=record.explore)
    toolbox = Toolbox(db=db, guard=guard, listing=record.listing_shape or record.format)
    planning = planner(resolve_store(record, store)) if record.explore else None
    explorer = None if planning is None else Explorer(planning)
    try:
        checks = [await _check(call, guard, explorer, toolbox, executor) for call in record.tool_calls]
    finally:
        if planning is not None:
            planning.close()
    diagnosis = resolve(
        record.report,
        record.tool_calls,
        toolbox.estimates,
        db,
        catalog,
        question=record.question,
        model=record.model,
        report_error=record.report_error,
    )
    return ReplayResult(record=record, checks=checks, diagnosis=diagnosis)


async def _check(
    call: ToolCall, guard: Guard, explorer: Explorer | None, toolbox: Toolbox, executor: Executor
) -> CallCheck:
    decision = guard.decide(call.tool, call.input)
    if explorer is not None and call.tool == READ_CYPHER:
        decision = explorer.vet(decision, call.input)
    tool = short_name(call.tool)
    if call.decision == "deny":
        if decision.allow:
            return CallCheck(call.n, tool, ok=False, note="was denied when recorded, is allowed now")
        return CallCheck(call.n, tool, ok=True, note="still denied")
    if not decision.allow:
        return CallCheck(call.n, tool, ok=False, note=f"is denied now: {decision.reason}")
    text_changed = decision.fingerprint != call.fingerprint
    content, is_error = await _execute(call, decision, toolbox, executor)
    facts = result_facts(call.tool, content)
    if call.error is not None:
        failed = is_error or facts.error is not None
        return CallCheck(
            call.n, tool, ok=failed, note="failed again" if failed else "failed when recorded, succeeds now"
        )
    if call.listing is not None and facts.listing is not None:
        # The menu may have grown since the recording; the entries the model was shown must not have changed.
        shown, added = shown_listing(content, call.listing)
        same = shown == call.digest
        return CallCheck(
            call.n,
            tool,
            ok=same,
            note=f"{tool}: {'same' if same else 'different'} entries ({len(call.listing)} shown when recorded"
            + (f", {len(added)} added since)" if added else ")"),
            expected=call.digest,
            actual=shown,
        )
    exact = facts.digest == call.digest
    # A card's memory names the ledger events behind its notes; those move as the ledger grows.
    # A search ranks differently once cards and notes change; what it finds on the building stays.
    moved = not exact and (
        _still_found(call, toolbox)
        if call.hits is not None
        else call.ledger_free_digest is not None and facts.ledger_free_digest == call.ledger_free_digest
    )
    later = None
    if not (exact or moved) and call.query_id == NOTES_QUERY and facts.error is None:
        later = without_later_notes(content, call, follow_up_notes())
    ok = (exact or moved or later is not None) and facts.error is None
    label = call.query_id or tool
    return CallCheck(
        call.n,
        tool,
        ok=ok,
        note=f"{label}: {'same' if ok else 'different'} result ({facts.row_count} rows)"
        + (", its ledger events renumbered" if moved else "")
        + (f", {later} notes people gave after the recorded answers left out" if later else "")
        + (", text changed" if text_changed else ""),
        expected=call.digest,
        actual=facts.digest,
        text_changed=text_changed and ok,
    )


NOTES_QUERY = "agent_feedback_in_force"
"""The notes in force on a card: the one read whose rows people's follow-ups to the recorded
answers add to (an expectation, a confirmation on the card an answer explained)."""


@functools.cache
def follow_up_notes(path: Path = APPROVALS) -> frozenset[str]:
    """The ids of the notes the follow-up commands of recorded sessions write (``F-<command id>``).

    A standing command is not one: it was in the store before any answer, so a session saw it.
    """
    return frozenset(
        f"F-{f.command.id}"
        for f in load_approvals(path).commands
        if f.session is not None and f.command.kind != "retract"
    )


def without_later_notes(content: Any, call: ToolCall, later: frozenset[str]) -> int | None:
    """How many notes from follow-ups to the recorded answers ``content`` holds, when leaving them
    out gives the recorded rows (or their ledger-free view); None otherwise.

    A session was recorded on the store before any answer and before what people did in response;
    replay checks the read against that view. Only those notes are left out, never another row.
    """
    data: Any = json.loads(content_text(content))
    if not isinstance(data, dict):
        return None
    columns = [str(c) for c in data.get("columns") or []]
    rows = [r for r in data.get("rows") or [] if isinstance(r, dict)]
    kept = [r for r in rows if r.get("feedback") not in later]
    if len(kept) == len(rows):
        return None
    same = rows_digest(columns, kept) == call.digest
    masked = (
        call.ledger_free_digest is not None
        and rows_digest(columns, ledger_free(kept)) == call.ledger_free_digest
    )
    return len(rows) - len(kept) if same or masked else None


FOUND_LIMIT = 50
"""How many hits replay reads when it looks for a recorded search's building hits: the most a search gives."""


def _still_found(call: ToolCall, toolbox: Toolbox) -> bool:
    """Whether the recorded search's words still find each building thing it found, described alike."""
    kinds = call.input.get("kinds")
    found = toolbox.search(
        str(call.input.get("text") or ""),
        [str(k) for k in kinds] if isinstance(kinds, list) else None,
        FOUND_LIMIT,
    )
    wanted = set(call.hits or [])
    hits = [h for h in found.get("hits") or [] if f"{h.get('kind')}:{h.get('id')}" in wanted]
    seen, view = search_view(hits)
    return set(seen) == wanted and view == call.ledger_free_digest


async def _execute(
    call: ToolCall, decision: Decision, toolbox: Toolbox, executor: Executor
) -> tuple[Any, bool]:
    if call.tool == READ_CYPHER:
        arguments = decision.updated_input or {
            "statement": call.input.get("statement"),
            "parameters": call.input.get("parameters") or {},
        }
        result = await executor.call("read_cypher", arguments)
        return result.content, result.is_error
    if call.tool == GET_SCHEMA:
        result = await executor.call("get_schema", call.input)
        return result.content, result.is_error
    text, is_error = toolbox.call(call.tool, call.input)
    return [{"type": "text", "text": text}], is_error
