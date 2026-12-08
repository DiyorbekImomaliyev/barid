# Data

This page lists every dataset Barid reads, its citation and licence, what Barid commits from
it, and a data card for each committed store. Each dataset has a manifest in
[`src/barid/data/manifests/`](../src/barid/data/manifests/) with its source URL, licence,
pinned file sizes and SHA-256 checksums. `barid data list` shows them; `make data` downloads
and verifies them. Raw downloads go to `data/raw/` and are never committed
([ADR 0008](decisions.md#adr-0008-committed-data-is-licence-clean)).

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
| **What it is** | QA-DOH Campus, a fictional four-building campus in Doha on a district cooling loop, with simulated hourly cooling and occupancy from January 2024 to October 2026 and nine planted faults |
| **Holds** | 14,271 nodes and 15,898 relationships: one plant, thermal storage, 4 ETS, 7 AHUs, 6 FCUs, 26 VAV boxes, 32 zones, 82 rooms, 110 points, 17 meters, 9 operating schedules, 234 courses, 39 calendar events, 12,420 daily load profiles, 179 faults and 545 anomalies, 8 interventions with 2 measured outcomes (I1, I2), 16 cards, 7 notes and 3 decisions, the judgments of nine recorded agent sessions (34 judgments, 57 query runs), 329 search entries and a ledger of 66 events ([`stores/FINGERPRINTS`](../stores/FINGERPRINTS)) |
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

## Cooling in Qatar: the context the data follows

Building cooling in Qatar follows a calendar and a climate that most energy tools do not
model: an Islamic calendar that moves eleven days a year, a Friday-Saturday weekend,
government-set working hours in Ramadan, a summer ban on midday outdoor work, district
cooling, and humid air that adds load a dry-bulb thermometer cannot see. This page explains
each, gives a source for every external figure, and says where Barid models it.

### Why cooling matters here

* Kahramaa, Qatar's electricity and water utility, says air conditioning accounts for around
  60 to 70 % of the electricity used in most buildings during the summer
  ([The Peninsula, 26 July 2026](https://www.thepeninsulaqatar.com/article/26/07/2026/qatar-makes-significant-progress-in-water-power-conservation-goals)).
* A Hamad Bin Khalifa University project on a Qatar thermal comfort standard states that
  energy demand for air conditioning in buildings is directly responsible for 36 % of Qatar's
  electricity consumption
  ([HBKU, Qatar Thermal Comfort Standard project](https://elmi.hbku.edu.qa/en/projects/qatar-thermal-comfort-standard-qtcs-maximizing-comfort-to-minimiz/)).

The two figures measure different things: the share of a building's own use in summer, and the
share of national consumption over the year.

### The Islamic calendar: Ramadan and Eid

Ramadan and the two Eids follow the lunar Hijri calendar, so they move about eleven days
earlier each Gregorian year. In 2025 Ramadan began on 1 March and Eid al-Fitr fell on 30 March.

* **Ramadan working hours.** For Ramadan 2025, official working hours were five hours a day,
  9am to 2pm, set by the General Secretariat of the Council of Ministers
  ([Gulf Times, 26 February 2025](https://gulf-times.com/article/701048/qatar/ramadan-working-hours-announced)).
  A building that keeps its normal schedule through Ramadan cools empty rooms every
  afternoon.
* **Eid.** Offices and campuses close for several days around each Eid; government closures
  are set by decree each year and are often longer than the three days of the festival.

**In Barid.** `barid.features.calendar` computes Ramadan and Eid from the Umm al-Qura
calendar and overrides them with announced Qatari dates where Barid has a source
([`calendar_overrides.yaml`](../src/barid/features/calendar_overrides.yaml) lists them). The
campus graph has `Event` nodes for every Ramadan, Eid and public holiday, and each building's
`OperatingSchedule` has Ramadan hours of 09:00 to 14:00. The campus timetable compresses
every class into that window in Ramadan. Planted fault S5 is an air handler left on its
normal schedule in Ramadan 2025; the `ahu_cooling_ramadan_offhours` rule finds it by asking
the graph which days are Ramadan working days and what hours the unit should keep.

Query 2 in the [README](../README.md#3-queries-to-try) shows the effect in the data: the days
whose 24-hour load shape is closest to a Ramadan Monday are all Ramadan days.

### The Friday-Saturday weekend

Qatar's weekend is Friday and Saturday, as in Oman, Bahrain and Kuwait
([The National, 7 December 2021](https://www.thenationalnews.com/mena/2021/12/07/when-is-the-weekend-in-the-arab-world)).
A tool that assumes Saturday and Sunday reads Friday's empty building as a fault and Sunday's
working day as waste.

**In Barid.** The weekend is a property of the region (`QATAR` in `barid.features.calendar`),
and the campus Site records its weekend days (`weekend_dows`). The campus library keeps Saturday
hours in term, so its weekend is Friday only; its `OperatingSchedule` says so, and the
weekend rule reads the schedule rather than assuming one weekend for every building. Planted
fault S3 is an air handler running through the weekend for three months; the weekend rule
finds it with no false alarms.

### The summer midday outdoor-work ban

Ministerial Decision No. 17 of 2021 bans outdoor work from 10:00 to 15:30 between 1 June and
15 September, and requires all work to stop when the wet-bulb globe temperature exceeds
32.1 °C. It replaced the 2007 rule, which covered 11:30 to 15:00 from 15 June to 31 August
([ILO, 27 May 2021](https://www.ilo.org/resource/news/new-legislation-qatar-provides-greater-protection-workers-heat-stress)).
The same window applies in 2026
([The Peninsula, 31 May 2026](https://www.thepeninsulaqatar.com/article/31/05/2026/regulated-outdoor-summer-working-hours-come-into-force-on-june-1-in-qatar)).

**In Barid.** The ban is an `Event` of kind `outdoor_work_ban` in the campus graph, with its
daily window. The campus simulation does not change any load for it; the event is context
the agent and future rules can read (for example, maintenance crews indoors at midday).

### District cooling and energy transfer stations

Much of Doha's cooling comes from district plants: central chillers that pump chilled water to
many buildings. Each building takes it through an energy transfer station (ETS), a heat
exchanger between the network and the building's own loop.

* Qatar has about 70 district cooling plants with a combined installed capacity of about
  1.15 million refrigeration tons, and Kahramaa says district cooling reduces electricity use
  by 30 to 40 % against conventional systems
  ([Gulf Times, 18 May 2026](https://www.gulf-times.com/article/725732/qatar/district-cooling-helps-reduce-electricity-usage)).
* Kahramaa's district cooling department gives the electricity used per ton-hour of cooling as
  0.9 kWh for district cooling, 1.7 kWh for air-cooled chillers and 2.0 kWh for split and
  window units, and notes that district cooling uses 50 to 80 % more water
  ([Kahramaa, "Opportunities of DC in Qatar", district cooling workshop, 16 June 2014](https://km.qa/MediaCenter/Documents/district/KM%20CD%20_oopertunities%20in%20DC-%20KM%20DC%20Workshop%2016062014.pdf)).

A building that returns chilled water too cold (a low delta-T) makes the plant pump more
water for the same cooling. District cooling operators contract capacity in refrigeration
tons and watch delta-T at each ETS.

**In Barid.** The ETS is a first-class node (`barid:Energy_Transfer_Station`; Brick has no
class for it), between the plant (`SUPPLIES_ETS`) and the building's AHUs and fan-coil units
(`CHW_SUPPLIES`), with its contracted capacity and its supply, return and flow points. The
`ets_low_delta_t` rule watches it, and planted fault S4 is a low delta-T at the
Administration building's ETS. In the twin S4 costs no chilled water but 4,221 kWh of plant
electricity ([campus_ground_truth.md](../reports/twin/campus_ground_truth.md)), which is the
pattern a district operator cares about. M&V turns a thermal saving into plant electricity
with the 0.9 kW/TR figure above (`barid.mv.impact`). Query 1 in the README walks from a fault
at an ETS to every zone it reaches.

### Humidity and latent load

Doha is hot and, for much of the year, humid. Cooling coils must remove moisture as well as
heat, from the outdoor air brought in for ventilation and from the people inside. That latent
load depends on the air's moisture content, not its dry-bulb temperature, so a baseline that
knows only dry-bulb temperature mistakes a dry spring for a saving and a humid one for waste.

**In Barid.**

* The campus simulation removes the ventilation load from the outdoor air's enthalpy and the
  occupants' latent gain at every coil (`barid.twin.simulate`).
* The M&V of intervention I1 shows the effect. The published TOWT model and the calendar-aware
  model use dry-bulb temperature only, and their baselines miss Guideline 14 (CV(RMSE) 79.2 %
  and 37.8 %). Adding outdoor humidity ratio as a covariate brings the baseline to 24.1 %, and
  it is the model recorded. The report also explains why that candidate was added: spring 2025
  was markedly drier than spring 2024 at similar dry-bulb temperatures
  ([campus_I1.md](../reports/mv/campus_I1.md)).
* On LBNL's data, a supply-air sensor bias and a leaking cooling valve are found on 1 % of
  summer days, because both are observable only when the cooling coil is shut, and in summer
  it rarely is. In Doha's climate those faults need other evidence, such as chilled-water
  energy at the ETS ([lbnl_eval.md](../reports/fdd/lbnl_eval.md)).

### What Barid cannot show

The metered buildings Barid uses (Building Data Genome 2) are in the United States. The
Ramadan, Eid, weekend and work-ban effects appear only on the simulated campus. They show
that Barid can represent and reason about them, not how large they are in real Doha
buildings.
