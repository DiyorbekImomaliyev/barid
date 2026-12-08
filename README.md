# Barid

**Find wasted cooling in Gulf buildings, explain it through a [Relate](https://github.com/relatedb/relate) graph, and measure the saving.**

A graph twin of building cooling for Gulf climates: a guarded AI agent reads the graph to find
where cooling is wasted, proposes a fix, and measured savings grade its judgment.

*Barid* (بارد) is Arabic for *cold*.

![The Barid explorer: the simulated Doha campus, its open faults and its verified saving, each a Cypher query run by Relate in the browser](docs/assets/explorer-overview.webp)

## Use case

In Qatar, air conditioning takes 60 to 70 % of the electricity of most buildings in summer
(Kahramaa, quoted in [The Peninsula, 2026](https://www.thepeninsulaqatar.com/article/26/07/2026/qatar-makes-significant-progress-in-water-power-conservation-goals)).
Much of the waste hides in the gap between how a building is run and how it is used: a
classroom held at 21 °C on a day with no classes, an air handler that runs through the
Friday-Saturday weekend, a schedule nobody switched to Ramadan hours, an energy transfer
station returning chilled water too cold to the district plant. Each of these is invisible in
a meter reading on its own and obvious once the reading is placed among the things around it.

Barid is for the facility or energy manager of a district-cooled campus in Doha, and for the
district cooling operator who supplies it. It answers three questions:

1. **Where is cooling wasted?** Deterministic fault rules bind to equipment through the graph
   and judge the building's time series.
2. **What should we fix first, and why?** A guarded agent explains the faults through the
   graph and proposes interventions, citing every query it ran.
3. **Did the fix work?** Measurement and verification (M&V) to ASHRAE Guideline 14 records a
   verified saving, and that Outcome grades the judgment that recommended the fix.

The relationships that matter:

* **Supply:** district plant → energy transfer station (ETS) → air handler (AHU) → VAV box
  → zone, or ETS → fan-coil unit (FCU) → zone; each zone has its rooms. A fault at the ETS
  reaches every zone downstream.
* **Use:** course → room (the teaching timetable), and calendar events → site (terms,
  Ramadan, Eid, holidays, the summer work ban). These say whether anyone should be there.
* **Behaviour:** meter → daily load profile, a 24-hour shape that vector search compares.
* **Diagnosis:** fault → rule, fault → equipment, fault → symptomatic zones.
* **The judgment ledger:** judgment → evidence (query runs) → intervention → M&V outcome.

## How it uses Relate

- **Mode:** single file and directory. Every store is built as a directory store and shipped
  as a compacted single-file `.rl` bundle; the browser explorer loads an export of a bundle
  into Relate's WebAssembly build.
- **Why this mode:**
  - **Directory stores for work.** Builds, fault detection and M&V write into a directory
    store under `stores/work/<id>/`. A directory store allows one writer and, beside it, a
    read-only MCP server that follows the writer's commits (`relate serve --read-only=live`),
    so the agent can read a store while Barid's harness records judgments in it.
  - **Single-file bundles for distribution and judging.** `relate clone` compacts each
    working store into one `.rl` file in `stores/`. A building's twin is one portable file
    that a judge opens with `relate --load`, which reads it into memory and leaves the file
    untouched and unlocked.
  - **WebAssembly in the browser.** The WASM build cannot open a `.rl` file, so
    `barid export` writes a small typed JSONL bundle that the explorer loads through Cypher.
    The explorer keeps it in the browser's private file system (OPFS) and reopens it
    read-only, or holds it in memory when OPFS is unavailable.
  - **One store per building.** Relate holds one graph per store and has no cross-store
    query, so the store boundary is the privacy boundary: nothing in one building's store can
    be joined with another's. The federated-learning clients each have their own store, and
    the federation store holds only provenance (clients, rounds, model lineage), never
    readings or weights.
- **What the graph models:** the Brick-aligned topology of a campus (plant, ETS, AHU, FCU, VAV,
  zone, room) with its points and meters; the teaching timetable, operating schedules and the
  Gulf calendar; one 24-hour load profile per meter per day as a vector; the fault rules and
  every fault they found, linked to equipment and symptomatic zones; and the judgment ledger:
  the agent's judgments, the query runs behind them, interventions and their M&V outcomes.
  Raw time series stay out of the graph, in Parquet beside each store
  ([ADR 0002](docs/decisions.md#adr-0002-the-graph-holds-context-parquet-holds-the-raw-series)).

The campus bundle `stores/qa-doh-campus.rl` holds 4,459 nodes and 5,917 relationships: 4
buildings, 7 AHUs, 6 FCUs, 26 VAV boxes, 32 zones, 82 rooms, 110 points, 10 meters, 234
courses, 28 calendar events, 3,655 daily load profiles, 149 faults, and the ledger of six
recorded agent sessions: 21 judgments backed by 40 query runs.

### Relate features Barid relies on

| Relate feature | Where |
|---|---|
| Single-file `.rl` stores and `relate clone` | [`stores/`](stores/), [`barid.store.clone`](src/barid/store.py) |
| Directory stores, one writer, a live read-only follower | [`barid.stores.registry`](src/barid/stores/registry.py), [`barid.agent.mcp`](src/barid/agent/mcp.py) |
| Read-only MCP server (`relate serve --mcp stdio --read-only`) | the agent's only window on the graph ([ADR 0006](docs/decisions.md#adr-0006-a-guarded-agent)) |
| Graph type: keys, property types, `VECTOR<FLOAT32>(24)`, relationship endpoints | [`graph_type.cypher`](src/barid/schema/graph_type.cypher) |
| Quantified path patterns | [`fdd_blast_radius`](queries/catalog/fdd_blast_radius.cypher), [`fdd_fault_search`](queries/catalog/fdd_fault_search.cypher) |
| Vector index with filter properties and `SEARCH` | [`agent_similar_days`](queries/catalog/agent_similar_days.cypher), [`fl_similar_clients`](queries/catalog/fl_similar_clients.cypher) |
| Full-text index and `SEARCH` | [`fdd_fault_search`](queries/catalog/fdd_fault_search.cypher) |
| `COLLECT`, `COUNT` and `EXISTS` subqueries | across [`queries/`](queries/) |
| Zoned datetimes (`Asia/Qatar`) | fault timestamps in the campus store, written by [`barid.fdd`](src/barid/fdd/) |
| Extensions (`relate run`) | [`extensions/brick-import`](extensions/brick-import/) loads a Brick model into a store |
| WebAssembly build (`@relate/relate-wasm`) | [`web/`](web/) |
| Python binding (`relate-db`) | every builder, through [`barid.store`](src/barid/store.py) |

### 3 queries to try

Each runs on the committed campus bundle with the `relate` CLI and needs nothing else.

**1. Blast radius: which zones does a fault at an energy transfer station reach?** A quantified
path pattern walks one to three supply hops of any type from the ETS, so it follows the air
side (AHU, then VAV box) and the water side (fan-coil unit) in one statement.

```bash
relate --load stores/qa-doh-campus.rl -c "
MATCH (f:Fault)-[:ON]->(ets:ETS {id: 'ETS-ADM'})
MATCH p = (ets) (()-[:CHW_SUPPLIES|FEEDS|SERVES]->()){1,3} (z:Zone)
RETURN f.rule_id AS fault, z.id AS zone, length(p) AS hops,
       [n IN nodes(p) | n.id] AS route
ORDER BY zone"
```

```
+-------------------+-------------+------+--------------------------------------------------------+
| fault             | zone        | hops | route                                                  |
+-------------------+-------------+------+--------------------------------------------------------+
| "ets_low_delta_t" | "ADM-L0-Z1" | 3    | ["ETS-ADM", "ADM-AHU-1", "ADM-L0-Z1-VAV", "ADM-L0-Z1"] |
| "ets_low_delta_t" | "ADM-L0-Z2" | 3    | ["ETS-ADM", "ADM-AHU-1", "ADM-L0-Z2-VAV", "ADM-L0-Z2"] |
| "ets_low_delta_t" | "ADM-L0-Z3" | 2    | ["ETS-ADM", "ADM-L0-Z3-FCU", "ADM-L0-Z3"]              |
| "ets_low_delta_t" | "ADM-L1-Z1" | 2    | ["ETS-ADM", "ADM-L1-Z1-FCU", "ADM-L1-Z1"]              |
| "ets_low_delta_t" | "ADM-L1-Z2" | 3    | ["ETS-ADM", "ADM-AHU-1", "ADM-L1-Z2-VAV", "ADM-L1-Z2"] |
| "ets_low_delta_t" | "ADM-L1-Z3" | 2    | ["ETS-ADM", "ADM-L1-Z3-FCU", "ADM-L1-Z3"]              |
+-------------------+-------------+------+--------------------------------------------------------+
```

**2. Days like this one: vector search over daily load shapes.** Each `DayProfile` stores the
day's 24 hourly chilled-water values as a share of the day's total. Starting from a Ramadan
Monday in the Lecture Hall, the nearest shapes in the same building are all Ramadan days, from
both years, although their energy differs by a factor of two. Nothing in the query mentions
Ramadan; the compressed teaching day is in the shape.

```bash
relate --load stores/qa-doh-campus.rl -c "
MATCH (q:DayProfile {id: 'LH-M-CHW:2025-03-10'})
MATCH (d:DayProfile)
SEARCH d IN (VECTOR INDEX day_profile_shape FOR q.shape
             WHERE d.building = 'QA-DOH-LH' LIMIT 6) SCORE AS score
RETURN d.id AS day, d.day_type AS day_type, round(d.kwh) AS kwh_th,
       round(score, 4) AS similarity
ORDER BY similarity DESC"
```

```
+-----------------------+-----------+--------+------------+
| day                   | day_type  | kwh_th | similarity |
+-----------------------+-----------+--------+------------+
| "LH-M-CHW:2025-03-10" | "ramadan" | 800.0  | 1.0        |
| "LH-M-CHW:2024-03-27" | "ramadan" | 1008.0 | 0.9992     |
| "LH-M-CHW:2024-03-21" | "ramadan" | 1304.0 | 0.9986     |
| "LH-M-CHW:2024-03-26" | "ramadan" | 1232.0 | 0.9986     |
| "LH-M-CHW:2025-03-19" | "ramadan" | 1377.0 | 0.9985     |
| "LH-M-CHW:2025-03-20" | "ramadan" | 1571.0 | 0.9984     |
+-----------------------+-----------+--------+------------+
```

**3. The ledger: from the agent's judgments to a verified outcome.** The recorded flagship
session made two judgments about intervention I1, which put the unscheduled classrooms of
two Lecture Hall zones into standby. The harness wrote each judgment into the graph with the
catalogue queries that evidence it. M&V verified I1's saving on the building's chilled-water
meter and wrote the Outcome, with its verdict, interval and `simulated` flag.

```bash
relate --load stores/qa-doh-campus.rl -c "
MATCH (j:Judgment)-[:ABOUT]->(i:Intervention {id: 'I1'})-[:VERIFIED_BY]->(o:Outcome)
RETURN j.session AS session, j.model AS model,
       COLLECT { MATCH (j)-[:EVIDENCED_BY]->(q:QueryRun)
                 RETURN DISTINCT q.query_id ORDER BY q.query_id } AS evidence,
       i.id AS intervention, o.verdict AS verdict,
       round(o.saved_kwh) AS saved_kwh_th,
       [round(o.ci_low), round(o.ci_high)] AS interval_90,
       o.simulated AS simulated
ORDER BY session"
```

```
+------------+-------------------+---------------------------------------------------------------+--------------+------------+--------------+----------------------+-----------+
| session    | model             | evidence                                                      | intervention | verdict    | saved_kwh_th | interval_90          | simulated |
+------------+-------------------+---------------------------------------------------------------+--------------+------------+--------------+----------------------+-----------+
| "flagship" | "claude-opus-5-5" | ["agent_faults", "mv_outcomes"]                               | "I1"         | "verified" | 146843.0     | [130796.0, 162889.0] | true      |
| "flagship" | "claude-opus-5-5" | ["agent_fault_detail", "agent_zone_occupancy", "mv_outcomes"] | "I1"         | "verified" | 146843.0     | [130796.0, 162889.0] | true      |
+------------+-------------------+---------------------------------------------------------------+--------------+------------+--------------+----------------------+-----------+
```

The Outcome also carries the baseline's Guideline 14 statistics, the saving restated as plant
electricity, CO2 and an illustrative cost, and the sources of every conversion factor
([`mv_outcomes`](queries/catalog/mv_outcomes.cypher) lists them all).

Running inside a coding agent such as Claude Code? Relate then switches to agent mode, which
caps results at 100 rows; add `--no-agent-mode`.

## Setup and run

**Prerequisites:** macOS or Linux (x86-64 or arm64), `git`, `curl`, OpenSSH (`ssh-keygen`
verifies the Relate release signature) and [uv](https://docs.astral.sh/uv/), which installs
Python 3.12 if needed. On macOS, LightGBM (the `ml` extra) needs OpenMP: `brew install libomp`.
The explorer also needs Node.js 22 or newer. Nothing below needs an
API key, an account or a server, except asking the agent a new question.

```bash
git clone https://github.com/DiyorbekImomaliyev/barid.git
cd barid
make relate                          # Relate 1.4.0 CLI to ~/.local/bin, signature and checksum verified
export PATH="$HOME/.local/bin:$PATH" DO_NOT_TRACK=1
uv sync --all-extras                 # Python environment with every extra
```

**First result**, straight from the committed bundle:

```bash
relate --load stores/qa-doh-campus.rl -c "
MATCH (p:CoolingPlant)-[:SUPPLIES_ETS]->(e:ETS)-[:SERVES_BUILDING]->(b:Building)
RETURN p.id AS plant, e.id AS ets, b.id AS building, b.name AS name
ORDER BY building"
```

```
+---------+-----------+--------------+----------------------------+
| plant   | ets       | building     | name                       |
+---------+-----------+--------------+----------------------------+
| "DCP-1" | "ETS-ADM" | "QA-DOH-ADM" | "Administration"           |
| "DCP-1" | "ETS-ENG" | "QA-DOH-ENG" | "Engineering Laboratories" |
| "DCP-1" | "ETS-LH"  | "QA-DOH-LH"  | "Lecture Hall"             |
| "DCP-1" | "ETS-LIB" | "QA-DOH-LIB" | "Library"                  |
+---------+-----------+--------------+----------------------------+
```

**Then:**

```bash
uv run barid check-stores            # every graph invariant in queries/checks/ on every bundle
uv run barid demo                    # replay the flagship agent session, offline
make web                             # re-export the campus bundle, build the explorer
(cd web && npm run preview)          # open http://localhost:4173
```

The explorer runs Relate's WebAssembly build in a web worker. Every number and graph in it is
a Cypher query against the exported campus graph. Ask Barid replays the recorded agent
answers, runs any of their catalogue queries again on your copy, and searches the graph, all
read-only and with no model in the browser.

![The explorer's faults and judgments view: the faults the rules found, the agent's judgments on each, and the supply path from the plant to the faulted zone](docs/assets/explorer-faults.webp)

`barid demo` replays a recorded agent session against the committed campus bundle: every
query the agent ran is run again through Relate's MCP server and must return the same rows,
and the diagnosis is rebuilt from those rows. No model is called. `DO_NOT_TRACK=1` turns off
the Relate CLI's anonymous usage metrics; `make relate` also runs `relate telemetry off`.

To ask the agent a new question, log in to Claude Code (`claude auth login`) or set
`ANTHROPIC_API_KEY`, then:

```bash
uv run barid agent ask "Where is the campus wasting the most cooling energy?"
```

Rebuilding everything from the public datasets is described in
[docs/reproducing.md](docs/reproducing.md).

## Where the data lives

| Path | What it is |
|---|---|
| [`stores/qa-doh-campus.rl`](stores/) | The simulated Doha campus: topology, timetable, calendar, load profiles, faults, the ledger |
| `stores/bdg2-<client>.rl` (seven) | One store per federated-learning client, built from Building Data Genome 2 |
| `stores/federation.rl` | Federation provenance: clients, rounds, model versions and lineage (no data, no weights) |
| `stores/lbnl-ahu.rl` | The LBNL single-duct AHU, its points and the fault cases the rules found |
| `stores/timeseries/qa-doh-campus/` | The campus's hourly streams and ERA5 weather drivers, in Parquet |
| `web/public/data/` | The JSONL bundles the browser explorer loads |
| `src/barid/agent/sessions/` | Recorded agent sessions that `barid demo` and the tests replay |
| `reports/` | Every evaluation result, as JSON, Markdown and SVG |
| `data/raw/` | Downloaded datasets (`make data`; not committed) |

[stores/README.md](stores/README.md) describes each bundle, its source, licence and size;
[docs/data.md](docs/data.md) has the full citations.

## Architecture

```mermaid
flowchart LR
  subgraph build["Build (directory stores)"]
    direction TB
    data["Public datasets<br/>make data, checksums"] --> builders["Store builders<br/>twin, BDG2, LBNL"]
    scenario["Campus scenario<br/>and ERA5 weather"] --> builders
    builders --> work[("stores/work/id")]
    builders --> series[("Parquet streams")]
    series --> fdd["Fault rules"]
    work --> fdd --> work
    series --> mv["M&V, Guideline 14"]
    work --> mv --> work
  end
  work -- "relate clone" --> rl[("stores/id.rl")]
  rl -- "barid export, JSONL" --> web["Explorer<br/>Relate WASM"]
  rl -- "read-only MCP server" --> agent["Guarded agent<br/>Claude Agent SDK"]
  agent -- "Diagnosis" --> harness["Harness writes<br/>the ledger"]
  harness --> work
```

Each stage is a `barid` subcommand (`barid --help`). The query catalogue in
[`queries/`](queries/) holds every Cypher statement Barid runs: 28 catalogue queries for the
agent, the explorer and the harness, 16 fault-rule bindings, and 8 store checks that CI runs
on every bundle. [docs/architecture.md](docs/architecture.md) walks through the components and
data flow.

## The diagnostic agent

The agent is a Claude model driven through the Claude Agent SDK, locked down so that its
judgment is the only thing it adds ([docs/agent.md](docs/agent.md)):

* **Guarded.** Its only tools are Relate's `read_cypher` and `get_schema`, from a read-only
  MCP server, and two Barid tools: the catalogue listing and a deterministic saving
  estimator. Built-in tools, user settings and other MCP servers are switched off.
* **Catalogue-only.** A pre-tool hook lets a `read_cypher` call through only when it names a
  catalogue entry with exactly that entry's parameters, then runs the catalogue's own text.
  A denial names the closest allowed entries.
* **Facts to code, judgments to the model.** The model cannot state a severity or a saving:
  its structured answer has no field for either. Severity comes from the rule-derived Fault
  nodes, estimates from the estimator and measured savings from M&V's Outcome, all copied in
  by the harness ([ADR 0005](docs/decisions.md#adr-0005-facts-go-to-code-judgments-go-to-the-model)).
* **A judgment ledger.** After a session the harness, never the agent, writes each finding
  into the graph as a Judgment linked to the entities it is about, the query runs that
  evidence it and the intervention it recommends. Once a person approves the intervention
  and M&V verifies it, `barid agent grade` copies the Outcome's verdict onto the judgment.
* **Deterministic replay.** Every session is recorded with a digest of each query's rows.
  Replay re-runs every call against the store and fails if any digest, or the rebuilt
  diagnosis, differs. The recorded sessions replay in the test suite.

## Results

Every figure below is produced by a command and committed under [`reports/`](reports/).

| What | Result | Report |
|---|---|---|
| Fault rules on labelled LBNL AHU data (simulated) | 0 false alarms on 303 fault-free operating days; outdoor-air damper stuck found on every day (precision and recall 1.00), stuck cooling valve at precision 1.00 and recall 0.81 | [lbnl_eval.md](reports/fdd/lbnl_eval.md) |
| Fault rules on the campus twin's planted faults (simulated) | 5 of 5 planted faults detected | [campus_scenarios.md](reports/fdd/campus_scenarios.md) |
| M&V of intervention I1 (simulated) | `verified`: 42,049 kWh of plant electricity saved (164,310 kWh_th of cooling on the air unit's meter, calibrated 90 % interval 161,554 to 175,113) against a true saving of 167,386 kWh_th, which lies inside the interval | [campus_I1.md](reports/mv/campus_I1.md) |
| M&V of the hotel's pool-hall fix I3 (simulated) | `verified` on the air unit's own meter: 10,786 kWh of plant electricity saved (42,145 kWh_th of cooling, calibrated 90 % interval 34,873 to 92,798) against a true saving of 41,097 kWh_th, which lies inside the interval; the hotel's building meter alone is `inconclusive` | [hotel_I3.md](reports/mv/hotel_I3.md) |
| TOWT baselines on real BDG2 chilled-water meters | 116 of 495 meters (23.4 %) meet Guideline 14 in-sample, 91 (18.4 %) on the following year | [bdg2_baseline_quality.md](reports/mv/bdg2_baseline_quality.md) |
| Federated forecasting on seven BDG2 clients | Local LightGBM is best (38.3 % CV(RMSE)); FedAvg (53.8 %) loses to pooling (49.8 % pooled MLP); for a client with no history, FedAvg (58.1 %) is on a par with the pooled models (58.6 % and 59.3 %) without centralising a reading | [results.md](reports/fl/results.md) |
| The agent on six recorded questions about the planted faults (simulated) | All six sessions replay with every digest matching. Every statement that reached the store was a catalogue entry, every finding is backed by a query run, and no cited id is invented. It names 85 % of the core entities, at 49 % precision under a strict count | [eval.md](reports/agent/eval.md) |
| Brick models mapped onto the graph type | 45 of 45 Mortar, 3 of 3 BTS and 1 of 1 LBNL models import under the enforced graph type | [brick_coverage.md](reports/twin/brick_coverage.md) |

[docs/evaluation.md](docs/evaluation.md) gives the protocols and the full tables.

## Limits

* **The campus is simulated.** QA-DOH Campus is fictional. Its loads come from Barid's own
  hourly model driven by real Doha ERA5 weather, and its faults are planted. Its savings, CO2
  and money figures demonstrate the method; they are not a measured Doha result.
* **Gulf effects are shown, not validated.** The metered data (BDG2) comes from US sites, so
  the Ramadan, Eid and weekend effects appear only on the simulated campus.
* **Federated learning has no privacy guarantees beyond data locality.** There is no
  differential privacy and no secure aggregation: model updates travel in the clear and can
  leak information about training data. Local LightGBM beats every federated model; what
  federation buys is that readings never leave a client, and a newcomer with no history gets
  a forecast on a par with pooling.
* **The narrow savings ranges are calibrated on the twin.** Each verdict's interval is
  calibrated on the twin's own no-fix units, and the true saving lies inside it. Calibrated on
  93 real chilled-water meters instead, the same savings are far less certain: 43,601 to
  320,847 kWh_th for I1, and a range that includes zero for the hotel's I3
  ([campus_I1.md](reports/mv/campus_I1.md), [hotel_I3.md](reports/mv/hotel_I3.md)). The
  humidity covariate was added after the dry-bulb baselines overstated the I1 saving.
* **Some faults are invisible in a Gulf summer.** On LBNL's data, a supply-air sensor bias and
  a leaking valve are found on 1 % of summer days, because both need a closed cooling coil.
* **The agent trusts the rules.** The flagship session ranks the Lecture Hall's December
  zone alarms first. The campus fault report attributes most December zone alarms to mild
  winter days rather than to a planted fault, and the agent takes them at face value
  ([campus_scenarios.md](reports/fdd/campus_scenarios.md),
  [eval.md](reports/agent/eval.md)).
* **No judgment in the committed ledger is graded yet.** Intervention I1 was approved
  before the agent sessions were recorded; the sessions cite it but did not recommend it, so
  `barid agent grade` has no judgment to grade. The grading path is covered by the test
  suite, not by the shipped data.
* **Search is exact and linear.** Relate's vector and full-text indexes scan every entry. That
  is fast at one building's scale, and one more reason for one store per building.

## Documentation

* [Architecture](docs/architecture.md): components, data flow, store modes, the agent loop
* [Data model](docs/data-model.md): labels, relationship types, the Brick mapping
* [Data](docs/data.md): dataset citations, licences, and a data card for every committed store
* [Evaluation](docs/evaluation.md): fault detection, M&V, federated learning, the agent
* [Gulf context](docs/data.md): Ramadan, the weekend, the work ban, district cooling
* [The agent](docs/agent.md): guard, catalogue, ledger, replay and recording
* [Reproducing](docs/reproducing.md): datasets, stores, reports and pinned versions
* [Architecture decision records](docs/decisions.md)

## How this was built

* The project was started during the contest window; the git history begins on 21 November
  2026.
* Development used Claude Code (Anthropic) as an AI coding assistant.
* The diagnostic agent calls Claude (Anthropic) through the Claude Agent SDK. Recorded
  sessions replay without it.
* Third-party data, ideas and rules are credited in [NOTICE](NOTICE) and
  [docs/data.md](docs/data.md). Barid builds on two ideas from Michael Hunger's
  [relate-ideas](https://github.com/jexp/relate-ideas) list (CC BY 4.0): *Buildings are
  Graphs* and *The Judgment Ledger*. The fault rules follow the public-domain NIST APAR rule
  set.
* Four Relate issues found while building were filed upstream, each with a minimal
  reproduction: [#1368](https://github.com/relatedb/relate/issues/1368) (Markdown codec body
  property), [#1369](https://github.com/relatedb/relate/issues/1369) (push with declared
  relationship ends), [#1370](https://github.com/relatedb/relate/issues/1370) (a quantified
  path planned from its unbound end) and [#1371](https://github.com/relatedb/relate/issues/1371)
  (a read-only `CALL {}` subquery reported as a write).

## Licence

Code: Apache-2.0 ([LICENSE](LICENSE)). The committed stores and reports derive from CC BY 4.0
datasets or from data Barid authored; attributions are in [NOTICE](NOTICE). To cite Barid, see
[CITATION.cff](CITATION.cff).
