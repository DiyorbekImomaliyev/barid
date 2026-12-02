# Architecture

Barid is a Python package (`barid`), a catalogue of Cypher queries, a set of Relate stores
built from them, and a browser explorer. Every stage is a subcommand of the `barid` CLI.

## Components

| Component | Code | What it does |
|---|---|---|
| Store helpers | [`barid.store`](../src/barid/store.py) | Open stores, run transactions, batched `MERGE` writers, `relate clone` |
| Schema | [`barid.schema`](../src/barid/schema/) | Labels and relationship types, the graph type, indexes, schema version |
| Query catalogue | [`barid.catalog`](../src/barid/catalog.py), [`queries/`](../queries/) | Every Cypher statement Barid runs, each a `.cypher` file with front matter (id, title, description, parameters, returned columns) |
| Datasets | [`barid.data`](../src/barid/data/) | Dataset manifests with licences and checksums; `barid data fetch` and `verify` |
| Calendar and climate | [`barid.features`](../src/barid/features/) | The Qatar calendar (weekend, Ramadan, Eid, public holidays, the summer work ban), psychrometrics |
| Twin | [`barid.twin`](../src/barid/twin/) | The Brick mapper, the simulated Doha campus (scenario, timetable, hourly simulation from ERA5), Brick coverage |
| Store registry | [`barid.stores`](../src/barid/stores/) | Which stores exist, their builders, post-build hooks, licences, and packaging |
| Fault detection | [`barid.fdd`](../src/barid/fdd/) | Rule runner (graph binding plus series condition), fault writer, LBNL and campus evaluations |
| M&V | [`barid.mv`](../src/barid/mv/) | TOWT baselines, ASHRAE Guideline 14 statistics, savings and their uncertainty, the Outcome contract, impact factors |
| Federated learning | [`barid.federated`](../src/barid/federated/) | BDG2 client stores, the numpy MLP, FedAvg and its variants, LightGBM references, the federation store |
| Agent | [`barid.agent`](../src/barid/agent/) | The guarded Claude Agent SDK session, the catalogue guard, the saving estimator, the ledger, recording, replay and evaluation |
| Browser export | [`barid.export`](../src/barid/export/) | A bounded, typed JSONL bundle of a store for the explorer |
| Explorer | [`web/`](../web/) | Vite, React and TypeScript on `@relate/relate-wasm` |
| Brick import extension | [`extensions/brick-import/`](../extensions/brick-import/) | A Relate extension that loads a mapped Brick model into any store |

## Data flow

```mermaid
flowchart TB
  subgraph sources["Inputs"]
    era5["ERA5 via Open-Meteo<br/>(D005)"]
    scen["Campus scenario<br/>doha_campus.yaml"]
    bdg2["BDG2 v1.0, Zenodo<br/>(D001)"]
    lbnl["LBNL FDD sets<br/>(D004)"]
    brick["Brick models<br/>(Mortar, BTS, LBNL)"]
  end

  subgraph campus["barid stores build qa-doh-campus"]
    sim["twin: simulate<br/>hourly streams"] --> pq[("Parquet streams")]
    sim --> gb["twin: build graph<br/>topology, timetable, calendar, DayProfiles"]
    gb --> w[("stores/work/qa-doh-campus")]
    w --> i1["hook: write intervention I1"] --> fdd["hook: fault rules"] --> mv["hook: M&V of I1"] --> led["hook: agent ledger<br/>from replayed sessions"]
    pq --> fdd
    pq --> mv
  end

  era5 --> sim
  scen --> sim
  led --> clone["relate clone"] --> rl[("stores/qa-doh-campus.rl")]

  bdg2 --> fl["barid federated run"] --> clients[("stores/bdg2-*.rl")]
  fl --> fed[("stores/federation.rl")]
  lbnl --> lb["barid fdd evaluate<br/>and the lbnl-ahu store"] --> lrl[("stores/lbnl-ahu.rl")]
  brick --> cov["barid fdd brick-coverage"]

  rl --> exp["barid export"] --> jsonl[("web/public/data")]
  jsonl --> web["Explorer, Relate WASM"]
  rl --> agent["barid agent ask / replay"]

  sim --> rep[("reports/")]
  fdd --> rep
  mv --> rep
  fl --> rep
  lb --> rep
  cov --> rep
```

Every report under `reports/` is written by one of these commands; [reproducing.md](reproducing.md)
lists which.

## Stores and modes

Barid uses each of Relate's store forms for what it is good at
([ADR 0003](adr/0003-store-layout.md)):

| Stage | Form | Opened by | Rules |
|---|---|---|---|
| Build | Directory store, `stores/work/<id>/` | `barid stores build`, through the `relate-db` Python binding | One writer. Rebuilt from empty on every build. Not committed. |
| Agent on a working store | The same directory store | `relate serve --mcp stdio --read-only=live` | The MCP server follows the writer's commits, so the harness can record the ledger while the agent reads. |
| Distribution | Single file, `stores/<id>.rl`, compacted by `relate clone` | `relate --load`, `relate.connect(path, read_only=True)`, `relate serve --read-only` | Committed. Opening one reads it into memory and never writes or locks the file. |
| Browser | JSONL export, `web/public/data/<id>/` | Relate WASM in a web worker | Loaded through Cypher `UNWIND` into an OPFS store, then reopened `readOnly`. Without OPFS (a private window, or another tab holding the store), an in-memory store guarded against writes. |

One store holds one building or one client's buildings
([ADR 0001](adr/0001-one-store-per-building.md)). The federation store holds only
provenance.

## The query catalogue

[`queries/`](../queries/) holds every Cypher statement Barid runs: 52 entries.

* **`catalog/`** (28): reads for the agent (`agent_*`, `fdd_*`, `mv_*`), the federation store
  (`fl_*`), the explorer and the harness. Entries marked `audience: harness` feed Barid's own
  code (severity lookups, entity checks, estimator inputs) and are not offered to the agent.
* **`rules/`** (16): the binding half of each fault rule. The condition half is in
  `barid.fdd`.
* **`checks/`** (8): graph invariants that return violations. `barid check-stores` and CI run
  them on every committed bundle.

`barid catalog` lists them. The bundle carries the catalogue entries that Relate's `EXPLAIN`
classifies as pure reads, and Ask Barid's "Show your work" runs a recorded call's entry again
on the visitor's copy.

## Fault detection

A rule binds through the graph, then judges the series:

1. The rule's Cypher (`queries/rules/<id>.cypher`) returns each piece of equipment with the
   `stream_id`s of the points it needs and the context the condition reads, such as its
   operating schedule, the site's calendar events and the timetable of the rooms it serves.
2. The runner reads those streams from Parquet and applies the rule's condition in pandas,
   with thresholds fixed in the code (from NIST APAR where a rule comes from it).
3. A condition becomes a fault only when it persists (APAR's persistence delay). Persistent
   runs are episodes, and episodes of one rule on one unit that recur within a set gap form
   one case. Each case is written as a `Fault` linked to its `Rule` (`DETECTED_BY`), the
   equipment or zone (`ON`) and the zones that show the symptom (`SYMPTOM_IN`), with a
   severity computed from the size of the violation and how long it lasted.

The Gulf calendar enters through the graph: `Event` nodes for Ramadan, Eid and the work ban,
and the `OperatingSchedule` each unit follows. A weekend or Ramadan rule asks the graph which
day type a date is and what hours the unit should keep.

## M&V

`barid mv verify --intervention I1` fits candidate baselines on the year before the
intervention and records the one with the lowest baseline CV(RMSE): the published LBNL
time-of-week-and-temperature (TOWT) model, a calendar-aware TOWT that fits one model per
operating mode, and the calendar-aware model with outdoor humidity as a covariate. The
saving's interval follows ASHRAE Guideline 14's fractional savings uncertainty with an
autocorrelation correction. The result is written to the graph as an `Outcome` with a
verdict (`verified`, `verified_not_g14_compliant`, `inconclusive` or `increased`), and the
saving is restated as plant electricity, CO2 and an illustrative cost using factors whose
sources are stored on the Outcome.

## The agent loop

```mermaid
sequenceDiagram
  participant P as Person
  participant H as Barid harness
  participant M as Claude (Agent SDK)
  participant G as Catalogue guard
  participant R as Relate MCP server (read-only)
  P->>H: barid agent ask "question"
  H->>M: system prompt, question, 4 tools
  loop until the model answers
    M->>G: read_cypher(catalogue id, parameters)
    G-->>M: denied, with the closest entries
    G->>R: the catalogue's own text
    R-->>H: columns and rows (digested for the record)
    H-->>M: columns and rows
    M->>H: estimate_saving(fault id)
    H-->>M: deterministic estimate
  end
  M->>H: AgentReport (claims, cited ids, cited query runs)
  H->>H: resolve: severity, estimates, outcomes, missing ids from code
  H->>P: Diagnosis
  H->>H: session record (and ledger, on a working store)
```

The guard either denies a call (with the reason and the closest allowed entries) or rewrites
it to the catalogue text. After the session the harness writes each finding into the ledger
of a working store. A person approves an intervention (`barid agent approve`); M&V verifies
it; `barid agent grade` copies the verdict onto the judgment. [agent.md](agent.md) has the
details.

## Continuous integration

[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) runs on every push to `main` and on
pull requests:

* Ruff (lint and format), Pyright, and the pytest suite, with the Relate CLI installed by
  `scripts/install-relate.sh` (signature and checksum verified). The suite includes the replay
  of every recorded agent session against the committed campus bundle.
* `barid check-stores` on every committed bundle.

[`.github/workflows/pages.yml`](../.github/workflows/pages.yml) builds the explorer for GitHub
Pages.
