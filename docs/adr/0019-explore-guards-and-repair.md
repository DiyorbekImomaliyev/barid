---
status: accepted, partly built
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0019: Explore mode has three guards and one repair; its rows are never a finding

## Context and problem statement

Explore mode (`barid agent ask --explore`) lets the model write its own Cypher when no catalogue
query answers. A hostile user can ask for a write, a huge scan or a file read, and a model can
loosen a refused statement step by step until something runs.

## Considered options

1. Free reads on the read-only server.
2. Three guards and a repair: a text guard, then `EXPLAIN` through Python, then the read-only safe
   server with a budget.
3. No Explore mode.

## Decision outcome

Chosen option: 2, because the read-only server is the hard guarantee, and the first two guards give
fast refusals in Relate's own words that teach the model to fix its query
([`explore.py`](../../src/barid/agent/explore.py)).

1. **Text guard**, on the statement with literals and comments blanked: no `LOAD CSV`, no procedure
   outside a read-only allow-list (schema, full-text and vector procedures), no function outside the
   temporal and vector namespaces, no unbounded variable-length path (at most 6 hops), and nothing
   that reads the agent's own judgments.
2. **Relate's plan**: `EXPLAIN` on the harness's Python connection must classify the statement as a
   read (`r`) and raise none of the warnings 01N50, 01N51, 01N52, 01N60 or 03N90. A refusal goes
   back to the model with Relate's message.
3. **The server**: the statement runs on the `--read-only --safe` server with the guard's 10 s
   budget.

One repair is allowed: a second refusal in a row closes Explore for the session, and catalogue
queries still run. Rows come back labelled "evidence for the conversation, not a finding", and the
resolver never backs a finding with an Explore call.

**Partly built:** Explore rows are not cut at the 40,000 characters that catalogue rows are, and
no recorded session uses Explore.

### Consequences

* Good, because a write, a file read or a slow query is refused before or during the run.
* Bad, because the plan step runs on the harness's connection, which is the writer during
  `barid agent ask` on a folder store; `EXPLAIN` only plans.

### Confirmation

* `tests/agent/test_explore.py::test_explain_refuses_with_relates_own_words` (writes hidden in
  `CALL {}`, `FOREACH` and `SET`, schema writes, each warning)
* `tests/agent/test_explore.py::test_the_text_guard_refuses`
* `tests/agent/test_explore.py::test_one_repair_then_explore_closes`
* `tests/agent/test_explore.py::test_rows_are_marked_as_explore_and_warnings_passed_on`
* `tests/agent/test_hostile.py::test_explore_rows_are_never_a_finding`

## More information

[AI design: the tools](../ai-design.md#the-tools), [threat model](../threat-model.md).
