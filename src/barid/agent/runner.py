"""Run one guarded agent session (ADR-006).

The model gets six tools and nothing else: Relate's ``read_cypher`` and ``get_schema``
(through the read-only MCP server the SDK spawns) and Barid's ``list_queries``,
``estimate_saving``, ``search`` and ``get_enhanced_schema`` (in process). The session is locked
down from every side:

* ``tools=[]`` removes Claude Code's built-in tools (no shell, files or web);
* ``setting_sources=[]`` and ``strict_mcp_config`` ignore user and project settings, so no
  other MCP server, hook or memory file reaches the session;
* ``permission_mode="dontAsk"`` with an explicit allow-list denies anything else;
* a PreToolUse hook (fail-closed) applies the catalogue :class:`~barid.agent.guard.Guard` and,
  with ``--explore``, the guards and bounded repair of :class:`~barid.agent.explore.Explorer`;
* a PostToolUse hook digests each result for the record and hands the model only its columns
  and rows, without Relate's plan and timings; an Explore result is marked as Explore output,
  and an empty one comes back as "returned nothing" with the statement asked.

The harness never lets the model write: the MCP server is read-only and the ledger is
written afterwards by Barid, from the Diagnosis.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import claude_agent_sdk
import relate
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    HookMatcher,
    ResultMessage,
    ToolAnnotations,
    ToolUseBlock,
    create_sdk_mcp_server,
    query,
    tool,
)
from claude_agent_sdk.types import McpServerConfig, McpStdioServerConfig

from barid.agent.cost import MAX_OUTPUT_TOKENS, turn_cost
from barid.agent.diagnosis import AgentReport, output_schema
from barid.agent.explore import Explorer, planner, result_text
from barid.agent.guard import (
    ALLOWED_TOOLS,
    ENHANCED_SCHEMA,
    ESTIMATE_SAVING,
    LIST_QUERIES,
    READ_CYPHER,
    SEARCH,
    STRUCTURED_OUTPUT,
    WHATIF_PREVIEW,
    Guard,
)
from barid.agent.horizon import store_horizon
from barid.agent.mcp import ENV, server_args
from barid.agent.prompt import CAMPUS, prompt_hash, system_prompt
from barid.agent.resolve import resolve
from barid.agent.session import SessionRecord, ToolCall, Usage, result_facts
from barid.agent.settings import AgentSettings, store_label
from barid.agent.tools import (
    ENHANCED_SCHEMA_DESCRIPTION,
    ENHANCED_SCHEMA_INPUT,
    ESTIMATE_DESCRIPTION,
    ESTIMATE_INPUT,
    LIST_DESCRIPTION,
    LIST_INPUT,
    SEARCH_DESCRIPTION,
    SEARCH_INPUT,
    WHATIF_DESCRIPTION,
    WHATIF_INPUT,
    Previewer,
    Toolbox,
)
from barid.catalog import Catalog
from barid.obs import TIMED_OUT, QueryTrace, emit, log, params_digest
from barid.store import relate_cli

__all__ = [
    "Backend",
    "Recorder",
    "auth_status",
    "build_options",
    "live_backend",
    "run_session",
    "sign_in",
    "store_label",
    "store_site",
]

Backend = Callable[[str, Any], AsyncIterator[Any]]
"""Yields SDK messages for a prompt and options: the live SDK, or a scripted stand-in in tests."""


class Recorder:
    """Applies the guard (and, in Explore, the explorer) to each tool call and keeps the calls in order."""

    def __init__(self, guard: Guard, explorer: Explorer | None = None) -> None:
        self.guard = guard
        self.explorer = explorer
        self.calls: list[ToolCall] = []
        self.traces: list[QueryTrace] = []
        """One trace per catalogue query; outside the record, so timing never changes a digest."""
        self._by_id: dict[str, ToolCall] = {}
        self._started: dict[str, float] = {}

    def before(self, tool_use_id: str, tool: str, tool_input: dict[str, Any]) -> dict[str, Any]:
        """PreToolUse: decide, record, and return the hook output."""
        started = time.perf_counter()
        decision = self.guard.decide(tool, tool_input)
        if self.explorer is not None and tool == READ_CYPHER:
            decision = self.explorer.vet(decision, tool_input)
        if tool != STRUCTURED_OUTPUT:
            call = ToolCall(
                n=len(self.calls) + 1,
                tool=tool,
                input=tool_input,
                decision="allow" if decision.allow else "deny",
                reason=decision.reason,
                query_id=decision.query_id,
                params=decision.params,
                fingerprint=decision.fingerprint,
                statement=str(tool_input.get("statement")) if decision.explore else None,
                explore=decision.explore,
            )
            if not decision.allow:
                call.ms = _ms_since(started)
            self.calls.append(call)
            self._by_id[tool_use_id] = call
            self._started[tool_use_id] = started
        output: dict[str, Any] = {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow" if decision.allow else "deny",
            "permissionDecisionReason": decision.reason,
        }
        if decision.updated_input is not None:
            output["updatedInput"] = decision.updated_input
        return {"hookSpecificOutput": output}

    def after(self, tool_use_id: str, tool: str, response: Any) -> dict[str, Any]:
        """PostToolUse: digest the result and, for Cypher, hand the model a compact copy."""
        call = self._by_id.get(tool_use_id)
        if call is None:
            return {}
        facts = result_facts(tool, response)
        call.row_count, call.digest, call.error = facts.row_count, facts.digest, facts.error
        call.listing = facts.listing
        call.ledger_free_digest = facts.ledger_free_digest
        call.hits = facts.hits
        self._timed(tool_use_id, call)
        self._trace(tool_use_id, call, rows=facts.row_count or 0, error=facts.error)
        text = facts.model_text
        if call.explore and call.statement is not None:
            params = call.input.get("parameters")
            text = result_text(call.statement, params if isinstance(params, dict) else {}, response)
        if text is None:
            return {}
        return {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "updatedMCPToolOutput": [{"type": "text", "text": text}],
            }
        }

    def failed(self, tool_use_id: str, error: str) -> dict[str, Any]:
        """PostToolUseFailure: keep the error, so replay expects the same failure."""
        call = self._by_id.get(tool_use_id)
        if call is not None:
            call.error = error
            self._timed(tool_use_id, call)
            self._trace(tool_use_id, call, rows=0, error=error)
        return {}

    def charge(self, turns: dict[str, tuple[dict[str, Any], list[str]]], model: str) -> None:
        """Give each call the cost of the turn that asked for it, shared among that turn's calls.

        ``turns`` maps an API message id to its usage and the tool-use ids it holds, as the
        session's assistant messages reported them.
        """
        for usage, tool_use_ids in turns.values():
            calls = [self._by_id[t] for t in tool_use_ids if t in self._by_id]
            if not calls:
                continue
            share = turn_cost(model, usage) / len(calls)
            for call in calls:
                call.cost_usd = round(share, 6)

    def _timed(self, tool_use_id: str, call: ToolCall) -> None:
        started = self._started.get(tool_use_id)
        if started is not None:
            call.ms = _ms_since(started)

    def _trace(self, tool_use_id: str, call: ToolCall, *, rows: int, error: str | None) -> None:
        """Emit the ``QueryTrace`` of an allowed catalogue call (wall time of the MCP round trip)."""
        started = self._started.pop(tool_use_id, None)
        if call.query_id is None or call.decision != "allow" or started is None or call.ms is None:
            return
        self.traces.append(
            emit(
                QueryTrace(
                    query_id=call.query_id,
                    params_digest=params_digest(call.params),
                    rows=rows,
                    ms=call.ms,
                    surface="mcp",
                    timed_out=error is not None and TIMED_OUT in error,
                )
            )
        )


def _ms_since(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 3)


def _hooks(recorder: Recorder) -> dict[Any, Any]:
    async def pre(data: Any, tool_use_id: str | None, _context: Any) -> Any:
        return recorder.before(tool_use_id or data["tool_use_id"], data["tool_name"], data["tool_input"])

    async def post(data: Any, tool_use_id: str | None, _context: Any) -> Any:
        return recorder.after(tool_use_id or data["tool_use_id"], data["tool_name"], data["tool_response"])

    async def failure(data: Any, tool_use_id: str | None, _context: Any) -> Any:
        return recorder.failed(tool_use_id or data["tool_use_id"], str(data.get("error", "")))

    return {
        "PreToolUse": [HookMatcher(matcher=None, hooks=[pre], on_failure="block")],
        "PostToolUse": [HookMatcher(matcher=None, hooks=[post])],
        "PostToolUseFailure": [HookMatcher(matcher=None, hooks=[failure])],
    }


def _barid_server(toolbox: Toolbox) -> Any:
    read_only = ToolAnnotations(readOnlyHint=True)

    def reply(name: str, args: dict[str, Any]) -> dict[str, Any]:
        text, is_error = toolbox.call(name, args)
        return {"content": [{"type": "text", "text": text}], "is_error": is_error}

    @tool("list_queries", LIST_DESCRIPTION, LIST_INPUT, annotations=read_only)
    async def list_queries(args: dict[str, Any]) -> dict[str, Any]:
        return reply(LIST_QUERIES, args)

    @tool("estimate_saving", ESTIMATE_DESCRIPTION, ESTIMATE_INPUT, annotations=read_only)
    async def estimate_saving(args: dict[str, Any]) -> dict[str, Any]:
        return reply(ESTIMATE_SAVING, args)

    @tool("search", SEARCH_DESCRIPTION, SEARCH_INPUT, annotations=read_only)
    async def search(args: dict[str, Any]) -> dict[str, Any]:
        return reply(SEARCH, args)

    @tool("get_enhanced_schema", ENHANCED_SCHEMA_DESCRIPTION, ENHANCED_SCHEMA_INPUT, annotations=read_only)
    async def get_enhanced_schema(args: dict[str, Any]) -> dict[str, Any]:
        return reply(ENHANCED_SCHEMA, args)

    @tool("whatif_preview", WHATIF_DESCRIPTION, WHATIF_INPUT, annotations=read_only)
    async def whatif_preview(args: dict[str, Any]) -> dict[str, Any]:
        return reply(WHATIF_PREVIEW, args)

    return create_sdk_mcp_server(
        "barid", "2.0.0", [list_queries, estimate_saving, search, get_enhanced_schema, whatif_preview]
    )


def build_options(
    store: Path, settings: AgentSettings, recorder: Recorder, toolbox: Toolbox, *, system: str
) -> Any:
    """The locked-down SDK options of one session; ``system`` is its system prompt."""
    relate_server = McpStdioServerConfig(type="stdio", command=relate_cli(), args=server_args(store), env=ENV)
    servers: dict[str, McpServerConfig] = {"relate": relate_server, "barid": _barid_server(toolbox)}
    return ClaudeAgentOptions(
        model=settings.model,
        system_prompt=system,
        tools=[],
        allowed_tools=list(ALLOWED_TOOLS),
        setting_sources=[],
        strict_mcp_config=True,
        mcp_servers=servers,
        permission_mode="dontAsk",
        hooks=_hooks(recorder),
        output_format={"type": "json_schema", "schema": output_schema()},
        max_turns=settings.max_turns,
        max_budget_usd=settings.max_budget_usd,
        effort=settings.effort,
        env={
            **ENV,
            "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(MAX_OUTPUT_TOKENS),
            "MAX_MCP_OUTPUT_TOKENS": str(MCP_RESULT_TOKENS),
        },
    )


MCP_RESULT_TOKENS = 1_000_000
"""The CLI's size limit on one MCP result, lifted. Over its default (25,000 tokens) the CLI saves a
result to a file and hands the hooks a note instead, so Barid would digest the note: five rehearsal
sessions went stale that way (agent_faults and fdd_room_findings on the hotel, 100 to 500 rows;
agent_daily_energy on the campus, 488). The model never sees a whole result: the PostToolUse hook
replaces it with the rows cut to MODEL_ROWS_CHARS (barid.agent.session)."""


def live_backend(prompt: str, options: Any) -> AsyncIterator[Any]:
    return query(prompt=prompt, options=options)


async def run_session(
    question: str,
    *,
    store: Path,
    db: relate.Connection,
    catalog: Catalog,
    settings: AgentSettings,
    backend: Backend = live_backend,
    question_id: str | None = None,
    whatif: Previewer | None = None,
) -> SessionRecord:
    """Ask one question and return the full record; ``db`` is the harness's own connection.

    Explore's free statements are planned on a read-only connection to ``store`` of their own.
    ``whatif`` simulates a fix's twin preview on request (the composition layer's previewer);
    without one, ``whatif_preview`` reads the previews the store build wrote, which replay reads
    too, so a recorded session uses those.
    """
    guard = Guard(catalog, explore=settings.explore)
    planning = planner(store) if settings.explore else None
    recorder = Recorder(guard, None if planning is None else Explorer(planning))
    toolbox = Toolbox(db=db, guard=guard, whatif=whatif)
    created = datetime.now(UTC)
    horizon = store_horizon(db, catalog)
    site = store_site(db)
    system = system_prompt(horizon, explore=settings.explore, site=site or CAMPUS)
    result: Any = None
    turns: dict[str, tuple[dict[str, Any], list[str]]] = {}
    options = build_options(store, settings, recorder, toolbox, system=system)
    try:
        async for message in backend(question, options):
            if isinstance(message, AssistantMessage):
                _turn(turns, message)
            elif isinstance(message, ResultMessage):
                result = message
    finally:
        if planning is not None:
            planning.close()
    if result is None:
        msg = "the agent session ended without a result"
        raise RuntimeError(msg)
    recorder.charge(turns, settings.model)
    report, report_error = _report(result.structured_output)
    if report is None and result.subtype != "success":
        report_error = f"session stopped: {result.subtype}"
    diagnosis = resolve(
        report,
        recorder.calls,
        toolbox.estimates,
        db,
        catalog,
        question=question,
        model=settings.model,
        report_error=report_error,
    )
    usage = _usage(result)
    if turns:
        first = next(iter(turns.values()))[0]
        usage.first_turn_cache_read = int(first.get("cache_read_input_tokens", 0))
        usage.first_turn_cache_write = int(first.get("cache_creation_input_tokens", 0))
    log(
        "agent.session",
        question_id=question_id,
        model=settings.model,
        cost_usd=usage.cost_usd,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        duration_ms=usage.duration_ms,
        tool_calls=len(recorder.calls),
        queries=len(recorder.traces),
    )
    return SessionRecord(
        id=question_id or f"ask-{created:%Y%m%dT%H%M%S}",
        question_id=question_id,
        question=question,
        model=settings.model,
        prompt_hash=prompt_hash(question, settings.model, system),
        store=store_label(store),
        site=site,
        explore=settings.explore,
        listing_shape=toolbox.listing,
        created_at=created.isoformat(timespec="seconds"),
        as_of=None if horizon is None else horizon.last_day.isoformat(),
        sdk_version=claude_agent_sdk.__version__,
        tool_calls=recorder.calls,
        estimates=list(toolbox.estimates.values()),
        report=report,
        report_error=report_error,
        diagnosis=diagnosis,
        usage=usage,
        stop_reason=result.subtype,
    )


def _turn(turns: dict[str, tuple[dict[str, Any], list[str]]], message: Any) -> None:
    """Note one assistant message: its API turn's usage and the tool calls it asked for.

    The CLI streams a turn's content blocks as several messages that share the turn's id; the
    last usage seen for an id is the turn's.
    """
    if message.parent_tool_use_id is not None or message.message_id is None:
        return
    usage, ids = turns.get(message.message_id, ({}, []))
    ids = ids + [b.id for b in message.content if isinstance(b, ToolUseBlock)]
    turns[message.message_id] = (message.usage or usage, ids)


_SITE = "MATCH (s:Site) RETURN s.id AS id ORDER BY id LIMIT 2"


def store_site(db: relate.Connection) -> str | None:
    """The id of the one Site the store holds; None when it holds none or several."""
    rows = db.execute(_SITE).fetchall()
    return str(rows[0]["id"]) if len(rows) == 1 else None


def _report(structured: Any) -> tuple[AgentReport | None, str | None]:
    if structured is None:
        return None, "the model returned no structured output"
    try:
        return AgentReport.model_validate(structured), None
    except ValueError as exc:
        return None, f"structured output did not validate: {exc}"


def _usage(result: Any) -> Usage:
    usage: dict[str, Any] = result.usage or {}
    return Usage(
        input_tokens=int(usage.get("input_tokens", 0)),
        output_tokens=int(usage.get("output_tokens", 0)),
        cache_read_tokens=int(usage.get("cache_read_input_tokens", 0)),
        cache_creation_tokens=int(usage.get("cache_creation_input_tokens", 0)),
        cost_usd=result.total_cost_usd,
        duration_ms=int(result.duration_ms or 0),
        duration_api_ms=int(result.duration_api_ms or 0),
        num_turns=int(result.num_turns or 0),
    )


def sign_in() -> str | None:
    """How a session would be signed in, in words with nothing secret; None without credentials.

    An API key in the environment comes first, as the CLI uses it; otherwise the Claude Code login.
    """
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "an API key (ANTHROPIC_API_KEY)"
    status = _auth_status()
    if not status.get("loggedIn"):
        return None
    return f"a Claude Code login ({status.get('authMethod') or 'unknown method'})"


def auth_status() -> bool:
    """Whether the Claude Code CLI the SDK drives is logged in. Prints nothing secret."""
    return bool(_auth_status().get("loggedIn"))


def _auth_status() -> dict[str, Any]:
    """``claude auth status --json``, or an empty dict when the CLI is missing or says nothing."""
    bundled = Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude"
    cli = str(bundled) if bundled.exists() else shutil.which("claude")
    if cli is None:
        return {}
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    done = subprocess.run(  # noqa: S603 - fixed arguments, no shell
        [cli, "auth", "status", "--json"], capture_output=True, text=True, check=False, timeout=60, env=env
    )
    try:
        data: Any = json.loads(done.stdout)
    except json.JSONDecodeError:
        return {}
    return cast("dict[str, Any]", data) if isinstance(data, dict) else {}
