"""Fixtures for the agent: the committed campus bundle, a scripted model, a ledger graph.

No test here calls a model. ``Scripted`` stands in for the SDK: it drives the runner's own
hooks and Barid's in-process MCP server exactly as the Claude Code CLI would, and runs Relate
tools through ``DirectExecutor`` (the Python driver, shaped like the MCP server's output), so
the guard, the recorder, the toolbox and the resolver are exercised without a network.
Fault ids are read from the store at run time, never hard-coded, because the bundle is
rebuilt as the fault rules improve.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import relate
from claude_agent_sdk import ResultMessage
from mcp import Client

from barid.agent.mcp import ToolResult
from barid.agent.session import content_text
from barid.catalog import Catalog
from barid.store import open_store

REPO = Path(__file__).resolve().parents[2]
BUNDLE = REPO / "stores" / "qa-doh-campus-2025.rl"
"""The snapshot the agent records and replays against."""
QUERIES = REPO / "queries"


@pytest.fixture(scope="session")
def catalog() -> Catalog:
    return Catalog.load(QUERIES)


@pytest.fixture(scope="session")
def bundle() -> Path:
    if not BUNDLE.exists():
        pytest.skip("campus bundle not built")
    return BUNDLE


@pytest.fixture(scope="session")
def bundle_db(bundle: Path) -> relate.Connection:
    """The committed campus bundle, read-only."""
    return relate.connect(str(bundle), read_only=True)


def _fault_of(db: relate.Connection, rule: str, equipment: str | None = None) -> str:
    """The id of the longest fault of ``rule`` (on ``equipment``) in the store."""
    rows = db.execute(
        "MATCH (f:Fault {rule_id: $rule})-[:ON]->(e) WHERE $equipment IS NULL OR e.id = $equipment "
        "RETURN f.id AS id ORDER BY f.active_minutes DESC, id LIMIT 1",
        {"rule": rule, "equipment": equipment},
    ).fetchall()
    if not rows:
        pytest.skip(f"no {rule} fault on {equipment} in this bundle")
    return str(rows[0]["id"])


FaultOf = Callable[..., str]


@pytest.fixture(scope="session")
def fault_of(bundle_db: relate.Connection) -> FaultOf:
    """Look up a fault id in the bundle: ``fault_of(rule, equipment=None)``."""
    return lambda rule, equipment=None: _fault_of(bundle_db, rule, equipment)


class DirectExecutor:
    """Runs Relate tools through the Python driver, answering in the MCP server's shape."""

    def __init__(self, db: relate.Connection) -> None:
        self.db = db

    async def call(self, tool: str, arguments: dict[str, Any]) -> ToolResult:
        if tool == "get_schema":
            rows = self.db.execute("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n").fetchall()
            schema = {str(r["label"]): {"count": int(r["n"]), "type": "node"} for r in rows}
            return ToolResult([{"type": "text", "text": json.dumps(schema)}], is_error=False)
        try:
            cursor = self.db.execute(str(arguments["statement"]), arguments.get("parameters") or {})
            rows = json.loads(json.dumps([dict(r) for r in cursor.fetchall()], default=str))
            columns = list(cursor.columns)
        except Exception as exc:
            return ToolResult([{"type": "text", "text": f"Error: {exc}"}], is_error=True)
        payload = {"columns": columns, "rows": rows, "error": None, "elapsed_ms": 1.0, "plan": {}}
        return ToolResult([{"type": "text", "text": json.dumps(payload)}], is_error=False)


@dataclass
class Scripted:
    """A scripted stand-in for the model: fixed tool calls, then a fixed structured answer."""

    executor: DirectExecutor
    steps: list[tuple[str, dict[str, Any]]]
    report: dict[str, Any] | Callable[[Scripted], dict[str, Any]] | None
    subtype: str = "success"
    decisions: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    seen: list[Any] = field(default_factory=list[Any])
    estimates: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    async def __call__(self, prompt: str, options: Any) -> AsyncIterator[Any]:
        pre = options.hooks["PreToolUse"][0].hooks[0]
        post = options.hooks["PostToolUse"][0].hooks[0]
        failed = options.hooks["PostToolUseFailure"][0].hooks[0]
        async with Client(options.mcp_servers["barid"]["instance"]) as barid:
            for n, (tool, args) in enumerate(self.steps):
                tid = f"toolu_{n}"
                base = {"tool_name": tool, "tool_input": args, "tool_use_id": tid}
                decision = (await pre({**base, "hook_event_name": "PreToolUse"}, tid, None))[
                    "hookSpecificOutput"
                ]
                self.decisions.append(decision)
                if decision["permissionDecision"] != "allow":
                    continue
                effective = decision.get("updatedInput", args)
                name = tool.rsplit("__", 1)[-1]
                if tool.startswith("mcp__relate__"):
                    result = await self.executor.call(name, effective)
                    content, is_error = result.content, result.is_error
                else:
                    called = await barid.call_tool(name, effective)
                    content = [b.model_dump(exclude_none=True) for b in called.content]
                    is_error = bool(called.is_error)
                    if name == "estimate_saving" and not is_error:
                        self.estimates.append(json.loads(content_text(content)))
                event = {**base, "tool_input": effective}
                if is_error:
                    await failed({**event, "error": content_text(content)}, tid, None)
                else:
                    self.seen.append(await post({**event, "tool_response": content}, tid, None))
        report = self.report(self) if callable(self.report) else self.report
        if report is not None:
            await pre(
                {"tool_name": "StructuredOutput", "tool_input": report, "tool_use_id": "toolu_out"}, "x", None
            )
        yield ResultMessage(
            subtype=self.subtype,
            duration_ms=4200,
            duration_api_ms=3900,
            is_error=self.subtype != "success",
            num_turns=len(self.steps) + 1,
            session_id="scripted",
            total_cost_usd=0.012,
            usage={
                "input_tokens": 120,
                "output_tokens": 80,
                "cache_read_input_tokens": 900,
                "cache_creation_input_tokens": 300,
            },
            structured_output=report,
        )


@pytest.fixture
def direct(bundle_db: relate.Connection) -> DirectExecutor:
    return DirectExecutor(bundle_db)


@pytest.fixture
def scripted(direct: DirectExecutor) -> Callable[..., Scripted]:
    """Build a scripted model: ``scripted(steps, report, subtype='success')``."""
    return lambda steps, report, subtype="success": Scripted(direct, steps, report, subtype)


LEDGER_GRAPH = """
CREATE (s:Site:Addressable {id: 'S', simulated: true}), (b:Building:Addressable {id: 'B'})-[:LOCATED_AT]->(s),
       (z:Zone:Addressable {id: 'Z1'}), (a:AHU:Addressable {id: 'A1'}),
       (r:Rule:Addressable {id: 'zone_overcooled_unscheduled', title: 't'}),
       (f:Fault:Finding:Addressable {id: 'zone_overcooled_unscheduled:Z1:1', status: 'resolved',
                                     severity: 0.7, severity_level: 'high'}),
       (f)-[:ON]->(z), (f)-[:DETECTED_BY]->(r),
       (i:Intervention:Addressable {id: 'I1', action: 'standby', status: 'approved'}),
       (o:Outcome:Addressable {id: 'I1-outcome', saved_kwh: 174561.0, unit: 'kWh_th',
                   verdict: 'verified_not_g14_compliant',
                   verdict_reason: 'The 90 % interval excludes zero, but the baseline fails Guideline 14.',
                   ci_low: 152224.0, ci_high: 196898.0, simulated: true}),
       (i)-[:APPLIED_TO]->(z), (i)-[:VERIFIED_BY]->(o)
"""
"""A built store's nodes carry ``Addressable`` (``stamp_labels``), which the ledger's id lookups use."""


@pytest.fixture
def ledger_graph() -> str:
    return LEDGER_GRAPH


@pytest.fixture
def ledger_db() -> relate.Connection:
    """An in-memory store with one zone, one fault and I1 verified by an Outcome with a verdict."""
    db = open_store(":memory:")
    db.execute(LEDGER_GRAPH).consume()
    return db
