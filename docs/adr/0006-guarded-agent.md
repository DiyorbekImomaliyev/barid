# ADR 0006: A guarded agent

**Status:** Accepted

## Context

The diagnostic agent reads a building's twin and writes recommendations a person may act on.
It must not change the twin, reach the network or the file system, or run Cypher that nobody
reviewed. Its answers must be reproducible without calling the model again, so that a judge,
a reviewer or a test can check them.

Claude Code, which the Claude Agent SDK drives, ships with a shell, file tools, web access,
user settings, hooks and MCP servers. All of that must be off.

## Decision

The agent runs through the Claude Agent SDK, locked down from every side
(`barid.agent.runner`):

* `tools=[]` removes the built-in tools; `setting_sources=[]` and `strict_mcp_config=True`
  ignore user and project settings and every other MCP server;
  `permission_mode="dontAsk"` with an explicit allow-list denies anything not listed.
* Four tools are allowed: Relate's `read_cypher` and `get_schema`, from
  `relate serve --mcp stdio` started read-only on the store (`--read-only` for a bundle,
  `--read-only=live` for a directory store), and two Barid tools in process, `list_queries`
  and `estimate_saving`.
* A fail-closed PreToolUse hook applies the catalogue guard (`barid.agent.guard`).
  `read_cypher` passes only when its statement is a catalogue entry the agent may use, named
  by id or by exact text, with exactly the entry's declared parameters; the guard then hands
  the server the catalogue's own text. A denial lists the closest allowed entries.
* The answer is structured output validated against `AgentReport`; the harness turns it into
  a `Diagnosis` (ADR 0005).
* The harness, never the agent, writes the judgment ledger, after the session.
* Every session can be recorded with a digest of each tool result, and replayed without a
  model against the same MCP server.

An explicit `--explore` mode lets free read-only statements through, starts the server with
`--safe` and flags every such call in the session record. Evaluation sessions do not use it.

## Consequences

* The model's only view of the building is the reviewed catalogue: 14 read-only entries.
  Adding a capability means adding a catalogue entry, which is reviewed like code.
* A recorded session is a claim about the graph that anyone can check offline with
  `barid agent replay`. Replay fails if the store, the catalogue or Barid's code changed.
* Recordings depend on the bundle. Rebuilding the campus bundle means re-recording any
  session whose digests no longer match; the campus build ships the ledger only of sessions
  that still verify (`barid.agent.build`).
* Details: [docs/agent.md](../agent.md).

## Confirmation

Amended by [ADR 0015](0015-tools-are-relate-mcp-behind-the-guard.md) (safe mode, a budget on
every call, typed parameters) and extended by [ADR 0019](0019-explore-guards-and-repair.md)
(Explore).

* `tests/agent/test_agent_guard.py::test_free_cypher_is_denied_with_close_catalogue_ids`
* `tests/agent/test_agent_guard.py::test_judgment_reading_entries_are_reserved`
* `tests/agent/test_agent_runner_replay.py::test_options_lock_the_session_down`
* `tests/agent/test_agent_runner_replay.py::test_replay_verifies_every_digest`
