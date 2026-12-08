# Stores

Each `.rl` file here is a compacted Relate store that `relate clone` packaged. They are
the bundles the repository ships, and every one of them passes the topology checks in
`queries/checks/` (`barid check-stores`). They hold graph structure only: no raw time
series. The campus streams the fault rules and M&V read are Parquet files under
`timeseries/`. `work/` is the scratch folder builds write into, and it is not committed.

## Open a bundle

```bash
# one query
relate --no-agent-mode --load stores/qa-doh-campus.rl \
  -c "MATCH (i:Intervention)-[:VERIFIED_BY]->(o:Outcome) RETURN i.id, o.verdict, o.saved_kwh"

# an interactive shell on an in-memory copy (the bundle is never written or locked)
relate --load stores/qa-doh-campus.rl
```

```python
import relate

db = relate.connect("stores/qa-doh-campus.rl", read_only=True)
db.execute("MATCH (f:Fault) WHERE f.status = 'open' RETURN f.id LIMIT 20").fetchall()
```

## Rebuild and check

```bash
barid stores list                     # id, bundle, size, licence, title
barid stores build qa-doh-campus      # or: barid stores build --all
barid check-stores                    # every check on every bundle; exit 1 on a violation
```

A build starts from an empty `work/<id>/`, runs the store's builder and then its post-build
hooks in order, and packages the result. The campus store has three hooks: write the
approved intervention I1, run the fault rules (`barid fdd run`), and verify I1
(`barid mv verify`). Builds that need downloads read `data/raw/` (`barid data fetch <id>`).
The campus build needs only the committed weather Parquet, so anyone with the repository
can rebuild it.

## Serve a store to other tools

```bash
barid stores serve                    # the portfolio; or a store id, a .rl bundle, a folder store
make serve STORE=qa-doh-campus
```

It prints the HTTP Query API URL (`POST http://127.0.0.1:7474/db/neo4j/query/v2`), the Bolt
URL (`bolt://127.0.0.1:7687`, for Neo4j Browser, cypher-shell or a driver) and a password made
for that run. It listens on 127.0.0.1 only, and it is read-only: a bundle is a snapshot taken
at start, a folder store is followed live as its writer commits (the live twin's
`work/live/<id>/<id>`). Statements run in safe mode with a 10 s budget; a request can ask for
less (`maxExecutionTime` over HTTP, in seconds; `tx_timeout` over Bolt) but never more than
30 s. Ctrl-C stops it.

## Push the portfolio to Neo4j Aura

```bash
scripts/push-portfolio.sh [CREDENTIALS_FILE]   # or: make aura; default .env.aura
```

The credentials file (`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`; mode 600, git-ignored)
is passed to `relate push` and `relate pull` by path and never read. The script pushes
`qa-doh-portfolio.rl`, reads every pushed id back and requires the same counts, fingerprint
and answers. A connection error is retried three times over about ten minutes; if Aura is
still not reached, the same store is served locally instead. `reports/portfolio/push.md`
says which ran; `reports/portfolio/console.md` has three queries to run in the Aura console
with the rows they return. The demo and the browser never call Aura.

## Bundles

Sizes are those of the committed files.

### `qa-doh-campus.rl` (3.84 MB) and `qa-doh-campus-2025.rl` (2.86 MB)

QA-DOH Campus is a fictional campus in Doha (Education City coordinates, no real
university). It has 4 buildings, **simulated** cooling and occupancy from 2024-01-01 to
2026-10-31, and five planted faults (S1 to S5). Both bundles come from one simulation run:

* `qa-doh-campus` covers the whole period, with intervention I1 (standby for two
  unscheduled classroom zones, from 2025-01-12) and I2 (break-day standby for the Lecture
  Hall AHUs, from 2026-01-04, shown as a new version of their `FOLLOWS_SCHEDULE` edges).
* `qa-doh-campus-2025` is the same run cut at 2025-12-31, with I1 only: the campus as it
  stood at the end of 2025. Its 2024-2025 streams and faults are exactly those of the
  full store.

* **Source:** authored by Barid (`src/barid/twin/scenarios/doha_campus.yaml`). Weather is
  ERA5 reanalysis through Open-Meteo (D005).
* **Licence:** CC BY 4.0. Barid authored the campus; ERA5 via Open-Meteo is CC BY 4.0.
* **Contents** (full store; the snapshot in brackets): 14,271 nodes and 15,898
  relationships (10,175 and 11,485):
  * the plant to zone topology: CoolingPlant, ThermalStorage, 4 ETS, 7 AHU, 26 VAV, 6 FCU,
    32 zones and 82 rooms
  * 110 points and 17 meters, with their `stream_id`s
  * 9 operating schedules (8)
  * the timetable: 234 courses and their weekly meetings
  * 39 calendar events (28): Ramadan, Eid, holidays, the summer work ban
  * 12,420 daily load-shape vectors (8,772)
  * 7 rules, 179 faults (5 still open on 2026-10-31) and 545 anomalies (149 faults, 340 anomalies)
  * 8 interventions (4) and their measured Outcomes: I1 and I2 (I1)
  * the agent's ledger: 34 judgments with 57 query runs from nine recorded sessions (5 and 7,
    from the flagship), 16 cards (7), 7 notes and 3 decisions, 329 search entries (290), and a
    hash chain of 66 events (13)
* **Time series:** `timeseries/qa-doh-campus/` (9.7 MB) and
  `timeseries/qa-doh-campus-2025/` (6.3 MB): `points.parquet`, `meters.parquet`,
  `weather.parquet`, and `streams.csv` (the stream index).
* **Build:** `barid stores build qa-doh-campus` and `barid stores build qa-doh-campus-2025`.

### `qa-doh-hotel.rl` (5.82 MB)

QA-DOH Hotel, a fictional 300-room tower in Doha on its own energy transfer station, with
simulated hourly cooling, room states and guest stays to 31 October 2026. Its rooms are cooled
by fan coils on two risers; its public spaces (ballroom, restaurants, pool hall) by air units.

* **Source:** authored by Barid (`src/barid/twin/scenarios/doha_hotel.yaml`). Weather is ERA5
  reanalysis through Open-Meteo (D005).
* **Licence:** CC BY 4.0, as the campus.
* **Contents:** 23,232 nodes and 27,795 relationships:
  * the tower: 28 floors, 334 zones, 338 rooms, 328 fan coils, 5 air units and 2 make-up air units
  * 2,282 points and 11 meters; 6,763 room stays and 350 events
  * 10,350 daily load-shape vectors
  * 11 rules and 761 faults (100 still open on 2026-10-31), grouped into 18 cards by cause
  * 6 interventions; the pool cover I3 and its measured Outcome
  * the agent's ledger: 29 judgments with 55 query runs from nine recorded sessions, 2 decisions,
    1 note, 1,473 search entries, and a hash chain of 51 events
* **Time series:** `timeseries/qa-doh-hotel/` (10 MB): `points.parquet`, `meters.parquet`,
  `weather.parquet`, `rooms.parquet`, `room_events.parquet` and `streams.csv`.
* **Build:** `barid stores build qa-doh-hotel`.

### `bdg2-<client>.rl` (seven bundles, 0.64 to 1.27 MB)

There is one store per federation client: `bull_edu`, `bull_other`, `cockatoo`, `eagle`,
`fox_edu`, `fox_other` and `panther`. Each is a Site with its buildings, the
chilled-water meter and ETS of each building, and typical-day load-shape vectors. Each
store is the privacy boundary of one client: no store holds another client's data.

* **Source:** Building Data Genome 2 v1.0, Zenodo record 3887306 (D001, variant
  `zenodo-v1.0`; doi:10.5281/zenodo.3887306; Miller et al. 2020, *Scientific Data* 7, 368).
  Each store's Site node records the same source and licence.
* **Licence:** CC BY 4.0, the licence of the Zenodo release. The later GitHub copy of BDG2
  is CC BY-SA 4.0 and its `weather.csv` differs, so the builders verify the files they
  read against the Zenodo checksums and refuse any other copy.
* **Build:** `barid data fetch D001 --variant zenodo-v1.0`, then
  `barid stores build bdg2-<client>`.

| Bundle | Size | Buildings | Day profiles |
|---|---|---|---|
| `bdg2-bull_edu.rl` | 1.00 MB | 55 | 1,320 |
| `bdg2-bull_other.rl` | 0.85 MB | 40 | 959 |
| `bdg2-cockatoo.rl` | 1.06 MB | 63 | 1,504 |
| `bdg2-eagle.rl` | 1.27 MB | 85 | 2,038 |
| `bdg2-fox_edu.rl` | 0.95 MB | 51 | 1,221 |
| `bdg2-fox_other.rl` | 0.92 MB | 46 | 1,102 |
| `bdg2-panther.rl` | 0.64 MB | 21 | 504 |

### `federation.rl` (0.62 MB)

This store records how the federation ran, with no client data and no model weights:
* the 7 clients and the federation they are members of
* 500 training rounds
* 507 model versions, with their lineage, and the similarity between clients

* **Source:** derived from the BDG2 client runs on the Zenodo v1.0 release (D001); the
  Federation node records the source, licence and data variant.
* **Licence:** CC BY 4.0, derived from BDG2 v1.0 (Zenodo).
* **Build:** `barid stores build federation`.

### `qa-doh-portfolio.rl` (0.17 MB)

The campus and the hotel added up, with nothing below building level: what an owner of
several sites can share, or push to Aura. The data is **simulated**.

* 2 sites, each `DETAILED_IN` the site store that holds its detail (its id and content
  fingerprint), 5 buildings, 2 cooling plants and 5 ETS
* the 14 rules the sites run and the 8 causes they diagnose; per building and rule
  (`FLAGGED_BY`) the findings, the open ones and the electricity their cards price a year
* the 2 measured interventions and their outcomes (`MeasuredOutcome`), with the causes
  they addressed
* electricity by building and month (`USED`, 34 months): the building's meter plus the
  plant electricity its chilled water took
* 39 calendar events, the ones both sites share stored once

Every id is the one the site store uses, so an answer leads back into the detail. Its own
graph type is `src/barid/schema/portfolio_graph_type.cypher`; three checks
(`portfolio_*`) hold it to aggregates that add up and link back. Five catalogue queries
(`portfolio_*`) answer across the sites: the rule that wastes most, the causes that repeat,
the measured fixes, energy by month with its calendar, the sites side by side.

* **Source:** `qa-doh-campus.rl`, `qa-doh-hotel.rl` and their meter streams.
* **Licence:** CC BY 4.0, as the campus.
* **Build:** `barid stores build qa-doh-portfolio`, after both site stores.

### `lbnl-ahu.rl` (0.39 MB)

This is the single-duct AHU of LBNL's fault-detection data sets: its Brick topology and
30 points (one AHU, five VAVs and zones, the chiller), plus the 189 fault cases the rules
found, each scored against LBNL's labels. The LBNL data is **simulated**.

* **Source:** LBNL FDD Data Sets, single-duct AHU (D004; DOI 10.25984/1881324).
* **Licence:** CC BY 4.0.
* **Build:** `barid stores build lbnl-ahu`, or `barid fdd evaluate`, which also scores the
  rules.

## Not shipped

* **BTS Site A.** The Brick model is CC BY 4.0 and its store is 1.5 MB, but it fails two
  store checks, so it is not shipped:
  * `building_without_cooling_source`: its chillers reach the AHUs through pumps and
    distribution headers, not directly.
  * `meter_unattached`: its 93 meters use Brick 1.2 `feeds` links to circuits and
    equipment, not `meters` links to a building or plant.

  To load it yourself:
  `uv run relate run brick-import data/raw/D003_bts/Site_A.ttl --building BTS-A -d <store>`
  (see `extensions/brick-import/`).
* **Mortar (D002), QUD (D007) and Overture (D006).** Mortar and QUD declare no licence,
  and Overture's ODbL is share-alike. All three are used locally only. Only aggregate
  figures from them are published (`reports/twin/brick_coverage.md`).
