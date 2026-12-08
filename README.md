<div align="center">

# Barid

**Find wasted cooling in Gulf buildings, explain it through a Relate graph, and measure the saving.**

A graph twin of building cooling, built on [Relate](https://github.com/relatedb/relate).
Barid finds where cooling is wasted, shows *why* by walking the building's graph from the
district plant to the empty room, lets a person decide, and measures whether the fix saved
anything. Every figure on every screen is a Cypher query you can run again.

![Relate 1.4](https://img.shields.io/badge/Relate-1.4-2f6fe4)
![Cypher 25](https://img.shields.io/badge/Cypher-25-2f6fe4)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776ab)
![TypeScript](https://img.shields.io/badge/TypeScript-React-3178c6)
![Licence Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-1fb68a)

[Use case](#use-case) · [How it uses Relate](#how-it-uses-relate) · [Setup and run](#setup-and-run) · [Where the data lives](#where-the-data-lives) · [System design](#system-design) · [Results](#results)

</div>

*Barid* (بارد) is Arabic for *cold*.

## Use case

In Qatar, air conditioning takes 60 to 70 % of the electricity of most buildings in summer
(Kahramaa, quoted in [The Peninsula, 2026](https://www.thepeninsulaqatar.com/article/26/07/2026/qatar-makes-significant-progress-in-water-power-conservation-goals)).
Much of the waste hides in the gap between how a building is run and how it is used: a
classroom held at 21 °C on a day with no classes, an air handler running through the
Friday-Saturday weekend, a schedule nobody switched to Ramadan hours, hotel rooms cooled
while nobody has checked in. Each is invisible in one meter reading and obvious once the
reading sits among the things around it: the plant that feeds it, the timetable that says
who should be there, the days that looked the same.

That context is a graph, so Barid keeps it in one. It closes a loop that meters alone cannot:

| Step | What Barid does | Where you see it |
|---|---|---|
| **Find** | 25 fault rules, each a Cypher statement bound to equipment through the graph | Today, Tonight |
| **Explain** | Walks from the plant through the energy transfer station and air unit to the rooms, and shows the query | Review, Explore |
| **Ask** | A read-only agent answers in the building's words; every step it took replays against the store | Ask Barid |
| **Decide** | Approve, dismiss or leave a note; each is a command written to a hash-chained ledger | Review, Audit |
| **Measure** | ASHRAE Guideline 14 measurement on the unit's own meter, with a placebo-calibrated range | Savings |
| **Learn** | The measured outcome grades the judgment that recommended the fix | Audit |

**Who it is for:** the facility or energy manager of a district-cooled campus, the chief
engineer of a hotel, and the district cooling operator who supplies them. It runs on two
simulated sites driven by real Doha weather, a four-building campus on a district cooling plant
and a 300-room hotel tower, with a portfolio over both.

### The relationships that matter

- **Supply:** district plant → energy transfer station (ETS) → air handler (AHU) → VAV box →
  zone, or ETS → fan-coil unit (FCU) → zone; each zone has its rooms. A fault at the ETS reaches
  every zone downstream, and a hotel riser reaches every room on it.
- **Use:** course → room (the teaching timetable), guest stay → room (the hotel), and calendar
  events → site (terms, Ramadan, Eid, holidays, the summer work ban). These say whether anyone
  should be there.
- **Behaviour:** meter → daily load profile, a 24-hour shape that vector search compares.
- **Diagnosis:** finding → rule, finding → equipment, finding → the zones and rooms it shows in;
  card → the findings it groups by cause.
- **The judgment ledger:** judgment → evidence (query runs) → intervention → measured outcome,
  and every decision, note and grade as a hash-chained ledger event.

### What it looks like

Every screen reads the visitor's own copy of the graph, in the browser, through Relate's
WebAssembly build. Click a title to open its screenshot.

<details>
<summary><b>Today</b>: what needs a person this morning, ranked by severity</summary>
<br>
<img src="docs/screenshots/01-today.png" alt="Today on the campus: three cards that need a person, each with its place, how long it has run, a rough estimate and a note that keeps it quiet until its review date" width="100%">
</details>

<details>
<summary><b>Review</b>: the path from the plant to the rooms, and the query behind it</summary>
<br>
<img src="docs/screenshots/02-review.png" alt="Review of a Lecture Hall card: the supply path drawn in the building from the cooling plant through the station and air unit to five room groups, with the steps listed beside it" width="100%">
</details>

<details>
<summary><b>Explore</b>: the campus in 3D, with a day of its readings</summary>
<br>
<img src="docs/screenshots/03-explore-3d.png" alt="Explore: the Administration building in 3D with its zones coloured by fault, the details dock and the day's cooling and calendar lanes underneath" width="100%">
</details>

<details>
<summary><b>Connections</b>: what one air unit affects, walked in the graph</summary>
<br>
<img src="docs/screenshots/04-connections.png" alt="Connections: the cooling plant, the Lecture Hall station, air unit 2, its room groups and rooms laid out as columns, with what the unit affects counted in the side panel" width="100%">
</details>

<details>
<summary><b>Ask Barid</b>: a recorded answer, one step run again on your copy</summary>
<br>
<img src="docs/screenshots/05-ask-barid.png" alt="Ask Barid: a recorded answer's fifteen steps, one expanded with its catalogue query, parameters and rows, and the line Matches the recording" width="100%">
</details>

<details>
<summary><b>Savings</b>: measured on the meter, with its range</summary>
<br>
<img src="docs/screenshots/06-savings.png" alt="Savings: the classroom standby fix verified on the air unit's meter, with the electricity saved, its range and the daily chart before and after" width="100%">
</details>

<details>
<summary><b>Audit</b>: every decision in a chain anyone can verify</summary>
<br>
<img src="docs/screenshots/07-audit.png" alt="Audit: approvals and notes listed newest first, and the ledger check passing on all events, with the audit pack to download" width="100%">
</details>

<details>
<summary><b>Charts</b>: the day a fault ran, against the calendar</summary>
<br>
<img src="docs/screenshots/12-charts.png" alt="Charts: an air unit's electricity by hour across a week, with its on and off schedule and the room temperature below" width="100%">
</details>

<details>
<summary><b>Tonight</b>: the hotel's rooms at the hour shown</summary>
<br>
<img src="docs/screenshots/08-tonight.png" alt="Tonight on the hotel: every room of the tower as a grid by floor at the hour shown, the tower in 3D beside it, and the cards that need the chief engineer" width="100%">
</details>

<details>
<summary><b>Hotel tower</b>: 300 rooms in 3D, the humid floors lit</summary>
<br>
<img src="docs/screenshots/09-hotel-tower.png" alt="Explore on the hotel: the 27-floor tower in 3D with the floors that hold findings lit, and the findings listed in the details dock" width="100%">
</details>

<details>
<summary><b>Portfolio</b>: both sites side by side</summary>
<br>
<img src="docs/screenshots/10-portfolio.png" alt="Portfolio: the campus and the hotel side by side with their yearly energy, measured fixes and open cards, and the rules that waste the most across both" width="100%">
</details>

<details>
<summary><b>Live</b>: readings arrive, cards follow</summary>
<br>
<img src="docs/screenshots/11-live.png" alt="Live twin: a recorded live run, its watermark and counters, and the cards it raised as the readings arrived" width="100%">
</details>

## How it uses Relate

Relate is the only database. Every number Barid shows, every rule it runs and every answer its
agent gives is a statement in one catalogue, run by Relate in Python, through Relate's MCP
server, or in the browser.

- **Mode:** single file, directory and in memory. Each site ships as one `.rl` file; it is
  built and kept live in a directory store; the browser and `relate --load` hold it in memory.
- **Why this mode:**
  - **Single-file stores for sharing and judging.** Each site is one portable `.rl` file,
    compacted with `relate clone`. A judge opens it with `relate --load`, which reads it into
    memory and never writes to it or locks it.
  - **Directory stores for work, one writer at a time.** Builds, fault detection, measurement,
    the live twin and the agent's harness write into directory stores under `stores/work/`. A
    read-only MCP server follows the writer's commits (`relate serve --read-only=live`), so the
    agent reads a store while the harness records its judgments in it.
  - **In memory in the browser, with the visitor's own copy.** Relate's WebAssembly build
    cannot open a `.rl` file, so `barid export` writes a typed JSONL bundle. The app loads it,
    keeps a private copy in the browser's file system (OPFS), and writes the visitor's
    approvals and notes to that copy with the same Cypher the Python commands run.
  - **One store per site, plus a portfolio.** Relate has no cross-store query, so the store
    boundary is the privacy boundary: nothing in one site can be joined with another. Only the
    portfolio's aggregates are pushed to Neo4j Aura, and the demo never depends on it.
  - **The schema is enforced.** A Brick-aligned graph type holds keys, property types, a
    24-float vector and relationship endpoints; 33 checks hold what a graph type cannot.
- **What the graph models:** the Brick-aligned topology of each site (plant, ETS, AHU, FCU, VAV,
  zone, room) with its points and meters; the teaching timetable, guest stays, operating
  schedules and the Gulf calendar; one 24-hour load profile per meter per day as a vector; the
  fault rules and every finding they raised, linked to equipment, zones and rooms; the cards a
  person decides, with their notes and decisions; and the judgment ledger: the agent's
  judgments, the query runs behind them, interventions and their measured outcomes, in one
  hash chain. Raw hourly series stay out of the graph, in Parquet beside each store
  ([ADR 0002](docs/decisions.md#adr-0002-the-graph-holds-context-parquet-holds-the-raw-series)).

The campus store holds 14,271 nodes and 15,898 relationships and the hotel 23,232 and 27,795
([`stores/FINGERPRINTS`](stores/FINGERPRINTS)); [stores/README.md](stores/README.md) lists what
each holds.

### Relate features Barid relies on

| Relate feature | Where Barid uses it |
|---|---|
| Quantified path patterns | [`fdd_blast_radius`](queries/catalog/fdd_blast_radius.cypher): every zone a fault upstream reaches |
| `SHORTEST k GROUPS` | [`agent_connection`](queries/catalog/agent_connection.cypher): how two things in a building are connected |
| `ALL SHORTEST` | [`web_today_path`](queries/catalog/web_today_path.cypher): the path Review draws from the plant to the rooms |
| Full-text and vector `SEARCH`, fused in one statement | [`agent_search`](queries/catalog/agent_search.cypher): the search box and the agent's search |
| Vector index with filter properties | [`agent_similar_days`](queries/catalog/agent_similar_days.cypher): days whose load shape looks like this one |
| `COLLECT`, `COUNT` and `EXISTS` subqueries | across [`queries/catalog`](queries/catalog) |
| Graph type: keys, types, `VECTOR<FLOAT32>(24)`, endpoints | [`graph_type.cypher`](src/barid/schema/graph_type.cypher) |
| Safe mode and the read-only MCP server | the agent's only window on the graph ([decisions](docs/decisions.md#adr-0015-tools-stay-relates-mcp-server-behind-the-guard)) |
| Zoned datetimes (`Asia/Qatar`) | every finding, decision and ledger event |
| `relate clone`, `relate push`, extensions | [`stores/`](stores/), [`make aura`](Makefile), [`extensions/`](extensions/) |
| WebAssembly build and Python binding | [`web/`](web/), [`barid.store`](src/barid/store.py) |

The catalogue holds 62 read queries, 9 command statements, 25 fault rules and 33 store checks
([`queries/`](queries/)). Each query is named, typed, bounded, tested on every store, and has
a ceiling on the db hits its plan may read ([`reports/relate/query-plans.md`](reports/relate/query-plans.md)).

**It scales by shape, not by size.** Loaded with a hundred copies of the hotel (2.3 million
nodes in one store), a card's path and what a unit affects read the same number of db hits as
with one ([`reports/relate/scaling.md`](reports/relate/scaling.md)).

### Three queries to try

Each runs on the committed campus store with the `relate` CLI.

**1. Which zones does a fault at an energy transfer station reach?** A quantified path pattern
follows the air side (air unit, then VAV box) and the water side (fan coil) in one statement.

<!-- readme-run -->
```bash
relate --load stores/qa-doh-campus.rl -c "
MATCH (f:Fault)-[:ON]->(ets:ETS {id: 'ETS-ADM'})
MATCH p = (ets) (()-[:CHW_SUPPLIES|FEEDS|SERVES]->()){1,3} (z:Zone)
RETURN DISTINCT f.rule_id AS fault, z.id AS zone, length(p) AS hops, [n IN nodes(p) | n.id] AS route
ORDER BY zone"
```

```
fault             zone        hops  route
ets_low_delta_t   ADM-L0-Z1   3     [ETS-ADM, ADM-AHU-1, ADM-L0-Z1-VAV, ADM-L0-Z1]
ets_low_delta_t   ADM-L0-Z2   3     [ETS-ADM, ADM-AHU-1, ADM-L0-Z2-VAV, ADM-L0-Z2]
ets_low_delta_t   ADM-L0-Z3   2     [ETS-ADM, ADM-L0-Z3-FCU, ADM-L0-Z3]
ets_low_delta_t   ADM-L1-Z1   2     [ETS-ADM, ADM-L1-Z1-FCU, ADM-L1-Z1]
ets_low_delta_t   ADM-L1-Z2   3     [ETS-ADM, ADM-AHU-1, ADM-L1-Z2-VAV, ADM-L1-Z2]
ets_low_delta_t   ADM-L1-Z3   2     [ETS-ADM, ADM-L1-Z3-FCU, ADM-L1-Z3]
```

**2. Days like this one.** Each day's 24 hourly chilled-water values, as shares of the day, are
a vector. From a Ramadan Monday in the Lecture Hall, the nearest shapes are Ramadan days from
all three years, though their energy differs by half. Nothing in the query says Ramadan.

<!-- readme-run -->
```bash
relate --load stores/qa-doh-campus.rl -c "
MATCH (q:DayProfile {id: 'LH-M-CHW:2025-03-10'})
MATCH (d:DayProfile)
SEARCH d IN (VECTOR INDEX day_profile_shape FOR q.shape WHERE d.building = 'QA-DOH-LH' LIMIT 6) SCORE AS score
RETURN d.id AS day, d.day_type AS day_type, round(d.kwh) AS kwh_th, round(score, 4) AS similarity
ORDER BY similarity DESC"
```

```
day                   day_type  kwh_th  similarity
LH-M-CHW:2025-03-10   ramadan   800     1.0
LH-M-CHW:2024-03-27   ramadan   1008    0.9992
LH-M-CHW:2026-02-23   ramadan   924     0.999
LH-M-CHW:2026-02-25   ramadan   1344    0.9986
LH-M-CHW:2024-03-21   ramadan   1304    0.9986
LH-M-CHW:2026-03-10   ramadan   1106    0.9986
```

**3. The judgment ledger, closed.** The agent's recorded answer recommended a fix, a person
approved it as work order I2, measurement verified the saving on the meter, and the outcome
graded the judgment.

<!-- readme-run -->
```bash
relate --load stores/qa-doh-campus.rl -c "
MATCH (j:Judgment)-[:RECOMMENDS]->(i:Intervention)-[:VERIFIED_BY]->(o:Outcome)
RETURN j.session AS session, j.model AS model,
       COLLECT { MATCH (j)-[:EVIDENCED_BY]->(q:QueryRun) RETURN DISTINCT q.query_id ORDER BY q.query_id } AS evidence,
       i.id AS fix, o.verdict AS measured, j.outcome_verdict AS judgment,
       round(o.saved_kwh) AS saved_kwh_th, [round(o.ci_low_cal), round(o.ci_high_cal)] AS range_90, o.simulated AS simulated"
```

```
session   model               evidence                          fix  measured  judgment  saved_kwh_th  range_90         simulated
flagship  claude-sonnet-5-5   [agent_calendar, agent_faults]    I2   verified  verified  21572         [17669, 25813]   true
```

## Setup and run

**Prerequisites:** macOS or Linux, `git`, `curl`, [uv](https://docs.astral.sh/uv/) (it installs
Python 3.12) and Node.js 22 or newer. On macOS, `brew install libomp` for LightGBM. No API
key, account or server is needed for anything below.

<!-- readme-run: skip the runner starts from a fresh clone and the judge path sets it up -->
```bash
git clone https://github.com/DiyorbekImomaliyev/barid.git && cd barid
make relate                                  # the Relate 1.4.0 CLI, signature and checksum verified
export PATH="$HOME/.local/bin:$PATH" DO_NOT_TRACK=1
uv sync --all-extras                         # Python environment with every extra
```

**Open the app** (a few minutes: it exports the stores, then builds):

<!-- readme-run: skip it serves the app until stopped; CI builds and tests the app in web.yml -->
```bash
make web && (cd web && npm run preview)      # then open http://localhost:4173
```

**Query a store directly**, with nothing else running:

<!-- readme-run -->
```bash
relate --load stores/qa-doh-campus.rl -c "
MATCH (p:CoolingPlant)-[:SUPPLIES_ETS]->(e:ETS)-[:SERVES_BUILDING]->(b:Building)
RETURN p.id AS plant, e.id AS ets, b.name AS building ORDER BY building"
```

**Check that everything holds:**

<!-- readme-run: skip the whole suite; CI runs each part in its own job -->
```bash
uv run barid check-stores                    # 33 graph checks on every store
uv run barid demo                            # replay the flagship agent answer, offline
make check                                   # lint, import layers, types and the Python tests
```

`make reproduce` rebuilds the site stores from the committed inputs in a scratch folder and
compares their fingerprints with [`stores/FINGERPRINTS`](stores/FINGERPRINTS);
[docs/reproducing.md](docs/reproducing.md) rebuilds every store and report from the public
datasets, step by step, with pinned versions. Running inside a coding agent? Relate then caps results at 100 rows; add
`--no-agent-mode`.

**Ask the agent a new question** (the only step that calls a model and costs money; it shows
the cost and asks first). Log in to Claude Code (`claude auth login`) or set
`ANTHROPIC_API_KEY`, then:

<!-- readme-run: skip it calls a model and needs a login or an API key -->
```bash
uv run barid agent ask "Where is the campus wasting the most cooling energy?"
```

## Where the data lives

The persistent stores are committed in [`stores/`](stores/); open any of them with
`relate --load <file>`.

| Path | What it is |
|---|---|
| [`stores/qa-doh-campus.rl`](stores/) | The simulated Doha campus: topology, timetable, calendar, load profiles, findings, cards, decisions and the ledger |
| [`stores/qa-doh-campus-2025.rl`](stores/) | The same campus as it stood on 31 December 2025, the store the flagship answer was recorded on |
| [`stores/qa-doh-hotel.rl`](stores/) | The simulated 300-room hotel: rooms, fan coils, risers, guest stays, findings, cards and its own ledger |
| [`stores/qa-doh-portfolio.rl`](stores/) | Aggregates over both sites, the only store pushed to Neo4j Aura |
| `stores/bdg2-<client>.rl` (seven) | One store per federated-learning client, built from Building Data Genome 2 |
| `stores/federation.rl` | Federation provenance: clients, rounds, model versions and lineage (no data, no weights) |
| `stores/lbnl-ahu.rl` | The LBNL single-duct air handler, its points and the fault cases the rules found |
| `stores/timeseries/<site>/` | Each site's hourly streams and ERA5 weather, in Parquet |
| `stores/decisions/<site>/` | A readable clone of each site's decisions and ledger, so a decision shows as a git diff |
| `stores/work/` | Directory stores a build or the live twin writes (created on demand; not committed) |
| [`src/barid/agent/sessions/`](src/barid/agent/sessions/) | The 18 recorded agent sessions that replay in the tests and the app |
| [`web/public/data/`](web/public/data/) | The bundles the browser app loads |
| [`reports/`](reports/) | Every evaluation result, as Markdown, JSON and SVG |
| `data/raw/` | Downloaded public datasets (`make data`; not committed) |

[stores/README.md](stores/README.md) describes each store, its source, licence and size;
[docs/data.md](docs/data.md) has every citation and a data card for each committed store.

## System design

<img src="docs/assets/system-design.svg" alt="Barid system design: data from meters, timetables, weather, live readings and people's actions flows into one build that loads the graph, finds faults, measures fixes, writes the agent's judgments, cards and search entries and runs 33 checks; the build writes one Relate store per site with its hash-chained ledger; a Cypher 25 catalogue is the only way to read the stores; the command line, the read-only agent, the browser app and Neo4j Aura read through it" width="100%">

One build turns each site's data into a Relate store; one catalogue is the only way to read
it; three readers share that catalogue. The same statement returns the same rows in Python
and in the browser (parity tests compare them on every store), and every agent step keeps the
digest of its rows so it can be replayed. [docs/architecture.md](docs/architecture.md) walks
through each part and the test or CI job that holds it.

## The agent

A Claude model, driven through the Claude Agent SDK and locked down so that its judgment is
the only thing it adds ([docs/agent.md](docs/agent.md)):

- **Read-only and catalogue-only.** Its tools are Relate's MCP server in safe mode and four
  in-process tools. A guard lets a query through only when it names a catalogue entry with
  that entry's parameters; a free statement it writes passes three checks or is refused.
- **Facts from code, judgments from the model.** Its structured answer has no field for a
  severity or a saving: those come from the rules, the estimator and measurement.
- **Recorded, then replayed.** 18 sessions, nine per site, recorded on `claude-sonnet-5-5`.
  Each step keeps the digest of its rows; replay runs every step again and fails on any
  difference. Visitors re-run steps in the browser; CI replays all of them with no key.
- **A ledger, not a chat log.** The harness, never the agent, writes each finding as a
  Judgment linked to the query runs that evidence it and the fix it recommends; people's
  decisions and the measured outcome follow it in the same hash chain.

## Results

Every figure is produced by a command and committed under [`reports/`](reports/). The campus
and the hotel are simulated twins; their savings demonstrate the method, not a Doha result.

| What | Result | Source |
|---|---|---|
| Fault rules on labelled LBNL air-handler data | 0 false alarms on 303 fault-free days | [lbnl_eval.md](reports/fdd/lbnl_eval.md) |
| Fault rules on the campus twin's planted faults | 9 of 9 detected | [campus_scenarios.md](reports/fdd/campus_scenarios.md) |
| Classroom standby, I1 (campus) | `verified`: 42,049 kWh of plant electricity (164,310 kWh_th; range 161,554 to 175,113; the true 167,386 inside) | [campus_I1.md](reports/mv/campus_I1.md) |
| Break standby, I2 (campus) | `verified`: 5,520 kWh (21,572 kWh_th; range 17,669 to 25,813; the true 22,500 inside) | [campus_I2.md](reports/mv/campus_I2.md) |
| Pool cover, I3 (hotel) | `verified` on the pool unit's meter: 10,786 kWh (42,145 kWh_th; range 34,873 to 92,798); the building meter alone is `inconclusive` | [hotel_I3.md](reports/mv/hotel_I3.md) |
| The agent on six evaluation questions | 6 of 6 replay with every digest matching; 100 % catalogue compliance; 100 % of 25 findings backed by a query run; 0 % invented entities; 72 % recall of planted entities (96 % of those the store can observe), 44 % precision | [eval.md](reports/agent/eval.md) |
| Baselines on 495 real chilled-water meters (BDG2) | 116 (23.4 %) meet Guideline 14 in-sample, 91 (18.4 %) on the next year | [bdg2_baseline_quality.md](reports/mv/bdg2_baseline_quality.md) |
| Federated forecasting, seven BDG2 clients | Local LightGBM best (38.3 % CV(RMSE)); FedAvg 53.8 % against a pooled MLP's 49.8 %; secure aggregation on by default at no cost | [results.md](reports/fl/results.md), [privacy.md](reports/fl/privacy.md) |
| Brick models under the enforced graph type | 45 of 45 Mortar, 3 of 3 BTS, 1 of 1 LBNL | [brick_coverage.md](reports/twin/brick_coverage.md) |

[docs/evaluation.md](docs/evaluation.md) gives each protocol and the full tables.

## Limits

- **The sites are simulated.** The campus and the hotel are fictional, their loads come from
  Barid's own model driven by real Doha ERA5 weather, and their faults are planted.
- **The narrow ranges are calibrated on the twin.** Calibrated on 93 real chilled-water meters
  instead, I1 stays above zero (43,601 to 320,847 kWh_th) but I2 and I3 include zero
  ([campus_I1.md](reports/mv/campus_I1.md), [campus_I2.md](reports/mv/campus_I2.md), [hotel_I3.md](reports/mv/hotel_I3.md)).
- **Gulf effects are shown, not validated.** The metered data (BDG2) comes from US sites; the
  Ramadan, Eid and weekend effects appear only on the twins.
- **Differential privacy costs too much here.** At ε = 4, DP-FedAvg's forecasts are useless;
  the cost stays under two points only at ε = 697 or weaker ([privacy.md](reports/fl/privacy.md)).
- **Three hotel answers fall short of the plan.** Of the 18 recordings, three pass every check
  but one: one does not walk the supply chain it was meant to show, two open with a sentence
  longer than 45 words (`uv run barid agent accept` lists each check).
- **Some faults hide in a Gulf summer.** A supply-air sensor bias and a leaking valve show on
  1 % of summer days, because both need a closed cooling coil ([lbnl_eval.md](reports/fdd/lbnl_eval.md)).

## Repository

```
queries/      the Cypher catalogue: queries, commands, fault rules, store checks
src/barid/    the Python package and the `barid` CLI: build, rules, M&V, agent, export, live twin
stores/       the committed Relate stores (.rl) and their hourly series (Parquet)
web/          the browser app: React, TypeScript, Relate WebAssembly
tests/        Python tests; web/src and web/e2e hold the unit and browser tests
reports/      every evaluation result, as Markdown, JSON and SVG
docs/         architecture, data model, agent, evaluation, decisions, model cards
extensions/   Relate extensions that import a Brick model and a hotel's feeds
```

## Documentation

| Page | What it covers |
|---|---|
| [Architecture](docs/architecture.md) | Components, data flow, store modes, and the test that holds each part |
| [Data model](docs/data-model.md) | Every label and relationship, generated from the schema |
| [Data](docs/data.md) | Each dataset, its citation and licence, and the Gulf context it follows |
| [The agent](docs/agent.md) | Guard, catalogue, ledger, recording and replay |
| [AI and ML design](docs/ai-ml-design.md) | Where a model judges, how it is grounded, splits, leakage and calibration |
| [Evaluation](docs/evaluation.md) | Fault detection, measurement, federated learning and the agent, with protocols |
| [Reproducing](docs/reproducing.md) | Every store and report from the public data, with pinned versions |
| [Threat model](docs/threat-model.md) | What Barid protects and what it does not defend |
| [Decisions](docs/decisions.md) | Thirty decision records, each with the test that keeps it true |
| [Model cards](docs/model-cards/README.md) | Data, metrics and limits of each model |
| [CLI](docs/cli.md) | Every `barid` command |

## How it was built

- Started in the contest window; the git history begins on 21 November 2026.
- Development used Claude Code (Anthropic) as an AI coding assistant. The agent calls Claude
  through the Claude Agent SDK; its recorded sessions replay without it.
- Barid builds on two ideas from Michael Hunger's [relate-ideas](https://github.com/jexp/relate-ideas)
  (CC BY 4.0), *Buildings are Graphs* and *The Judgment Ledger*. The fault rules follow the
  public-domain NIST APAR rule set. Data and other credits are in [NOTICE](NOTICE).
- Four Relate issues found while building were filed upstream with a minimal reproduction:
  [#1368](https://github.com/relatedb/relate/issues/1368), [#1369](https://github.com/relatedb/relate/issues/1369),
  [#1370](https://github.com/relatedb/relate/issues/1370) and [#1371](https://github.com/relatedb/relate/issues/1371).

## Licence

Code: Apache-2.0 ([LICENSE](LICENSE)). The committed stores and reports derive from CC BY 4.0
datasets or from data Barid authored; attributions are in [NOTICE](NOTICE). To cite Barid,
see [CITATION.cff](CITATION.cff).
