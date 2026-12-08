# The diagnostic agent

Barid's agent answers a facility manager's question about the campus: where cooling is
wasted, what to fix first, and whether an approved fix worked. It reads the building's graph
through Relate's MCP server, and every number in its answer comes from code
([ADR 0005](decisions.md#adr-0005-facts-go-to-code-judgments-go-to-the-model),
[ADR 0006](decisions.md#adr-0006-a-guarded-agent)).

```bash
uv run barid demo                                   # replay the flagship session, offline
uv run barid agent replay s4                        # replay any recorded session
uv run barid agent ask "Is the Administration ETS a poor chilled-water customer?"   # live
```

`barid demo` and `barid agent replay` need no API key. `barid agent ask` calls the model: log
in to Claude Code (`claude auth login`) or set `ANTHROPIC_API_KEY`.

## The session

`barid.agent.runner` starts one Claude Agent SDK session per question:

| Setting | Value | Effect |
|---|---|---|
| `tools` | `[]` | No built-in tools: no shell, files or web |
| `setting_sources` | `[]` | No user or project settings, hooks or memory files |
| `strict_mcp_config` | `True` | Only the MCP servers Barid passes |
| `permission_mode` | `"dontAsk"`, with an explicit allow-list | Anything not listed is denied |
| `hooks` | PreToolUse (fail-closed), PostToolUse, PostToolUseFailure | The catalogue guard; result digests for the record |
| `output_format` | JSON schema of `AgentReport` | A structured answer, validated |
| `max_turns`, `max_budget_usd` | 40 and USD 3.00 by default (`--max-turns`, `--budget`) | A runaway loop has a ceiling |
| `model` | `BARID_AGENT_MODEL`, from an allow-list; default `claude-opus-5-5` | Ledger accuracy is comparable per model |

The model has four tools:

| Tool | From | What it does |
|---|---|---|
| `mcp__relate__read_cypher` | `relate serve --mcp stdio`, read-only | Runs a catalogue query (after the guard) |
| `mcp__relate__get_schema` | the same server | Returns the store's schema |
| `mcp__barid__list_queries` | Barid, in process | Describes the catalogue entries the agent may use |
| `mcp__barid__estimate_saving` | Barid, in process | A deterministic saving estimate for a fault, with method, inputs and assumptions |

The MCP server is the stock Relate server: `relate --no-agent-mode serve --database <store>
--mcp stdio`, with `--read-only` for a `.rl` bundle or `--read-only=live` for a directory
store that the harness writes beside (`barid.agent.mcp`). The PostToolUse hook digests each
result for the session record and hands the model only the columns and rows, without
Relate's plan and timings. The system prompt (`barid.agent.prompt`) tells the model the
campus is simulated, and its hash is recorded with every judgment.

## The catalogue guard

The model never writes Cypher of its own. `barid.agent.guard` decides every tool call:

* `get_schema`, `list_queries`, `estimate_saving` and the structured answer pass.
* `read_cypher` passes only when its statement is a catalogue entry the agent may use, given
  by id or by its exact text, with exactly the entry's declared parameters. The guard then
  hands the server the catalogue's own text.
* Everything else is denied with a reason that teaches: it names up to three of the closest
  allowed entries (by id spelling, else by statement text) and points to `list_queries`.

The agent may use catalogue entries whose id starts with `agent_`, `fdd_` or `mv_`, except
those marked `audience: harness` (they feed Barid's own code) and those that read the agent's
own judgments (a session that read its own ledger could not be replayed once the ledger
grew). That leaves 14 entries:

| Entry | Title |
|---|---|
| `agent_campus_overview` | Buildings on the site, their cooling supply and their fault counts |
| `agent_equipment` | One piece of equipment, zone or room in its place: what supplies it, what it serves, its points and faults |
| `agent_faults` | Faults the rules recorded, most severe first, with their equipment and zones |
| `agent_fault_detail` | One fault in full: its rule, its equipment, the supply path to it and the rooms it affects |
| `agent_calendar` | Calendar events that overlap a window: Ramadan, Eid, holidays, closures and terms |
| `agent_daily_energy` | A building's daily chilled-water use over a window, day by day |
| `agent_energy_by_day_type` | A building's chilled-water use over a window, grouped by day type and day of week |
| `agent_hourly_profile` | When in the day a building cools: mean hourly chilled-water use by year |
| `agent_similar_days` | Days like this one: nearest day profiles by load shape, in the same building (vector search) |
| `agent_zone_occupancy` | Zones of a building against the timetable: who could be in them, and how long they were overcooled |
| `agent_ets_capacity` | Energy transfer stations: contracted capacity against the peak load they carried |
| `fdd_blast_radius` | Upstream equipment ranked by how many symptomatic zones it explains (quantified path pattern) |
| `fdd_fault_search` | Search fault notes in words, then place each hit in the topology (full-text search) |
| `mv_outcomes` | Verified savings and how far to trust them |

Each entry's front matter in [`queries/catalog/`](../queries/catalog/) documents its
parameters and returned columns.

`--explore` lets free read-only statements through. The server then also runs with
`--safe`, which refuses unbounded results, and every free call is flagged in the session
record. Recorded and evaluated sessions do not use it.

## From the model's answer to a Diagnosis

The model answers with an `AgentReport`: a short summary, up to six findings and the open
questions the data cannot settle. Each finding has a claim, the fault and entity ids it rests
on, the query runs that back it, a recommended action, a confidence and, optionally, the id of
an estimate. There is no field for severity or for a saving amount.

`barid.agent.resolve` builds the `Diagnosis` from it, using code for every fact:

* **Evidence.** Each cited query must match a call the session made, with the same id and
  parameters. The match supplies the row count and digest; a citation with no match is kept
  and flagged.
* **Severity.** The highest severity of the cited Fault nodes, read from the graph.
* **Saving.** Copied from the estimate the session produced under the cited id.
* **Measured outcome.** For a cited intervention with an M&V Outcome, its verdict, interval and
  impact factors, copied as recorded.
* **Existence.** Every cited id is looked up, and ids not in the graph are listed.
* **Path.** The supply path from the plant to the most severe cited fault's equipment.

## The judgment ledger

After a session the harness, never the agent, writes each finding into a directory store
(`barid.agent.ledger`):

```
(Judgment)-[:ABOUT]->(cited entities and faults)
(Judgment)-[:EVIDENCED_BY]->(QueryRun)        one per backing query call
(Judgment)-[:RECOMMENDS]->(Intervention)      status 'proposed'
(Intervention)-[:APPLIED_TO]->(cited entities)
```

Ids are hashes of the session and the claim, so writing a session twice changes nothing. A
`.rl` bundle is read-only, so `barid agent ask` on the committed bundle prints the diagnosis
and writes no ledger.

The ledger closes the loop:

1. **Approve.** `barid agent approve <judgment> --store <dir> --work-order I1` records that a
   person (a role, such as `facility-manager`, never a name) approved the recommendation,
   optionally under the work order it was carried out as. Any finding can be approved, since
   what is worth doing is the person's decision. A finding with no saving estimate has no
   proposal, so its approval names the work order, and states the `--action` when that work
   order is new. M&V alone then grades it.
2. **Verify.** M&V records the Outcome of that work order (`barid mv verify`).
3. **Grade.** `barid agent grade --store <dir>` copies each Outcome's verdict onto the
   judgments that recommended it. The grade is M&V's verdict as recorded; the ledger never
   derives one.
4. **Read.** `barid agent ledger` shows accuracy per model (the `agent_ledger_accuracy`
   query); `barid agent ledger --judgment <id>` shows one judgment's trail from claim to
   evidence, intervention and outcome.

The committed stores hold the judgments of the 18 recorded sessions, nine on each site. On the
campus, the flagship answer recommended the Lecture Hall's break standby; a person approved it
as work order I2, measurement verified its saving on the building meter, and `barid agent grade`
copied that verdict onto the judgment (`verified`). Intervention I1 was approved before any
session was recorded, so the judgments cite it (`ABOUT`) rather than recommend it.

## Recording and replay

A session is saved as JSON in `src/barid/agent/sessions/`: the question, the model, the prompt
hash, every tool call in order (what the model asked for, what the guard decided, what ran,
and a digest of what came back), the model's report and the Diagnosis
(`barid.agent.session`). A digest covers only facts about the graph: the columns and rows of
a query, or a Barid tool's payload. Timings and query plans are left out, and so are the
ledger's own labels and the `Bundle` provenance node, so a replay still verifies after the
ledger is written into the store (`barid.agent.digest`).

**Replay** (`barid agent replay <session>`, `barid demo`) re-runs every call through the same
MCP server, with no model:

* a call the guard denied must still be denied;
* an allowed catalogue call must still name the same catalogue text (its fingerprint) and
  return the same digest of columns and rows;
* `get_schema` must return the same schema, and Barid's tools the same payload;
* the recorded report is resolved again, and the Diagnosis must equal the recorded one.

Any difference means the graph, the catalogue or Barid's code changed since the recording,
and replay says which call broke. The test suite replays every committed session against the
committed campus bundle.

**Recording** costs money and is done deliberately, with one command:

```bash
uv run barid agent record            # every question in questions.yaml
uv run barid agent record --only s4  # one question
```

It asks each question of [`questions.yaml`](../src/barid/agent/questions.yaml) against the
campus store, saves the sessions, writes the judgments of every session that replays cleanly
into the store (rebuilding the `.rl` bundle from a working copy), then replays and scores
every session into `reports/agent/eval.md`. The campus build repeats the ledger step on every
rebuild (`barid.agent.build`): it replays each committed session against the fresh working
store and ships the judgments only of sessions that still verify.

## Evaluation

`barid agent eval` scores the recorded sessions by replay, without a model call. The
questions are one per planted scenario (S1 to S5), phrased as a facility manager would ask
them without naming the equipment or the fault, plus a flagship question that spans all five
and intervention I1. The metrics (precision, recall, catalogue compliance, first-try
compliance, evidence completeness and the hallucinated-entity rate) are defined in
[evaluation.md](evaluation.md#the-agent).
