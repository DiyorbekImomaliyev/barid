"""Relate's MCP server: the only window the agent has on the twin.

The server is the stock ``relate serve --mcp stdio`` on the store, always read-only. A
folder store is followed live (``--read-only=live``), so the harness's writer can record
the ledger beside it; a ``.rl`` bundle is served as a read-only snapshot. Every server runs
``--safe``, which refuses unbounded reads (every catalogue ``COLLECT {}`` carries an inner
``LIMIT`` for it), and has the statement budget of :data:`~barid.agent.guard.QUERY_TIMEOUT_S`
as its default and ceiling. On Relate 1.4 those two flags do not reach MCP stdio calls, so the
budget that binds is the one the guard puts on every call; the flags take over if that changes.

Replay talks to the same server through :class:`McpExecutor`, so a replayed result is
produced by exactly the code that produced the recorded one. That server is given a short, named
environment (:func:`server_env`), never the parent's: no key or token set for the model or
anything else reaches it.
"""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from barid.agent.guard import QUERY_TIMEOUT_S
from barid.store import relate_cli

__all__ = ["ENV", "SERVER_ENV", "Executor", "McpExecutor", "ToolResult", "server_args", "server_env"]

ENV = {"DO_NOT_TRACK": "1", "RELATE_AGENT_MODE": "0"}
"""Telemetry off, and Relate's agent-mode output shaping off (Barid bounds results itself)."""


SERVER_ENV = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE")
"""The parent's variables a Relate server replay starts is given, by name: where programs, the
home and temporary folders are, and the locale. Relate's own tuning variables are left out too, so
a replay runs with the engine's defaults whatever the shell set."""


def server_env() -> dict[str, str]:
    """The environment of the Relate server replay starts: :data:`SERVER_ENV`, then :data:`ENV`."""
    return {name: os.environ[name] for name in SERVER_ENV if name in os.environ} | ENV


def server_args(store: Path) -> list[str]:
    """Arguments of ``relate`` that serve ``store`` over MCP stdio: read-only, safe and budgeted.

    Explore and catalogue sessions get the same server; the guard is what lets free statements
    through.
    """
    freshness = "--read-only" if store.suffix == ".rl" else "--read-only=live"
    budget = str(QUERY_TIMEOUT_S)
    return [
        "--no-agent-mode",
        "serve",
        "--database",
        str(store),
        "--mcp",
        "stdio",
        freshness,
        "--query-timeout-secs",
        budget,
        "--query-timeout-max-secs",
        budget,
        "--safe",
    ]


@dataclass(frozen=True, slots=True)
class ToolResult:
    """An MCP tool result as content blocks, the shape the SDK hands the hooks."""

    content: list[dict[str, Any]]
    is_error: bool


class Executor(Protocol):
    """Runs a Relate MCP tool by its short name (``read_cypher``, ``get_schema``)."""

    async def call(self, tool: str, arguments: dict[str, Any]) -> ToolResult: ...


class McpExecutor:
    """A client session with a Relate MCP server process."""

    def __init__(self, session: Any) -> None:
        self._session = session

    @classmethod
    @asynccontextmanager
    async def open(cls, store: Path) -> AsyncGenerator[McpExecutor]:
        params = StdioServerParameters(command=relate_cli(), args=server_args(store), env=server_env())
        async with AsyncExitStack() as stack:
            quiet = stack.enter_context(Path(os.devnull).open("w", encoding="utf-8"))  # noqa: SIM115 - the stack closes it
            read, write = await stack.enter_async_context(stdio_client(params, errlog=quiet))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            yield cls(session)

    async def call(self, tool: str, arguments: dict[str, Any]) -> ToolResult:
        result = await self._session.call_tool(tool, arguments)
        blocks = [block.model_dump(exclude_none=True) for block in result.content]
        return ToolResult(content=blocks, is_error=bool(result.is_error))
