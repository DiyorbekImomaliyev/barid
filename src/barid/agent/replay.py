"""Replay a recorded session against a store, with no model and no API key.

Each recorded call is checked again:

* a call the guard denied must still be denied;
* an allowed catalogue call must still name the same catalogue text (fingerprint), and its
  re-run through Relate's MCP server must give the same digest of columns and rows;
* ``get_schema`` must give the same schema (ledger excluded), and Barid's own tools the same
  payload.

The model's recorded report is then resolved again against the store, and the resulting
Diagnosis must equal the recorded one. Any difference means the graph, the catalogue or
Barid's code changed since the recording, and replay says which call broke.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import relate

from barid.agent.diagnosis import Diagnosis
from barid.agent.digest import canonical
from barid.agent.guard import GET_SCHEMA, READ_CYPHER, Decision, Guard, short_name
from barid.agent.resolve import resolve
from barid.agent.session import SessionRecord, ToolCall, result_facts
from barid.agent.settings import REPO_ROOT, SESSIONS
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
    record: SessionRecord, *, db: relate.Connection, catalog: Catalog, executor: Executor
) -> ReplayResult:
    """Re-run every call of ``record`` and re-resolve its Diagnosis."""
    guard = Guard(catalog, explore=record.explore)
    toolbox = Toolbox(db=db, guard=guard)
    checks = [await _check(call, guard, toolbox, executor) for call in record.tool_calls]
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


async def _check(call: ToolCall, guard: Guard, toolbox: Toolbox, executor: Executor) -> CallCheck:
    decision = guard.decide(call.tool, call.input)
    tool = short_name(call.tool)
    if call.decision == "deny":
        if decision.allow:
            return CallCheck(call.n, tool, ok=False, note="was denied when recorded, is allowed now")
        return CallCheck(call.n, tool, ok=True, note="still denied")
    if not decision.allow:
        return CallCheck(call.n, tool, ok=False, note=f"is denied now: {decision.reason}")
    if decision.fingerprint != call.fingerprint:
        return CallCheck(
            call.n, tool, ok=False, note=f"catalogue entry {call.query_id} changed since recording"
        )
    content, is_error = await _execute(call, decision, toolbox, executor)
    facts = result_facts(call.tool, content)
    if call.error is not None:
        failed = is_error or facts.error is not None
        return CallCheck(
            call.n, tool, ok=failed, note="failed again" if failed else "failed when recorded, succeeds now"
        )
    ok = facts.digest == call.digest and facts.error is None
    label = call.query_id or tool
    return CallCheck(
        call.n,
        tool,
        ok=ok,
        note=f"{label}: {'same' if ok else 'different'} result ({facts.row_count} rows)",
        expected=call.digest,
        actual=facts.digest,
    )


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
