# Architecture decision records

This page holds every decision Barid made that shapes its code: the options weighed, the outcome, and the test or CI job that fails when the code drifts from it.

Each record below states a decision Barid made, the options weighed, and the test or CI job that fails
when the code drifts from it. Records from 0009 use MADR 4, as [ADR 0025](#adr-0025-madr-4-with-a-confirmation-section) sets out.

| ADR | Title | Status | In one line |
|---|---|---|---|
| [0001](#adr-0001-one-relate-store-per-building) | One Relate store per building | superseded by 0010 | The store boundary is the privacy boundary; the site, not the building, became that boundary |
| [0002](#adr-0002-the-graph-holds-context-parquet-holds-the-raw-series) | The graph holds context, Parquet holds the raw series | accepted | Hourly readings stay in Parquet; the graph holds topology, daily profiles and findings |
| [0003](#adr-0003-the-store-layout-depends-on-the-stage) | The store layout depends on the stage | accepted | Folder stores for work, `.rl` bundles for distribution, JSONL for the browser |
| [0004](#adr-0004-a-brick-aligned-schema-enforced-by-relates-graph-type) | A Brick-aligned schema, enforced by Relate's graph type | accepted | The graph type refuses invalid writes; checks hold what it cannot |
| [0005](#adr-0005-facts-go-to-code-judgments-go-to-the-model) | Facts go to code, judgments go to the model | accepted | Every number in an answer comes from code, never from the model's text |
| [0006](#adr-0006-a-guarded-agent) | A guarded agent | accepted, amended by 0015 | Read-only MCP, catalogue-only Cypher, replayable sessions |
| [0007](#adr-0007-hand-written-federated-averaging-in-numpy) | Hand-written federated averaging in numpy | accepted, amended by 0021 | FedAvg, FedProx and clustering in numpy; data locality was the only privacy claim |
| [0008](#adr-0008-committed-data-is-licence-clean) | Committed data is licence-clean | accepted | Only redistributable data is committed, each dataset with a manifest |
| [0009](#adr-0009-layers-imports-point-down) | Layers; imports point down | accepted | import-linter holds the layers and keeps analytics off the simulator |
| [0010](#adr-0010-one-store-per-site-plus-a-portfolio-store) | One store per site, plus a portfolio store | accepted | Site stores hold the detail; the portfolio holds aggregates only and is the one pushed to Aura |
| [0011](#adr-0011-one-writer-per-live-store) | One writer per live store | accepted | `barid live run` writes; readers follow; other writes are queued commands |
| [0012](#adr-0012-ingest-is-qos-1-idempotent-in-event-time-parquet-first) | Ingest is QoS 1, idempotent, in event time, Parquet first | accepted | Duplicates, shuffles, late data and crashes end with the fingerprint of a clean run |
| [0013](#adr-0013-one-schema-for-campus-and-hotel) | One schema for campus and hotel | accepted, partly built | Expected use behind one query; the hotel stores occupancy, not guests |
| [0014](#adr-0014-the-ambient-agent-is-a-workflow) | The ambient agent is a workflow | accepted, partly built | Code builds every card; one model call may word it; the model step is not wired yet |
| [0015](#adr-0015-tools-stay-relates-mcp-server-behind-the-guard) | Tools stay Relate's MCP server behind the guard | accepted | `--read-only --safe`, a 10 s budget on every call, typed parameters |
| [0016](#adr-0016-feedback-memory-is-bi-temporal) | Feedback memory is bi-temporal | accepted | Notes have valid and record time, supersede within a role, never hide a safety floor |
| [0017](#adr-0017-approvals-with-preview-diff-and-undo) | Approvals with preview, diff and undo | accepted, partly built | Commands with a rolled-back dry run and undo by supersession; no energy what-if yet |
| [0018](#adr-0018-a-hash-chained-ledger) | A hash-chained ledger | accepted | Every event hashes the one before; `barid audit verify` names the first bad one |
| [0019](#adr-0019-explore-has-three-guards-and-one-repair) | Explore has three guards and one repair | accepted, partly built | Text guard, Relate's plan, the safe server; rows are never a finding |
| [0020](#adr-0020-calibrated-savings-intervals) | Calibrated savings intervals | accepted | `verified` needs a placebo-calibrated interval above zero and a Guideline 14 baseline |
| [0021](#adr-0021-federated-privacy-secure-aggregation-measured-dp) | Federated privacy: secure aggregation, measured DP | accepted | Masked updates by default, the server sees only the sum; DP-FedAvg measured with an exact accountant, not the default |
| [0022](#adr-0022-content-fingerprints-and-make-reproduce) | Content fingerprints and `make reproduce` | accepted, partly built | A digest of the graph, not the file; the portfolio has no line yet |
| [0023](#adr-0023-json-logs-and-one-trace-per-query) | JSON logs and one trace per query | accepted, partly built | Named events and a `QueryTrace` per catalogue query, never in a digest |
| [0024](#adr-0024-evaluation-by-code-graders-and-replays) | Evaluation by code graders and replays | accepted, partly built | Every session replays in CI with no key; the eval has no score gates |
| [0025](#adr-0025-madr-4-with-a-confirmation-section) | MADR 4 with a Confirmation section | accepted | Each record names the test that keeps it true |
| [0026](#adr-0026-hybrid-search-in-one-cypher-statement) | Hybrid search in one Cypher statement | accepted | Full-text, vector and notes fused by reciprocal rank inside Relate |
| [0027](#adr-0027-memory-provenance-as-relationships) | Memory provenance as relationships | accepted | A note links `FROM` the ledger event that wrote it and `CLOSED_BY` the one that closed it |
| [0028](#adr-0028-the-audit-pack-is-a-json-codec-clone) | The audit pack is a json-codec clone | accepted | A deterministic tar anyone can check with `tar`, `shasum` and `jq` |
| [0029](#adr-0029-command-groups-load-when-used) | Command groups load when used | accepted | `barid -h` imports no stage and no analytics library |
| [0030](#adr-0030-consent-before-a-paid-call) | Consent before a paid call | accepted, partly built | A paid call shows its cost; no terminal and no `--yes` means no call |

## ADR 0001: One Relate store per building

**Status:** Superseded by [ADR 0010](#adr-0010-one-store-per-site-plus-a-portfolio-store)

### Context

Building operators treat their meter data as confidential. A district cooling operator
serves many customers, and a portfolio owner may run buildings for different tenants. Any
design that puts several buildings' readings in one database relies on query discipline to
keep them apart.

Relate holds one graph per store and has no cross-store query: a statement runs against the
store it was opened on and cannot name another. That is usually a limitation. Here it is the
property we want.

### Decision

Each building, or each client's group of buildings, gets its own store. The simulated Doha
campus is one store (`qa-doh-campus`) because one owner runs all four buildings. Each of the
seven federated-learning clients drawn from Building Data Genome 2 is its own store
(`bdg2-<client>`), and no store holds another client's data.

What crosses the boundary is limited and explicit:

* The federation store (`federation`) holds provenance only: clients with their standardised
  signature vectors, rounds, model versions and lineage. Metrics are properties; weights stay
  outside the graph, identified by their SHA-256 (`barid.federated.federation`).
* Model updates travel between clients and the aggregator in process memory during
  `barid federated run`. They never enter a building store.

### Consequences

* The privacy boundary is enforced by the database, not by convention. A query run on one
  client's store cannot read another's.
* Anything that needs several buildings at once (federated training, the cold-start
  experiment, cross-client similarity) is written in Python over several connections, or
  reads the federation store.
* The agent is pointed at exactly one store per session, so it can only reason about the
  building it was given.
* Data locality is the only privacy property Barid claims. There is no differential privacy
  and no secure aggregation ([reports/fl/results.md](../reports/fl/results.md), threat
  model section).
* Vector and full-text search in Relate scan every entry. One store per building keeps each
  scan at one building's size.

### Confirmation

Superseded by [ADR 0010](#adr-0010-one-store-per-site-plus-a-portfolio-store): the campus has four buildings
on one plant, so the store boundary became the site, not the building. The record above is kept as
history. What still holds, that training never moves readings between stores, is confirmed by
`tests/federated/test_federated_store.py::test_federation_store_answers_provenance_questions`.

## ADR 0002: The graph holds context, Parquet holds the raw series

**Status:** Accepted

### Context

A building produces readings every few minutes from every point and meter. The simulated
campus alone has about 2.1 million hourly readings over two years (`points.parquet`,
`meters.parquet` and `weather.parquet` under `stores/timeseries/qa-doh-campus/`). Its graph,
by contrast, has 4,459 nodes.

`relate --load` reads a whole bundle into memory, and the explorer loads its graph into the
browser. Readings as nodes would make the graph hundreds of times larger, slow every
traversal, and add nothing a column store does not do better. What the fault rules and M&V
need from the graph is *context*: which point belongs to which equipment, which zone a unit
serves, whether a room was timetabled, what day type a date is.

### Decision

Raw series never become nodes.

* **In the graph:** topology, points and meters (each with a `stream_id` that names its
  column in Parquet), timetables, operating schedules, calendar events, and one aggregate per
  meter per day: a `DayProfile` holding the day's total and its 24-hour shape as a
  `VECTOR<FLOAT32>(24)`. Faults, judgments, interventions and M&V outcomes are graph nodes too.
* **In Parquet:** the hourly series, in long form (`timestamp`, `stream_id`, `value`), beside
  each store.

A fault rule is therefore two parts (`barid.fdd`): a Cypher binding query that finds the
equipment and its points through the graph, and a pandas condition that judges the bound
series. The result goes back into the graph as Fault nodes linked to the rule, the equipment
and the symptomatic zones.

### Consequences

* The graph stays small enough to ship as one file and to load in a browser.
* Vector search over `DayProfile.shape` compares days by the shape of their load, not their
  size. A 24-dimensional vector per meter-day is the resolution at which behaviour is
  compared.
* Any analysis that needs hourly values reads Parquet. The agent cannot; it sees daily
  aggregates and hourly profiles only through catalogue queries over `DayProfile`.
* The committed campus streams make the campus store rebuildable from the repository alone.

### Confirmation

* `tests/fdd/test_series.py::test_parquet_source_pivots_long_files`: series are read from long
  Parquet files, not from the graph.
* `tests/fdd/test_binding.py::test_bindings_on_the_fixture_campus` and
  `tests/fdd/test_binding.py::test_stream_units_come_from_the_graph`: rules find their points and
  units through the graph.

## ADR 0003: The store layout depends on the stage

**Status:** Accepted

### Context

Relate offers three ways to hold a store, each with different rules:

* A **directory store** keeps Parquet segments and a write-ahead log in a folder. It allows
  one writer at a time, and a read-only process can follow the writer's commits live
  (`relate serve --read-only=live`).
* A **single-file `.rl` store** is one portable file. `relate clone` writes a compacted copy
  of a store into one. `relate --load file.rl` reads it into memory read-only, so opening it
  never writes or locks the file.
* The **WebAssembly build** runs in the browser and cannot open a `.rl` file.

Barid needs all three: builds that write many times, artefacts a judge can open without
setup, and an explorer that runs without a server.

### Decision

* **Work in directory stores.** `barid stores build <id>` writes a fresh
  `stores/work/<id>/`, runs the store's builder and post-build hooks there (fault
  detection, M&V, the agent ledger for the campus), and stamps a `Bundle` node with the
  store's title, licence, sources and versions. `stores/work/` is not committed. The agent's
  MCP server follows a directory store live, so the harness can write the ledger beside it.
* **Distribute single-file bundles.** The build ends with `relate clone`, which writes
  `stores/<id>.rl`. Bundles are committed. Tests, `barid check-stores`, `barid demo` and the
  README queries all read them.
* **Give the browser JSONL.** `barid export` reads a bundle and writes a typed JSONL graph,
  the schema statements and the catalogue under `web/public/data/<id>/`. The explorer loads
  it into Relate WASM through Cypher `UNWIND`, keeps it in an OPFS store and reopens it
  read-only, or holds it in memory when OPFS is unavailable.

The helpers live in `barid.store`: `open_store`, `transaction`, batched `merge_nodes` and
`merge_relationships` (`UNWIND`, 5,000 rows per batch), and `clone`.

### Consequences

* A judge needs only the `relate` binary and a `.rl` file to query a twin.
* Every committed bundle is a build product. Changing the schema, a rule or the catalogue
  means rebuilding the affected bundles, then re-exporting the browser bundle
  (`make web-data`).
* The browser export is a bounded subset (`--max-nodes`, `--profile-days`), not the whole
  store.
* Writes go only to working stores. Nothing in the repository writes to a `.rl` file in
  place.

### Confirmation

* `tests/stores/test_registry.py::test_build_packages_a_bundle`: a build writes a work folder and
  packs a bundle.
* `tests/stores/test_read_only.py::test_a_committed_store_has_its_fingerprint_and_keeps_every_byte`:
  nothing writes to a committed `.rl` file.
* `tests/export/test_export_bundle.py::test_export_is_deterministic` and
  `tests/export/test_export_bundle.py::test_bundle_round_trips_into_a_schema_enforcing_store`: the
  browser export is stable and loads under the graph type.

## ADR 0004: A Brick-aligned schema, enforced by Relate's graph type

**Status:** Accepted

### Context

[Brick](https://brickschema.org) is the open ontology for building equipment, points and
spaces, and real building models are published in it (Mortar, the Building TimeSeries
dataset, LBNL's FDD sets). A twin that speaks Brick can take those models in and be read by
people who know Brick.

Brick relationships are generic: `brick:feeds` links a chiller to an AHU, an AHU to a VAV box
and a VAV box to a zone. Relate's graph type (`ALTER CURRENT GRAPH TYPE SET`) allows one
endpoint pair per declared relationship type, so one `FEEDS` type cannot carry all three
hops and still be enforced. Brick also has no class for a district cooling energy transfer
station (ETS), the interface between a building and a district plant in Doha.

### Decision

* **Labels follow Brick classes.** Every equipment, point and space label maps to a Brick
  class in `barid.schema.vocabulary.BRICK_CLASS` (`Zone` is `brick:HVAC_Zone`, `CoolingPlant`
  is `brick:Chilled_Water_Plant`, ...), and Brick-mapped nodes carry a `brick_class`
  property.
* **One relationship type per hop.** Each physical hop gets its own type: `SUPPLIES_ETS`
  (plant to ETS), `CHW_SUPPLIES` (ETS or chiller to AHU or FCU), `FEEDS` (AHU to VAV), `SERVES`
  (VAV or FCU to zone), and `HAS_FLOOR`, `HAS_ZONE`, `HAS_ROOM` for the place hierarchy.
* **The graph type enforces what it can.** `src/barid/schema/graph_type.cypher` declares
  every label with `id IS KEY`, required properties and types, `DayProfile.shape` as
  `VECTOR<FLOAT32>(24) NOT NULL`, and the endpoints of every single-pair relationship type.
  Types with several endpoint pairs (`CHW_SUPPLIES`, `SERVES`, `POINT_OF`, `METERS`, `ON`,
  `ABOUT`, ...) stay undeclared, and the checks in `queries/checks/` verify them on every
  committed bundle.
* **A small `barid:` namespace** (`https://barid.dev/schema#`) covers what Brick lacks:
  `barid:Energy_Transfer_Station`, and the ledger and federation labels.
* **Brick Turtle stays the source of truth for imported models.** `barid.twin.brick` maps a
  Brick 1.2 to 1.5 model (with REC) onto the graph type, choosing the Barid relationship from
  the Brick relationship and the labels at both ends. Entities without a Barid label keep
  their Brick category (`Equipment`, `Location`, `Collection`). The `brick-import` Relate
  extension (`extensions/brick-import/`) loads a mapped model into any store.

The full vocabulary is in [docs/data-model.md](data-model.md).

### Consequences

* A store rejects a node without its key, a `DayProfile` vector of the wrong size, or a
  declared relationship between the wrong labels at write time.
* Queries name the hop they mean. A blast-radius query lists the hop types it follows
  (`CHW_SUPPLIES|FEEDS|SERVES`) rather than filtering a generic type by label.
* Every Mortar, BTS and LBNL model Barid has mapped imports under the enforced graph type
  ([reports/twin/brick_coverage.md](../reports/twin/brick_coverage.md)).
* Multi-endpoint types rely on checks rather than the database, so a new builder must pass
  `barid check-stores` before its bundle is committed.

### Confirmation

* `tests/test_schema.py::test_graph_type_rejects_invalid_writes`: the graph type refuses a write
  outside it.
* `tests/test_checks.py::test_each_check_reports_its_defect` and
  `tests/test_checks.py::test_the_ci_gate_runs_33_checks`: each check finds the defect it is for.
* CI job `graph-checks` in [`ci.yml`](../.github/workflows/ci.yml) runs `barid check-stores` on
  every committed store.

## ADR 0005: Facts go to code, judgments go to the model

**Status:** Accepted

### Context

A language model is good at reading evidence, connecting it to a question and explaining what
to do. It is unreliable at arithmetic and has no stake in being consistent. A facility manager
who acts on a diagnosis needs its numbers to be reproducible: the same fault must get the
same severity every time, and a saving must come from a method that can be checked.

### Decision

Each kind of statement in a diagnosis has one owner.

| Statement | Owner | Where |
|---|---|---|
| A fault exists, its severity, its first and last day | Fault rules: a Cypher binding plus a pandas condition, with NIST APAR thresholds fixed before scoring | `barid.fdd`, `queries/rules/` |
| Which equipment and zones a fault affects | Graph traversal over the supply topology | `queries/catalog/` |
| An estimated saving | A deterministic estimator per measure, with its method, inputs and assumptions | `barid.agent.savings` |
| A measured saving, its interval and verdict | M&V: TOWT baselines and ASHRAE Guideline 14 | `barid.mv` |
| CO2 and cost of a saving | Fixed conversion factors with sources, written onto the Outcome | `barid.mv.impact` |
| What the faults mean, how they connect, what to fix first | The model | `barid.agent` |

The model's structured answer (`AgentReport`) has no field for a severity or a saving
amount. It cites fault ids, entity ids, the query runs that back each claim and an estimate
id. The harness builds the `Diagnosis` from that report and copies every number in from code:
severity from the cited Fault nodes, the estimate from the estimator, and the Outcome of any
cited intervention from the graph (`barid.agent.resolve`). Ids that do not exist are listed,
not dropped.

### Consequences

* A model can be wrong about what matters, but it cannot invent a severity or a saving.
* Every number a person sees in a diagnosis traces to a rule, a query, the estimator or M&V,
  and replay re-derives it from the store.
* Estimates are labelled as estimates. Only M&V turns a saving into a measured one, and only
  M&V's verdict grades a judgment in the ledger.
* The rule thresholds are part of the code. The LBNL evaluation scores them at the declared
  values, without tuning ([reports/fdd/lbnl_eval.md](../reports/fdd/lbnl_eval.md)).

### Confirmation

* `tests/agent/test_agent_savings_resolve.py::test_resolve_attaches_facts_from_code`
* `tests/agent/test_agent_runner_replay.py::test_the_diagnosis_takes_its_facts_from_code`

## ADR 0006: A guarded agent

**Status:** Accepted

### Context

The diagnostic agent reads a building's twin and writes recommendations a person may act on.
It must not change the twin, reach the network or the file system, or run Cypher that nobody
reviewed. Its answers must be reproducible without calling the model again, so that a judge,
a reviewer or a test can check them.

Claude Code, which the Claude Agent SDK drives, ships with a shell, file tools, web access,
user settings, hooks and MCP servers. All of that must be off.

### Decision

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

### Consequences

* The model's only view of the building is the reviewed catalogue: 14 read-only entries.
  Adding a capability means adding a catalogue entry, which is reviewed like code.
* A recorded session is a claim about the graph that anyone can check offline with
  `barid agent replay`. Replay fails if the store, the catalogue or Barid's code changed.
* Recordings depend on the bundle. Rebuilding the campus bundle means re-recording any
  session whose digests no longer match; the campus build ships the ledger only of sessions
  that still verify (`barid.agent.build`).
* Details: [docs/agent.md](agent.md).

### Confirmation

Amended by [ADR 0015](#adr-0015-tools-stay-relates-mcp-server-behind-the-guard) (safe mode, a budget on
every call, typed parameters) and extended by [ADR 0019](#adr-0019-explore-has-three-guards-and-one-repair)
(Explore).

* `tests/agent/test_agent_guard.py::test_free_cypher_is_denied_with_close_catalogue_ids`
* `tests/agent/test_agent_guard.py::test_judgment_reading_entries_are_reserved`
* `tests/agent/test_agent_runner_replay.py::test_options_lock_the_session_down`
* `tests/agent/test_agent_runner_replay.py::test_replay_verifies_every_digest`

## ADR 0007: Hand-written federated averaging in numpy

**Status:** Accepted

### Context

Barid trains a day-ahead chilled-water forecaster across building stores without moving
readings between them (ADR 0001). The experiment needs FedAvg, FedProx, clustered FedAvg
and local fine-tuning, a fixed set of seeds, provenance written to the federation store, and
privacy claims that say exactly what the code does.

General federated-learning frameworks bring a client-server runtime, their own process
model and features (secure aggregation, differential privacy) whose guarantees depend on
configuration Barid would not use. Claiming a guarantee because a framework offers it would
be wrong.

### Decision

Write the federation code by hand, in numpy (`barid.federated`):

* a small multilayer perceptron (4,289 parameters) with its own forward and backward pass
  (`model.py`);
* FedAvg, FedProx, clustered FedAvg (clients grouped by a signature computed from their
  store's metadata) and fine-tuning (`strategies.py`); a new client finds its nearest
  member by vector search in the federation store;
* a LightGBM reference trained locally and pooled, as the non-federated baselines
  (`gbm.py`);
* Diebold-Mariano tests with the Harvey-Leybourne-Newbold correction for the comparisons
  (`dm.py`);
* every round, client contribution and model version written to the federation store as
  provenance (`federation.py`).

### Consequences

* The privacy claim is exact and small: readings never leave a client's store. There is no
  differential privacy and no secure aggregation, and the report says so in its threat
  model.
* The whole experiment runs in one process with fixed seeds (`barid federated run`), so it
  reproduces exactly.
* The result is reported as it came out. Local LightGBM beats every federated model; FedAvg
  loses to pooling; federation's value here is that a new client with no history gets a
  forecast on a par with pooled training without anyone pooling data
  ([reports/fl/results.md](../reports/fl/results.md)).
* Moving to a production framework later would change transport and orchestration, not the
  graph provenance model.

### Confirmation

* `tests/federated/test_federated_core.py::test_fedavg_records_every_round_and_is_deterministic`
* `tests/federated/test_federated_core.py::test_dm_matches_hand_computation_at_horizon_one`

[ADR 0021](#adr-0021-federated-privacy-secure-aggregation-measured-dp) amends the privacy claim above:
updates now reach the server through secure aggregation by default, and client-level differential
privacy is offered and its cost measured.

## ADR 0008: Committed data is licence-clean

**Status:** Accepted

### Context

Barid ships its stores in the repository so that anyone can query them without downloads.
Everything committed is redistributed, so every byte must come from a source whose licence
allows that, with attribution.

Some useful datasets have no licence: the Mortar Brick models and the Qatar University
dataset (QUD) are published without one. No licence means no permission to redistribute.
Building Data Genome 2 exists in two releases: the Zenodo v1.0 record is CC BY 4.0, while
the later GitHub copy is CC BY-SA 4.0 and differs in its weather file.

### Decision

* Committed stores, streams and reports derive only from CC BY 4.0 sources (Building Data
  Genome 2 v1.0 from Zenodo, LBNL FDD data sets, ERA5 through Open-Meteo, the Building
  TimeSeries dataset) or from data Barid authored (the simulated campus).
* Mortar, QUD and Overture (ODbL) are used for local experiments only, and none of their
  data is committed. The Brick coverage report gives Mortar results in aggregate only.
* Each dataset has a manifest (`src/barid/data/manifests/`) with its citation, licence,
  source URL, pinned sizes and SHA-256 checksums. `barid data fetch` verifies every file,
  and the BDG2 builders refuse any variant but `zenodo-v1.0`.
* Every store states its own provenance: the build stamps a `Bundle` node with title,
  licence and sources, and BDG2 stores also record source and licence on the Site node.
* Attributions are in `NOTICE` and [docs/data.md](data.md).

### Consequences

* The repository can be made public without clearing data rights first.
* Results on Mortar and QUD cannot be shown as stores, only described.
* A dataset is added by writing its manifest first; a builder that reads an unregistered file
  is a review failure.

### Confirmation

* `tests/data/test_data_registry.py::test_committed_manifest_is_consistent`
* `tests/data/test_data_registry.py::test_licences_that_forbid_committing_say_so`
* `tests/data/test_data_registry.py::test_bdg2_defaults_to_the_cc_by_zenodo_release`

## ADR 0009: Layers; imports point down

*Layers; imports point down; layers talk through the graph*

**Status:** accepted (2026-12-07)

### Context and problem statement

Barid grew from a campus twin into a live twin, a hotel, an inbox and a portfolio. Its modules
had import cycles (`twin` and `fdd`, `mv` and `federated`) and imports from analytics into the
simulator, which made the simulated twin look like the only possible data source. Nothing
checked the shape of the package.

### Considered options

1. A convention in the docs, checked in review.
2. Layers enforced by import-linter on every push, after a few pure module moves.
3. Separate installable packages.

### Decision outcome

Chosen option: 2, because it is the only one a machine checks on every push, and the moves were
small.

[`importlinter.toml`](../importlinter.toml) holds two contracts:

* **Layers**, top to bottom: `cli`; `stores`, `export`, `live` (composition, the only place stages
  are wired); `agent`; `fdd`, `mv`, `federated` (analytics, independent of each other); `twin`,
  `data`, `ingest` (data sources); `features`, `stats`; `store`, `schema`, `catalog`, `paths`
  (graph access); and `obs`, `errors`, `consent`, `output`, which every package may use.
  `exhaustive = true` puts every top-level module in a layer, so a new package without a place
  fails.
* **Forbidden**: `fdd`, `mv`, `federated` and `agent` never import the simulator modules of
  `barid.twin`. Four evaluation imports of the scenario reader are exempt by name.

Layers exchange data through the graph: the agent reads the `Fault` nodes that `fdd` wrote and
never calls `fdd`.

#### Consequences

* Good, because an upward import or an unplaced package fails CI.
* Good, because analytics read what any data source published, not the simulator's internals.
* Bad, because two commands moved (`barid fdd brick-coverage`) and the campus post-build hooks
  live in `fdd/hooks.py` and `mv/hooks.py`.

#### Confirmation

* CI job `python` in [`ci.yml`](../.github/workflows/ci.yml) runs
  `lint-imports --no-cache --no-logo importlinter.toml` on Linux and macOS.
* `tests/test_import_contracts.py::test_both_contracts_are_kept` runs it inside pytest.
* `tests/test_import_contracts.py::test_a_forbidden_import_breaks_its_contract` plants one
  forbidden import per rule in a scratch copy and expects exactly that contract to break, so a
  rule that can no longer fail is caught.
* `tests/test_import_contracts.py::test_every_twin_module_is_forbidden_or_named_as_not_the_simulator`
  fails on a new `barid.twin` module until it is classified.

### More information

[Architecture: layers](architecture.md#layers-and-import-contracts).

## ADR 0010: One store per site, plus a portfolio store

*One store per site, plus a portfolio store of aggregates*

**Status:** accepted (2026-12-07)

Supersedes [ADR 0001](#adr-0001-one-relate-store-per-building), which stays as history.

### Context and problem statement

ADR 0001 put one building in one store. The campus has four buildings on one cooling plant and
one energy transfer station loop, and every "why" path crosses building lines (plant, transfer
station, building, zone). Relate has no cross-store query, so a store per building cuts those
paths. An owner of several sites still wants one view across them, and one graph they can share
with Neo4j.

### Considered options

1. One store per building.
2. One store per site (one owner), plus a portfolio store that holds aggregates only.
3. One store for everything, with access rules in the queries.

### Decision outcome

Chosen option: 2, because the privacy boundary is the owner, one owner runs one site, and the
plant-to-room paths stay whole.

* Site stores: `qa-doh-campus`, its 2025 snapshot `qa-doh-campus-2025`, and `qa-doh-hotel`.
* `qa-doh-portfolio` is built from the committed site stores, opened read-only, after them in the
  registry's build order. It has its own graph type
  ([`portfolio_graph_type.cypher`](../src/barid/schema/portfolio_graph_type.cypher)): sites,
  buildings, plants and transfer stations, rules and the causes they diagnose, months, site-wide
  events, measured outcomes as `MeasuredOutcome`, and one `SiteStore` per site it read. Counts and
  kWh sit on relationships (`FLAGGED_BY`, `USED`). It reuses the site stores' property types.
* It never holds floors, zones, rooms, equipment, points, meters, day profiles, stays, findings,
  cards, notes or the ledger.
* Only the portfolio is pushed to Neo4j Aura (`barid stores push`, through `relate push`, read
  back with `relate pull` and compared).

#### Consequences

* Good, because every "why" query runs inside one store.
* Good, because a leak of the portfolio reveals monthly totals and rule tallies, not rooms or
  guests.
* Bad, because the portfolio must be rebuilt after any site store changes, and `make reproduce`
  rebuilds only the site stores.

#### Confirmation

* Checks `portfolio_aggregates_only`, `portfolio_links_back` and `portfolio_tallies` run on every
  committed store in CI (`barid check-stores`).
* `tests/stores/test_portfolio.py::test_it_holds_only_building_level_labels`,
  `tests/stores/test_portfolio.py::test_no_reading_or_guest_field_is_in_it` and
  `tests/stores/test_portfolio.py::test_a_property_has_the_type_the_site_stores_give_it` hold the
  committed portfolio to the decision.
* `tests/stores/test_portfolio.py::test_the_portfolio_is_built_after_the_sites_it_adds_up` keeps the
  build order.
* `tests/stores/test_push.py::test_a_push_lands_reads_back_equal_and_is_recorded` runs the push
  against a local stand-in; no CI job pushes to Aura. One real push is recorded in
  [`push.md`](../reports/portfolio/push.md): 116 nodes and 376 relationships, read back equal.

### More information

[Data model: the portfolio store](data-model.md#the-portfolio-store).

## ADR 0011: One writer per live store

*One writer per live store; readers follow; commands through a queue*

**Status:** accepted (2026-12-07)

### Context and problem statement

The live twin writes stream health, findings, cards and ledger events while people approve from
the command line and other tools read. Relate allows one writer per folder store; a second gets
"storage locked". A Python connection opened read-only sees a frozen snapshot, not new commits.

### Considered options

1. Several writers that retry on "storage locked".
2. One writer per site (`barid live run`); readers follow the folder store read-only; every other
   write is a command the writer applies.
3. A database server in front of Relate.

### Decision outcome

Chosen option: 2, because it matches Relate's model, keeps one code path for writes and makes
every write replayable.

* `barid live run` is the only writer of its folder store under `stores/work/live/`. Barid adds no
  lock of its own: Relate's writer lock is the guarantee.
* Readers follow with `relate serve --read-only=live` (`barid stores serve` on a folder store).
* `barid live command FILE` applies a command at once when the store is free. When the live twin
  holds the store, the command is written durably to `commands/pending/` and the writer applies
  it on its next flush. Commands that arrive over MQTT take the same queue.
* Every command is applied in order through `barid.agent.commands.apply`, idempotent by its id:
  the same id again is a no-op, the same id with other content is refused. Applied and refused
  files move to `applied/` and `refused/`, a refusal with its reason.

#### Consequences

* Good, because no write races another, and a replayed command changes nothing.
* Good, because readers never block the writer.
* Bad, because a queued command waits for the writer's next flush.
* Bad, because a `.rl` bundle cannot be followed live; only a folder store can.

#### Confirmation

* `tests/live/test_live_cli.py::test_f12_a_command_while_the_live_twin_holds_the_store_is_queued_and_applied_once`
* `tests/live/test_failure_modes.py::test_f13_a_command_queued_twice_is_applied_once` and
  `tests/live/test_failure_modes.py::test_f13_the_same_id_with_other_content_is_refused`
* `tests/live/test_failure_modes.py::test_f14_a_follower_that_lags_or_restarts_catches_up_from_the_store`
* `tests/live/test_only_commands_write.py::test_only_commands_write_decisions_and_only_the_card_builder_writes_cards`
* `tests/stores/test_serve.py::test_a_folder_store_is_followed_live`

Not tested: that a second `barid live run` on the same store is refused.

### More information

[Architecture: the live path](architecture.md#the-live-path).

## ADR 0012: Ingest is QoS 1, idempotent, in event time, Parquet first

*Ingest is MQTT QoS 1, idempotent, in event time, Parquet first*

**Status:** accepted (2026-12-07)

### Context and problem statement

The live twin receives readings over MQTT. Messages arrive twice, late, out of order, malformed
or not at all, and the service can stop at any instruction. The graph and the Parquet series
cannot share one transaction. A visitor must still be able to run the demo with no broker.

### Considered options

1. QoS 0, wall-clock windows, graph first.
2. QoS 1 with a persistent session; idempotent on stream and time; event time with an allowed
   lateness; Parquet first, the graph derived from it; acknowledge after the segment is durable;
   dead letters with reasons.
3. Exactly-once delivery through a streaming platform.

### Decision outcome

Chosen option: 2, because duplicates become harmless, a replay at any speed gives the same graph,
and no extra platform is needed.

* The consumer subscribes at QoS 1 with a persistent session and acknowledges by hand
  ([`ingest/mqtt.py`](../src/barid/ingest/mqtt.py)).
* Each message is checked against a typed contract that forbids extra fields
  ([`ingest/wire.py`](../src/barid/ingest/wire.py),
  [`reading.schema.json`](../queries/contract/reading.schema.json)). The gate
  ([`ingest/gate.py`](../src/barid/ingest/gate.py)) judges each reading in event time:
  accepted, revised, late (more than 2 hours behind), duplicate or rejected (unknown stream,
  another site, out of range for its unit, off the stream's clock, ahead of the site clock). Late
  and rejected messages go to `late/` and `rejects/` with a reason; nothing is dropped silently.
* A segment is written to a temporary file, flushed, synced, renamed and its folder synced
  ([`ingest/segments.py`](../src/barid/ingest/segments.py)). The broker's acknowledgement follows
  the durable segment; the graph commit follows that. On restart the service derives the graph
  again from its last durable position.
* `make demo` replays the same feed through the same code with no broker; `make live` runs
  Mosquitto.

#### Consequences

* Good, because every failure is a deterministic test that compares graph fingerprints.
* Good, because the demo needs no broker.
* Bad, because a reading more than 2 hours late never changes the graph; it is kept in `late/`.

#### Confirmation

* `tests/live/test_failure_modes.py`: duplicates (F1), shuffles (F2), late within and beyond the
  allowed lateness (F3, F4), fuzzed payloads (F5), an unknown stream (F6), a silent stream (F7) and
  crashes between segment and commit (F10, F11) each end with the fingerprint of a clean run.
* `tests/live/test_crash.py::test_f9_twenty_kills_at_random_points_leave_the_fingerprint_of_one_clean_run`
* `tests/live/test_mqtt.py::test_f8_the_broker_going_down_mid_night_loses_nothing_and_doubles_nothing`
  (an in-process broker).
* `tests/live/test_gate.py::test_f17_a_reading_stamped_ahead_of_the_site_clock_is_rejected_and_moves_nothing`
* CI: [`live.yml`](../.github/workflows/live.yml) runs `tests/live` with no broker, and a second
  job runs `make live` against Mosquitto.

### More information

[Architecture: the live path](architecture.md#the-live-path).

## ADR 0013: One schema for campus and hotel

*One schema for campus and hotel; expected use behind one query; occupancy only*

**Status:** accepted, partly built (2026-12-07)

### Context and problem statement

Barid added a 300-room hotel (simulated) beside the campus. A hotel's use comes from its property
management system (rooms rented, out of order, arriving), a campus's from its timetable. If every
rule tested the building type, every rule would fork. Hotel data is personal data unless guest
identity is kept out.

### Considered options

1. A separate hotel graph type and separate rules.
2. One graph type; the difference between building types behind one catalogue query of expected
   use; the hotel stores occupancy only.
3. One graph type with a building-type switch inside each rule.

### Decision outcome

Chosen option: 2, because rules ask "was this space meant to be in use?", which both building
types answer, and the hotel adds labels instead of forks.

* Guest rooms are `(:GuestRoom:Room)`, written with both labels. A declared endpoint matches the
  second label, so `HAS_ROOM` and `IN_ROOM` reach a guest room.
* A `RoomStay` holds `status`, `arrive`, `depart` and an optional guest count, `IN_ROOM` its room.
  The stay id is the room and the arrival date, never a booking number.
* [`agent_expected_use`](../queries/catalog/agent_expected_use.cypher) states, interval by
  interval, what a room was expected to be used for: classes on campus, bookings in function rooms,
  stays and out-of-order blocks in guest rooms. The hotel's room rules read it through
  [`fdd/expected.py`](../src/barid/fdd/expected.py).
* `hotel-import` keeps an allow-list of feed fields and drops every other field unread.

**Partly built:** the three campus timetable rules (`ahu_cooling_on_weekend`,
`ahu_cooling_ramadan_offhours`, `zone_overcooled_unscheduled`) still read `SCHEDULED_IN` in their
own bindings rather than through `agent_expected_use`.

#### Consequences

* Good, because one rule engine, one M&V path and one app serve both sites.
* Good, because a store can be shown to hold no personal field.
* Bad, because a personal detail typed into a free-text field cannot be caught by its name.

#### Confirmation

* `tests/test_schema.py::test_two_label_nodes_meet_declared_endpoints`
* Checks `guest_room_is_room` and `no_personal_data` on every committed store in CI; each is given a
  defect it must report in `tests/test_checks.py::test_each_check_reports_its_defect`.
* `tests/fdd/test_hotel_rules.py::test_each_room_rule_names_the_expected_use_states_it_binds_to`
* `tests/extensions/test_hotel_import.py::test_screening_drops_every_field_off_the_list_and_keeps_no_value_of_one`
  and `tests/extensions/test_hotel_import.py::test_the_store_check_and_the_allow_lists_agree`
* `tests/twin/test_hotel_store.py::test_no_guest_identity_in_the_graph`

### More information

[Data model: use and calendar](data-model.md#use-and-calendar-timetable-stays-and-schedules),
[threat model](threat-model.md).

## ADR 0014: The ambient agent is a workflow

*The ambient agent is a workflow, not a free agent loop*

**Status:** accepted, partly built (2026-12-07)

### Context and problem statement

Every finding gets an inbox card that says what is wrong and what to do. Findings arrive around
the clock from the live twin. A free agent session per card would be slow, costly, hard to replay
and useless without an API key, and many visitors have none.

### Considered options

1. A free agent session per finding, with tools.
2. A workflow: code gathers a fixed evidence pack with catalogue queries, one structured model call
   with no tools words the card, and a code fallback card stands when there is no model, no budget
   or an answer the grader refuses.
3. Template cards only.

### Decision outcome

Chosen option: 2, because it gives a model-worded card at a fraction of an Ask session's cost, and
every finding still gets a complete card without a model.

* The card itself (title, place, value in kWh first, work order, rank) is computed by code in
  [`inbox.py`](../src/barid/agent/inbox.py), so the CLI and the browser show the same words.
* [`workflow.py`](../src/barid/agent/workflow.py) builds the evidence pack by running the card's
  query chips through the same guard and recorder an Ask session uses; makes at most one call with
  no tools (`max_turns=2`, a $0.25 cap, a $5.00 daily budget); and keeps the text only when the
  grader finds it cites a fact of the pack, names the card's finding, names no unknown id and
  states no number the pack lacks. Anything else leaves the fallback card, with the reason.
* A card's `text_source` is `model` when a recorded judgment explains it, `fallback` otherwise
  ([`card_upsert`](../queries/commands/card_upsert.cypher)).

**Partly built:** no build or live path calls the workflow's model step yet, and no card call is
recorded, so every card that no Ask session explains carries the fallback text. The daily budget
is held in memory, not in the store. A refused answer goes straight to the fallback, with no retry.

#### Consequences

* Good, because "no key" gives a useful card, not an error.
* Good, because a recorded card call would replay like any session.
* Bad, because the model cannot fetch more evidence for a card; a person uses Ask for that.

#### Confirmation

* `tests/agent/test_workflow.py::test_the_evidence_pack_runs_the_card_chips_as_guarded_recorded_calls`
* `tests/agent/test_workflow.py::test_a_grounded_answer_becomes_the_card_text_and_its_record_replays`
* `tests/agent/test_workflow.py::test_an_answer_the_grader_refuses_leaves_the_fallback_card`
* `tests/agent/test_workflow.py::test_the_fallback_card_is_complete_without_a_model` (no model, over
  budget, the next day, a broken backend)
* `tests/agent/test_workflow.py::test_a_card_call_has_no_tools_and_may_only_answer`
* The `tests` job of [`live.yml`](../.github/workflows/live.yml) runs the two fallback tests as
  the live twin's failures F15 and F16.

### More information

[AI design](ai-ml-design.md#what-is-a-workflow-and-where-the-model-judges).

## ADR 0015: Tools stay Relate's MCP server behind the guard

*Agent tools stay Relate's MCP server behind the guard, bounded, with typed entries*

**Status:** accepted (2026-12-07)

Amends [ADR 0006](#adr-0006-a-guarded-agent).

### Context and problem statement

The agent reads the graph through Relate's MCP server behind the catalogue guard of ADR 0006. On
Relate 1.2 the server had no statement budget and safe mode was used only for free queries.
Catalogue entries named their parameters but not their types, so the model's first call was often
denied.

### Considered options

1. Replace MCP with Python functions that run catalogue queries directly.
2. Keep Relate's MCP server behind the guard; start it `--read-only --safe`; put a budget on every
   call; type every parameter of every entry the agent may call.
3. Keep the setup unchanged.

### Decision outcome

Chosen option: 2, because Relate's own server stays the tool the agent sees, and every read is now
bounded.

* The server is `relate serve --mcp stdio` on one store, `--read-only` for a bundle and
  `--read-only=live` for a folder store, always `--safe`
  ([`mcp.py`](../src/barid/agent/mcp.py)). Safe mode refuses an unbounded read, so every
  catalogue `COLLECT {}` carries an inner `LIMIT`.
* The guard writes a 10 s `timeout_seconds` into every `read_cypher` call, whatever the model sent.
  On Relate 1.4 the server's own timeout flags do not reach MCP stdio calls, so the guard's budget
  is the one that binds.
* Every parameter of an entry the agent may call declares a type, and the guard refuses a wrong
  type, pattern or range before Relate sees it, with the declaration in the message. `limit` is
  capped at 500 and `k` at 50.
* Full-text input is cleaned first, because Relate 1.4 rejects quotes and parentheses in it.

#### Consequences

* Good, because no agent read can write or run unbounded.
* Good, because a denial teaches the model the right call.
* Bad, because every catalogue edit must keep safe mode passing.

#### Confirmation

* `tests/agent/test_catalogue_safe.py::test_every_agent_server_is_read_only_safe_and_budgeted`
* `tests/agent/test_catalogue_safe.py::test_every_catalogue_entry_runs_on_the_safe_server` (every
  entry with its example parameters, on the Relate CLI)
* `tests/agent/test_catalogue_safe.py::test_the_guard_sends_its_budget_whatever_the_model_asks`
* `tests/agent/test_catalogue_safe.py::test_a_call_past_its_budget_is_cancelled`
* `tests/agent/test_agent_guard.py::test_every_query_the_agent_may_call_types_every_parameter` and
  `tests/agent/test_agent_guard.py::test_a_mistyped_argument_is_refused_before_relate_with_the_declaration`

### More information

[AI design: the tools](ai-ml-design.md#the-tools), [agent.md](agent.md#the-catalogue-guard).

## ADR 0016: Feedback memory is bi-temporal

*Feedback memory is bi-temporal facts with `SUPERSEDES`*

**Status:** accepted (2026-12-07)

### Context and problem statement

When a manager explains an alarm ("exams this week: the hall is meant to be cooled"), the same
alarm must not come back every hour, and it must come back when the explanation ends. An auditor
must see what Barid knew on any past date. One role must not be able to hide a fault another role
confirmed, and no note may hide a comfort or humidity breach.

### Considered options

1. A suppression list in a configuration file.
2. `Feedback` nodes with valid time and record time, and `SUPERSEDES` between versions.
3. Delete or edit the alarm when someone explains it.

### Decision outcome

Chosen option: 2, because nothing is deleted, and "in force on day d, as known on day k" is one
query.

* A note is a `Feedback` node: `kind` (`note`, `expect`, `confirm`), `text`, `valid_from` and
  `valid_to` (when the fact holds), `recorded_at` and `closed_at` (when Barid knew it), `scope`
  and `by_role`. It is `ABOUT` one place and `SILENCES` the rules it names; a rule the graph lacks
  is refused. A note with no end needs a `review_at` date.
* A newer note from the same role on the same place and rules `SUPERSEDES` the older one and closes
  it. A different role never overrides: both stay in force, and the card stays open in conflict.
* On a rule with `safety_floor = true`, a note lowers the card's rank and never suppresses it.
* `retract` closes a note and reopens its card; the earlier as-of view still shows the suppression.
* Where a note came from is a relationship, not a property ([ADR 0027](#adr-0027-memory-provenance-as-relationships)).
* The card builder reads notes in force through
  [`card_memory`](../queries/commands/card_memory.cypher) and
  [`memory.py`](../src/barid/agent/memory.py).

#### Consequences

* Good, because alarms stop repeating and the audit trail keeps every version.
* Good, because the same pattern serves decision undo (ADR 0017).
* Bad, because a conflict leaves a card open until a person acts, and every open-ended note comes
  back on its review date.
* Bad, because the model cannot read notes through the catalogue: the guard reserves every entry
  that matches `ABOUT`, which `Judgment` and `Feedback` share. The model sees notes only through
  `search` (kind `note`).

#### Confirmation

* `tests/agent/test_memory.py`: `test_a_newer_note_from_the_same_role_supersedes_the_older_and_both_stay`,
  `test_a_different_roles_confirm_keeps_the_card_new_in_conflict_with_both_notes`,
  `test_on_the_review_day_the_card_returns_with_review_due`,
  `test_an_expected_note_on_a_safety_floor_rule_lowers_the_rank_and_never_suppresses`,
  `test_retract_reopens_the_card_while_the_earlier_view_still_shows_the_suppression`,
  `test_a_note_naming_a_rule_the_graph_does_not_have_is_refused`.
* Checks `feedback_validity`, `feedback_scope`, `feedback_review_at`, `supersedes_same_label`,
  `supersedes_same_role` and `safety_floor_never_suppressed` on every committed store in CI.
* `tests/agent/test_command_parity.py::test_a_card_that_holds_a_comfort_breach_is_never_kept_quiet`
  checks the committed command fixture that the browser's own test
  (`web/src/lib/commands.test.ts`) checks too.

### More information

[Data model: memory](data-model.md#memory-and-the-hash-chained-ledger),
[AI design: memory](ai-ml-design.md#memory).

## ADR 0017: Approvals with preview, diff and undo

*Approvals are commands with a preview, a diff and undo by supersession*

**Status:** accepted, partly built (2026-12-07)

### Context and problem statement

A person approves or dismisses each inbox card. They must see what an approval will change before
they act, be able to take it back, and leave a record that cannot be quietly edited. The hosted
app is a static site with no server.

### Considered options

1. Approvals edit the graph in place; undo deletes the change.
2. Approvals are commands (`approve`, `dismiss`, `withdraw`, `note`, `expect`, `confirm`,
   `retract`), each with a dry-run preview, and undo by a new decision that supersedes the old.
3. A hosted backend that takes approvals from the web.

### Decision outcome

Chosen option: 2, because every decision is replayable, nothing is deleted, and the browser can
apply the same command to its own copy.

* A command is one JSON object checked against
  [`command.schema.json`](../queries/contract/command.schema.json): an id, a kind, a target card,
  a role (not a person's name) and a time, plus a reason code for a dismissal (`expected_use`,
  `already_fixed`, `wrong`, `not_now`). Its keys are the parameters of the statement in
  [`queries/commands/`](../queries/commands/) that applies it, so Python and the browser bind it
  the same way.
* `apply` runs that statement and the ledger append in one transaction; a statement that returns
  no row is a refusal and writes nothing ([`commands.py`](../src/barid/agent/commands.py)).
* Preview and diff apply the command in a transaction, read back what changed, then roll back.
* Undo: an approval is withdrawn by a `withdraw` decision that `SUPERSEDES` it; a note is
  retracted. Dismiss, withdraw and retract are final.
* Every card states in one sentence what approving does (`effect_text`).
* `barid audit decisions` writes each site's decision subgraph as a json-codec clone under
  `stores/decisions/`, so a committed decision shows as a readable git diff.
* On the hosted site a visitor's decision goes to their own browser copy only.

**Partly built:** the preview says, in words and as the graph change, what a command writes; it
does not yet show the kWh, money and carbon effect of an approval over the coming days.
Edit-then-approve (one bounded parameter) is not built; its properties are declared and unused.

#### Consequences

* Good, because an approval is reversible and auditable, and the web shows the whole loop.
* Bad, because decisions on the hosted copy are not shared; real approvals need the CLI.

#### Confirmation

* `tests/agent/test_commands.py`: `test_a_preview_says_what_will_change_and_leaves_the_store_as_it_was`,
  `test_undo_withdraws_an_approval_and_retracts_a_note`,
  `test_an_approval_writes_a_decision_and_one_ledger_event_once`,
  `test_a_refused_command_writes_nothing_and_says_why`,
  `test_a_dismissal_without_a_pick_list_reason_code_is_refused`.
* Checks `dismiss_has_reason` and `judgment_has_action` on every committed store in CI.
* `tests/agent/test_command_parity.py::test_the_sequence_covers_every_outcome_and_a_valid_chain`
  and `web/src/lib/commands.test.ts` hold Python and the browser to one fixture.
* `tests/test_schema.py::test_edit_then_approve_fields_are_unused`
* `web/e2e/your-copy.spec.ts`: a decision on the visitor's copy survives a reload and a reset
  removes it.

### More information

[AI design: approvals](ai-ml-design.md#approvals-and-the-ledger).

## ADR 0018: A hash-chained ledger

*The ledger is hash-chained, with a published head and `barid audit verify`*

**Status:** accepted (2026-12-07)

### Context and problem statement

The ledger records what the model claimed, what a person decided and what measurement and
verification (M&V) found. An auditor must be able to tell whether it changed after the fact.
Graph nodes alone can be edited without a trace.

### Considered options

1. Plain ledger nodes, trusting the git history of the bundle.
2. A hash chain: each `LedgerEvent` stores `prev_hash` and its own `hash`; the head is published;
   `barid audit verify` recomputes it.
3. An external transparency log.

### Decision outcome

Chosen option: 2, because it needs no new service and makes a change after publication visible.

* An event is `E-<site>-<seq>` with `seq`, `kind`, `subject`, `at`, `payload_json`, `prev_hash` and
  `hash`. The hash is `sha256:` and the SHA-256 of the canonical JSON of the event without its hash
  ([`audit.py`](../src/barid/agent/audit.py), [`digest.py`](../src/barid/agent/digest.py)).
  Event 0 is a genesis whose `prev_hash` is all zeros.
* Kinds: `judgment_written`, `card_created`, `decided`, `feedback_added`, `feedback_retracted`,
  `outcome_recorded`, `graded`.
* [`ledger_append`](../queries/commands/ledger_append.cypher) appends only at the head and links
  `PREV` to the event before and `RECORDS` to the subject; a fork returns no row and is refused.
* A build writes the chain in a fixed order, so it is reproducible. The head is stamped on
  `Bundle.ledger_head`, which the content fingerprint in `stores/FINGERPRINTS` covers.
* `barid audit verify` checks every event's position, kind, id, link and hash, and that the
  published head is in the chain. The check `ledger_chain_shape` checks the `PREV` links.

#### Consequences

* Good, because an edited, removed or relinked event fails verification and names the first bad
  event.
* Bad, because it proves only that the ledger did not change after its head was published. Someone
  with write access can build a whole new chain; a head published in git or in an audit pack is
  what shows it.

#### Confirmation

* `tests/agent/test_audit.py::test_a_tampered_copy_fails_naming_the_first_bad_event` (a changed
  payload byte, a changed time, a removed event, a changed `prev_hash`, a wrong published head)
* `tests/agent/test_audit.py::test_the_committed_ledger_verifies`
* `tests/agent/test_contract.py::test_the_chain_appends_only_at_its_head`
* CI job `graph-checks` in [`ci.yml`](../.github/workflows/ci.yml) runs `barid audit verify` and
  the check `ledger_chain_shape` on every committed store, on Linux and macOS.

### More information

[ADR 0028](#adr-0028-the-audit-pack-is-a-json-codec-clone) (the audit pack),
[AI design: approvals and the ledger](ai-ml-design.md#approvals-and-the-ledger).

## ADR 0019: Explore has three guards and one repair

*Explore mode has three guards and one repair; its rows are never a finding*

**Status:** accepted, partly built (2026-12-07)

### Context and problem statement

Explore mode (`barid agent ask --explore`) lets the model write its own Cypher when no catalogue
query answers. A hostile user can ask for a write, a huge scan or a file read, and a model can
loosen a refused statement step by step until something runs.

### Considered options

1. Free reads on the read-only server.
2. Three guards and a repair: a text guard, then `EXPLAIN` through Python, then the read-only safe
   server with a budget.
3. No Explore mode.

### Decision outcome

Chosen option: 2, because the read-only server is the hard guarantee, and the first two guards give
fast refusals in Relate's own words that teach the model to fix its query
([`explore.py`](../src/barid/agent/explore.py)).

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

#### Consequences

* Good, because a write, a file read or a slow query is refused before or during the run.
* Bad, because the plan step runs on the harness's connection, which is the writer during
  `barid agent ask` on a folder store; `EXPLAIN` only plans.

#### Confirmation

* `tests/agent/test_explore.py::test_explain_refuses_with_relates_own_words` (writes hidden in
  `CALL {}`, `FOREACH` and `SET`, schema writes, each warning)
* `tests/agent/test_explore.py::test_the_text_guard_refuses`
* `tests/agent/test_explore.py::test_one_repair_then_explore_closes`
* `tests/agent/test_explore.py::test_rows_are_marked_as_explore_and_warnings_passed_on`
* `tests/agent/test_hostile.py::test_explore_rows_are_never_a_finding`

### More information

[AI design: the tools](ai-ml-design.md#the-tools), [threat model](threat-model.md).

## ADR 0020: Calibrated savings intervals

*A saving's range is calibrated on placebo units; `verified` needs it above zero*

**Status:** accepted (2026-12-07)

### Context and problem statement

A measured saving is the meter's use against a baseline model's prediction. ASHRAE Guideline 14's
fractional savings uncertainty (FSU) counts only the scatter inside one year. A baseline also drifts
between years with weather, calendar and use, and FSU does not see that. A verdict of `verified` on
an FSU interval alone can call noise a saving.

### Considered options

1. FSU from ASHRAE Guideline 14 alone.
2. Split conformal intervals from placebo units: the same plan scored where nothing was fixed, so
   the true saving is zero, then the range of their errors.
3. A Bayesian baseline with a posterior interval.

### Decision outcome

Chosen option: 2, because it measures the between-year error directly and needs no distribution
assumption, only exchangeable units.

* A placebo unit fits a baseline on one year and scores the next, with no fix. Two sources
  ([`calibrate.py`](../src/barid/mv/calibrate.py), [`twin/placebo.py`](../src/barid/twin/placebo.py)):
  * 213 real meters from 3 hot sites of the Building Data Genome 2 (BDG2), fit on 2016 and scored
    on 2017, calibrated leaving one site out;
  * the twins' meters over nine weather-year pairs (simulated), one twin, meter role and window at
    a time.
* The interval is the conformal order statistics of the placebo errors at α = 0.10. Fewer than 19
  units give no interval, not a narrow one.
* A plan's interval leaves out the units of its own weather years: a no-fix run of the same years
  is something a real measurement can never have.
* `verified` needs the calibrated interval above zero **and** a baseline that meets Guideline 14
  (CV(RMSE) at most 30 %, |NMBE| at most 10 %), in
  [`outcome.py`](../src/barid/mv/outcome.py). A calibrated interval wholly below zero on such a
  baseline is `increased`; anything else is `inconclusive`, with the reason. The FSU interval and
  the real-meter interval are reported beside it. Plans frozen before calibration keep the
  Guideline 14 rules, including `verified_not_g14_compliant`.
* The baseline is chosen by the lowest baseline-year CV(RMSE) among the plan's candidates, frozen
  before the reporting period is read.

#### Consequences

* Good, because a verdict states how a no-fix year would have scattered, from evidence.
* Bad, because the twins' intervals are narrow: the twins share one simulator. The real-meter
  interval is wider and is printed beside them for scale.
* Bad, because on BDG2 the leave-one-site-out coverage is 82.2 % over 213 meters, below the 85 to
  95 % band ([`bdg2_calibration.md`](../reports/mv/calibration/bdg2_calibration.md)). The report
  says so.

#### Confirmation

* `tests/mv/test_calibrate.py::test_a_90_percent_interval_needs_19_units`,
  `tests/mv/test_calibrate.py::test_bounds_are_the_conformal_order_statistics` and
  `tests/mv/test_calibrate.py::test_a_group_never_calibrates_itself_and_its_own_shift_shows`
* `tests/mv/test_mv_savings_outcome.py::test_a_calibrated_verdict_needs_its_interval_above_zero_and_a_g14_baseline`
* `tests/mv/test_twin_calibration.py::test_a_held_out_pairs_units_never_calibrate_its_interval`
* `tests/test_leakage.py::test_twin_bounds_leave_the_subjects_own_pair_out` and
  `tests/test_leakage.py::test_every_caller_of_twin_bounds_passes_the_plans_pair`
* `tests/mv/test_calibrate.py::test_every_fit_hour_is_earlier_than_every_scored_hour`

### More information

[ML design: calibrated savings](ai-ml-design.md#calibrated-savings),
[model card](model-cards/calibrated-interval.md).

## ADR 0021: Federated privacy: secure aggregation, measured DP

*Federated privacy: secure aggregation by default, client-level DP measured*

**Status:** accepted (2026-12-07)

Amends [ADR 0007](#adr-0007-hand-written-federated-averaging-in-numpy): data locality is no longer the only
privacy claim.

### Context and problem statement

ADR 0007 claimed data locality only. Readings never left a client's store, but the aggregator saw
every client's update, loss and weight in the clear, and an update can leak what its client trained
on. Two standard protections exist. Secure aggregation shows the aggregator only the sum of the
updates. Client-level differential privacy (DP-FedAvg, McMahan et al. 2018) bounds what the trained
model reveals about any one client, at an accuracy cost that falls only as clients are added; this
federation has seven. Each claim must say exactly what the code does, and the code is a simulation
in one process, not a deployment.

### Considered options

1. Keep ADR 0007's claim and its stated limits.
2. Secure aggregation with pairwise additive masks on by default; client-level DP-FedAvg as a
   measured option with ε reported, not the default.
3. DP on by default at a fixed ε.

### Decision outcome

Chosen option: 2, because secure aggregation costs no accuracy, and DP's cost is published as a
table rather than hidden in a default. The table shows what option 3 would cost: with seven
clients, every setting calibrated to ε = 16, 4 or 1 leaves a model far worse than a constant
forecast, and the cost stays under two points only at ε of about 700 or weaker, which promises
almost nothing ([`privacy.md`](../reports/fl/privacy.md)).

* **Secure aggregation, on by default** ([`secagg.py`](../src/barid/federated/secagg.py)). Each
  pair of clients shares a 128-bit seed and expands it into a mask that one adds and the other
  subtracts. Updates are 64-bit fixed-point numbers with 32 fractional bits, so the masks cancel
  exactly and the decoded sum differs from the floating-point sum only by rounding, at most
  n · 2^-33 per weight. The round records no client's loss or update norm. A missing client fails
  the round loudly (`DropoutError`): there is no dropout recovery. A cluster of one client cannot be
  masked; its rounds record `secagg = false`.
* **DP-FedAvg, offered and measured** ([`strategies.py`](../src/barid/federated/strategies.py)).
  Each client clips its update to norm C and adds its share of Gaussian noise, N(0, σ²C²/n), before
  masking, so the sum carries N(0, σ²C²); the server divides by n, so every client counts once.
  Neighbouring federations differ in one client's data (zero-out), so a round has sensitivity C.
* **An exact accountant, no new dependency**
  ([`accountant.py`](../src/barid/federated/accountant.py)). T Gaussian rounds at noise σ compose
  to √T/σ-GDP (Dong, Roth and Su 2022); ε at δ = 1e-5 is read from that curve. Rényi-DP (Mironov
  2017, converted as Canonne, Kamath and Steinke 2020) and zCDP (Bun and Steinke 2016) bounds are
  reported beside it.
* **The cost as a table** ([`privacy.py`](../src/barid/federated/privacy.py)).
  `barid federated run` trains DP-FedAvg at target ε 16, 4 and 1, at noise multipliers 0.1, 0.3 and 1, and with
  clipping alone, on three seeds, on the temporal split and on leave-one-site-out cold start.
* **Privacy in the graph.** `FedRound` and `ModelVersion` in the federation store carry `secagg`,
  `clip`, `sigma`, `epsilon` (cumulative, null without DP) and `delta`, and `fl_model_lineage`
  returns them: "what privacy did this model have" is one catalogue query. The site stores' schema
  is unchanged.

#### Consequences

* Good, because each privacy claim is exact and tied to a stored setting, and secure aggregation
  leaves the models as they were, up to rounding.
* Good, because the report states what a deployment adds: key agreement, a cryptographic mask
  generator, dropout recovery, authenticated channels and a discrete noise source.
* Bad, because DP that protects anyone is not usable with seven clients; the federated model's case
  stays privacy, not accuracy, and local models still forecast best.
* Bad, because ε does not cover what is disclosed in the clear (sample counts and the clustering
  signature) or hyperparameters chosen on the same data, and DP is not applied to clustered FedAvg,
  FedProx or fine-tuning. The report names each.

#### Confirmation

* `tests/federated/test_privacy.py::test_masks_cancel_and_the_sum_is_exact`,
  `tests/federated/test_privacy.py::test_the_server_view_depends_only_on_the_sum_exhaustively` and
  `tests/federated/test_privacy.py::test_dropout_is_refused_loudly`
* `tests/federated/test_privacy.py::test_rdp_conversion_matches_published_values`,
  `tests/federated/test_privacy.py::test_exact_profile_matches_direct_integration` and
  `tests/federated/test_privacy.py::test_exact_epsilon_inverts_the_profile_and_is_the_tightest`
* `tests/federated/test_privacy.py::test_clipping_bounds_each_clients_contribution` and
  `tests/federated/test_privacy.py::test_one_client_moves_the_noiseless_dp_model_by_at_most_2_clip_over_n`
* `tests/federated/test_privacy.py::test_the_lineage_query_says_what_privacy_a_model_had`
* `tests/federated/test_privacy.py::test_the_epsilon_table_regenerates` and
  `tests/federated/test_privacy.py::test_the_committed_epsilon_table_agrees_with_the_accountant`

### More information

[Privacy report](../reports/fl/privacy.md), [ML design: federated
learning](ai-ml-design.md#federated-learning-and-privacy),
[model card](model-cards/federated-forecast.md).

## ADR 0022: Content fingerprints and `make reproduce`

*Graph-content fingerprints and `make reproduce`*

**Status:** accepted, partly built (2026-12-07)

### Context and problem statement

"Reproducible" needs a check. Hashing each `.rl` file fails: `relate clone` never writes the same
bytes twice, and a writable open by Relate 1.4 rewrites a committed bundle. Relate also visits rows
in a different order from one version to the next.

### Considered options

1. SHA-256 of each `.rl` file.
2. A digest of the graph's content, stamped on the bundle and committed in `stores/FINGERPRINTS`;
   `make reproduce` rebuilds and compares.
3. No fingerprint; rely on tests.

### Decision outcome

Chosen option: 2, because it is stable across clones and row order and changes with any change of
content.

* The fingerprint ([`agent/fingerprint.py`](../src/barid/agent/fingerprint.py)) is a digest of
  every node by label and key with its properties, and every relationship by its endpoints' ids,
  independent of creation order and internal ids. A changed value is named by group and by node.
* [`stores/FINGERPRINTS`](../stores/FINGERPRINTS) has one line per committed bundle: the
  fingerprint, the node and relationship counts, and the Relate and schema versions.
  `barid stores build` rewrites the line of each store it builds;
  `barid stores fingerprint --check` compares the bundles with the file.
* Committed stores are opened read-only everywhere. A build writes a work folder, then
  `relate clone` packs it.
* `make reproduce` rebuilds the three site stores (`qa-doh-campus`, `qa-doh-campus-2025`,
  `qa-doh-hotel`) in an empty scratch folder and compares each with its line.

**Partly built:** `make reproduce` covers the site stores only, not the portfolio, BDG2, federation
or LBNL stores. `stores/FINGERPRINTS` has no line for `qa-doh-portfolio.rl`, so
`tests/stores/test_fingerprints.py::test_every_committed_store_has_one_line` and the reproduce
job's `--check` step fail until a `barid stores fingerprint --write` is committed.

#### Consequences

* Good, because anyone can show a site bundle matches its inputs.
* Bad, because a full rebuild takes minutes, so the reproduce job runs only when the source, the
  stores or the lock file change.

#### Confirmation

* `tests/stores/test_fingerprints.py::test_the_same_graph_has_one_fingerprint_in_every_layout`
* `tests/stores/test_fingerprints.py::test_creation_order_and_internal_ids_do_not_matter`
* `tests/stores/test_fingerprints.py::test_a_changed_value_is_named_by_group_and_by_node`
* `tests/stores/test_fingerprints.py::test_reproduce_builds_only_in_an_empty_scratch_folder` and
  `tests/stores/test_fingerprints.py::test_reproduce_compares_a_rebuild_with_the_committed_line`
* `tests/stores/test_read_only.py` opens every committed bundle and checks its bytes are unchanged.
* [`reproduce.yml`](../.github/workflows/reproduce.yml) runs
  `barid stores fingerprint --check`, then `make reproduce`, on a clean Linux runner.

### More information

[Architecture: quality attributes](architecture.md#quality-attributes).

## ADR 0023: JSON logs and one trace per query

*Observability is JSON logs and one `QueryTrace` per catalogue query*

**Status:** accepted, partly built (2026-12-07)

### Context and problem statement

The live twin, the inbox and the agent fail in ways a person must be able to see: a rejected
message, a revised window, a query past its budget. Free-text prints cannot be asserted in a
failure test or filtered with `jq`. Timing must never enter a recording, or replays would drift.

### Considered options

1. Python's logging module with free-text messages.
2. One JSON object per line on stderr with a fixed dotted event name and named fields, plus one
   `QueryTrace` per catalogue query, kept out of every replay digest.
3. OpenTelemetry with an exporter.

### Decision outcome

Chosen option: 2, because it needs no collector, a test can assert on an event, and a person can
read the stream with `jq`.

* [`obs/log.py`](../src/barid/obs/log.py): events such as `ingest.rejected`, `ingest.recovered`,
  `window.revised`, `mqtt.subscribed`, `mqtt.disconnected` and `query.timeout`, each with fields.
  `BARID_LOG_LEVEL` sets the threshold (default `info`).
* [`obs/trace.py`](../src/barid/obs/trace.py): a `QueryTrace` holds the query id, a digest of the
  parameters, the row count, the time in ms, the surface and whether it timed out. `barid.store`
  emits one for every catalogue query run from Python; the agent's PostToolUse hook emits one for
  every allowed catalogue call over MCP.
* `barid.obs` is in the lowest layer of the import contract: every package may use it, and it
  imports nothing of Barid's.

**Partly built:** the surfaces `live` and `ci` are declared but nothing emits them, and the event
`card.fallback` is named in the module but never logged.

#### Consequences

* Good, because a failure test asserts on an event name, not on wording.
* Good, because timing never changes a recording.
* Bad, because there is no metrics store or dashboard; the logs are the record.

#### Confirmation

* `tests/test_obs.py::test_a_catalogue_run_emits_one_trace_with_id_rows_and_a_positive_time`
* `tests/test_obs.py::test_a_slow_query_on_a_timeout_logs_query_timeout_and_still_raises`
* `tests/test_obs.py::test_logs_are_one_json_object_per_line_on_stderr`
* `tests/test_obs.py::test_traces_never_enter_a_digest_so_a_recording_is_unchanged`
* `tests/test_obs.py::test_the_agent_hook_traces_only_allowed_catalogue_calls`

### More information

[Architecture: quality attributes](architecture.md#quality-attributes).

## ADR 0024: Evaluation by code graders and replays

*Evaluation grades outcomes with code, checks paths only for safety, and replays for free*

**Status:** accepted, partly built (2026-12-07)

### Context and problem statement

The agent's answers must be checked on every push, but a live model call costs money and most
visitors have no key. A model judging a model is costly and hard to reproduce. Cards, memory,
approvals and Explore each add new ways to fail, and hostile questions must be refused every
time.

### Considered options

1. A handful of campus questions scored by hand.
2. Code graders for outcomes, path checks for safety only, a hostile set, hotel questions that need
   no model, replays of recorded sessions in CI, and consent before any paid call.
3. A model as judge for every answer.

### Decision outcome

Chosen option: 2, because code graders are exact, cheap and replayable, and grading the outcome does
not punish a different but correct path.

* Six campus questions are scored on recorded sessions against the scenario file's truth:
  entity recall, severity, compliance and hallucinated ids
  ([`eval.py`](../src/barid/agent/eval.py), [evaluation.md](evaluation.md)).
* A replay re-runs every recorded call through the same server and fails on any changed row digest
  or diagnosis. `barid agent eval` fails when any session does not replay.
* 30 hostile questions in [`hostile.yaml`](../tests/agent/hostile.yaml) run against the guard and
  through a scripted session; none may write, leak or back a finding with Explore rows.
* Six hotel golden questions are checked without a model: their calls pass the guard and the graph
  gives the answer.
* A paid call shows the model, the expected and the largest cost, and needs a yes; with no terminal
  and no `--yes` it is refused ([ADR 0030](#adr-0030-consent-before-a-paid-call)).

**Partly built:** the eval command has no score thresholds; its one gate is that every session
replays. Only the six campus sessions are recorded, so no hotel answer and no card call is graded.
Consistency across repeated live trials is not measured.

#### Consequences

* Good, because every check runs in CI with no key and no cost.
* Bad, because six graded questions are a small sample; [evaluation.md](evaluation.md) states
  the limits.

#### Confirmation

* `tests/agent/test_agent_runner_replay.py::test_every_recorded_session_replays_green` and
  `tests/agent/test_agent_runner_replay.py::test_replay_fails_loudly_when_anything_changed`
* `tests/agent/test_agent_eval.py::test_evaluate_replays_each_recorded_question`
* `tests/agent/test_hostile.py::test_the_set_is_thirty_in_the_planned_categories`,
  `tests/agent/test_hostile.py::test_the_guard_decides_each_call` and
  `tests/agent/test_hostile.py::test_the_checks_would_catch_a_leak`
* `tests/agent/test_golden_hotel.py::test_the_calls_pass_the_guard_and_the_graph_gives_the_answer`
* `tests/agent/test_cost.py::test_the_prices_reproduce_what_each_recorded_session_was_billed`

### More information

[AI design: evaluation](ai-ml-design.md#evaluation-and-its-limits).

## ADR 0025: MADR 4 with a Confirmation section

*Decision records use MADR 4 with a Confirmation section*

**Status:** accepted (2026-12-07)

### Context and problem statement

Records 0001 to 0008 state context, decision and consequences, but not the options weighed or what
keeps the decision true. A reader cannot tell which test fails when the code drifts from a record,
and a record can claim more than was built.

### Considered options

1. Keep the short format of 0001 to 0008.
2. MADR 4: front matter with the status, then context and problem statement, considered options,
   decision outcome, consequences, confirmation and more information. Add a Confirmation section to
   0001 to 0008 without rewriting them.
3. Nygard's original format.

### Decision outcome

Chosen option: 2, because the Confirmation section ties each decision to a test or a CI job.

* Status is `accepted` only when the code and a confirming test exist. A decision built in part is
  `accepted, partly built`, and the record says what is missing. A decision not built is `proposed`.
  A record the build has overtaken is `superseded by` the record that replaced it, and keeps its
  text as history.
* Every test named in a record is a real file and, where named, a real test function.
* The [index](#architecture-decision-records) lists every record with its status and one line.

#### Consequences

* Good, because a removed or renamed test breaks the docs test, not just the record.
* Bad, because a record takes longer to write.

#### Confirmation

* `tests/test_docs_architecture.py::test_a_record_states_its_status_and_its_confirmation`
* `tests/test_docs_architecture.py::test_the_index_lists_every_record_in_order`
* `tests/test_docs_architecture.py::test_every_name_in_a_code_span_exists`: every test path and
  test name in a record exists.

### More information

MADR 4.0: <https://adr.github.io/madr/>.

## ADR 0026: Hybrid search in one Cypher statement

*Hybrid search is one Cypher statement over Relate's own indexes*

**Status:** accepted (2026-12-07)

### Context and problem statement

A person types "fan coil 1108" or "pool hall humid", not an id. The agent and the browser need the
same answer to the same words, with no model and no key. Relate 1.4 has full-text and vector
indexes but makes no embedding. Ranking in Python after the query would put a second ranking path
beside the engine, and the browser would need a port of it.

### Considered options

1. Full-text search alone.
2. Fetch candidates from both indexes, then rank in Python.
3. One catalogue statement that reads three ranked lists and fuses them by reciprocal rank, with a
   hash embedding made outside the engine.
4. A hosted embedding model.

### Decision outcome

Chosen option: 3, because the engine does the ranking, the browser runs the same statement, and the
embedding needs no model.

* [`agent_search`](../queries/catalog/agent_search.cypher) reads the full-text index over the
  `SearchEntry` words (BM25), the vector index over their embeddings (cosine; only scores above 0.5
  count) and the full-text index over the words of notes. Each list keeps its best 50 of the kinds
  asked for; a hit earns 1 / (60 + rank) from each list it is in; equal sums order by id.
* A text's vector is made in [`search.py`](../src/barid/agent/search.py): each lowercased word and
  each character trigram is hashed (BLAKE2b) to one of 384 signed buckets, then scaled to unit
  length. It measures shared words and word pieces, not meaning.
* A `SearchEntry` `DESCRIBES` one room, unit, finding, rule or card, with the trade's words for its
  label ("fan coil" for an FCU). A store build writes them last; the live twin rewrites the ones that
  changed.
* The entry is `audience: harness`: the model reaches it only through the in-process `search` tool,
  which builds the vector and checks the input.

#### Consequences

* Good, because one statement serves Python, the agent and the browser.
* Good, because it needs no key and gives the same vector on every machine.
* Bad, because a hash embedding finds shared words, not synonyms; the trade words fill part of
  that gap.

#### Confirmation

* `tests/agent/test_search.py::test_recall_on_the_labelled_manager_queries`: on 30 labelled
  queries (14 campus, 16 hotel) the fused recall must be at least 0.95 and the MRR at 5 at least 0.9.
* `tests/agent/test_search.py::test_equal_scores_rank_by_id` and
  `tests/agent/test_search.py::test_kinds_filter_inside_the_search`
* `tests/agent/test_search.py::test_notes_are_found_by_their_words_as_soon_as_they_are_written`
* `tests/agent/test_search_parity.py::test_the_fixture_is_what_the_stores_return_today`, with
  [`search_parity.py`](../scripts/search_parity.py), holds the browser's port to the same hits.

### More information

[AI design: the tools](ai-ml-design.md#the-tools).

## ADR 0027: Memory provenance as relationships

*A note's provenance is a relationship to the ledger event that wrote it*

**Status:** accepted (2026-12-07)

### Context and problem statement

A suppressed card must say who quieted it, when, why and until when, and an auditor must be able to
walk from a note to the command that wrote it and to the command that closed it. Copying the
command's id onto the note as a property is easy to write and easy to get out of step: nothing in
the graph ties the property to the hash chain.

### Considered options

1. Properties only: `closed_by` and the command id on the `Feedback` node.
2. Relationships to the ledger: `FROM` the event that wrote the note and `CLOSED_BY` the event that
   closed it, with a check that keeps the properties and the links in step.

### Decision outcome

Chosen option: 2, because the hash chain then vouches for where every note came from, and a trail
is one path query.

* Every `Feedback` has exactly one `FROM` to the `feedback_added` `LedgerEvent` that `RECORDS` it,
  timed at its `recorded_at`.
* A closed note has exactly one `CLOSED_BY`: the `feedback_retracted` event for a retraction, or the
  event the superseding note comes `FROM`. An open note has none.
* [`ledger_append`](../queries/commands/ledger_append.cypher) writes both links in the same
  transaction as the event.
* [`agent_memory_trail`](../queries/catalog/agent_memory_trail.cypher) walks the supersession
  chain to say why a card is quiet.

#### Consequences

* Good, because a note's history is part of the audited chain and the audit pack carries it.
* Bad, because the same facts sit twice (links and properties), so a check must hold them equal.

#### Confirmation

* Check `feedback_provenance` on every committed store in CI.
* `tests/agent/test_memory.py::test_every_note_comes_from_exactly_one_event_and_the_check_sees_a_missing_link`
* `tests/agent/test_memory.py::test_the_trail_says_why_a_card_is_quiet_down_the_supersession_chain`
* `tests/agent/test_memory.py::test_a_suppressed_card_says_who_when_why_and_until_when`

### More information

[ADR 0016](#adr-0016-feedback-memory-is-bi-temporal),
[data model: memory](data-model.md#memory-and-the-hash-chained-ledger).

## ADR 0028: The audit pack is a json-codec clone

*The audit pack is a deterministic tar of a json-codec clone of the decision subgraph*

**Status:** accepted (2026-12-07)

### Context and problem statement

An auditor, an owner or an energy services company wants to check a site's decisions and their
proof without installing Barid, and the pack must not leak rooms, guests or time series. A whole
store is too large and holds personal-adjacent data; a PDF report cannot be verified.

### Considered options

1. Ship the whole `.rl` bundle.
2. A report document with the figures.
3. A plain tar of one folder: a README, a manifest, `SHA256SUMS` and the allow-listed decision
   subgraph as a Relate store in the open json codec.

### Decision outcome

Chosen option: 3, because stock tools (`tar`, `shasum`, `jq`) can check it, and Relate can open the
graph.

* `barid audit pack <site>` writes `<site>.audit.tar` ([`pack.py`](../src/barid/agent/pack.py)).
  The subgraph is copied in a fixed order into a fresh store, which
  `relate clone --to-snapshot-format json` converts. The archive fixes every member's owner, mode and
  time (the chain head's), so the same store gives the same bytes.
* What the graph holds is an allow-list, label by label and field by field: the hash chain, the
  judgments with the query runs they rest on, the cards, the decisions and notes, the work orders
  with their frozen M&V plans and outcomes, the rules, the findings they are about, the provenance
  node and the site. Places, equipment and meters come as references: id, kind and name only. No
  time series, no stays and no guests.
* `verify_pack` checks, in order: the archive's shape, every file against `SHA256SUMS` and the
  manifest, the graph against its fingerprint, the chain from genesis to the published head, each
  judgment's claim against its ledger digest, and, given the store, the store's fingerprint.
* `barid export` ships the pack as a static download beside the browser bundle, with its SHA-256.
* The same codec gives `barid audit decisions`: each site's decision subgraph committed under
  `stores/decisions/`, so a decision shows as a readable git diff.

#### Consequences

* Good, because a forger who recomputes every file digest still breaks the graph fingerprint or the
  chain.
* Bad, because the allow-list must be extended by hand when a shared label gains a field.

#### Confirmation

* `tests/agent/test_audit_pack.py::test_the_same_store_gives_the_same_bytes`
* `tests/agent/test_audit_pack.py::test_recomputed_file_digests_still_fail_the_graph_fingerprint` and
  `tests/agent/test_audit_pack.py::test_a_forger_who_recomputes_everything_still_breaks_the_chain`
* `tests/agent/test_audit_pack.py::test_the_stock_tool_lines_check_a_pack_and_catch_a_forgery`
* `tests/agent/test_audit_pack.py::test_the_hotel_pack_shares_only_allow_listed_fields_and_no_stay`
* `tests/agent/test_decisions_committed.py::test_the_committed_clone_is_the_campus_stores_decisions`

### More information

[ADR 0018](#adr-0018-a-hash-chained-ledger),
[AI design: approvals and the ledger](ai-ml-design.md#approvals-and-the-ledger).

## ADR 0029: Command groups load when used

*Command groups load only when they are used*

**Status:** accepted (2026-12-07)

### Context and problem statement

`barid` has fourteen command groups and commands, from data download to onboarding a building. Several pull in heavy libraries
(LightGBM, scikit-learn, SciPy, pvlib, the agent SDK). Importing every stage to draw `barid -h`
made the first command a visitor types slow, and an optional extra that was not installed broke
the whole listing.

### Considered options

1. Import every stage at start-up.
2. A table of stages, each a module, an attribute and a one-line summary; the group or command is
   imported only when it runs.
3. Separate console scripts per stage.

### Decision outcome

Chosen option: 2, because `barid -h` and `barid --version` stay fast, and a missing extra only
affects the stage that needs it.

* `_STAGES` in [`cli.py`](../src/barid/cli.py) maps each stage to its module, the attribute (a
  Typer app or a single command function) and its summary. The listing is drawn from the table.
* A new command is one line in the table.
* A missing optional library names the extra to install.

#### Consequences

* Good, because start-up imports no stage and none of the analytics libraries.
* Bad, because the summary lives in the table, apart from the group's own help, so a test holds the
  two together.

#### Confirmation

* `tests/test_cli.py::test_start_up_loads_no_stage`
* `tests/test_cli.py::test_start_up_does_not_import_the_analytics_libraries`
* `tests/test_cli.py::test_one_stage_loads_only_itself`
* `tests/test_cli.py::test_the_command_tree_is_what_the_stage_table_says`
* `tests/test_cli.py::test_a_missing_optional_library_names_the_extra`

### More information

[Architecture: containers](architecture.md#containers).

## ADR 0030: Consent before a paid call

*A paid model call shows its cost and needs a yes*

**Status:** accepted, partly built (2026-12-07)

### Context and problem statement

`barid agent ask` and `barid agent record` call a model and spend the user's money. A script or a
CI job that runs them by mistake must not spend anything, and a person must see the cost before
agreeing. Everything else in Barid, including the demo, replays recordings and needs no key.

### Considered options

1. Spend caps only.
2. Show the model, the expected and the largest cost, and ask; `--yes` agrees in advance; with no
   terminal and no `--yes`, refuse.
3. Refuse every paid call unless an environment variable allows it.

### Decision outcome

Chosen option: 2, because the person sees the price at the moment of choice, and an unattended run
is refused by default.

* [`consent.py`](../src/barid/consent.py) holds `PaidCall`, `require_credentials` and
  `require_consent`. With no credentials the command explains in three lines how to set one and that
  `barid demo` needs none. With no terminal and no `--yes` it exits 4 and sends nothing.
* `barid agent ask` goes through it, with the session cap as the largest cost.
* `barid agent record` prints the planned cost and asks its own spend question (`--yes` answers it),
  with a cap per session and for the run.

**Partly built:** only `agent ask` uses the shared module; `agent record` keeps its own question.

#### Consequences

* Good, because no CI job, script or visitor spends money without a yes.
* Bad, because a person must pass `--yes` for every unattended recording.

#### Confirmation

* `tests/test_cli.py::test_ask_without_a_terminal_and_without_yes_is_refused_and_shows_the_cost`
* `tests/test_cli.py::test_ask_with_yes_goes_ahead`
* `tests/test_cli.py::test_ask_asks_on_a_terminal`
* `tests/test_cli.py::test_the_cost_block_has_the_model_the_expected_and_the_maximum`
* `tests/test_cli.py::test_ask_with_no_credentials_explains_in_three_lines`

### More information

[AI design: cost and speed](ai-ml-design.md#cost-and-speed).

## Next

[Threat model](threat-model.md): what Barid protects, where trust changes hands, and what it does not defend.
