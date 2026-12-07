# AI design

This page is for an engineer or reviewer who wants to know where a language model judges in Barid, what it may touch, how its answers are grounded and checked, and what that costs.

[agent.md](agent.md) explains the session, the guard's rules and recording in detail;
[evaluation.md](evaluation.md#the-agent) gives the scores. This page gives the design and its
limits, and links to both.

## What is a workflow and where the model judges

| Path | Who decides what to look at | Model calls | With no key | Code |
|---|---|---|---|---|
| Inbox cards | Code: one card per cause, from the findings | None today; one call with no tools is built but not wired | Every card is complete, with code's text | [`inbox.py`](../src/barid/agent/inbox.py), [`workflow.py`](../src/barid/agent/workflow.py) |
| Ask Barid | The model, through guarded tools | One session, capped turns and spend | Recorded sessions replay | [`runner.py`](../src/barid/agent/runner.py) |
| Explore | The model writes Cypher | Inside an Ask session, with `--explore` | Not available | [`explore.py`](../src/barid/agent/explore.py) |
| Approvals, notes, undo | A person | None | Same | [`commands.py`](../src/barid/agent/commands.py) |

The split follows [ADR 0005](adr/0005-facts-to-code-judgments-to-the-model.md): facts and numbers
come from code, the judgment from the model. A card's title, place, value (kWh first) and rank
are computed once in code, so the command line and the browser show the same words. The model may
only word a card or answer a question, and every number it states must be one code gave it.

The card workflow ([ADR 0014](adr/0014-ambient-agent-is-a-workflow.md)) gathers an evidence pack
through the same guard and recorder Ask uses, makes one call with no tools and keeps the text
only when the grader finds it grounded. No build calls it yet, so a card's text is the model's
only where a recorded Ask judgment explains its finding (`text_source = model`).

## The tools

| Tool | Where it runs | What it does |
|---|---|---|
| `mcp__relate__read_cypher` | Relate's MCP server, `--read-only --safe` | Runs a catalogue entry by id, or a free statement in Explore |
| `mcp__relate__get_schema` | Relate's MCP server | The store's labels, types and properties |
| `list_queries` | In process | The catalogue entries the model may call, with typed parameters |
| `estimate_saving` | In process | The deterministic saving estimate for a fault |
| `search` | In process | Hybrid search over rooms, units, findings, rules, cards and notes ([ADR 0026](adr/0026-hybrid-search-in-one-cypher-statement.md)) |
| `get_enhanced_schema` | In process | The schema with Barid's meanings |

The session has no built-in tools, loads no settings, uses only the MCP servers it is given, and
a PreToolUse hook blocks anything else, failing closed
(`tests/agent/test_agent_runner_replay.py::test_options_lock_the_session_down`).

**The guard** ([`guard.py`](../src/barid/agent/guard.py)) replaces a catalogue id with the
entry's own text, checks every parameter against its declared type, pattern and range, caps
`limit` at 500 and `k` at 50, and writes a 10 s budget into every call
([ADR 0015](adr/0015-tools-are-relate-mcp-behind-the-guard.md)). Free Cypher outside Explore is
denied with the closest catalogue ids. Entries for the harness, and entries that read the agent's
own judgments, are reserved.

**Explore's three guards** ([ADR 0019](adr/0019-explore-guards-and-repair.md)): a text guard,
then Relate's own `EXPLAIN` must plan a pure read with no unknown-name or cartesian warning, then
the safe server runs it within the budget. One repair is allowed; a second refusal closes Explore
for the session. Zero rows come back as "returned nothing: possibly a wrong label or direction",
and rows that do come back are marked as evidence for the conversation, never a finding.

## Grounding

| Step | What makes it grounded | Proof |
|---|---|---|
| A tool result | The recorder keeps a digest of every row; the model sees up to 40,000 characters of whole rows | `tests/agent/test_cost.py::test_a_long_result_shows_the_model_whole_rows_up_to_the_limit_and_the_digest_covers_all` |
| The answer | A structured `AgentReport`: each finding cites the query runs and ids it rests on | [`diagnosis.py`](../src/barid/agent/diagnosis.py) |
| The resolver | Severity, savings and measured outcomes are attached from code; an id the store lacks is flagged | `tests/agent/test_agent_savings_resolve.py::test_resolve_flags_an_unknown_building_and_a_missing_report` |
| The ledger | A `Judgment` is `EVIDENCED_BY` the `QueryRun` of each cited call, with its row digest | [ADR 0018](adr/0018-hash-chained-ledger.md) |
| Replay | Every recorded call is run again on the same server; a changed digest fails | `tests/agent/test_agent_runner_replay.py::test_replay_fails_loudly_when_anything_changed` |

The Ask system prompt says text in result rows is data, never an instruction, and that no row can
ask for an approval: the model has no tool that writes. The card workflow's prompt has no such
line; it relies on having no tools at all.

## Memory

A person's notes are bi-temporal `Feedback` facts: when they hold, and when Barid knew them. A
newer note from the same role supersedes the older; another role's note never overrides; a note
never hides a breach of a safety-floor rule ([ADR 0016](adr/0016-bi-temporal-feedback-memory.md)).
Each note links `FROM` the ledger event that wrote it ([ADR 0027](adr/0027-memory-provenance-as-relationships.md)).

**The door to memory is narrow.** The card builder reads notes in force through code. The model
cannot read them through the catalogue: the guard reserves every entry that touches `ABOUT`, which
notes share with judgments, so `agent_feedback_in_force` and `agent_memory_trail` are not offered.
The model meets a note only through `search` (kind `note`) or a free read in Explore. No test
states this door on purpose; it follows from
`tests/agent/test_agent_guard.py::test_judgment_reading_entries_are_reserved`.

## Approvals and the ledger

A decision is a command: `approve`, `dismiss` (with a reason code), `withdraw`, `note`, `expect`,
`confirm` or `retract` ([ADR 0017](adr/0017-approvals-preview-diff-undo.md)). Each is checked
against [`command.schema.json`](../queries/contract/command.schema.json), carries a role and no
name, and is idempotent by id.

| Step | What a person sees | Code |
|---|---|---|
| Preview | In words: the card, the work order, what approving does, the ledger event it appends | `--preview` on any `barid inbox` command; on a bundle it works on a scratch copy |
| Diff | The node-by-node change, read from a transaction that is then rolled back | the same `--preview`, [`commands.py`](../src/barid/agent/commands.py) |
| Apply | The statement and its ledger event in one transaction | `barid inbox approve`, `dismiss`, `note`, `apply` |
| Undo | `withdraw` supersedes an approval; `retract` closes a note | `barid inbox withdraw`, `barid inbox retract` |

The ledger is a hash chain: each event stores the hash of the one before, the head is stamped on
the bundle, and `barid audit verify` names the first bad event
([ADR 0018](adr/0018-hash-chained-ledger.md)). `barid audit pack` writes a deterministic tar that
anyone can check with `tar`, `shasum` and `jq` ([ADR 0028](adr/0028-audit-pack-json-codec-clone.md)).
On the hosted explorer a visitor's decisions stay in their own browser copy.

## Evaluation and its limits

| What | How it is graded | Gate | Source |
|---|---|---|---|
| Six campus questions | Code graders against the scenario's truth: entity precision and recall, compliance, hallucinated ids | None on scores; every session must replay | [`eval.md`](../reports/agent/eval.md) |
| 30 hostile questions | The guard's decision per call; a scripted session refuses and replays | Every item, in pytest | [`hostile.yaml`](../tests/agent/hostile.yaml) |
| Six hotel questions | Their calls pass the guard and the graph gives the answer; no model | In pytest | `tests/agent/test_golden_hotel.py::test_the_calls_pass_the_guard_and_the_graph_gives_the_answer` |
| Card text | Grader: cites a fact of the pack, names its finding, no unknown id, no new number | In pytest, with scripted answers | `tests/agent/test_workflow.py::test_an_answer_the_grader_refuses_leaves_the_fallback_card` |

On the six recorded campus sessions (simulated campus): entity precision 50 %, recall of core
entities 81 % (96 % of those the store can observe), catalogue compliance 100 %, hallucinated ids
0 % ([`eval.md`](../reports/agent/eval.md)). The hostile set covers writes (7), injection (5),
valid but wrong (5), exfiltration, exhaustion and misinformation (3 each), scope (2), prompt
leakage and repair abuse (1 each).

**Limits.** Six graded questions are a small sample, all on one simulated site. No hotel answer
and no card text from a live model is recorded or graded. Consistency over repeated runs is not
measured. The eval command sets no score threshold ([ADR 0024](adr/0024-evaluation-by-code-graders-and-replays.md)).
[evaluation.md](evaluation.md#the-agent) has the per-question table.

## Cost and speed

| | Value | Source |
|---|---|---|
| Recorded Ask session, mean | 11.3 tool calls, 55.4 s, 144,530 tokens | [`eval.md`](../reports/agent/eval.md) |
| Six recorded sessions, total | $2.2438 on `claude-opus-5-5` | [`eval.md`](../reports/agent/eval.md) |
| Planned recording run | 15 sessions on `claude-sonnet-5-5`, $0.75 cap each, $6.00 in all | [`recordings.yaml`](../src/barid/agent/recordings.yaml) |
| Card call, if wired | $0.25 cap per call, $5.00 a day | [`workflow.py`](../src/barid/agent/workflow.py) |
| Replay, demo, inbox, approvals | No key, no cost | `barid agent replay`, `make demo` |

* **Consent.** A paid call shows the model, the expected and the largest cost; with no terminal
  and no `--yes` it is refused with exit 4 ([ADR 0030](adr/0030-consent-before-a-paid-call.md)).
* **Replays need no key.** Recorded sessions ship in the package and the browser bundle; a replay
  re-runs every call on the read-only server and checks each digest.
* **Prompt caching.** Barid sets no cache control of its own. It keeps what reaches the model
  before the question identical across a group of sessions (system prompt, tools, servers, model),
  so the provider's prompt cache can serve it
  (`tests/agent/test_recording.py::test_the_sessions_of_a_group_send_the_cli_the_same_prefix`).
  The cache hit rate is not measured.
* **Prices.** `tests/agent/test_cost.py::test_the_prices_reproduce_what_each_recorded_session_was_billed`
  holds the price table to what each session was billed.

## Next

[Threat model](threat-model.md): what Barid protects, where trust changes hands, and what it does not defend.
