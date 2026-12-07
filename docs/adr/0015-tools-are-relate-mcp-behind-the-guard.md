---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0015: Agent tools stay Relate's MCP server behind the guard, bounded, with typed entries

Amends [ADR 0006](0006-guarded-agent.md).

## Context and problem statement

The agent reads the graph through Relate's MCP server behind the catalogue guard of ADR 0006. On
Relate 1.2 the server had no statement budget and safe mode was used only for free queries.
Catalogue entries named their parameters but not their types, so the model's first call was often
denied.

## Considered options

1. Replace MCP with Python functions that run catalogue queries directly.
2. Keep Relate's MCP server behind the guard; start it `--read-only --safe`; put a budget on every
   call; type every parameter of every entry the agent may call.
3. Keep the setup unchanged.

## Decision outcome

Chosen option: 2, because Relate's own server stays the tool the agent sees, and every read is now
bounded.

* The server is `relate serve --mcp stdio` on one store, `--read-only` for a bundle and
  `--read-only=live` for a folder store, always `--safe`
  ([`mcp.py`](../../src/barid/agent/mcp.py)). Safe mode refuses an unbounded read, so every
  catalogue `COLLECT {}` carries an inner `LIMIT`.
* The guard writes a 10 s `timeout_seconds` into every `read_cypher` call, whatever the model sent.
  On Relate 1.4 the server's own timeout flags do not reach MCP stdio calls, so the guard's budget
  is the one that binds.
* Every parameter of an entry the agent may call declares a type, and the guard refuses a wrong
  type, pattern or range before Relate sees it, with the declaration in the message. `limit` is
  capped at 500 and `k` at 50.
* Full-text input is cleaned first, because Relate 1.4 rejects quotes and parentheses in it.

### Consequences

* Good, because no agent read can write or run unbounded.
* Good, because a denial teaches the model the right call.
* Bad, because every catalogue edit must keep safe mode passing.

### Confirmation

* `tests/agent/test_catalogue_safe.py::test_every_agent_server_is_read_only_safe_and_budgeted`
* `tests/agent/test_catalogue_safe.py::test_every_catalogue_entry_runs_on_the_safe_server` (every
  entry with its example parameters, on the Relate CLI)
* `tests/agent/test_catalogue_safe.py::test_the_guard_sends_its_budget_whatever_the_model_asks`
* `tests/agent/test_catalogue_safe.py::test_a_call_past_its_budget_is_cancelled`
* `tests/agent/test_agent_guard.py::test_every_query_the_agent_may_call_types_every_parameter` and
  `tests/agent/test_agent_guard.py::test_a_mistyped_argument_is_refused_before_relate_with_the_declaration`

## More information

[AI design: the tools](../ai-design.md#the-tools), [agent.md](../agent.md#the-catalogue-guard).
