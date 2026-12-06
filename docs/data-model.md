# Data model

Every node label and relationship type Barid uses is defined once, in
[`src/barid/schema/vocabulary.py`](../src/barid/schema/vocabulary.py). The graph type that
Relate enforces is in [`graph_type.cypher`](../src/barid/schema/graph_type.cypher), and the
indexes in [`schema.cypher`](../src/barid/schema/schema.cypher). Schema version: 2.1.0
(`barid version`).

The model is Brick-aligned ([ADR 0004](adr/0004-brick-aligned-graph-type.md)). Raw time
series are not in the graph ([ADR 0002](adr/0002-graph-for-context-parquet-for-series.md)).

## Overview

```mermaid
flowchart LR
  Plant[CoolingPlant] -- SUPPLIES_ETS --> ETS
  TES[ThermalStorage] -- BUFFERS --> Plant
  ETS -- SERVES_BUILDING --> Building
  ETS -- CHW_SUPPLIES --> AHU
  ETS -- CHW_SUPPLIES --> FCU
  AHU -- FEEDS --> VAV
  VAV -- SERVES --> Zone
  FCU -- SERVES --> Zone
  Building -- LOCATED_AT --> Site
  Building -- HAS_FLOOR --> Floor -- HAS_ZONE --> Zone -- HAS_ROOM --> Room
  Course -- SCHEDULED_IN --> Room
  Event -- AFFECTS --> Site
  Meter -- METERS --> Building
  Meter -- HAS_DAY --> DayProfile
  Point -- POINT_OF --> AHU
  Fault -- ON --> AHU
  Fault -- DETECTED_BY --> Rule
  Fault -- SYMPTOM_IN --> Zone
  Judgment -- ABOUT --> Fault
  Judgment -- EVIDENCED_BY --> QueryRun
  Judgment -- RECOMMENDS --> Intervention
  Intervention -- APPLIED_TO --> Zone
  Intervention -- VERIFIED_BY --> Outcome
```

The diagram shows one representative endpoint for each multi-endpoint type; the tables below
list them all.

## Node labels

Every label has `id :: STRING IS KEY`. Brick-mapped nodes also carry `brick_class`, the
compact name of their Brick class (for example `HVAC_Zone`).

### Place

| Label | Brick class | Notable properties |
|---|---|---|
| `Site` | `brick:Site` | `name`, `tz` (the campus uses `Asia/Qatar`), `lat`, `lon`; the campus adds `weekend_dows`, `simulated` and `provenance`, and BDG2 sites `source` and `licence` |
| `Building` | `brick:Building` | `name`, `use_type`, `floor_area_m2` |
| `Floor` | `brick:Floor` | `level` |
| `Zone` | `brick:HVAC_Zone` | `setpoint_c` |
| `Room` | `brick:Room` | `area_m2`, `capacity` |
| `WeatherStation` | `brick:Weather_Station` | the ERA5 grid point the site uses |

### Cooling plant and HVAC equipment

| Label | Brick class | Notable properties |
|---|---|---|
| `CoolingPlant` | `brick:Chilled_Water_Plant` | `capacity_tr` |
| `ETS` | `barid:Energy_Transfer_Station` | `contracted_tr` |
| `Chiller` | `brick:Chiller` | `capacity_kw` |
| `ThermalStorage` | `brick:Thermal_Energy_Storage` | `capacity_tr_h` |
| `AHU` | `brick:AHU` | |
| `VAV` | `brick:VAV` | |
| `FCU` | `brick:FCU` | |
| `Point` | `brick:Point` (and subclasses in `brick_class`) | `stream_id`, the column of its series in Parquet; `part` and `part_class` when the point belongs to a part of the equipment (a fan or a coil) |
| `Meter` | `brick:Meter` | `kind` (`chilledwater` in `kWh_th`, `electricity` in `kWh`), `unit`, `stream_id` |

### Use, calendar and behaviour

| Label | Meaning | Notable properties |
|---|---|---|
| `Course` | A taught course in the timetable | its weekly meetings are `SCHEDULED_IN` relationships |
| `Event` | A calendar period that affects the site | `kind`: `academic_term`, `ramadan`, `eid`, `public_holiday`, `holiday`, `outdoor_work_ban` |
| `OperatingSchedule` | The hours a building's equipment is meant to keep, by day type | `precedence` (how a date's day type is resolved), and start and end minutes per day type (`term`, `ramadan`, `saturday`, `break`, `closed`); a version introduced or retired by a schedule change also has `effective_from` or `effective_until` (DATE); a schedule with a setback has `<day type>_setback_c`, the setpoint a zone nobody occupies all day is held at within that day type's hours |
| `DayProfile` | One meter on one day | `day`, `dow`, `day_type`, `season`, `building`, `kwh` (the day's total), `peak_kwh`, `shape :: VECTOR<FLOAT32>(24)`: each hour's share of the day's total |

`DayProfile` ids are `<meter id>:<YYYY-MM-DD>`, for example `LH-M-CHW:2025-03-10`.

### Diagnostics

| Label | Meaning | Notable properties |
|---|---|---|
| `Rule` | A fault-detection rule from `queries/rules/` | `title` |
| `Fault` | One fault episode a rule found | `rule_id`, `status` (`open` or `resolved`), `severity`, `severity_level`, `first_seen`, `last_seen`, `resolved_at`, `days`, `magnitude`, `unit`, `code`, `note`, `diagnosis` |

### The judgment ledger

| Label | Meaning | Notable properties |
|---|---|---|
| `Judgment` | One finding of an agent session, written by the harness | `claim`, `model`, `confidence`, `status`, `prompt_hash`, `session`, `question`, the severity and estimate copied in by code; after grading, `outcome_verdict`, `measured_kwh` and `graded_at` |
| `QueryRun` | One catalogue query the session ran | `query_id`, `params_json`, `row_count`, `rows_hash` (the digest of its columns and rows) |
| `Intervention` | A proposed or approved change | `action`, `status`, `start`; one the twin's operator approved also has `kind` (`zone_standby`, `schedule_change`) and its M&V plan; one the agent proposed also has `measure`, `estimate_id` and `proposed_by` |
| `Outcome` | M&V's record of an intervention's saving | `saved_kwh` (required), `ci_low`, `ci_high`, `verdict`, `verdict_reason`, the baseline's Guideline 14 statistics (`cv_rmse`, `nmbe`, `fsu_68`, ...), `saved_kwh_elec`, `saved_tco2`, `saved_qar`, the conversion factors and their sources (`impact_assumptions`), `simulated` |

### Federation store

| Label | Meaning |
|---|---|
| `Federation` | The signature definition and standardiser every client applies |
| `Client` | One participant, with its standardised signature vector and cluster |
| `FedRound` | One aggregation round |
| `ModelVersion` | The model a round produced, with metrics; weights stay outside the graph, identified by `weights_sha256` |

### Search

| Label | Meaning |
|---|---|
| `SearchEntry` | One per searchable node (a room, a unit, a finding, a rule, a card), written from the graph with the store by `barid.agent.search`: its `kind`, `title`, the `text` full-text search reads and the hashed 384-dimension `embedding` of its name. It `DESCRIBES` that node and is not `Addressable`: it describes the twin rather than belongs to it |

### Imported Brick models and provenance

| Label | Meaning |
|---|---|
| `Equipment`, `Location`, `Collection`, `Entity` | Imported Brick entities with no more specific Barid label keep their Brick category |
| `Bundle` | The store's provenance, stamped at build time: `title`, `licence`, `sources`, `schema_version`, Barid and Relate versions |

## Relationship types

Relate's graph type allows one endpoint pair per declared relationship type, so each
physical hop has its own type. "Declared" types are enforced by the graph type; the others
are checked by `queries/checks/`.

| Type | From | To | Brick | Declared |
|---|---|---|---|---|
| `LOCATED_AT` | Building | Site | `hasPart` (reversed) / `hasLocation` | yes |
| `NEAREST_STATION` | Site | WeatherStation | | yes |
| `HAS_FLOOR` | Building | Floor | `hasPart` | yes |
| `HAS_ZONE` | Floor | Zone | `hasPart` | yes |
| `HAS_ROOM` | Zone | Room | `hasPart` | yes |
| `SUPPLIES_ETS` | CoolingPlant | ETS | `feeds` | yes |
| `SERVES_BUILDING` | ETS | Building | `feeds` | yes |
| `BUFFERS` | ThermalStorage | CoolingPlant | | yes |
| `CHW_SUPPLIES` | Chiller, ETS | AHU, FCU | `feeds` | no |
| `FEEDS` | AHU | VAV | `feeds` | yes |
| `SERVES` | VAV, FCU | Zone | `feeds` | no |
| `POINT_OF` | Point | equipment or space | `isPointOf` | no |
| `METERS` | Meter | Building, CoolingPlant, Chiller, ETS, AHU | `meters` | no |
| `HAS_DAY` | Meter | DayProfile | | yes |
| `HAS_OPERATING_SCHEDULE` | Building | OperatingSchedule | | yes |
| `FOLLOWS_SCHEDULE` | AHU, FCU | OperatingSchedule | | no; optional `from`, `until` (DATE) |
| `SCHEDULED_IN` | Course | Room | | yes, with `dow`, `start_min`, `end_min` |
| `AFFECTS` | Event | Site | | yes |
| `DETECTED_BY` | Fault | Rule | | yes |
| `ON` | Fault | the equipment or zone at fault | | no |
| `SYMPTOM_IN` | Fault | Zone | | no |
| `ABOUT` | Judgment | any entity or fault | | no |
| `EVIDENCED_BY` | Judgment | QueryRun | | yes |
| `RECOMMENDS` | Judgment | Intervention | | yes |
| `APPLIED_TO` | Intervention | any entity | | no |
| `VERIFIED_BY` | Intervention | Outcome | | yes |
| `INCLUDED` | FedRound | Client | | yes |
| `TRAINED_IN` | ModelVersion | FedRound | | yes |
| `DERIVED_FROM` | ModelVersion | ModelVersion | | yes |
| `USES_MODEL` | Client | ModelVersion | | yes |
| `SIMILAR_TO` | Client | Client | | yes, with `score` |
| `MEMBER_OF` | Client | Federation | | no |
| `HAS_PART` | imported entity | imported entity | `hasPart`, other than the place hierarchy | no |
| `LOCATED_IN` | equipment or point | location | `hasLocation` | no |
| `SUPPLIES` | imported entity | imported entity | `feeds`, other than the hops above | no |
| `DESCRIBES` | SearchEntry | the Addressable node it makes searchable | | yes |

### Schedule versions

`FOLLOWS_SCHEDULE` is versioned. Its `from` and `until` properties are DATE values, both
inclusive, and a missing bound is unbounded, so an edge with neither is in force on every
date. At most one edge of a unit is in force on any date (`check_schedule_versions`), and the
calendar fault rules judge each local date by that edge. A work order that changes a unit's
hours or setpoints closes its old edge on the eve of the change and opens one to a new
`OperatingSchedule` node. On the campus, intervention I2 moves LH-AHU-1 and LH-AHU-2 from
`QA-DOH-LH:SCHEDULE:teaching` (`until: 2026-01-03`) to
`QA-DOH-LH:SCHEDULE:teaching_break_setback` (`from: 2026-01-04`): the same hours, with
`break_setback_c: 28.0`. I2's `param_change` says what the version changes (`setpoint`).

## Indexes

| Index | On | Used for |
|---|---|---|
| `point_stream`, `meter_stream` | `Point.stream_id`, `Meter.stream_id` | joining a series back to its point or meter |
| `day_profile_day` | `DayProfile.day` | date-range lookups |
| `fault_status`, `judgment_status` | `Fault.status`, `Judgment.status` | open faults, ungraded judgments |
| `day_profile_shape` (vector, 24 dimensions, cosine) | `DayProfile.shape`, with filter properties `building`, `season`, `dow` | days with a similar load shape ([`agent_similar_days`](../queries/catalog/agent_similar_days.cypher)) |
| `fault_text` (full-text) | `Fault.code`, `Fault.note` | searching fault diagnoses ([`fdd_fault_search`](../queries/catalog/fdd_fault_search.cypher)) |
| `search_entry_text` (full-text, `standard-folding`) | `SearchEntry.text` | the words list of search ([`agent_search`](../queries/catalog/agent_search.cypher)) |
| `search_entry_embedding` (vector, 384 dimensions, cosine) | `SearchEntry.embedding`, with filter property `kind` | the vector list of search ([`agent_search`](../queries/catalog/agent_search.cypher)) |
| `feedback_text` (full-text, `standard-folding`) | `Feedback.text` | the notes list of search ([`agent_search`](../queries/catalog/agent_search.cypher)) |
| `client_signature` (vector, federation store) | `Client.signature` | nearest clients by building signature ([`fl_similar_clients`](../queries/catalog/fl_similar_clients.cypher)) |

## The Brick mapping

`barid.twin.brick` maps a Brick model (Brick 1.2 to 1.5, with REC) onto this model. It reads
each Brick relationship together with the Barid labels at its two ends and picks the hop it
denotes:

| Brick relationship | Endpoints (Barid labels) | Barid type |
|---|---|---|
| `feeds` / `isFedBy` | AHU to VAV | `FEEDS` |
| | Chiller or plant to AHU or FCU | `CHW_SUPPLIES` |
| | equipment to Zone or Room | `SERVES` |
| | anything else | `SUPPLIES` |
| `hasPart` / `isPartOf` | Site to Building | `LOCATED_AT` (reversed) |
| | Building to Floor | `HAS_FLOOR` |
| | Floor to Zone | `HAS_ZONE` |
| | Zone to Room | `HAS_ROOM` |
| | anything else | `HAS_PART` |
| `hasLocation` / `isLocationOf` | Building to Site | `LOCATED_AT` |
| | anything else | `LOCATED_IN` |
| `hasPoint` / `isPointOf` | Point to owner | `POINT_OF` |
| `meters` / `isMeteredBy` | Meter to metered entity | `METERS` |

Labels are chosen by the most specific Brick or REC class an entity descends from, using a
committed class table ([`brick_classes.json`](../src/barid/twin/brick_classes.json), 1,847
classes from Brick 1.2.1, 1.4.4 and 1.5.0). The parser executes and fetches nothing:
`owl:imports` is ignored. A point on an equipment part (a fan or coil inside an AHU) is
attached to the host equipment with `part` and `part_class` set, which is the shape the fault
rules read.

`barid twin brick-export` writes a mapped model as interchange JSON, and the
[`brick-import`](../extensions/brick-import/) Relate extension loads it into a store
(`relate run brick-import`). Coverage over every Mortar, BTS and LBNL model is in
[reports/twin/brick_coverage.md](../reports/twin/brick_coverage.md).

## The `barid:` extension

Namespace: `https://barid.dev/schema#`. It names what Brick has no class for:

* `barid:Energy_Transfer_Station`: the heat exchanger station between a district cooling
  network and a building's chilled-water loop. Its points (chilled-water supply and return
  temperature, flow) and its contracted capacity in refrigeration tons are what the
  `ets_low_delta_t` rule and the district cooling queries read.
* The ledger labels (`Judgment`, `QueryRun`, `Intervention`, `Outcome`), the federation labels
  (`Federation`, `Client`, `FedRound`, `ModelVersion`), `OperatingSchedule`, `Course`,
  `Event`, `DayProfile`, `Rule`, `Fault` and `Bundle`, which describe Barid's own records
  rather than building equipment.

## Checks

The checks in [`queries/checks/`](../queries/checks/) return violations, so zero rows means
pass. `barid check-stores` runs every check on every committed bundle and exits 1 on any
violation; CI runs it on every push.

| Check | Invariant |
|---|---|
| `check_building_without_cooling_source` | Every building is served by an energy transfer station or a chiller |
| `check_zone_without_supply` | Every zone is reachable from a cooling source |
| `check_vav_without_zone` | Every VAV box serves at least one zone |
| `check_room_without_zone` | Every room belongs to an HVAC zone |
| `check_point_without_stream` | Every point has a stream id and belongs to something |
| `check_meter_unattached` | Every meter measures a building or a plant |
| `check_day_profile_dimension` | Every day profile has a 24-value shape |
| `check_fault_resolution` | A fault's status and `resolved_at` agree |
| `check_schedule_versions` | A unit's `FOLLOWS_SCHEDULE` edges never overlap and none has `from` after `until` |
| `check_search_entry_target` | Every search entry describes exactly one node |
