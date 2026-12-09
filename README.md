<div align="center">

# Barid

**Finds wasted cooling in Gulf buildings, explains it through a Relate graph, and proves the saving on the meter.**

A graph twin of building cooling, built on [Relate](https://github.com/relatedb/relate). Walks the
building's graph from the district plant to the empty room, puts each fault in front of the right
person, and measures whether the fix worked. Runs from one file per site, in a browser tab, with
no server.

**9 of 9** planted faults found ([report](reports/fdd/campus_scenarios.md)) · **0 false alarms**
on 303 fault-free days of labelled test data ([report](reports/fdd/lbnl_eval.md)) · **3 of 3** fixes
measured to ASHRAE Guideline 14 on simulated meters ([results](#results))

[![CI](https://github.com/DiyorbekImomaliyev/barid/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/DiyorbekImomaliyev/barid/actions/workflows/ci.yml)
[![Judge path](https://github.com/DiyorbekImomaliyev/barid/actions/workflows/judge-path.yml/badge.svg?branch=main)](https://github.com/DiyorbekImomaliyev/barid/actions/workflows/judge-path.yml)
![Relate 1.4](https://img.shields.io/badge/Relate-1.4-2f6fe4)
![Cypher 25](https://img.shields.io/badge/Cypher-25-2f6fe4)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776ab)
![TypeScript](https://img.shields.io/badge/TypeScript-React-3178c6)
![Licence Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-1fb68a)

**[▶ Open the live app](https://diyorbekimomaliyev.github.io/barid/)** · [Highlights](#highlights) · [Use case](#use-case) · [How it uses Relate](#how-it-uses-relate) · [Setup and run](#setup-and-run) · [Where the data lives](#where-the-data-lives) · [Architecture](#system-architecture) · [Results](#results) · [Impact](#impact-and-what-comes-next)

<br>

<img src="docs/assets/hero.gif" alt="The live app: Today lists the cards that need a person; Review draws the path from the cooling plant to the rooms in 3D and names the Relate features behind it; Show why steps through the path; Approve opens a work order to download; Audit verifies the hash-chained record of every decision" width="100%">

<sub>Today → the path from the plant to the rooms → Approve → the tamper check, in the live app (simulated campus).</sub>

</div>

*Barid* (بارد) is Arabic for *cold*.

## Highlights

**Relate and connected context**
- Models each site as one connected graph: plant → energy transfer station → air unit → room, with timetables, guest stays, the Gulf calendar and every decision.
- Runs every read through one Cypher 25 catalogue: 62 queries, 9 commands, 25 fault rules and 33 store checks ([`queries/`](queries/)).
- Uses Relate in all three modes: one `.rl` file per site, directory stores for builds and live data, and in memory in the browser.
- Uses quantified path patterns, `SHORTEST k GROUPS`, `ALL SHORTEST`, and full-text plus vector search fused in one statement.
- Keeps a card's path at the same db hits from one hotel tower to a hundred, 2.3 million nodes ([scaling.md](reports/relate/scaling.md)).

**Functionality**
- Finds faults with 25 rules: 9 of 9 planted faults on the campus twin ([campus_scenarios.md](reports/fdd/campus_scenarios.md)), 0 false alarms on 303 fault-free days of labelled data ([lbnl_eval.md](reports/fdd/lbnl_eval.md)).
- Draws the cause as a path in 3D, with the query, its rows and its time one click away.
- Applies approvals, dismissals and notes to the visitor's own copy of the graph, undoes them, and chains each one into a tamper-evident ledger.
- Measures each fix on its own meter to ASHRAE Guideline 14, with a placebo-calibrated range.
- Replays every recorded AI answer step by step against the store, in the tests and in the browser.

**Usefulness**
- Puts the right card in front of the right person: Today for a facility manager, Tonight for a hotel's chief engineer, Savings for an energy manager.
- Reads the local calendar: Ramadan hours, the Friday-Saturday weekend, Eid and the summer work ban.
- Hands each approved card to the site team as a work order to download.
- Separates a measured saving from a twin preview, and never calls a preview a saving.

**Completeness**
- Ships two sites (a four-building campus and a 300-room hotel), a portfolio, a live twin, twelve screens and 18 recorded AI answers.
- Tests every push on GitHub: Python, browser-engine parity, answer replays, the app on desktop and phone, and this README's own commands.
- Rebuilds the site stores from committed inputs with one command and checks their fingerprints.

**Creativity**
- **Meter-graded judgment.** Grades the AI by the meter: the agent recommended break standby, a person approved it as work order I2, the meter verified 21,572 kWh_th saved, and the judgment now reads `verified` ([query 3](#queries-to-try)).
- **Days like this.** Finds days by the shape of their load, a 24-hour vector in the graph: from one Ramadan Monday, the nearest days are Ramadan days from three years, though no query names Ramadan ([query 2](#queries-to-try)).
- **A pocket graph.** Opens the whole system in a browser tab, offline: each visitor decides on their own copy of the graph and checks its tamper-evident ledger in a second ([live app](https://diyorbekimomaliyev.github.io/barid/)).

## Use case

### Why I built it

I live in Qatar. I read a LinkedIn post about how much energy the Gulf uses, Qatar most of all.
I checked the numbers:

- Qatar uses more energy per person than any country except Iceland, and all six Gulf states rank in the world's top twelve ([Our World in Data, 2024](https://ourworldindata.org/grapher/per-capita-energy-use)).
- In summer, air conditioning takes 60 to 70 % of the electricity in most Qatar buildings ([Kahramaa, in The Peninsula, 2026](https://www.thepeninsulaqatar.com/article/26/07/2026/qatar-makes-significant-progress-in-water-power-conservation-goals)).
- Cooling uses about 10 % of the world's electricity, and its demand grew 50 % since 2015 ([IEA, 2026](https://www.iea.org/commentaries/cooling-a-hotter-world-el-nino-meets-strong-growth-in-global-electricity-demand)).

Then I looked at where the cooling goes: a lecture hall cooled at 2 a.m., a hotel room cooled
with no guest. Software that finds such faults saved a median of 9 % of energy a year across
6,500 US buildings ([Lawrence Berkeley National Laboratory, 2020](https://eta-publications.lbl.gov/publications/proving-business-case-building)).
But an alarm alone does not say why it happened, what it costs, or whether the fix worked. I felt
something was missing. When I found this hackathon, I decided to build the tool I wanted.

### The problem: wasted cooling is a connection problem

The cause of waste is a path: the cooling plant, the air unit, the room, then the timetable or the
hotel booking that says whether anyone is there. One meter reading hides that path. A graph shows
it, and Relate keeps that graph in one portable file that runs on a laptop, behind an AI agent and
in the browser.

### What Barid does

| Step | What Barid does | Where you see it |
|---|---|---|
| **Find** | Runs 25 fault rules, each a Cypher statement bound to equipment through the graph | Today, Tonight |
| **Explain** | Walks from the plant through the station and air unit to the rooms, and shows the query | Review, Explore |
| **Ask** | Answers questions in the building's words; replays every step against the store | Ask Barid |
| **Decide** | Records an approval, a dismissal or a note as a command in a hash-chained ledger | Review, Audit |
| **Measure** | Verifies the saving on the unit's own meter, with a placebo-calibrated range | Savings |
| **Learn** | Grades the judgment that recommended the fix by its measured outcome | Audit |

**Who it is for:** the facility or energy manager of a district-cooled campus, the chief engineer
of a hotel, and the district cooling operator who supplies them. It runs on two simulated sites
driven by real Doha weather, a four-building campus on a district cooling plant and a 300-room
hotel tower, with a portfolio over both.

### The relationships that matter

- **Supply:** district plant → energy transfer station (ETS) → air handler (AHU) → VAV box → zone, or ETS → fan-coil unit (FCU) → zone; each zone has its rooms. A fault at the ETS reaches every zone downstream, and a hotel riser reaches every room on it.
- **Use:** course → room (the teaching timetable), guest stay → room (the hotel), and calendar events → site (terms, Ramadan, Eid, holidays, the summer work ban). These say whether anyone should be there.
- **Behaviour:** meter → daily load profile, a 24-hour shape that vector search compares.
- **Diagnosis:** finding → rule, finding → equipment, finding → the zones and rooms it shows in; card → the findings it groups by cause.
- **The judgment ledger:** judgment → evidence (query runs) → intervention → measured outcome, and every decision, note and grade as a hash-chained ledger event.

### What it looks like

Every screen reads the visitor's own copy of the graph through Relate's WebAssembly build. Click a
title to open its screenshot.

<details>
<summary><b>Today</b>: what needs a person this morning, ranked by severity</summary>
<br>
<img src="docs/screenshots/01-today.png" alt="Today on the campus: three cards that need a person, each with its place, how long it has run, a rough estimate and a note that keeps it quiet until its review date" width="100%">
</details>

<details>
<summary><b>Review</b>: the path from the plant to the rooms, and the query behind it</summary>
<br>
<img src="docs/screenshots/02-review.png" alt="Review of a card in the Engineering Laboratories: the supply path drawn in the building from the cooling plant through the station and air unit to the rooms, the Relate features behind it named above the path, and the steps listed beside it" width="100%">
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

Relate is the only database. Every figure on a screen, every fault rule and every answer of the
agent is a statement in one catalogue, run by Relate in Python, through Relate's MCP server, or in
the browser.

### Mode

**Single file, directory and in memory.** Each site ships as one `.rl` file, is built and kept
live in a directory store, and opens in memory in the browser and with `relate --load`.

### Why this mode

- **Single-file stores for sharing and judging.** Packs each site into one portable `.rl` file with `relate clone`; `relate --load` reads it into memory and never writes to it or locks it.
- **Directory stores for work, one writer at a time.** Writes builds, fault detection, measurement, the live twin and the agent's records into directory stores under `stores/work/`; a read-only MCP server follows the writer's commits (`relate serve --read-only=live`).
- **In memory in the browser, with the visitor's own copy.** Loads a typed export of each store into Relate's WebAssembly build, keeps a private copy in the browser's file system (OPFS), and writes the visitor's approvals and notes to it with the same Cypher the Python commands run.
- **One store per site, plus a portfolio.** Keeps each site's detail in its own store, the privacy boundary, and pushes only the portfolio's aggregates to Neo4j Aura; the demo never depends on Aura.
- **An enforced schema.** Holds keys, property types, a 24-float vector and relationship endpoints in a Brick-aligned graph type; 33 checks hold what a graph type cannot.

### What the graph models

<p align="center">
  <img src="docs/assets/graph-model.svg" alt="The site graph: the cooling chain from the district plant through the transfer station, air unit or fan coil and air box to the zone and room; the timetable, guest stays and unit schedules attached to rooms and units; each meter's day profiles; faults on equipment and zones, found by rules; cards a person decides, recorded in a hash-chained ledger; and the agent's judgments, the query runs behind them, the work orders they recommend and the outcomes measured on the meter" width="100%">
</p>

- **The building:** the Brick-aligned topology of each site (plant, ETS, AHU, FCU, VAV, zone, room), with its points and meters.
- **How it is used:** the teaching timetable, guest stays, operating schedules and the Gulf calendar.
- **How it behaves:** one 24-hour load profile per meter per day, stored as a vector.
- **What is wrong:** the fault rules and every finding they raised, linked to equipment, zones and rooms; the cards a person decides, with their notes and decisions.
- **What was decided and proved:** the agent's judgments, the query runs behind them, the interventions and their measured outcomes, in one hash chain.

Every label, relationship type, property and index is in [docs/data-model.md](docs/data-model.md). Raw hourly series stay out of the graph, in Parquet beside each store ([ADR 0002](docs/decisions.md#adr-0002-the-graph-holds-context-parquet-holds-the-raw-series)).

The campus store holds 14,271 nodes and 15,898 relationships, the hotel 23,232 and 27,795
([`stores/FINGERPRINTS`](stores/FINGERPRINTS)); [stores/README.md](stores/README.md) lists what
each holds.

### Relate features Barid relies on

| Relate feature | Where Barid uses it |
|---|---|
| Quantified path patterns | [`fdd_blast_radius`](queries/catalog/fdd_blast_radius.cypher): walks up from every zone with a fault and ranks the shared upstream units against chance |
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

**A card's queries scale by shape, not by size.** Loaded with a hundred copies of the hotel
(2.3 million nodes in one store), a card's path and what a unit affects read the same number of
db hits as with one. Site-wide queries, such as the campus overview, grow with the store, as
they should ([`reports/relate/scaling.md`](reports/relate/scaling.md)).

### Queries to try

Each runs on the committed campus store with the `relate` CLI. On a terminal Relate prints a
table, shown here without its borders; piped, it prints one JSON line per row.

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

**4. How is a room connected to the cooling plant?** `SHORTEST 2 GROUPS` returns every path of
the shortest length and of the next length. The first is the supply chain; the second shows
what a timetable ties together: the room's air unit shares its schedules with the hall's other
air unit, so a schedule fix reaches both.

<!-- readme-run -->
```bash
relate --load stores/qa-doh-campus.rl -c "
MATCH (room:Room {id: 'LH-R101'}), (plant:CoolingPlant {id: 'DCP-1'})
MATCH p = SHORTEST 2 GROUPS (room) (()-[:HAS_ROOM|SERVES|FEEDS|CHW_SUPPLIES|SUPPLIES_ETS|FOLLOWS_SCHEDULE]-()){1,8} (plant)
RETURN length(p) AS hops, [n IN nodes(p) | n.id] AS route
ORDER BY hops, route"
```

```
hops  route
5     [LH-R101, LH-L1-Z1, LH-L1-Z1-VAV, LH-AHU-2, ETS-LH, DCP-1]
7     [LH-R101, LH-L1-Z1, LH-L1-Z1-VAV, LH-AHU-2, QA-DOH-LH:SCHEDULE:teaching, LH-AHU-1, ETS-LH, DCP-1]
7     [LH-R101, LH-L1-Z1, LH-L1-Z1-VAV, LH-AHU-2, QA-DOH-LH:SCHEDULE:teaching_break_setback, LH-AHU-1, ETS-LH, DCP-1]
```

**See the plan.** Put `PROFILE` in front of any of these queries to get Relate's plan with
its rows and db hits; query 1 reads 29 db hits.
[`reports/relate/query-plans.md`](reports/relate/query-plans.md) holds the plan of every
catalogue query on both sites.

**Use the graph from your own MCP client.** Relate's MCP server, read-only and in safe mode,
gives any MCP host the tools `get_schema` and `read_cypher`. It refuses writes and any read
without a `LIMIT`. It is the same server the agent uses. Add it to your host's configuration,
with the path to your clone:

```json
{
  "mcpServers": {
    "barid-campus": {
      "command": "relate",
      "args": ["serve", "--database", "/path/to/barid/stores/qa-doh-campus.rl",
               "--mcp", "stdio", "--read-only", "--safe"]
    }
  }
}
```

<p align="center">
  <img src="docs/assets/relationships.gif" alt="A mug printed with a Cypher pattern: a node, an arrow labelled VALUE, and a relationship" width="480">
  <br>
  <sub><i>(node)-[:VALUE]->(relationship): the value is in the relationships. Clip from the NODES 2026 Live Q&amp;A (Neo4j).</i></sub>
</p>

## Setup and run

**Try it first in the browser, with nothing to install:** [diyorbekimomaliyev.github.io/barid](https://diyorbekimomaliyev.github.io/barid/).
The live app runs Relate's WebAssembly build on your own copy of each site's graph.

**Prerequisites:** macOS or Linux, `git`, `curl`, [uv](https://docs.astral.sh/uv/) (it installs
Python 3.12) and Node.js 22 or newer. On macOS, `brew install libomp` for LightGBM. No API
key, account or server is needed for anything below.

<!-- readme-run: skip the runner starts from a fresh clone and the judge path sets it up -->
```bash
git clone --depth 1 https://github.com/DiyorbekImomaliyev/barid.git && cd barid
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
make check                                   # lint, import layers, types and the Python tests (about 25 min)
```

`make reproduce` rebuilds the site stores from the committed inputs in a scratch folder and
compares their fingerprints with [`stores/FINGERPRINTS`](stores/FINGERPRINTS);
[docs/reproducing.md](docs/reproducing.md) rebuilds every store and report from the public
datasets, step by step, with pinned versions. Running inside a coding agent? Relate then caps results at 100 rows; add
`--no-agent-mode`.

**Ask the agent a new question with your own key** (the only step that calls a model and costs
money; it shows the cost and asks first). **Keys:** the provider is Anthropic; the default model
is `claude-opus-5-5`, and `BARID_AGENT_MODEL` picks `claude-sonnet-5-5` or `claude-haiku-5-5`
instead. Use your own API key, or log in with `claude auth login`; nothing else is needed (the
agent SDK brings its own Claude CLI). Barid never stores the key, and a rejected key gets a
plain message. The 18 recorded answers were made with `claude-sonnet-5-5`; without a key, every
one still replays in the app and with `uv run barid demo`.

<!-- readme-run: skip it calls a model and needs a login or an API key -->
```bash
export ANTHROPIC_API_KEY=sk-ant-...            # your key from console.anthropic.com
export BARID_AGENT_MODEL=claude-sonnet-5-5     # optional: a cheaper model than the default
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

## System architecture

<img src="docs/assets/architecture.svg" alt="Barid system architecture: people and AI clients use the browser app or Relate's MCP server; the barid Python package builds the stores, runs the fault rules, measures fixes, records the agent's answers, applies commands and runs the live twin; Relate stores, the query catalogue, the hash-chained ledger and the graph type are the one source of truth; Claude Sonnet is called only by the agent harness, after consent; the portfolio is pushed to Neo4j Aura" width="100%">

- **Builds once, reads everywhere.** Writes each site's store with one Python build; serves it to the command line, the MCP server and the browser through the same catalogue.
- **Proves the two engines agree.** Compares the rows of every statement in Python and in the browser on every store, in CI.
- **Keeps the AI on a short leash.** Lets the agent read only through the read-only MCP server and the catalogue; the harness, never the agent, writes its judgments.
- **Opens fast.** Draws each screen's first view from the bundle at once, then confirms it on the visitor's copy.

[docs/architecture.md](docs/architecture.md) walks through each part and the test or CI job that holds it.

## Ask Barid

- **Reads only.** Runs on Relate's MCP server in safe mode; a guard lets a query through only when it names a catalogue entry with that entry's parameters.
- **Cites everything.** Takes severities and savings from the rules, the estimator and measurement, never from its own text; links every finding to the query runs behind it.
- **Replays.** Keeps the digest of each step's rows; replays every step in CI with no key, and lets a visitor re-run any step in the browser ([docs/agent.md](docs/agent.md)).

## Results

Every figure is produced by a command and committed under [`reports/`](reports/). The campus
and the hotel are simulated twins; their savings demonstrate the method, not a Doha result.

| What | Result | Source |
|---|---|---|
| Fault rules on labelled LBNL air-handler data | 0 false alarms on 303 fault-free days | [lbnl_eval.md](reports/fdd/lbnl_eval.md) |
| Fault rules on the campus twin's planted faults | 9 of 9 detected | [campus_scenarios.md](reports/fdd/campus_scenarios.md) |
| Classroom standby, I1 (campus) | `verified`: 42,049 kWh of plant electricity (164,310 kWh_th, 29.1 % of the air unit's cooling; range 161,554 to 175,113; the true 167,386 inside) | [campus_I1.md](reports/mv/campus_I1.md) |
| Break standby, I2 (campus) | `verified`: 5,520 kWh (21,572 kWh_th; range 17,669 to 25,813; the true 22,500 inside) | [campus_I2.md](reports/mv/campus_I2.md) |
| Pool cover, I3 (hotel) | `verified` on the pool unit's meter: 10,786 kWh (42,145 kWh_th; range 34,873 to 92,798); the building meter alone is `inconclusive`, and with real-meter scatter the same saving's range includes zero | [hotel_I3.md](reports/mv/hotel_I3.md) |
| Rough estimates on cards, before any fix | Rank cards only: within 13 % on one of three tested hotel faults, about double on one, zero on one; measurement, not the estimate, decides a saving | [fault-cost-estimate.md](docs/model-cards/fault-cost-estimate.md) |
| The agent on six evaluation questions | 6 of 6 replay with every digest matching; 100 % catalogue compliance; 100 % of 25 findings backed by a query run; 0 % invented entities; 72 % recall of planted entities (96 % of those the store can observe), 44 % precision | [eval.md](reports/agent/eval.md) |
| Baselines on 495 real chilled-water meters (BDG2) | 116 (23.4 %) meet Guideline 14 in-sample, 91 (18.4 %) on the next year | [bdg2_baseline_quality.md](reports/mv/bdg2_baseline_quality.md) |
| Federated forecasting, seven BDG2 clients | Local LightGBM best (38.3 % CV(RMSE)); FedAvg 53.8 % against a pooled MLP's 49.8 %; secure aggregation on by default at no cost | [results.md](reports/fl/results.md), [privacy.md](reports/fl/privacy.md) |
| Brick models under the enforced graph type | 45 of 45 Mortar, 3 of 3 BTS, 1 of 1 LBNL | [brick_coverage.md](reports/twin/brick_coverage.md) |

[docs/evaluation.md](docs/evaluation.md) gives each protocol and the full tables.

## Impact and what comes next

### Why it matters beyond one campus

- Buildings use about 30 % of the world's final energy ([IEA, 2026](https://www.iea.org/reports/special-report-on-buildings-efficiency/executive-summary)), and cooling about 10 % of its electricity ([IEA, 2026](https://www.iea.org/commentaries/cooling-a-hotter-world-el-nino-meets-strong-growth-in-global-electricity-demand)).
- Fault-finding software already saves a median 9 % of energy a year ([LBNL, 2020](https://eta-publications.lbl.gov/publications/proving-business-case-building)); Barid adds the *why* behind each fault and the *proof* after each fix, which is what turns an alarm into a decision.
- Every building is a new store, not a new system: the same catalogue, rules and screens work on the next campus, hotel or tower, and a portfolio sums them.

### Who could use it

| Organisation | What Barid gives them | Examples in the Gulf |
|---|---|---|
| District cooling operators | Finds stations returning water too cold, and the buildings behind them | Qatar Cool, Marafeq Qatar, Tabreed, Empower |
| Universities and school campuses | Stops cooling classrooms that have no class, by the timetable | Qatar University, Education City |
| Hotels and resorts | Sets back rooms with no guest and halls with no event, by the booking | International and local hotel groups |
| Hospitals | Finds waste in offices and public areas; clinical areas would need their own rules | Hamad Medical Corporation |
| Malls, airports and offices | Matches cooling to opening hours and the local calendar | Large mixed-use operators |
| Facility management and energy service companies | Proves each saving to ASHRAE Guideline 14 for performance contracts | Regional FM providers |
| Utilities and energy programmes | Compares buildings in one portfolio without sharing their detail | Kahramaa's Tarsheed programme |

The names are examples of organisations that run such buildings; none is a partner of Barid.

### What comes next

- **Connect a real building.** Import its Brick model ([`extensions/brick-import`](extensions/brick-import/)) and stream its meters over MQTT into the live twin.
- **Grow the portfolio.** Add buildings as stores; push only the aggregates to Neo4j Aura.
- **Learn across sites without sharing readings.** Extend the federated forecasting, with secure aggregation on by default ([privacy.md](reports/fl/privacy.md)).
- **Cover more equipment.** Add rules for chillers and cooling towers as new Cypher files.
- **Close the loop with maintenance.** Send approved work orders to the site's maintenance system; never control equipment directly.

## Repository

```
queries/       the Cypher catalogue: queries, commands, fault rules, store checks
src/barid/     the Python package and the `barid` CLI: build, rules, M&V, agent, export, live twin
stores/        the committed Relate stores (.rl), decision stores and hourly series (Parquet)
web/           the browser app: React, TypeScript, Relate WebAssembly; unit and browser tests
tests/         the Python tests, one folder per package
reports/       every evaluation result, as Markdown, JSON and SVG
docs/          architecture, data model, agent, evaluation, decisions, model cards
extensions/    Relate extensions that import a Brick model and a hotel's feeds
scripts/       release and check scripts: the README runner, the judge path, query plans, scaling
deploy/        the live twin's local MQTT broker and its configuration
.github/       CI, the judge path, the app's tests and deploy, the live twin, the exact rebuild
.devcontainer/ a ready development container with Relate, uv and Node.js
Makefile       one entry point: `make relate`, `make web`, `make check`, `make reproduce`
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

## Credits

- Builds on two ideas from Michael Hunger's [relate-ideas](https://github.com/jexp/relate-ideas) (CC BY 4.0): *Buildings are Graphs* and *The Judgment Ledger*. The fault rules follow the public-domain NIST APAR rule set. Data and other credits are in [NOTICE](NOTICE).
- Reported four Relate issues upstream, each with a minimal reproduction: [#1368](https://github.com/relatedb/relate/issues/1368), [#1369](https://github.com/relatedb/relate/issues/1369), [#1370](https://github.com/relatedb/relate/issues/1370), [#1371](https://github.com/relatedb/relate/issues/1371).
- Built during the contest window; the history begins on 21 November 2026. Development used AI coding assistance.

## Licence

Code: Apache-2.0 ([LICENSE](LICENSE)). The committed stores and reports derive from CC BY 4.0
datasets or from data Barid authored; attributions are in [NOTICE](NOTICE). To cite Barid, see
[CITATION.cff](CITATION.cff).
