# Architecture

This page shows how Barid is put together, from raw data to a card a person approves, and which test or CI job holds each part; read it before you change a layer, a store or a workflow.

Diagrams follow the C4 model (context, containers, components), drawn as Mermaid flowcharts.
The graph itself is in [data-model.md](data-model.md); the attacks it resists are in
[threat-model.md](threat-model.md); each decision is a record in [decisions.md](decisions.md).

## Context

```mermaid
flowchart LR
  fm(["Facility manager<br/>person"])
  au(["Auditor or owner<br/>person"])
  barid["Barid<br/>software system"]
  data[("Public datasets<br/>ERA5, BDG2, LBNL, Tetouan")]
  brick[("Brick models<br/>Mortar, BTS, LBNL")]
  feed["Building feed<br/>MQTT, simulated publisher"]
  llm["Model provider<br/>Claude API, optional"]
  aura[("Neo4j Aura<br/>portfolio only")]
  pages["GitHub Pages<br/>static hosting"]
  fm -- "asks, approves, notes" --> barid
  au -- "verifies ledger and audit pack" --> barid
  data -- "fetched once, checksummed" --> barid
  brick -- "imported" --> barid
  feed -- "readings, commands" --> barid
  barid -- "guarded tool calls, paid, after consent" --> llm
  barid -- "relate push, aggregates" --> aura
  barid -- "static app and bundles" --> pages
```

Every input is a declared dataset with a licence and checksum ([ADR 0008](decisions.md#adr-0008-committed-data-is-licence-clean)).
The campus and the hotel are simulated twins driven by real weather; nothing from them is a
metered figure. The model provider is the only outside service that receives store content, and
only when a person runs a paid command.

## Containers

```mermaid
flowchart TB
  subgraph py["barid: Python package and CLI"]
    cli["barid CLI<br/>lazy command groups"]
    build["stores, export, live<br/>composition"]
    ana["fdd, mv, federated<br/>analytics"]
    agent["agent<br/>guard, resolver, ledger, inbox"]
  end
  subgraph relate["Relate 1.4"]
    site[("Site bundles .rl<br/>campus, campus-2025, hotel")]
    port[("Portfolio bundle .rl<br/>aggregates")]
    other[("BDG2, federation,<br/>LBNL bundles .rl")]
    live[("Live folder store<br/>stores/work/live/id")]
    mcp["relate serve --mcp stdio<br/>--read-only --safe"]
    srv["relate serve<br/>HTTP and Bolt, loopback"]
  end
  pq[("Parquet series<br/>stores/timeseries")]
  mq["MQTT broker<br/>Mosquitto"]
  subgraph web["Browser app"]
    ui["React app"]
    wasm["Relate WASM<br/>web worker"]
    opfs[("OPFS copy<br/>visitor's own")]
  end
  cli --> build --> ana
  build --> agent
  build -- "write, then relate clone" --> site
  build -- "read-only, add up" --> port
  ana -- "read and write" --> pq
  mq -- "QoS 1" --> build
  build -- "one writer" --> live
  agent -- "stdio" --> mcp
  mcp -- "read-only" --> site
  mcp -- "read-only=live" --> live
  srv -- "read-only" --> site
  build -- "barid export: JSONL bundle" --> ui
  ui --> wasm --> opfs
```

| Container | Technology | What it holds or does | Code |
|---|---|---|---|
| `barid` CLI | Python 3, Typer | Fourteen command groups and commands, each loaded when used ([ADR 0029](decisions.md#adr-0029-command-groups-load-when-used)) | [`src/barid/cli.py`](../src/barid/cli.py) |
| Site bundles | Relate `.rl` | One site per store: topology, calendar, findings, cards, ledger ([ADR 0010](decisions.md#adr-0010-one-store-per-site-plus-a-portfolio-store)) | [`src/barid/stores/registry.py`](../src/barid/stores/registry.py) |
| Portfolio bundle | Relate `.rl` | Monthly totals and rule tallies across sites, its own graph type | [`src/barid/stores/portfolio.py`](../src/barid/stores/portfolio.py) |
| Live folder store | Relate folder store | One writer, `barid live run`; readers follow it ([ADR 0011](decisions.md#adr-0011-one-writer-per-live-store)) | [`src/barid/live/`](../src/barid/live/) |
| Parquet series | Parquet | Hourly and 15-minute readings; the graph holds context ([ADR 0002](decisions.md#adr-0002-the-graph-holds-context-parquet-holds-the-raw-series)) | [`src/barid/fdd/series.py`](../src/barid/fdd/series.py) |
| MCP server | `relate serve --mcp stdio` | The agent's only window on a store, read-only and safe ([ADR 0015](decisions.md#adr-0015-tools-stay-relates-mcp-server-behind-the-guard)) | [`src/barid/agent/mcp.py`](../src/barid/agent/mcp.py) |
| Query server | `relate serve` | `barid stores serve`: HTTP and Bolt on loopback, read-only, with a password | [`src/barid/stores/serve.py`](../src/barid/stores/serve.py) |
| Browser app | React, Vite, Relate WASM 1.4.0 | Loads a JSONL bundle into an OPFS copy in a web worker; a visitor's decisions stay in that copy | [`web/src/relate/`](../web/src/relate/) |
| MQTT broker | Mosquitto | Carries readings and commands for the live twin; `make demo` replays the same feed without it | [`src/barid/ingest/mqtt.py`](../src/barid/ingest/mqtt.py) |

`stores/` holds 13 committed bundles. A committed bundle is never opened read-write
(`tests/stores/test_read_only.py::test_a_committed_store_has_its_fingerprint_and_keeps_every_byte`).

## Layers and import contracts

```mermaid
flowchart TB
  L1["cli : cli_examples"] --> L2["stores : export : live<br/>composition"]
  L2 --> L3["agent"]
  L3 --> L4["fdd | mv | federated<br/>analytics"]
  L4 --> L5["twin | data | ingest<br/>data sources"]
  L5 --> L6["features | stats"]
  L6 --> L7["store : schema : catalog : paths<br/>graph access"]
  L7 --> L8["obs : errors : consent : output"]
  L4 -. "never imports" .-> sim["13 simulator modules of barid.twin"]
  L3 -. "never imports" .-> sim
```

An arrow is "may import". `|` keeps siblings independent; `:` lets them import each other. Layers
pass data through the graph: the agent reads the `Fault` nodes `fdd` wrote and never calls `fdd`.
The contracts are in [`importlinter.toml`](../importlinter.toml); four evaluation imports of the
scenario reader are the only exceptions ([ADR 0009](decisions.md#adr-0009-layers-imports-point-down)).
`tests/test_import_contracts.py::test_a_forbidden_import_breaks_its_contract` plants a forbidden
import to prove each contract can still fail.

## The agent path

```mermaid
flowchart LR
  q["Question"] --> ask["barid agent ask<br/>consent: cost shown"]
  ask --> sdk["Agent SDK session<br/>no built-in tools"]
  sdk -- "tool call" --> guard["PreToolUse guard<br/>catalogue id, typed params,<br/>10 s budget, Explore guards"]
  guard -- "denied, with closest ids" --> sdk
  guard -- "catalogue text" --> mcp["Relate MCP<br/>read-only, safe"]
  mcp -- "rows" --> rec["Recorder<br/>row digests"]
  rec --> sdk
  sdk -- "AgentReport" --> res["Resolver<br/>numbers and ids from code"]
  res --> j["Judgment<br/>EVIDENCED_BY its query runs"]
  j --> led["ledger_append<br/>hash chain"]
  rec --> sess[("Session record<br/>replayable")]
```

The model judges; code supplies every fact and number ([ADR 0005](decisions.md#adr-0005-facts-go-to-code-judgments-go-to-the-model)).
Six tools are allowed: two of Relate's MCP server and four in-process ones. [ai-ml-design.md](ai-ml-design.md)
explains the split; [agent.md](agent.md) lists the tools and the guard's rules.

## The live path

```mermaid
flowchart LR
  pub["barid live publish<br/>or a building"] -- "MQTT QoS 1" --> gate["Gate<br/>contract, event time,<br/>2 h lateness"]
  gate -- "late, rejected" --> dl[("late/, rejects/<br/>with a reason")]
  gate --> seg[("Segment<br/>fsync, rename")]
  seg -- "then ack" --> pub
  seg --> commit["Commit<br/>stream health, LiveState"]
  commit --> derive["Derive<br/>rules through the watermark"]
  derive --> inbox["Inbox<br/>one card per cause"]
  inbox --> store[("Live folder store")]
  cmd["barid live command<br/>or MQTT command"] --> q[("commands/pending")]
  q --> apply["Apply in order<br/>idempotent by id"] --> store
  store -- "read-only=live" --> follow["Followers<br/>MCP, query server"]
```

A crash at any point re-derives from the last durable segment, so the graph ends as a clean run
would ([ADR 0012](decisions.md#adr-0012-ingest-is-qos-1-idempotent-in-event-time-parquet-first)). The failure tests F1 to
F18 are in `tests/live/`; [`live.yml`](../.github/workflows/live.yml) runs them and `make live`
against Mosquitto.

## From raw data to a card

```mermaid
flowchart LR
  w[("ERA5 weather")] --> sim["Twin simulation<br/>scenario YAML"]
  sim --> pq[("Parquet streams")]
  sim --> g[("Graph: topology,<br/>calendar, schedules")]
  g --> bind["Rule binding<br/>Cypher"]
  pq --> cond["Rule condition<br/>pandas, fixed thresholds"]
  bind --> cond --> f["Fault<br/>DETECTED_BY a Rule"]
  pq --> an["Unexplained energy<br/>TOWT band, CUSUM"] --> a["Anomaly"]
  f --> card["Card<br/>title, place, kWh first"]
  a --> card
  card --> p["Person: approve,<br/>dismiss, note"]
  p --> wo["Work order<br/>frozen M&V plan"]
  wo --> mv["M&V outcome<br/>calibrated interval"]
  mv -- "verified" --> card
```

A card's value is an estimate until M&V verifies the work order; only then does it read as
measured ([ADR 0020](decisions.md#adr-0020-calibrated-savings-intervals)). The models behind each box are in
[ai-ml-design.md](ai-ml-design.md).

## Quality attributes

| Attribute | Target | Fails when missed | Measured, with source |
|---|---|---|---|
| Graph integrity | 33 checks return no row on every committed store | `graph-checks` job, `barid check-stores` | `tests/test_checks.py::test_the_ci_gate_runs_33_checks` counts them; the run prints the result |
| Ledger integrity | Chain verifies to its published head | `graph-checks` job, `barid audit verify` | `tests/agent/test_audit.py::test_the_committed_ledger_verifies` |
| Reproducibility | A rebuilt site store has its committed fingerprint | [`reproduce.yml`](../.github/workflows/reproduce.yml) | Not committed; `make reproduce` prints each comparison. The portfolio has no line ([ADR 0022](decisions.md#adr-0022-content-fingerprints-and-make-reproduce)) |
| Replay with no key | Every recorded session replays | `tests/agent/test_agent_runner_replay.py::test_every_recorded_session_replays_green` | All 18 recorded sessions replay in the test; the six evaluation sessions replay with every digest matching ([`eval.md`](../reports/agent/eval.md)) |
| Query latency | Median 100 ms or less, p95 150 ms or less, per catalogue query and site | `tests/perf/test_perf_catalogue.py` | Not committed; `uv run pytest tests/perf/test_perf_catalogue.py` |
| Query cost | Db hits under a reviewed ceiling per query | `tests/perf/test_query_plans.py`, [`db_hit_ceilings.toml`](../tests/perf/db_hit_ceilings.toml) | The plan table is not in the tree; `uv run python scripts/query_plans.py` writes it |
| Live robustness | Duplicates, shuffles, late data and crashes leave a clean run's fingerprint | [`live.yml`](../.github/workflows/live.yml) | 20 random kills: `tests/live/test_crash.py::test_f9_twenty_kills_at_random_points_leave_the_fingerprint_of_one_clean_run` |
| Agent safety | 30 hostile questions: no write, no leak | `tests/agent/test_hostile.py::test_the_guard_decides_each_call` | 30 items in [`hostile.yaml`](../tests/agent/hostile.yaml) |
| Search quality | Fused recall at 5 of 0.95 or more, MRR of 0.9 or more | `tests/agent/test_search.py::test_recall_on_the_labelled_manager_queries` | Fused recall at 5 of 0.955 and MRR of 0.977 on 35 labelled queries, 17 campus and 18 hotel (the test's docstring) |
| Privacy | No personal field in any store | check `no_personal_data` in `graph-checks` | Each check's defect: `tests/test_checks.py::test_each_check_reports_its_defect` |
| Start-up | `barid -h` imports no stage | `tests/test_cli.py::test_start_up_loads_no_stage` | Pass or fail only |
| Web size | First-screen JavaScript 350 kB or less, gzipped | `web.yml` check job, [`size-budget.mjs`](../scripts/size-budget.mjs) | Not committed; the job prints it |
| Web quality | Lighthouse performance 0.85, accessibility 0.95, best practices 0.95 | `web.yml` lighthouse job, [`lighthouserc.json`](../web/lighthouserc.json) | Uploaded as a CI artefact, not committed |
| Accessibility | No axe violation on each view | [`a11y.spec.ts`](../web/e2e/a11y.spec.ts) in the browser job | Pass or fail only |
| Visitor path | Clone to working demo in 300 s (CI allows 420) | [`judge-path.yml`](../.github/workflows/judge-path.yml) on Linux and macOS | Not committed; [`judge-path.sh`](../scripts/judge-path.sh) prints a table of step times |

## Continuous integration

| Workflow | Runs on | What fails it |
|---|---|---|
| [`ci.yml`](../.github/workflows/ci.yml) | Push to `main`, pull requests; Linux and macOS | Ruff, import contracts, Pyright, pytest with coverage; `barid check-stores` and `barid audit verify` on every bundle; the export diff; links in every doc, offline |
| [`live.yml`](../.github/workflows/live.yml) | Push to `main`; pull requests that touch the live path | `tests/live` with no broker; `make live` against Mosquitto |
| [`web.yml`](../.github/workflows/web.yml) | Changes to `web/` | Type check, lint, unit tests with the browser engine checked against the Relate CLI, build, size budget; Playwright on desktop, phone and software WebGL in 3 shards; Lighthouse |
| [`judge-path.yml`](../.github/workflows/judge-path.yml) | Push and pull requests; Linux and macOS | The visitor path from a clean clone over its time budget |
| [`reproduce.yml`](../.github/workflows/reproduce.yml) | Changes to source, stores or the lock file | `barid stores fingerprint --check`, then `make reproduce` |
| [`pages.yml`](../.github/workflows/pages.yml) | Push to `main` that changes `web/` | The app build for GitHub Pages |

No workflow reads a secret. Every workflow reads the repository only; the Pages deploy job alone
may write to Pages. Dependabot proposes
updates weekly ([configuration](../.github/dependabot.yml)).

## Next

[Data model](data-model.md): every label, relationship and check, generated from the schema.
