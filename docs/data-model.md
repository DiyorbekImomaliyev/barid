# Data model

This page is the reference for the graph Barid builds: every label, relationship type, key and
index, by sub-graph. Read it before you write a query, a rule or an importer.

<!-- BEGIN GENERATED: version -->
Schema version: **2.1.0** (`barid.schema.SCHEMA_VERSION`; `barid version` prints it).
<!-- END GENERATED: version -->

The tables marked "generated" are written from the schema source by
[`scripts/data_model_tables.py`](../scripts/data_model_tables.py), and
[`tests/test_docs_architecture.py`](../tests/test_docs_architecture.py) fails when they differ
from it. The same test checks every edge of every diagram below against the allowed pairs.

## Where the schema lives

| File | What it decides | What enforces it |
|---|---|---|
| [`vocabulary.py`](../src/barid/schema/vocabulary.py) | Every label and relationship type of a site store, and the Brick class of each Brick-mapped label | Code refers to the `Label` and `Rel` constants, so a typo fails at import |
| [`graph_type.cypher`](../src/barid/schema/graph_type.cypher) | Keys, property types, required properties, and the endpoints of every type with one pair | Relate, on every write ([`tests/test_schema.py`](../tests/test_schema.py)) |
| [`undeclared_endpoints.cypher`](../queries/checks/undeclared_endpoints.cypher) | The allowed pairs of the types that join several pairs | `barid check-stores` in CI ([`ci.yml`](../.github/workflows/ci.yml), job `graph-checks`) |
| [`schema.cypher`](../src/barid/schema/schema.cypher) | Range, full-text and vector indexes | `tests/test_schema.py::test_every_index_in_the_script_exists` |
| [`labels.py`](../src/barid/schema/labels.py) | `primary_label` and the shared `Addressable` label | Checks `primary_label` and `addressable_missing` |
| [`portfolio_graph_type.cypher`](../src/barid/schema/portfolio_graph_type.cypher), [`portfolio.py`](../src/barid/schema/portfolio.py) | The portfolio store's own contract | Checks `portfolio_aggregates_only`, `portfolio_links_back`, `portfolio_tallies` |
| [`queries/checks/`](../queries/checks/) | Every other invariant, as a query that returns violations | `barid check-stores` on every committed store; `tests/test_checks.py` gives each check a defect it must report |

The model is Brick-aligned ([ADR 0004](decisions.md#adr-0004-a-brick-aligned-schema-enforced-by-relates-graph-type)). Raw time series
are not in the graph: they stay in Parquet, and a `Point` or `Meter` names its column in
`stream_id` ([ADR 0002](decisions.md#adr-0002-the-graph-holds-context-parquet-holds-the-raw-series)).

## Rules that hold in every store

| Rule | Where it is held |
|---|---|
| Every label has `id :: STRING IS KEY`; the graph type is the only place keys are declared | [`graph_type.cypher`](../src/barid/schema/graph_type.cypher); `tests/test_schema.py::test_unique_ids_are_enforced_after_reapply` |
| Every node with an id also carries `:Addressable`, whose key makes an id unique across labels; the bundle and the search entries are the two exceptions | `barid.schema.labels.stamp_labels`; `tests/test_schema.py::test_stamp_labels_refuses_an_id_two_nodes_share`; check `addressable_missing` |
| An id lookup is one index seek on that key | `tests/test_schema.py::test_an_id_lookup_is_one_seek_on_the_addressable_key` |
| Every node states its most specific label in `primary_label`, because label order is not stable on a node with two labels | `barid.schema.labels.primary_label`; `tests/test_schema.py::test_primary_label_is_the_most_specific`; check `primary_label` |
| A second label is written explicitly: `:GuestRoom:Room`, `:Fault:Finding`, `:Anomaly:Finding`, `:DataGap:Finding` | `tests/test_schema.py::test_two_label_nodes_meet_declared_endpoints`; checks `guest_room_is_room`, `finding_has_label` |
| The graph type is open: undeclared labels and properties are allowed, declared ones are enforced | [`graph_type.cypher`](../src/barid/schema/graph_type.cypher) header; `tests/test_schema.py::test_graph_type_rejects_invalid_writes` |
| Event times are `ZONED DATETIME`; calendar days are `DATE` | [`graph_type.cypher`](../src/barid/schema/graph_type.cypher) header |
| One property name has one type in every store | The browser wire format refuses a second type (`tests/export/test_export_committed.py::test_the_committed_store_exports`); `tests/stores/test_portfolio.py::test_a_property_has_the_type_the_site_stores_give_it` |

The tables list the properties the graph type declares. A store holds more (the campus `Site`
also has `lat`, `lon` and `weekend_dows`, for example), because the graph type is open.

## Stores and their graph types

| Store | Graph type | Builder |
|---|---|---|
| `qa-doh-campus`, `qa-doh-campus-2025` (simulated) | site | [`barid.twin.build`](../src/barid/twin/build.py) |
| `qa-doh-hotel` (simulated) | site | [`barid.twin.hotel.build`](../src/barid/twin/hotel/build.py) |
| `bdg2-<client>` (seven real-meter clients) and `federation` | site | [`barid.federated.build`](../src/barid/federated/build.py) |
| `lbnl-ahu` (simulated by LBNL) | site | [`barid.fdd.lbnl_store`](../src/barid/fdd/lbnl_store.py) |
| `qa-doh-portfolio` | portfolio | [`barid.stores.portfolio`](../src/barid/stores/portfolio.py) |

The list is [`barid.stores.registry`](../src/barid/stores/registry.py); `barid stores list` prints
it. [ADR 0010](decisions.md#adr-0010-one-store-per-site-plus-a-portfolio-store) says why there is one store per
site and one portfolio.

## The sub-graphs

Each diagram shows one sub-graph. Node names are labels; a solid edge is a relationship type; a
dotted "is also" edge is a second label on the same node.

### Place, plant and telemetry

```mermaid
flowchart LR
  Building -- LOCATED_AT --> Site
  Site -- NEAREST_STATION --> WeatherStation
  Building -- HAS_FLOOR --> Floor
  Floor -- HAS_ZONE --> Zone
  Zone -- HAS_ROOM --> Room
  GuestRoom -. is also .-> Room
  CoolingPlant -- SUPPLIES_ETS --> ETS
  ThermalStorage -- BUFFERS --> CoolingPlant
  ETS -- SERVES_BUILDING --> Building
  ETS -- CHW_SUPPLIES --> AHU
  ETS -- CHW_SUPPLIES --> FCU
  ETS -- CHW_SUPPLIES --> MAU
  AHU -- FEEDS --> VAV
  VAV -- SERVES --> Zone
  FCU -- SERVES --> Zone
  MAU -- SERVES --> Zone
  Point -- POINT_OF --> AHU
  Meter -- METERS --> Building
  Meter -- HAS_DAY --> DayProfile
```

A district-cooled site reaches its rooms through one chain: plant, energy transfer station (ETS),
building, air handler (AHU) or fan coil (FCU), zone, room. Relate allows one endpoint pair per
declared relationship type, so each hop has its own type. `CHW_SUPPLIES` and `SERVES` join
several pairs and are held by the check `undeclared_endpoints`. A `DayProfile` is one meter on one
day: the day's total and its 24-hour shape as `VECTOR<FLOAT32>(24)`, the input of the
`day_profile_shape` vector index.

### Use and calendar: timetable, stays and schedules

```mermaid
flowchart LR
  Course -- SCHEDULED_IN --> Room
  Event -- AFFECTS --> Site
  Event -- BOOKS --> Room
  RoomStay -- IN_ROOM --> Room
  GuestRoom -. is also .-> Room
  Building -- HAS_OPERATING_SCHEDULE --> OperatingSchedule
  AHU -- FOLLOWS_SCHEDULE --> OperatingSchedule
  FCU -- FOLLOWS_SCHEDULE --> OperatingSchedule
```

Both sites answer one question the rules ask: is this space meant to be in use now? The campus
answers from its timetable (`Course` `SCHEDULED_IN` a `Room`, with `dow`, `start_min` and
`end_min`), the hotel from its stays and bookings.

**The hotel's labels.** A guest room is `:GuestRoom:Room`: it shares the room's key, so
`HAS_ROOM` and `IN_ROOM` reach it, and it adds `number`, `room_type`, `has_balcony` and the nights
its stays are known for. A `RoomStay` is one stay as the property management system (PMS) states
it: `status`, `arrive`, `depart` and an optional guest count, never a guest's identity. The check
[`no_personal_data`](../queries/checks/no_personal_data.cypher) holds every store to that: a
`RoomStay` may have only those properties, and no node or relationship anywhere may have a
property named like a guest, booking, contact, name, email, phone, passport or payment field.
An `Event` that `BOOKS` a `Room` is a function-space booking. A `MAU` (make-up air unit) feeds
corridors and kitchens.

**Schedule versions.** `FOLLOWS_SCHEDULE` is versioned by optional `from` and `until` DATE
properties, both inclusive. At most one edge of a unit is in force on any date (check
`schedule_versions`), and the calendar rules judge each local date by that edge. A work order that
changes a unit's hours closes its old edge on the eve of the change and opens one to a new
`OperatingSchedule`.

### Findings

```mermaid
flowchart LR
  Fault -. is also .-> Finding
  Anomaly -. is also .-> Finding
  DataGap -. is also .-> Finding
  Finding -- DETECTED_BY --> Rule
  Fault -- ON --> AHU
  Fault -- SYMPTOM_IN --> Zone
  Anomaly -- ON_METER --> Meter
  DataGap -- ON --> Meter
```

A finding has two labels: its kind and `Finding`. A `Fault` is a rule's persistent violation, an
`Anomaly` is unexplained energy on one meter-day, and a `DataGap` says a rule could not judge
because an input was silent or rejected. `DETECTED_BY` is declared on `Finding`, so the graph type
holds every kind to it.

### The judgment ledger and measurement

```mermaid
flowchart LR
  Judgment -- ABOUT --> Fault
  Judgment -- EVIDENCED_BY --> QueryRun
  Judgment -- RECOMMENDS --> Intervention
  Intervention -- APPLIED_TO --> Zone
  Intervention -- BOUNDED_BY --> Meter
  Intervention -- VERIFIED_BY --> Outcome
  Outcome -- MEASURED_ON --> Meter
```

A `Judgment` is one finding of an agent session. It is `EVIDENCED_BY` the `QueryRun` of each
catalogue query that backs it, and each run keeps the digest of its rows. An `Intervention` is
also the work order: its `mv_*` properties are the measurement and verification (M&V) plan frozen
at approval, and `BOUNDED_BY` names the meter that plan measures on. An `Outcome` is M&V's
measured saving, `MEASURED_ON` exactly one meter (check `outcome_measured_on`).
[ai-ml-design.md](ai-ml-design.md) explains the intervals it carries.

### The inbox and decisions

```mermaid
flowchart LR
  InboxItem -- RAISED_FOR --> Finding
  InboxItem -- COVERS --> Finding
  InboxItem -- EXPLAINED_BY --> Judgment
  Decision -- DECIDES --> InboxItem
  Decision -- AUTHORISES --> Intervention
  Decision -- SUPERSEDES --> Decision
```

A finding is on at most one card (check `one_card_per_finding`). A card that groups a hotel's
guest-room findings of one cause is `RAISED_FOR` the newest and `COVERS` the others. A
`Decision` records an approval, a dismissal or a withdrawal, with the role that made it (the
[command contract](../queries/contract/command.schema.json) asks for a role, not a person's
name). Undo is a `withdraw` decision that `SUPERSEDES` the approval; the approval stays.

### Memory and the hash-chained ledger

```mermaid
flowchart LR
  Feedback -- ABOUT --> Zone
  Feedback -- SILENCES --> Rule
  Feedback -- SUPERSEDES --> Feedback
  Feedback -- FROM --> LedgerEvent
  Feedback -- CLOSED_BY --> LedgerEvent
  LedgerEvent -- PREV --> LedgerEvent
  LedgerEvent -- RECORDS --> Decision
```

A `Feedback` node is a note a person gave about a place ("exams this week"). It is bi-temporal:
`valid_from` and `valid_to` say when the fact holds, `recorded_at` and `closed_at` say when Barid
knew it. Its provenance is in relationships, not properties: it comes `FROM` the `LedgerEvent`
that wrote it, and once closed it is `CLOSED_BY` the event that closed it. Those links are made
by [`ledger_append`](../queries/commands/ledger_append.cypher), and the check
[`feedback_provenance`](../queries/checks/feedback_provenance.cypher) holds every note to them.
A newer note from the same role `SUPERSEDES` the old one (check `supersedes_same_role`).

Each `LedgerEvent` stores `prev_hash` and its own `hash`, and links `PREV` to the event before it.
`ledger_append` appends only at the head, so a fork cannot be written; the check
`ledger_chain_shape` holds the chain's shape and `barid audit verify` recomputes every hash.
[ai-ml-design.md](ai-ml-design.md) covers how the agent reads memory and the ledger.

### Search

```mermaid
flowchart LR
  SearchEntry -- DESCRIBES --> Addressable
  Zone -. is also .-> Addressable
```

One `SearchEntry` describes each searchable node (a room, a unit, a finding, a rule, a card): its
words for the `search_entry_text` full-text index and their hashed 384-dimension embedding for the
`search_entry_embedding` vector index. It is written from the graph with the store, and it is not
`Addressable`, because it describes the twin rather than belongs to it (check
`search_entry_target`).

### The federation store

```mermaid
flowchart LR
  FedRound -- INCLUDED --> Client
  ModelVersion -- TRAINED_IN --> FedRound
  ModelVersion -- DERIVED_FROM --> ModelVersion
  Client -- USES_MODEL --> ModelVersion
  Client -- SIMILAR_TO --> Client
  Client -- MEMBER_OF --> Federation
```

The `federation` store holds provenance only: clients with their signature vectors, rounds,
model versions and lineage. Weights stay outside the graph
([ADR 0007](decisions.md#adr-0007-hand-written-federated-averaging-in-numpy)).

### The portfolio store

```mermaid
flowchart LR
  %% graph: portfolio
  Building -- LOCATED_AT --> Site
  Site -- DETAILED_IN --> SiteStore
  CoolingPlant -- SUPPLIES_ETS --> ETS
  ETS -- SERVES_BUILDING --> Building
  Site -- RUNS --> Rule
  Rule -- DIAGNOSES --> Cause
  Building -- FLAGGED_BY --> Rule
  Building -- USED --> Month
  Event -- AFFECTS --> Site
  Event -- DURING --> Month
  Intervention -- APPLIED_TO --> Building
  Intervention -- ADDRESSES --> Cause
  Intervention -- VERIFIED_BY --> MeasuredOutcome
```

The portfolio is the one graph an owner of several sites can share or push to Neo4j Aura. It has
its own graph type and holds aggregates only. Counts and kWh sit on relationships: a building
`FLAGGED_BY` a rule carries that rule's findings there, and a building that `USED` a month
carries its electricity (`kwh`) and its cooling (`cooling_kwh_th`) in that month. Every `Site` is
`DETAILED_IN` the `SiteStore` that holds its detail.

**What it leaves out:** floors, zones, rooms, equipment, points, meters, day profiles, stays,
findings, cards, notes and the ledger. The check `portfolio_aggregates_only` reports any of them,
and two tests hold the committed store to it:
`tests/stores/test_portfolio.py::test_it_holds_only_building_level_labels` and
`tests/stores/test_portfolio.py::test_no_reading_or_guest_field_is_in_it`. An M&V outcome is
shared as `MeasuredOutcome`, because the site stores hold every `Outcome` to its meter, which a
portfolio leaves behind.

## Node labels (generated)

<!-- BEGIN GENERATED: labels -->
**Place**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `Site` | `brick:Site` | `id :: STRING` (key) | `name`, `tz` |  |
| `Building` | `brick:Building` | `id :: STRING` (key) | `name`, `use_type`, `floor_area_m2`, `keys`, `stars` |  |
| `Floor` | `brick:Floor` | `id :: STRING` (key) | `level` |  |
| `Zone` | `brick:HVAC_Zone` | `id :: STRING` (key) | `setpoint_c` |  |
| `Room` | `brick:Room` | `id :: STRING` (key) | `area_m2`, `capacity` |  |
| `GuestRoom` | `barid:Guest_Room` | `number :: STRING` | `room_type`, `has_balcony`, `stays_from`, `stays_until` | a hotel guest room, always written with Room: (:GuestRoom:Room) |
| `WeatherStation` |  | `id :: STRING` (key) |  |  |

**Cooling plant and HVAC equipment**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `CoolingPlant` | `brick:Chilled_Water_Plant` | `id :: STRING` (key) | `capacity_tr` |  |
| `ETS` | `barid:Energy_Transfer_Station` | `id :: STRING` (key) | `contracted_tr` |  |
| `Chiller` | `brick:Chiller` | `id :: STRING` (key) | `capacity_kw` |  |
| `ThermalStorage` | `brick:Thermal_Energy_Storage` | `id :: STRING` (key) | `capacity_tr_h` |  |
| `AHU` | `brick:AHU` | `id :: STRING` (key) |  |  |
| `VAV` | `brick:VAV` | `id :: STRING` (key) |  |  |
| `FCU` | `brick:FCU` | `id :: STRING` (key) |  |  |
| `MAU` | `brick:Makeup_Air_Unit` | `id :: STRING` (key) | `serves_role` | make-up air: corridor fresh air, kitchen make-up air |
| `Point` | `brick:Point` | `id :: STRING` (key) | `health`, `health_since`, `last_ts`, `late_count`, `reject_count` |  |
| `Meter` | `brick:Meter` | `id :: STRING` (key), `kind :: STRING`, `unit :: STRING` | `health`, `health_since`, `last_ts`, `late_count`, `reject_count` |  |

**Occupancy and calendar context**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `Course` |  | `id :: STRING` (key) |  |  |
| `Event` |  | `id :: STRING` (key), `kind :: STRING` | `attendance` |  |
| `RoomStay` |  | `id :: STRING` (key), `status :: STRING`, `arrive :: DATE`, `depart :: DATE` | `guests` | a hotel room's stay as the PMS states it: state and a count, no identity |

**Aggregated behaviour**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `DayProfile` |  | `id :: STRING` (key), `day :: DATE`, `shape :: VECTOR<FLOAT32>(24)` | `kwh` |  |

**Diagnostics**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `Rule` |  | `id :: STRING` (key), `title :: STRING` | `safety_floor`, `phrase`, `repairs` |  |
| `Finding` |  | `id :: STRING` (key), `status :: STRING` |  |  |
| `Fault` |  | `id :: STRING` (key), `status :: STRING` | `severity`, `unscheduled_cooling_kwh`, `unscheduled_cooling_hours`, `unscheduled_cooling_meter`, `unscheduled_cooling_share`, `fan_coil_cooling_kwh`, `fan_coil_hours`, `fan_coil`, `fan_coil_capacity_kw`, `fan_coil_avoidable_kwh`, `fan_coil_avoidable_low_kwh`, `fan_coil_avoidable_high_kwh`, `fan_coil_spells`, `fan_coil_spells_compared`, `fan_coil_peers`, `fan_coil_peers_alike`, `fan_coil_calibration`, `fan_coil_calibration_meter` |  |
| `Anomaly` |  | `id :: STRING` (key), `day :: DATE`, `residual_kwh :: FLOAT`, `status :: STRING` | `band_lo`, `band_hi`, `cusum` | unexplained energy on a meter-day |
| `DataGap` |  | `id :: STRING` (key), `status :: STRING`, `reason :: STRING` |  | a rule could not judge: an input was silent or rejected |

**Judgment ledger**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `Judgment` |  | `id :: STRING` (key), `model :: STRING`, `claim :: STRING` | `recommended_action` |  |
| `QueryRun` |  | `id :: STRING` (key), `query_id :: STRING` |  |  |
| `Intervention` |  | `id :: STRING` (key), `action :: STRING`, `status :: STRING` | `start`, `mv_option`, `acts_on`, `plan_frozen_at`, `mds_kwh`, `proposed_by`, `param_name`, `param_min`, `param_max`, `param_grid`, `preview_kwh_grid`, `preview_worst_zone_c_grid`, `external_id`, `priority`, `assigned_role`, `due_date`, `failure_code`, `cause_code`, `actual_hours`, `completed_at`, `mv_plan`, `mv_plan_digest`, `mv_plan_version`, `mv_plan_history`, `mv_plan_rules`, `mv_window`, `mv_model`, `mv_features`, `mv_interval_method`, `mv_calibration` | also the work order |
| `Outcome` |  | `id :: STRING` (key), `saved_kwh :: FLOAT` | `option`, `interval_method`, `ci_low_cal`, `ci_high_cal`, `n_calibration`, `window`, `plan_version`, `plan_digest`, `calibration_set`, `calibration_report`, `calibration_coverage_pct`, `ci_low_cal_elec`, `ci_high_cal_elec`, `ci_low_real`, `ci_high_real`, `real_includes_zero`, `n_real_calibration`, `real_calibration_report`, `whole_building_meter`, `whole_building_saved_kwh`, `whole_building_saved_pct`, `whole_building_ci_low_cal`, `whole_building_ci_high_cal`, `whole_building_verdict`, `whole_building_verdict_reason`, `whole_building_ci_low_real`, `whole_building_ci_high_real`, `whole_building_real_includes_zero` |  |

**Inbox, decisions, memory and the hash-chained ledger**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `InboxItem` |  | `id :: STRING` (key), `state :: STRING`, `opened_at :: ZONED DATETIME`, `text_source :: STRING`, `rank :: INTEGER` | `updated_at`, `suppressed_by`, `rank_lowered_by`, `conflict`, `review_due`, `note_ids`, `effect_text`, `cost_usd`, `title`, `place`, `summary`, `recommended_action`, `work_order`, `severity_level`, `site`, `building`, `zone`, `unit`, `meter`, `zones`, `simulated`, `metered`, `work_order_shown`, `value_what`, `value_basis`, `value_kwh`, `value_low`, `value_high`, `value_qar`, `value_tco2`, `value_period`, `value_source`, `value_note`, `value_query`, `value_day_types`, `rooms`, `rooms_open`, `floors`, `room_names`, `shared` | one card per finding |
| `Decision` |  | `id :: STRING` (key), `kind :: STRING`, `role :: STRING`, `at :: ZONED DATETIME`, `command_id :: STRING` | `reason`, `reason_code`, `work_order`, `param_name`, `param_value` |  |
| `Feedback` |  | `id :: STRING` (key), `kind :: STRING`, `text :: STRING`, `valid_from :: ZONED DATETIME`, `recorded_at :: ZONED DATETIME`, `by_role :: STRING`, `scope :: STRING` | `valid_to`, `review_at`, `closed_at`, `closed_reason`, `closed_by` |  |
| `LedgerEvent` |  | `id :: STRING` (key), `seq :: INTEGER`, `kind :: STRING`, `subject :: STRING`, `at :: ZONED DATETIME`, `payload_json :: STRING`, `prev_hash :: STRING`, `hash :: STRING` |  |  |
| `TwinPreview` |  | `id :: STRING` (key), `target :: STRING`, `title :: STRING`, `simulated :: BOOLEAN`, `method :: STRING`, `as_of :: DATE`, `window_start :: DATE`, `window_end :: DATE`, `remedy :: STRING`, `verdict :: STRING`, `reason :: STRING`, `digest :: STRING` | `kwh`, `kwh_low`, `kwh_high`, `kwh_th`, `building_kwh`, `comfort_hours_before`, `comfort_hours_after`, `humid_hours_before`, `humid_hours_after`, `in_force`, `refused_zones` | the twin's what-if of a fix before approval: simulated, never an Outcome |

**Live operations**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `LiveState` |  | `id :: STRING` (key) | `watermark`, `committed_at`, `readings`, `rejects`, `late` |  |
| `Notice` |  | `id :: STRING` (key), `channel :: STRING`, `state :: STRING`, `receiver :: STRING`, `body_json :: STRING`, `posted_at :: ZONED DATETIME`, `attempts :: INTEGER` | `sent_at`, `error` | one channel's delivery of a card that needs a person (barid.live.notices) |

**Federation store**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `Client` |  | `id :: STRING` (key) |  |  |
| `FedRound` |  | `id :: STRING` (key), `round :: INTEGER` |  |  |
| `ModelVersion` |  | `id :: STRING` (key) | `sigma`, `clip`, `epsilon`, `delta`, `secagg` |  |
| `Federation` |  | not in the graph type |  | the signature definition and standardiser clients share |

**Imported Brick models**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `Equipment` |  | `id :: STRING` (key) |  | any other brick:Equipment (fans, pumps, coils, dampers, ...) |
| `Location` |  | `id :: STRING` (key) |  | any other brick:Location or rec:Space |
| `Collection` |  | `id :: STRING` (key) |  | brick:Collection (systems, loops) |
| `Entity` |  | `id :: STRING` (key) |  | typed with a class outside the Brick and REC hierarchies |

**Operating hours a building's equipment is meant to keep, by day type**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `OperatingSchedule` |  | `id :: STRING` (key), `name :: STRING`, `building :: STRING`, `precedence :: LIST<STRING NOT NULL>`, `closed_start_min :: LIST<INTEGER NOT NULL>`, `closed_end_min :: LIST<INTEGER NOT NULL>`, `saturday_start_min :: LIST<INTEGER NOT NULL>`, `saturday_end_min :: LIST<INTEGER NOT NULL>`, `ramadan_start_min :: LIST<INTEGER NOT NULL>`, `ramadan_end_min :: LIST<INTEGER NOT NULL>`, `term_start_min :: LIST<INTEGER NOT NULL>`, `term_end_min :: LIST<INTEGER NOT NULL>`, `break_start_min :: LIST<INTEGER NOT NULL>`, `break_end_min :: LIST<INTEGER NOT NULL>` | `setback` |  |

**Search**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `SearchEntry` |  | `id :: STRING` (key), `kind :: STRING`, `title :: STRING`, `text :: STRING`, `embedding :: VECTOR<FLOAT32>(384)` |  |  |

**Provenance**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `Bundle` |  | `id :: STRING` (key), `title :: STRING`, `licence :: STRING`, `sources :: LIST<STRING NOT NULL>`, `schema_version :: STRING` | `fingerprint`, `relate_version`, `ledger_head` |  |

**The shared lookup label of every node with an id**

| Label | Brick class | Required | Other declared properties | Note |
|---|---|---|---|---|
| `Addressable` |  | `id :: STRING` (key) |  |  |
<!-- END GENERATED: labels -->

## Relationship types (generated)

"Graph type" means Relate refuses any other endpoint pair on write. "Check" means
`barid check-stores` reports any other pair. A type that is only stated in `vocabulary.py` has no
enforcement yet.

<!-- BEGIN GENERATED: relationships -->
**Place hierarchy**

| Type | From | To | Properties | Enforced by |
|---|---|---|---|---|
| `LOCATED_AT` | `Building` | `Site` |  | graph type |
| `NEAREST_STATION` | `Site` | `WeatherStation` |  | graph type |
| `HAS_FLOOR` | `Building` | `Floor` |  | graph type |
| `HAS_ZONE` | `Floor` | `Zone` |  | graph type |
| `HAS_ROOM` | `Zone` | `Room` |  | graph type |

**Chilled-water and air distribution**

| Type | From | To | Properties | Enforced by |
|---|---|---|---|---|
| `SUPPLIES_ETS` | `CoolingPlant` | `ETS` |  | graph type |
| `SERVES_BUILDING` | `ETS` | `Building` |  | graph type |
| `BUFFERS` | `ThermalStorage` | `CoolingPlant` |  | graph type |
| `CHW_SUPPLIES` | `Chiller` or `ETS` or `CoolingPlant` or `ThermalStorage` | `AHU` or `FCU` or `MAU` |  | check `undeclared_endpoints` |
| `FEEDS` | `AHU` | `VAV` |  | graph type |
| `SERVES` | `VAV` or `FCU` or `MAU` | `Zone` |  | check `undeclared_endpoints` |

**Telemetry**

| Type | From | To | Properties | Enforced by |
|---|---|---|---|---|
| `POINT_OF` | `Point` | `CoolingPlant` or `ETS` or `Chiller` or `ThermalStorage` or `AHU` or `VAV` or `FCU` or `MAU` or `Equipment` or `Site` or `Building` or `Floor` or `Zone` or `Room` or `Location` or `WeatherStation` or `Collection` or `Entity` |  | check `undeclared_endpoints` |
| `METERS` | `Meter` | `Building` or `CoolingPlant` or `Chiller` or `ETS` or `AHU` |  | check `undeclared_endpoints` |
| `HAS_DAY` | `Meter` | `DayProfile` |  | graph type |

**Context**

| Type | From | To | Properties | Enforced by |
|---|---|---|---|---|
| `SCHEDULED_IN` | `Course` | `Room` | `dow :: INTEGER NOT NULL`, `start_min :: INTEGER NOT NULL`, `end_min :: INTEGER NOT NULL` | graph type |
| `AFFECTS` | `Event` | `Site` |  | graph type |
| `BOOKS` | `Event` | `Room` |  | graph type |
| `IN_ROOM` | `RoomStay` | `Room` |  | graph type |

**Diagnostics**

| Type | From | To | Properties | Enforced by |
|---|---|---|---|---|
| `DETECTED_BY` | `Finding` | `Rule` |  | graph type |
| `ON` | `Fault` or `Anomaly` or `DataGap` | `CoolingPlant` or `ETS` or `Chiller` or `ThermalStorage` or `AHU` or `VAV` or `FCU` or `MAU` or `Equipment` or `Zone` or `Meter` |  | check `undeclared_endpoints` |
| `ON_METER` | `Anomaly` | `Meter` |  | graph type |
| `SYMPTOM_IN` | `Fault` | `Zone` |  | check `undeclared_endpoints` |

**Judgment ledger**

| Type | From | To | Properties | Enforced by |
|---|---|---|---|---|
| `ABOUT` | `Judgment` or `Feedback` | any node |  | check `undeclared_endpoints` |
| `EVIDENCED_BY` | `Judgment` | `QueryRun` |  | graph type |
| `RECOMMENDS` | `Judgment` | `Intervention` |  | graph type |
| `APPLIED_TO` | `Intervention` | any node |  | check `undeclared_endpoints` |
| `VERIFIED_BY` | `Intervention` | `Outcome` |  | graph type |
| `MEASURED_ON` | `Outcome` | `Meter` |  | graph type |
| `BOUNDED_BY` | `Intervention` | `Meter` |  | graph type |

**Inbox, decisions, memory and the ledger**

| Type | From | To | Properties | Enforced by |
|---|---|---|---|---|
| `RAISED_FOR` | `InboxItem` | `Finding` |  | graph type |
| `COVERS` | `InboxItem` | `Finding` |  | graph type |
| `EXPLAINED_BY` | `InboxItem` | `Judgment` |  | graph type |
| `DECIDES` | `Decision` | `InboxItem` |  | graph type |
| `AUTHORISES` | `Decision` | `Intervention` |  | graph type |
| `SUPERSEDES` | `Decision` or `Feedback` | `Decision` or `Feedback` |  | check `undeclared_endpoints` |
| `SILENCES` | `Feedback` | `Rule` |  | graph type |
| `FROM` | `Feedback` | `LedgerEvent` |  | graph type |
| `CLOSED_BY` | `Feedback` | `LedgerEvent` |  | graph type |
| `PREV` | `LedgerEvent` | `LedgerEvent` |  | graph type |
| `RECORDS` | `LedgerEvent` | any node |  | check `undeclared_endpoints` |
| `PREVIEWS` | `TwinPreview` | `InboxItem` or `Intervention` |  | check `undeclared_endpoints` |
| `OF_SITE` | `LiveState` | `Site` |  | graph type |
| `NOTICE_OF` | `Notice` | `InboxItem` |  | graph type |

**Federation**

| Type | From | To | Properties | Enforced by |
|---|---|---|---|---|
| `INCLUDED` | `FedRound` | `Client` |  | graph type |
| `TRAINED_IN` | `ModelVersion` | `FedRound` |  | graph type |
| `DERIVED_FROM` | `ModelVersion` | `ModelVersion` |  | graph type |
| `USES_MODEL` | `Client` | `ModelVersion` |  | graph type |
| `SIMILAR_TO` | `Client` | `Client` | `score :: FLOAT NOT NULL` | graph type |
| `MEMBER_OF` | Client | Federation |  | not enforced: stated in `vocabulary.py` |

**Imported Brick models**

| Type | From | To | Properties | Enforced by |
|---|---|---|---|---|
| `HAS_PART` | `CoolingPlant` or `ETS` or `Chiller` or `ThermalStorage` or `AHU` or `VAV` or `FCU` or `MAU` or `Equipment` or `Collection` | `CoolingPlant` or `ETS` or `Chiller` or `ThermalStorage` or `AHU` or `VAV` or `FCU` or `MAU` or `Equipment` or `Entity` |  | check `undeclared_endpoints` |
| `LOCATED_IN` | brick:hasLocation, equipment or point | location |  | not enforced: stated in `vocabulary.py` |
| `SUPPLIES` | brick:feeds between entities other than the hops above |  |  | not enforced: stated in `vocabulary.py` |

**Operating hours**

| Type | From | To | Properties | Enforced by |
|---|---|---|---|---|
| `HAS_OPERATING_SCHEDULE` | `Building` | `OperatingSchedule` |  | graph type |
| `FOLLOWS_SCHEDULE` | `AHU` or `FCU` | `OperatingSchedule` |  | check `undeclared_endpoints` |

**Search**

| Type | From | To | Properties | Enforced by |
|---|---|---|---|---|
| `DESCRIBES` | `SearchEntry` | `Addressable` |  | graph type |
<!-- END GENERATED: relationships -->

## Indexes (generated)

Keys need no index here: the graph type's keys back every id lookup.

<!-- BEGIN GENERATED: indexes -->
| Index | Kind | On | Options |
|---|---|---|---|
| `point_stream` | range | `Point.stream_id` | |
| `meter_stream` | range | `Meter.stream_id` | |
| `day_profile_day` | range | `DayProfile.day` | |
| `fault_status` | range | `Fault.status` | |
| `judgment_status` | range | `Judgment.status` | |
| `stream_health` | range | `Point.health` | |
| `anomaly_day` | range | `Anomaly.day` | |
| `room_stay_arrive` | range | `RoomStay.arrive` | |
| `inbox_state` | range | `InboxItem.state` | |
| `feedback_review_at` | range | `Feedback.review_at` | |
| `ledger_seq` | range | `LedgerEvent.seq` | |
| `fed_round_round` | range | `FedRound.round` | |
| `model_version_kind` | range | `ModelVersion.kind` | |
| `day_profile_shape` | vector | `DayProfile.shape` | 24 dimensions, cosine; filter on `building`, `season`, `dow` |
| `fault_text` | full-text | `Fault.code`, `Fault.note` | default analyzer |
| `search_entry_text` | full-text | `SearchEntry.text` | analyzer `standard-folding` |
| `search_entry_embedding` | vector | `SearchEntry.embedding` | 384 dimensions, cosine; filter on `kind` |
| `feedback_text` | full-text | `Feedback.text` | analyzer `standard-folding` |
<!-- END GENERATED: indexes -->

Full-text input is cleaned first, because Relate 1.4 rejects quotes and parentheses in it. A
vector search filters only on the properties its index declares in `WITH [...]`.

## Portfolio labels and relationship types (generated)

<!-- BEGIN GENERATED: portfolio-labels -->
| Label | Only in the portfolio | Required | Other declared properties |
|---|---|---|---|
| `Addressable` |  | `id :: STRING` (key) |  |
| `Bundle` |  | `id :: STRING` (key), `title :: STRING`, `licence :: STRING`, `sources :: LIST<STRING NOT NULL>`, `schema_version :: STRING` | `fingerprint`, `relate_version`, `ledger_head` |
| `SiteStore` | yes | `id :: STRING` (key), `title :: STRING`, `licence :: STRING`, `schema_version :: STRING`, `fingerprint :: STRING`, `nodes :: INTEGER`, `relationships :: INTEGER` | `relate_version`, `ledger_head` |
| `Site` |  | `id :: STRING` (key), `simulated :: BOOLEAN`, `plant_kw_per_tr :: FLOAT` | `name`, `tz` |
| `Building` |  | `id :: STRING` (key) | `name`, `use_type`, `floor_area_m2`, `keys`, `stars` |
| `CoolingPlant` |  | `id :: STRING` (key) | `capacity_tr` |
| `ETS` |  | `id :: STRING` (key) | `contracted_tr` |
| `Rule` |  | `id :: STRING` (key), `title :: STRING` | `safety_floor`, `phrase` |
| `Cause` | yes | `id :: STRING` (key) |  |
| `Month` | yes | `id :: STRING` (key), `first_day :: DATE`, `days :: INTEGER` |  |
| `Event` |  | `id :: STRING` (key), `kind :: STRING`, `first_day :: DATE`, `last_day :: DATE` | `name` |
| `Intervention` |  | `id :: STRING` (key), `kind :: STRING`, `status :: STRING` | `start` |
| `MeasuredOutcome` | yes | `id :: STRING` (key), `saved_kwh :: FLOAT`, `verdict :: STRING`, `unit :: STRING`, `saved_kwh_elec :: FLOAT`, `simulated :: BOOLEAN`, `reporting_start :: STRING`, `reporting_end :: STRING` | `ci_low_cal`, `ci_high_cal`, `ci_low_cal_elec`, `ci_high_cal_elec`, `whole_building_saved_kwh`, `whole_building_saved_pct`, `whole_building_verdict` |
<!-- END GENERATED: portfolio-labels -->

<!-- BEGIN GENERATED: portfolio-relationships -->
| Type | From | To | Properties | Only in the portfolio |
|---|---|---|---|---|
| `LOCATED_AT` | `Building` | `Site` |  |  |
| `DETAILED_IN` | `Site` | `SiteStore` |  | yes |
| `SUPPLIES_ETS` | `CoolingPlant` | `ETS` |  |  |
| `SERVES_BUILDING` | `ETS` | `Building` |  |  |
| `RUNS` | `Site` | `Rule` |  | yes |
| `DIAGNOSES` | `Rule` | `Cause` |  | yes |
| `FLAGGED_BY` | `Building` | `Rule` | `findings :: INTEGER NOT NULL`, `open_findings :: INTEGER NOT NULL`, `first_day :: DATE NOT NULL`, `last_day :: DATE NOT NULL`, `open_cards :: INTEGER NOT NULL`, `cards_to_decide :: INTEGER NOT NULL`, `open_kwh_per_year :: FLOAT` | yes |
| `USED` | `Building` | `Month` | `kwh :: FLOAT NOT NULL`, `building_kwh :: FLOAT NOT NULL`, `cooling_kwh :: FLOAT NOT NULL`, `cooling_kwh_th :: FLOAT NOT NULL`, `hours :: INTEGER NOT NULL` | yes |
| `AFFECTS` | `Event` | `Site` |  |  |
| `DURING` | `Event` | `Month` |  | yes |
| `APPLIED_TO` | `Intervention` | `Building` |  |  |
| `ADDRESSES` | `Intervention` | `Cause` |  | yes |
| `VERIFIED_BY` | `Intervention` | `MeasuredOutcome` |  |  |
<!-- END GENERATED: portfolio-relationships -->

## Checks (generated)

Each check returns violations, so zero rows means pass. `barid check-stores` runs every check on
every committed store and exits 1 on any violation; the CI job `graph-checks` runs it on every
push.

<!-- BEGIN GENERATED: checks -->
| Check | Invariant |
|---|---|
| [`addressable_missing`](../queries/checks/addressable_missing.cypher) | Every node with an id is Addressable, and no two share an id |
| [`building_without_cooling_source`](../queries/checks/building_without_cooling_source.cypher) | Every building is served by an energy transfer station or a chiller |
| [`day_profile_dimension`](../queries/checks/day_profile_dimension.cypher) | Every day profile has a 24-value shape |
| [`dismiss_has_reason`](../queries/checks/dismiss_has_reason.cypher) | Every dismissal gives a reason from the pick-list |
| [`fault_resolution`](../queries/checks/fault_resolution.cypher) | A fault's status and resolved_at agree |
| [`feedback_provenance`](../queries/checks/feedback_provenance.cypher) | Every note comes FROM one ledger event, and a closed note is CLOSED_BY the one that closed it |
| [`feedback_review_at`](../queries/checks/feedback_review_at.cypher) | A note in force either ends or comes back for review |
| [`feedback_scope`](../queries/checks/feedback_scope.cypher) | A note's scope matches the level of what it is about |
| [`feedback_validity`](../queries/checks/feedback_validity.cypher) | A note's valid time and its closing agree |
| [`finding_has_label`](../queries/checks/finding_has_label.cypher) | Every finding carries Finding and exactly one kind |
| [`guest_room_is_room`](../queries/checks/guest_room_is_room.cypher) | Every guest room is also a Room and has a room number |
| [`judgment_has_action`](../queries/checks/judgment_has_action.cypher) | Every judgment written from 6 December 2026 states its recommended action |
| [`ledger_chain_shape`](../queries/checks/ledger_chain_shape.cypher) | The ledger is one chain, each event linked to the one before it |
| [`meter_unattached`](../queries/checks/meter_unattached.cypher) | Every meter measures a building, a plant or an air-handling unit |
| [`no_personal_data`](../queries/checks/no_personal_data.cypher) | No store holds a guest's personal data |
| [`notice_of_card`](../queries/checks/notice_of_card.cypher) | Every notice is one channel's delivery of one card, and says how it went |
| [`one_card_per_finding`](../queries/checks/one_card_per_finding.cypher) | Each finding is on at most one inbox card, and each card is raised for one finding |
| [`outcome_measured_on`](../queries/checks/outcome_measured_on.cypher) | Every outcome is measured on exactly one meter |
| [`point_without_stream`](../queries/checks/point_without_stream.cypher) | Every point has a stream id and belongs to something |
| [`portfolio_aggregates_only`](../queries/checks/portfolio_aggregates_only.cypher) | A portfolio store holds nothing below building level |
| [`portfolio_links_back`](../queries/checks/portfolio_links_back.cypher) | Every portfolio aggregate leads back to the site store that holds its detail |
| [`portfolio_tallies`](../queries/checks/portfolio_tallies.cypher) | The portfolio's counts and kWh add up |
| [`primary_label`](../queries/checks/primary_label.cypher) | Every node names its most specific label in primary_label |
| [`room_without_zone`](../queries/checks/room_without_zone.cypher) | Every room belongs to an HVAC zone |
| [`safety_floor_never_suppressed`](../queries/checks/safety_floor_never_suppressed.cypher) | A safety-floor finding is never suppressed |
| [`schedule_versions`](../queries/checks/schedule_versions.cypher) | A unit follows at most one operating schedule on any date |
| [`search_entry_target`](../queries/checks/search_entry_target.cypher) | Every search entry describes one node of the twin |
| [`stays_do_not_overlap`](../queries/checks/stays_do_not_overlap.cypher) | A room's rented stays do not overlap |
| [`supersedes_same_label`](../queries/checks/supersedes_same_label.cypher) | A correction replaces a fact of its own kind, and no chain of corrections loops |
| [`supersedes_same_role`](../queries/checks/supersedes_same_role.cypher) | A note is superseded only by a note of the same role |
| [`undeclared_endpoints`](../queries/checks/undeclared_endpoints.cypher) | Relationship types with several endpoint pairs join only their allowed pairs |
| [`vav_without_zone`](../queries/checks/vav_without_zone.cypher) | Every VAV box serves at least one zone |
| [`zone_without_supply`](../queries/checks/zone_without_supply.cypher) | Every zone is reachable from a cooling source |
<!-- END GENERATED: checks -->

## The Brick mapping

`barid.twin.brick` maps a Brick model (Brick 1.2 to 1.5, with REC) onto this model. It reads each
Brick relationship together with the Barid labels at its two ends and picks the hop it denotes
([`brick.py`](../src/barid/twin/brick.py)):

| Brick relationship | Endpoints (Barid labels) | Barid type |
|---|---|---|
| `feeds` / `isFedBy` | AHU to VAV | `FEEDS` |
| | Chiller or plant to AHU or FCU | `CHW_SUPPLIES` |
| | equipment to Zone or Room | `SERVES` |
| | anything else | `SUPPLIES` |
| `hasPart` / `isPartOf` | Site to Building | `LOCATED_AT` (reversed) |
| | Building to Floor, Floor to Zone, Zone to Room | `HAS_FLOOR`, `HAS_ZONE`, `HAS_ROOM` |
| | anything else | `HAS_PART` |
| `hasLocation` / `isLocationOf` | Building to Site | `LOCATED_AT` |
| | anything else | `LOCATED_IN` |
| `hasPoint` / `isPointOf` | Point to owner | `POINT_OF` |
| `meters` / `isMeteredBy` | Meter to metered entity | `METERS` |

Labels are chosen by the most specific Brick or REC class an entity descends from, using a
committed class table ([`brick_classes.json`](../src/barid/twin/brick_classes.json): 1,847
classes from Brick 1.2.1, 1.4.4 and 1.5.0). The parser executes and fetches nothing:
`owl:imports` is ignored. A point on an equipment part (a fan or coil inside an AHU) is attached
to the host equipment with `part` and `part_class` set, which is the shape the fault rules read.
The [`brick-import`](../extensions/brick-import/) Relate extension loads a mapped model into a
store, and `barid onboard brick` runs it.

## The `barid:` extension

Namespace: `https://barid.dev/schema#`. It names what Brick has no class for:

* `barid:Energy_Transfer_Station`: the heat exchanger station between a district cooling network
  and a building's chilled-water loop.
* `barid:Guest_Room`: a hotel room let to guests, a kind of `brick:Room`.
* Every label without a Brick class in the table above: Barid's own records (findings, the
  ledger, memory, search, provenance) rather than building equipment.

## Next

[AI and ML design](ai-ml-design.md): the rules and models that write findings and outcomes into this graph.
