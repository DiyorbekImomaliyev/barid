# Data

This page lists every dataset Barid reads, its citation and licence, what Barid commits from
it, and a data card for each committed store. Each dataset has a manifest in
[`src/barid/data/manifests/`](../src/barid/data/manifests/) with its source URL, licence,
pinned file sizes and SHA-256 checksums. `barid data list` shows them; `make data` downloads
and verifies them. Raw downloads go to `data/raw/` and are never committed
([ADR 0008](adr/0008-licence-clean-committed-data.md)).

## Datasets

| Id | Dataset | Licence | Committed derivatives |
|---|---|---|---|
| D001 | Building Data Genome 2, Zenodo v1.0 | CC BY 4.0 | the seven `bdg2-<client>` stores, `federation.rl`, FL and baseline-quality reports |
| D002 | Mortar Brick models | none declared | aggregate figures in the Brick coverage report only |
| D003 | Building TimeSeries (BTS) | CC BY 4.0 | Brick coverage figures |
| D004 | LBNL FDD data sets | CC BY 4.0 (SDAHU); CC0 1.0 (2020 synthesis) | `lbnl-ahu.rl`, the LBNL evaluation report, Brick coverage figures |
| D005 | ERA5 hourly reanalysis through Open-Meteo | CC BY 4.0, Copernicus licence | the campus weather drivers and everything simulated from them |
| D006 | Overture Maps buildings | ODbL 1.0 | nothing |
| D007 | Qatar University dataset (QUD) | none | nothing |
| D008 | ERA5 hourly reanalysis through Open-Meteo, 2018 to 2022 | CC BY 4.0, Copernicus licence | the no-fix placebo runs of both twins (`reports/twin/placebo.md`) |
| D009 | Power consumption of Tetouan city (UCI, 2017), Salam and El Hibaoui, doi 10.24432/C5B034 | CC BY 4.0 | the Ramadan load-shape figures (`reports/ml/ramadan.md`) |

### D001: Building Data Genome 2

Miller, C., Kathirgamanathan, A., Picchetti, B. et al. (2020). The Building Data Genome
Project 2, energy meter data from the ASHRAE Great Energy Predictor III competition.
*Scientific Data* 7, 368. [doi:10.1038/s41597-020-00712-x](https://doi.org/10.1038/s41597-020-00712-x)

Data: Zenodo record 3887306, version 1.0,
[doi:10.5281/zenodo.3887306](https://doi.org/10.5281/zenodo.3887306). Licence: CC BY 4.0, as
declared in the record's metadata.

The later copy on GitHub is CC BY-SA 4.0, and its `weather.csv` differs from v1.0 in about
211,000 timestamps. Barid reads only the Zenodo release: the BDG2 builders verify
`metadata.csv`, `weather.csv` and `chilledwater_cleaned.csv` against the v1.0 checksums and
refuse any other copy. Barid uses the chilled-water meters, building metadata and site
weather of 2016 and 2017.

### D002: Mortar

Fierro, G., Pritoni, M., Abdelbaky, M. et al. (2019). Mortar: an open testbed for portable
building analytics. *ACM Transactions on Sensor Networks* 16(1).
[doi:10.1145/3366375](https://doi.org/10.1145/3366375)

The published models declare no licence, so they are used locally only. Barid maps all 45
Brick models to test its mapper; only aggregate counts and coverage shares are published.

### D003: Building TimeSeries (BTS)

Prabowo, A. et al. (2024). BTS: Building Timeseries Dataset: Empowering Large-Scale Building
Analytics. NeurIPS 2024 Datasets and Benchmarks Track.
[arXiv:2406.08990](https://arxiv.org/abs/2406.08990)

Data: Prabowo, A. et al. (2025). BTS: Building Timeseries dataset. Figshare,
[doi:10.6084/m9.figshare.28705559.v3](https://doi.org/10.6084/m9.figshare.28705559.v3).
Licence: CC BY 4.0.

Barid reads the three Brick models and their metadata, not the raw time series. A store built
from Site A fails two store checks, so it is not committed; `stores/README.md` explains why
and how to load it yourself with the `brick-import` extension.

### D004: LBNL fault detection and diagnostics data sets

Granderson, J., Lin, G., Chen, Y. et al. (2023). A labeled dataset for building HVAC systems
operating in faulted and fault-free states. *Scientific Data* 10, 342.
[doi:10.1038/s41597-023-02197-w](https://doi.org/10.1038/s41597-023-02197-w)

Data: LBNL FDD Data Sets, single-duct AHU (SDAHU), Open Energy Data Initiative,
[doi:10.25984/1881324](https://doi.org/10.25984/1881324). Licence: CC BY 4.0.

Granderson, J., Lin, G., Harding, A., Im, P. and Chen, Y. (2020). Building fault detection
data to aid diagnostic algorithm creation and performance testing. *Scientific Data* 7, 65.
[doi:10.1038/s41597-020-0398-6](https://doi.org/10.1038/s41597-020-0398-6). Inventory:
[doi:10.6084/m9.figshare.11752740.v3](https://doi.org/10.6084/m9.figshare.11752740.v3),
CC0 1.0.

Barid uses one SDAHU scenario per fault type plus the fault-free year, extracted from the
archive by HTTP range requests. The SDAHU data is **simulated**.

### D005: Doha weather, ERA5 through Open-Meteo

Hersbach, H., Bell, B., Berrisford, P. et al. (2023). ERA5 hourly data on single levels from
1940 to present. Copernicus Climate Change Service (C3S) Climate Data Store.
[doi:10.24381/cds.adbb2d47](https://doi.org/10.24381/cds.adbb2d47)

Hersbach, H. et al. (2020). The ERA5 global reanalysis. *Quarterly Journal of the Royal
Meteorological Society* 146, 1999-2049. [doi:10.1002/qj.3803](https://doi.org/10.1002/qj.3803)

Served by the Open-Meteo historical weather API: Zippenfenig, P. (2023). Open-Meteo.com
Weather API. [doi:10.5281/zenodo.7970649](https://doi.org/10.5281/zenodo.7970649).
Licence: CC BY 4.0 (Open-Meteo) and the Copernicus ERA5 licence.

Attribution, as both licences require:

> Weather data by Open-Meteo.com. Contains modified Copernicus Climate Change Service
> information.

Barid reads the point 25.2854 N, 51.5310 E (ERA5 cell 25.25 N, 51.50 E) for 2024 and 2025.
NASA POWER is downloaded as a cross-check only; nothing derived from it is committed.

### D006: Overture Maps buildings

Overture Maps Foundation, release 2026-11-18.0, buildings theme. Licence: ODbL 1.0, with
CDLA-Permissive-2.0 sources. Share-alike, so local use only; nothing is committed.

### D007: Qatar University dataset (QUD)

The repository declares no licence. Local use only; nothing is committed.

## Schemas and rules

* **Brick.** Balaji, B. et al. (2016). Brick: Towards a Unified Metadata Schema For
  Buildings. *BuildSys '16*, 41-50.
  [doi:10.1145/2993422.2993577](https://doi.org/10.1145/2993422.2993577). The ontology
  (<https://brickschema.org>) is BSD 3-Clause. [`brick_classes.json`](../src/barid/twin/brick_classes.json)
  is a class table derived from the Brick 1.2.1, 1.4.4 and 1.5.0 release files.
* **RealEstateCore (REC).** The Brick release files include REC classes
  (<https://github.com/RealEstateCore/rec>), BSD-licensed since REC 4.0.
* **APAR fault rules.** House, J. M., Vaezi-Nejad, H. and Whitcomb, J. M. (2001). An expert
  rule set for fault detection in air-handling units. *ASHRAE Transactions* 107(1). Rule
  numbering, operating modes and recommended parameters as given in Schein, J. (2006).
  *Results from field testing of embedded air handling unit and variable air volume box
  fault detection tools.* NISTIR 7365, National Institute of Standards and Technology.
  [doi:10.6028/NIST.IR.7365](https://doi.org/10.6028/NIST.IR.7365). A work of the US
  government. Where each rule comes from is in
  [`queries/rules/PROVENANCE.md`](../queries/rules/PROVENANCE.md). No text from ASHRAE
  Guideline 36 is reproduced.
* **M&V conversion factors.** The plant efficiency (0.90 kW/TR), grid emission factor and
  illustrative tariff, with their sources, are in
  [`src/barid/mv/impact.py`](../src/barid/mv/impact.py) and are written onto every Outcome.

## Data cards for the committed stores

Every committed bundle carries its title, licence and sources in a `Bundle` node:

```bash
relate --load stores/qa-doh-campus.rl -c "MATCH (b:Bundle) RETURN b.title, b.licence, b.sources"
```

### `qa-doh-campus.rl`

| | |
|---|---|
| **What it is** | QA-DOH Campus, a fictional four-building campus in Doha on a district cooling loop, with two years (2024 and 2025) of simulated hourly cooling and occupancy and five planted faults |
| **Holds** | 4,459 nodes and 5,917 relationships: one plant, thermal storage, 4 ETS, 7 AHUs, 6 FCUs, 26 VAV boxes, 32 zones, 82 rooms, 110 points, 10 meters, 8 operating schedules, 234 courses with 1,122 weekly meetings, 28 calendar events, 3,655 daily load profiles, 6 rules with 149 faults, intervention I1 and its Outcome, and the ledger of the six recorded agent sessions (21 judgments, 40 query runs, 21 proposed interventions) |
| **Time series** | `stores/timeseries/qa-doh-campus/`: hourly `points.parquet`, `meters.parquet`, `weather.parquet` and the stream index `streams.csv` |
| **Source** | Authored by Barid ([`doha_campus.yaml`](../src/barid/twin/scenarios/doha_campus.yaml)); simulated by `barid.twin.simulate` from ERA5 weather (D005) |
| **Licence** | CC BY 4.0. Weather data by Open-Meteo.com; contains modified Copernicus Climate Change Service information |
| **Not** | Measured data, or a real university. Its savings, CO2 and money figures demonstrate the method only |
| **Build** | `barid stores build qa-doh-campus` (needs only the repository) |

### `bdg2-<client>.rl` (seven)

| | |
|---|---|
| **What it is** | One federated-learning client per store: `bull_edu`, `bull_other`, `cockatoo`, `eagle`, `fox_edu`, `fox_other`, `panther` |
| **Holds** | A Site with its buildings, each building's chilled-water meter and ETS, and typical-day load-shape vectors; the Site records source and licence |
| **Source** | Building Data Genome 2, Zenodo v1.0 (D001); five sites in the United States |
| **Licence** | CC BY 4.0. Contains data from Miller et al. (2020) |
| **Not** | Gulf buildings. No store holds another client's data |
| **Build** | `barid data fetch D001 --variant zenodo-v1.0`, then `barid stores build bdg2-<client>` |

### `federation.rl`

| | |
|---|---|
| **What it is** | Provenance of the federated-learning experiment |
| **Holds** | The 7 clients with their standardised signatures, 500 training rounds, 507 model versions with metrics and lineage, client similarity; weights are identified by SHA-256 and not stored |
| **Source** | Derived from the BDG2 client runs (D001) |
| **Licence** | CC BY 4.0, derived from BDG2 v1.0 |
| **Not** | A store of readings or model weights |
| **Build** | `barid federated run`, or `barid stores build federation` |

### `lbnl-ahu.rl`

| | |
|---|---|
| **What it is** | LBNL's single-duct AHU: its Brick topology and 30 points (one AHU, five VAV boxes and zones, the chiller), and the fault cases the rules found, each scored against LBNL's labels |
| **Source** | LBNL FDD data sets, SDAHU (D004) |
| **Licence** | CC BY 4.0. Contains data from Granderson et al. (2023) |
| **Not** | Measured data: SDAHU is simulated |
| **Build** | `barid stores build lbnl-ahu` |

Sizes and per-client counts are in [stores/README.md](../stores/README.md).
