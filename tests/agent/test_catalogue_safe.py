"""The agent's Relate server: read-only, ``--safe`` and a statement budget, for the whole catalogue.

The server tests run the stock ``relate serve --mcp stdio`` on the committed bundles, exactly as
a session does, and send each entry the input the guard would send it.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
import relate

from barid.agent.guard import QUERY_TIMEOUT_S, READ_CYPHER, Guard
from barid.agent.mcp import McpExecutor, server_args
from barid.agent.session import content_text
from barid.catalog import Catalog, Query
from barid.store import relate_cli

REPO = Path(__file__).resolve().parents[2]
CAMPUS = REPO / "stores" / "qa-doh-campus.rl"
FEDERATION = REPO / "stores" / "federation.rl"
PORTFOLIO = REPO / "stores" / "qa-doh-portfolio.rl"

needs_relate = pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not on PATH")

STATIC: dict[str, Any] = {
    "building": "QA-DOH-LH",
    "since": "2025-01-01",
    "until": "2025-12-31",
    "limit": 50,
    "k": 5,
    "text": "cold OR warm",
    "day_type": None,
    "day_types": ["term", "closed"],
    "id": "ENG-AHU-1",
    "meter": "ENG-M-ELEC",
    "ids": ["ENG-AHU-1", "QA-DOH-LH"],
    "ets": None,
    "status": None,
    "rule": None,
    "rules": None,
    "min_severity": None,
    "round": 1,
    "use_groups": ["Education", "Office", "Other"],
    "space": "LH-R001",
    "subject": None,
    "at": "2026-12-03T09:00:00+03:00",
    "known_at": None,
    "kinds": ["card", "equipment", "finding", "note", "room", "rule"],
    "findings": ["no-such-finding"],
    "scope": None,
    "site": "QA-DOH",
    "min_sites": 1,
    "from": "LH-L1-Z1",
    "to": "DCP-1",
    "through": "findings",
    "groups": 2,
}
LOOKUP = {
    "fault": "MATCH (f:Fault) RETURN f.id AS v ORDER BY f.active_minutes DESC, v LIMIT 1",
    "day": "MATCH (d:DayProfile) RETURN d.id AS v ORDER BY v LIMIT 1",
    "days": "MATCH (d:DayProfile) WITH d ORDER BY d.id LIMIT 5 RETURN collect(d.id) AS v",
    "judgment": "MATCH (j:Judgment) RETURN j.id AS v ORDER BY v LIMIT 1",
    "card": "MATCH (c:InboxItem) RETURN c.id AS v ORDER BY v LIMIT 1",
    "client": "MATCH (c:Client) RETURN c.id AS v ORDER BY v LIMIT 1",
    "signature": "MATCH (c:Client) RETURN c.signature AS v ORDER BY c.id LIMIT 1",
    "model": "MATCH (m:ModelVersion {kind: 'personalised'}) RETURN m.id AS v ORDER BY v LIMIT 1",
    "vector": "MATCH (e:SearchEntry) RETURN e.embedding AS v ORDER BY e.id LIMIT 1",
}
"""Parameters that must name something in the store; a lookup with no row passes null."""


def _params(query: Query, db: relate.Connection) -> dict[str, Any]:
    params: dict[str, Any] = {}
    for name in query.params:
        if name in LOOKUP:
            rows = db.execute(LOOKUP[name]).fetchall()
            value = rows[0]["v"] if rows else None
            params[name] = list(value.values) if isinstance(value, relate.Vector) else value
        else:
            params[name] = STATIC[name]
    return params


def test_every_agent_server_is_read_only_safe_and_budgeted(tmp_path: Path) -> None:
    budget = str(QUERY_TIMEOUT_S)
    for store, freshness in ((CAMPUS, "--read-only"), (tmp_path / "campus", "--read-only=live")):
        args = server_args(store)
        assert args[:7] == ["--no-agent-mode", "serve", "--database", str(store), "--mcp", "stdio", freshness]
        assert args[7:] == ["--query-timeout-secs", budget, "--query-timeout-max-secs", budget, "--safe"]


@pytest.mark.parametrize("explore", [False, True])
def test_the_guard_sends_its_budget_whatever_the_model_asks(catalog: Catalog, *, explore: bool) -> None:
    """The model cannot lengthen a call: its own timeout_seconds is replaced by the guard's."""
    guard = Guard(catalog, explore=explore)
    calendar = catalog.get("agent_calendar")
    asks = [
        {"statement": "agent_calendar", "parameters": {"since": "2025-01-01", "until": "2025-01-31"}},
        {"statement": calendar.statement, "parameters": {"since": "2025-01-01", "until": "2025-01-31"}},
    ]
    if explore:
        asks.append({"statement": "MATCH (z:Zone) RETURN z.id LIMIT 5", "parameters": {}})
    for ask in asks:
        decision = guard.decide(READ_CYPHER, {**ask, "timeout_seconds": 3600})
        assert decision.allow and decision.updated_input is not None
        assert decision.updated_input["timeout_seconds"] == QUERY_TIMEOUT_S == 10
        assert set(decision.updated_input) == {"statement", "parameters", "timeout_seconds"}


@pytest.mark.cli
@needs_relate
def test_the_cli_is_the_pinned_release() -> None:
    done = subprocess.run(
        [relate_cli(), "--no-agent-mode", "--version"], capture_output=True, text=True, check=True
    )
    assert done.stdout.splitlines()[0] == f"Relate v{relate.__version__}"


async def _run_all(store: Path, queries: list[Query]) -> dict[str, str]:
    """Each entry under --safe with the guard's input; returns the failures by id."""
    db = relate.connect(str(store), read_only=True)
    failures: dict[str, str] = {}
    try:
        async with McpExecutor.open(store) as executor:
            for query in queries:
                arguments = {
                    "statement": query.statement,
                    "parameters": _params(query, db),
                    "timeout_seconds": QUERY_TIMEOUT_S,
                }
                result = await executor.call("read_cypher", arguments)
                if result.is_error:
                    failures[query.id] = content_text(result.content)[:300]
            refused = await executor.call(
                "read_cypher", {"statement": "MATCH (z) RETURN z", "parameters": {}}
            )
            if "SafeModeViolation" not in content_text(refused.content):
                failures["(unbounded read)"] = "the server ran an unbounded MATCH ... RETURN: not in --safe"
    finally:
        db.close()
    return failures


@pytest.mark.cli
@needs_relate
def test_every_catalogue_entry_runs_on_the_safe_server(catalog: Catalog) -> None:
    """All of them, not only the agent's: a COLLECT {} without an inner LIMIT would be refused."""
    if not (CAMPUS.exists() and FEDERATION.exists() and PORTFOLIO.exists()):
        pytest.skip("committed stores not built")
    entries = catalog.of_kind("catalog")
    own = {"fl_": FEDERATION, "portfolio_": PORTFOLIO}
    failures = asyncio.run(_run_all(CAMPUS, [q for q in entries if not q.id.startswith(tuple(own))]))
    for prefix, store in own.items():
        failures |= asyncio.run(_run_all(store, [q for q in entries if q.id.startswith(prefix)]))
    assert not failures


SLOW = "MATCH (a:DayProfile), (b:DayProfile), (c:Room) RETURN count(*) AS n"
"""Allowed by --safe (one aggregate row), but billions of rows to count."""


async def _timed(store: Path, seconds: int) -> tuple[float, str]:
    async with McpExecutor.open(store) as executor:
        start = time.monotonic()
        result = await executor.call(
            "read_cypher", {"statement": SLOW, "parameters": {}, "timeout_seconds": seconds}
        )
        return time.monotonic() - start, content_text(result.content) if result.is_error else ""


@pytest.mark.cli
@needs_relate
def test_a_call_past_its_budget_is_cancelled() -> None:
    """timeout_seconds is what bounds an MCP call on Relate 1.4; a one-second budget shows it binds."""
    if not CAMPUS.exists():
        pytest.skip("campus bundle not built")
    elapsed, error = asyncio.run(_timed(CAMPUS, 1))
    assert "timed out" in error
    assert elapsed < 5


def test_no_key_in_the_parent_reaches_the_relate_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server replay starts gets a short, named environment, never the parent's."""
    import contextlib  # noqa: PLC0415

    from mcp.client.stdio import get_default_environment  # noqa: PLC0415

    import barid.agent.mcp as mcp_module  # noqa: PLC0415

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-parent-only")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "parent-only")
    monkeypatch.setenv("RELATE_MAX_ROWS", "3")
    seen: dict[str, str] = {}

    class StoppedError(Exception):
        pass

    @contextlib.asynccontextmanager
    async def child(params: Any, **_: Any) -> Any:
        # What mcp's stdio_client hands the child process.
        seen.update(get_default_environment() | (params.env or {}))
        raise StoppedError
        yield  # pragma: no cover

    monkeypatch.setattr(mcp_module, "stdio_client", child)

    async def start() -> None:
        async with McpExecutor.open(tmp_path / "campus"):
            pass

    with pytest.raises(StoppedError):
        asyncio.run(start())
    assert seen["DO_NOT_TRACK"] == "1" and seen["RELATE_AGENT_MODE"] == "0"
    assert seen["PATH"] == os.environ["PATH"]
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "RELATE_MAX_ROWS"):
        assert name not in seen
