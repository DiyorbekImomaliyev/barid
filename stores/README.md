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

## Bundles

Sizes are those of the committed files.

### `qa-doh-campus.rl` (1.36 MB)

QA-DOH Campus is a fictional campus in Doha (Education City coordinates, no real
university). It has 4 buildings and 2 years (2024 to 2025) of **simulated** cooling and
occupancy, and five planted faults (S1 to S5).

* **Source:** authored by Barid (`src/barid/twin/scenarios/doha_campus.yaml`). Weather is
  ERA5 reanalysis through Open-Meteo (D005).
* **Licence:** CC BY 4.0. Barid authored the campus; ERA5 via Open-Meteo is CC BY 4.0.
* **Contents:** 4,380 nodes and 5,643 relationships:
  * the plant to zone topology: CoolingPlant, ThermalStorage, 4 ETS, 7 AHU, 26 VAV, 6 FCU,
    32 zones and 82 rooms
  * 110 points and 10 meters, with their `stream_id`s
  * 8 operating schedules
  * the timetable: 234 courses and 1,122 weekly meetings
  * 28 calendar events (Ramadan, Eid, holidays, the summer work ban)
  * 3,655 daily load-shape vectors
  * 6 rules and 153 faults (15 still open)
  * intervention I1 and its verified Outcome
* **Time series:** `timeseries/qa-doh-campus/` (6.1 MB): `points.parquet`,
  `meters.parquet`, `weather.parquet`, and `streams.csv` (the stream index).
* **Build:** `barid stores build qa-doh-campus`.

### `bdg2-<client>.rl` (seven bundles, 0.36 to 1.01 MB)

There is one store per federation client: `bull_edu`, `bull_other`, `cockatoo`, `eagle`,
`fox_edu`, `fox_other` and `panther`. Each is a Site with its buildings, the
chilled-water meter and ETS of each building, and typical-day load-shape vectors. Each
store is the privacy boundary of one client: no store holds another client's data.

* **Source:** Building Data Genome 2 (D001; Miller et al. 2020, *Scientific Data* 7, 368).
* **Licence:** the registry records CC BY 4.0, which is the licence of the Zenodo release.
  The bundles in this commit were built from the GitHub copy of BDG2, which is CC BY-SA
  4.0. Rebuild them from the Zenodo release before redistributing:
  `barid data fetch D001 --variant zenodo-v1.0`, then
  `barid stores build bdg2-<client>`.
* **Build:** `barid stores build bdg2-<client>`.

| Bundle | Size | Buildings | Day profiles |
|---|---|---|---|
| `bdg2-bull_edu.rl` | 0.74 MB | 55 | 1,320 |
| `bdg2-bull_other.rl` | 0.58 MB | 40 | 959 |
| `bdg2-cockatoo.rl` | 0.79 MB | 63 | 1,504 |
| `bdg2-eagle.rl` | 1.01 MB | 85 | 2,038 |
| `bdg2-fox_edu.rl` | 0.68 MB | 51 | 1,221 |
| `bdg2-fox_other.rl` | 0.65 MB | 46 | 1,102 |
| `bdg2-panther.rl` | 0.36 MB | 21 | 504 |

### `federation.rl` (0.30 MB)

This store records how the federation ran, with no client data and no model weights:
* the 7 clients and the federation they are members of
* 500 training rounds
* 507 model versions, with their lineage, and the similarity between clients

* **Source:** derived from the BDG2 client runs (D001).
* **Licence:** CC BY 4.0, derived from BDG2. The BDG2 variant note above applies here too.
* **Build:** `barid stores build federation`.

### `lbnl-ahu.rl` (0.21 MB)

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
