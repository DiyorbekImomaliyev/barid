---
status: accepted, partly built
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0023: Observability is JSON logs and one `QueryTrace` per catalogue query

## Context and problem statement

The live twin, the inbox and the agent fail in ways a person must be able to see: a rejected
message, a revised window, a query past its budget. Free-text prints cannot be asserted in a
failure test or filtered with `jq`. Timing must never enter a recording, or replays would drift.

## Considered options

1. Python's logging module with free-text messages.
2. One JSON object per line on stderr with a fixed dotted event name and named fields, plus one
   `QueryTrace` per catalogue query, kept out of every replay digest.
3. OpenTelemetry with an exporter.

## Decision outcome

Chosen option: 2, because it needs no collector, a test can assert on an event, and a person can
read the stream with `jq`.

* [`obs/log.py`](../../src/barid/obs/log.py): events such as `ingest.rejected`, `ingest.recovered`,
  `window.revised`, `mqtt.subscribed`, `mqtt.disconnected` and `query.timeout`, each with fields.
  `BARID_LOG_LEVEL` sets the threshold (default `info`).
* [`obs/trace.py`](../../src/barid/obs/trace.py): a `QueryTrace` holds the query id, a digest of the
  parameters, the row count, the time in ms, the surface and whether it timed out. `barid.store`
  emits one for every catalogue query run from Python; the agent's PostToolUse hook emits one for
  every allowed catalogue call over MCP.
* `barid.obs` is in the lowest layer of the import contract: every package may use it, and it
  imports nothing of Barid's.

**Partly built:** the surfaces `live` and `ci` are declared but nothing emits them, and the event
`card.fallback` is named in the module but never logged.

### Consequences

* Good, because a failure test asserts on an event name, not on wording.
* Good, because timing never changes a recording.
* Bad, because there is no metrics store or dashboard; the logs are the record.

### Confirmation

* `tests/test_obs.py::test_a_catalogue_run_emits_one_trace_with_id_rows_and_a_positive_time`
* `tests/test_obs.py::test_a_slow_query_on_a_timeout_logs_query_timeout_and_still_raises`
* `tests/test_obs.py::test_logs_are_one_json_object_per_line_on_stderr`
* `tests/test_obs.py::test_traces_never_enter_a_digest_so_a_recording_is_unchanged`
* `tests/test_obs.py::test_the_agent_hook_traces_only_allowed_catalogue_calls`

## More information

[Architecture: quality attributes](../architecture.md#quality-attributes).
