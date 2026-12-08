# How Relate runs each catalogue query

Every query in `queries/catalog`, profiled with `PROFILE` on read-only copies of the committed stores (Relate 1.4.0). **Db hits** are summed over every operator of the plan Relate returns (`ResultSummary.plan`), subqueries included; with **rows** they are deterministic for a store and a statement, and `tests/perf/test_query_plans.py` checks this table against a fresh run and holds each query under its ceiling in `tests/perf/db_hit_ceilings.toml`. **ms** is the median of 9 runs after 2 warm-up runs on the machine that wrote the table: indicative only. **Leading operators** are where the plan reads the store first, leaf first.

Regenerate with `uv run python scripts/query_plans.py` after a change to a query or a store; `--check` compares without writing.

## Campus and hotel

| Query | What it is for | Leading operators | Campus db hits | rows | ms | Hotel db hits | rows | ms |
|---|---|---|--:|--:|--:|--:|--:|--:|
| `agent_affected` | What a unit or finding affects downstream, and what serves it upstream | `NodeIndexSeek > Optional(Expand) > Projection` | 44 | 13 | 1.8 | 5,148 | 500 | 34.9 |
| `agent_calendar` | Calendar events that overlap a window - Ramadan, Eid, holidays, closures and terms | `Expand > ProduceResults` | 40 | 26 | 0.7 | 16 | 10 | 0.5 |
| `agent_campus_overview` | Buildings on the site, their cooling supply and their fault counts | `NodeByLabelScan > Optional(Expand) > Optional(Expand)` | 1,081 | 4 | 1.8 | 7,965 | 1 | 7.1 |
| `agent_connection` | How two things in a building are connected - the shortest paths between them | `NodeIndexSeek > NodeIndexSeek > Optional(Expand)` | 2 | 3 | 1.4 | 2 | 5 | 1.7 |
| `agent_daily_energy` | A building's daily chilled-water use over a window, day by day | `NodeIndexSeek > ProduceResults` | 2,073 | 400 | 5.2 | 2,073 | 400 | 5.1 |
| `agent_energy_by_day_type` | A building's chilled-water use over a window, grouped by day type and day of week | `NodeIndexSeek > EagerAggregation > ProduceResults` | 2,073 | 23 | 3.5 | 2,073 | 21 | 3.4 |
| `agent_entity_lookup` | Which of these ids exist in the store, and as what | `Unwind > Projection > Optional(NodeByLabelSeek)` | 7 | 7 | 0.4 | 5 | 5 | 0.4 |
| `agent_equipment` | One piece of equipment, zone or room in its place - what supplies it, what it serves, its points and faults | `NodeIndexSeek > Optional(Expand) > Optional(Expand)` | 42 | 1 | 1.4 | 30 | 1 | 1.0 |
| `agent_ets_capacity` | Energy transfer stations - contracted capacity against the peak load they carried | `Expand > Optional(Expand) > Projection` | 2,082 | 1 | 3.9 | 2,079 | 1 | 3.9 |
| `agent_expected_use` | Expected use of a room, zone, floor or building over a window - one contract for campus and hotel | `NodeIndexSeek > Expand > Expand` | 1,998 | 0 | 6.0 | 667 | 37 | 4.6 |
| `agent_fault_detail` | One fault in full - its rule, its equipment, the supply path to it and the rooms it affects | `NodeIndexSeek > Optional(Expand) > Optional(Expand)` | 25 | 1 | 1.3 | 19 | 1 | 1.1 |
| `agent_fault_severity` | Rule-derived severity of the faults a diagnosis cites | `Unwind > NodeByLabelSeek > ProduceResults` | 40 | 20 | 0.7 | 40 | 20 | 0.7 |
| `agent_faults` | Faults the rules recorded, most severe first, with their equipment and zones | `Expand > Projection > ProduceResults` | 1,964 | 179 | 11.3 | 13,502 | 500 | 57.1 |
| `agent_feedback_in_force` | The notes in force on a card, or on every card, as of a time | `Projection > NodeByLabelScan > Unwind` | 44 | 1 | 0.8 | 2,550 | 5 | 3.7 |
| `agent_hourly_profile` | When in the day a building cools - mean hourly chilled-water use by year | `NodeIndexSeek > Unwind > EagerAggregation` | 2,073 | 48 | 27.4 | 2,073 | 48 | 27.9 |
| `agent_inbox` | The inbox in rank order, one card per cause, with its symptoms, value, decision and evidence | `Expand > Optional(Expand) > Optional(Expand)` | 74 | 4 | 1.6 | 6,264 | 18 | 11.4 |
| `agent_judgment_trace` | One judgment's full trail, from claim to measured outcome | `NodeIndexSeek > Projection > Optional(Expand)` | 0 | 0 | 0.7 | 0 | 0 | 0.7 |
| `agent_ledger_accuracy` | How often the agent's judgments held up, per model | `NodeByLabelScan > Projection > EagerAggregation` | 0 | 0 | 0.7 | 0 | 0 | 0.7 |
| `agent_memory_trail` | Why a card is quiet, as a trail from the card to the commands behind it | `NodeIndexSeek > Unwind > NodeByLabelSeek` | 8 | 1 | 1.1 | 8 | 1 | 1.5 |
| `agent_meter_subtree` | What a meter measures, from the meter down to the units and rooms behind it | `NodeIndexSeek > Optional(Expand) > Optional(Expand)` | 51 | 10 | 1.0 | 19 | 5 | 0.8 |
| `agent_observability` | Whether the store can observe each of these entities | `Unwind > Projection > Optional(NodeByLabelSeek)` | 84 | 7 | 0.7 | 64 | 5 | 0.6 |
| `agent_outcome_lookup` | M&V Outcomes of the given interventions, exactly as recorded | `Unwind > NodeByLabelSeek > ProduceResults`<br>`Unwind > Expand > ProduceResults` | 4 | 2 | 0.5 | 4 | 1 | 0.6 |
| `agent_room_stays` | Guest-room stays over a window - rented or out of order, with their dates and head count | `NodeIndexSeek > Expand > Expand` | 62 | 0 | 0.8 | 8,503 | 567 | 24.5 |
| `agent_saving_days` | Daily chilled-water use inside and outside a schedule fault's window | `NodeIndexSeek > Expand > Projection` | 1,051 | 1 | 15.3 | 1,049 | 1 | 2.2 |
| `agent_saving_zone_inputs` | Inputs to the zone standby saving estimate for one zone fault | `NodeIndexSeek > Expand > Projection` | 1,049 | 1 | 3.4 | 1,049 | 1 | 3.6 |
| `agent_schema_examples` | Example values of the twin's enum-like properties | `Optional(NodeByLabelScan) > Projection > Projection` | 2,782 | 13 | 5.4 | 5,098 | 13 | 10.5 |
| `agent_search` | Search the graph by the words a person types - full-text and vector search, fused | `Projection > Projection > Projection` | 612 | 10 | 15.5 | 441 | 10 | 28.9 |
| `agent_similar_days` | Days like this one - nearest day profiles by load shape, in the same building | `NodeIndexSeek > NodeByLabelScan > ProduceResults` | 6 | 5 | 1.2 | 6 | 5 | 1.1 |
| `agent_store_horizon` | The days the store's data covers | `NodeByLabelScan > EagerAggregation` | 12,420 | 1 | 7.2 | 10,350 | 1 | 6.0 |
| `agent_stream_health` | Health of each telemetry stream - one point or meter, or every stream of a piece of equipment or a space | `NodeIndexSeek > Optional(Expand) > EagerAggregation` | 18 | 5 | 0.6 | 18 | 5 | 0.6 |
| `agent_whatif_preview` | The twin preview behind a card, a work order or a decision | `Optional(NodeIndexSeek) > EagerAggregation > Expand` | 10 | 1 | 0.5 | 38 | 1 | 0.5 |
| `agent_zone_occupancy` | Zones of a building against the timetable - who could be in them, and how long they were overcooled | `NodeIndexSeek > Optional(Expand) > EagerAggregation` | 225 | 6 | 1.5 | 10,001 | 334 | 36.5 |
| `fdd_blast_radius` | Upstream equipment ranked by how much more often than chance its zones show symptoms | `NodeIndexSeek > EagerAggregation > Projection` | 293 | 4 | 1.6 | 8,197 | 97 | 17.1 |
| `fdd_fault_context` | Everything the graph knows around one fault | `NodeIndexSeek > Optional(Expand) > Projection` | 117 | 1 | 1.5 | 474 | 1 | 2.2 |
| `fdd_fault_search` | Search fault notes in words, then place each hit in the topology | `NodeByLabelScan > Expand > Projection` | 403 | 4 | 10.0 | 1,305 | 20 | 48.0 |
| `fdd_open_faults` | Open faults, most severe first, with what each one touches | `NodeIndexSeek > Projection > Projection` | 1,526 | 5 | 2.1 | 1,400 | 100 | 8.9 |
| `fdd_room_findings` | Findings on guest rooms, with the room, its floor and the card that holds each | `Expand > Expand > Expand` | 0 | 0 | 0.4 | 6,948 | 756 | 33.2 |
| `fdd_shared_cause` | What the zones of some findings share, and how much of it shows the fault | `Expand > Projection > Projection` | 702 | 20 | 3.1 | 9,409 | 29 | 32.7 |
| `mv_anomalies` | Unexplained energy, meter by meter and day by day | `Expand > ProduceResults` | 562 | 500 | 6.2 | 0 | 0 | 0.4 |
| `mv_outcomes` | Verified savings and how far to trust them | `Expand > Optional(Expand) > ProduceResults` | 23 | 2 | 0.6 | 7 | 1 | 0.5 |
| `mv_unverified_interventions` | Interventions still waiting for verification | `NodeByLabelScan > ProduceResults` | 2 | 0 | 0.4 | 75 | 1 | 0.6 |
| `web_audit_events` | The ledger newest first, each event with the card it is about | `Optional(NodeByLabelScan) > Projection > NodeByLabelScan` | 32 | 9 | 0.7 | 128 | 21 | 1.2 |
| `web_card_notices` | Who was told about a card, by which channel, when, and how it went | `Expand > ProduceResults` | 0 | 0 | 0.4 | 0 | 0 | 0.4 |
| `web_day_shapes` | The hourly load shape of a few day profiles | `Unwind > Projection > NodeByLabelSeek` | 50 | 50 | 1.9 | 50 | 50 | 1.9 |
| `web_explore_campus` | The campus the explorer draws - every building, floor, zone, room, unit, schedule, event and class | `NodeByLabelScan > ProduceResults > UnionAll`<br>`Expand > ProduceResults > UnionAll`<br>`Expand > Optional(Expand) > Optional(Expand)`<br>`NodeByLabelScan > Optional(Expand) > ProduceResults` | 1,796 | 1,326 | 13.5 | 3,430 | 1,060 | 17.7 |
| `web_explore_faults` | Every fault the detectors recorded, open or ended, with the unit it is on and the zones it shows in | `NodeByLabelScan > Optional(Expand) > Optional(Expand)` | 924 | 179 | 6.3 | 4,787 | 761 | 30.8 |
| `web_explore_rules` | The fault detection rules, with their symptom, causes and source in words | `NodeByLabelScan > ProduceResults` | 7 | 7 | 0.5 | 11 | 11 | 0.5 |
| `web_live_state` | How far the live twin has got on a site - ingested, derived and committed | `Expand > ProduceResults` | 0 | 0 | 0.4 | 0 | 0 | 0.4 |
| `web_savings_outcomes` | What each measured fix saved, with the plan it was measured on | `Expand > Optional(Expand) > Optional(Expand)` | 14 | 2 | 0.5 | 8 | 1 | 0.5 |
| `web_savings_waiting` | Approved fixes that have not been measured yet | `NodeByLabelScan > Optional(NodeByLabelScan) > Optional(Expand)` | 2 | 0 | 0.5 | 77 | 1 | 0.6 |
| `web_today_context` | What Today shows beside each inbox card, its place in words and its work order | `Expand > Optional(NodeByLabelSeek) > Optional(Expand)` | 68 | 4 | 0.8 | 4,627 | 18 | 17.2 |
| `web_today_outcome` | What has been measured for one inbox card, its own work order and earlier fixes on the same place | `NodeIndexSeek > Optional(Expand) > Optional(NodeByLabelSeek)` | 19 | 0 | 1.0 | 80 | 0 | 1.2 |
| `web_today_path` | The evidence path behind one inbox card, from the cooling plant to the rooms | `NodeIndexSeek > Expand > Optional(Expand)` | 40 | 7 | 2.1 | 1,038 | 7 | 5.7 |

## Federated learning

These read the federation's store and one client building's store, not a site's.

| Query | What it is for | Leading operators | Store | Db hits | rows | ms |
|---|---|---|---|--:|--:|--:|
| `fl_client_signature` | A client's graph signature (store metadata only, never load) | `Expand > EagerAggregation > ProduceResults` | client | 126 | 1 | 0.6 |
| `fl_contamination` | Blast radius of a bad client update | `NodeIndexSeek > Expand > Optional(Expand)` | federation | 2,428 | 603 | 13.3 |
| `fl_model_lineage` | How a model version came to be, and with what privacy | `Expand > Optional(Expand) > ProduceResults` | federation | 802 | 101 | 14.2 |
| `fl_similar_clients` | Nearest federation clients to a signature, and the cluster model to start from | `NodeByLabelScan > Optional(Expand) > ProduceResults` | federation | 15 | 3 | 0.7 |

## Portfolio

These read the portfolio store: both sites added up per building, nothing below building level.

| Query | What it is for | Leading operators | Store | Db hits | rows | ms |
|---|---|---|---|--:|--:|--:|
| `portfolio_energy_by_month` | Electricity by building and month across the sites, with the calendar of each month | `Expand > Expand > ProduceResults` | portfolio | 1,264 | 170 | 8.8 |
| `portfolio_outcomes` | Which site's fix measured best | `Expand > Expand > ProduceResults` | portfolio | 23 | 3 | 0.3 |
| `portfolio_repeat_causes` | Where the same cause repeats across sites, and where a fix for it was measured | `Expand > EagerAggregation > ProduceResults` | portfolio | 346 | 8 | 1.3 |
| `portfolio_rule_waste` | Which rule wastes the most across the sites | `Expand > EagerAggregation > ProduceResults` | portfolio | 157 | 13 | 0.9 |
| `portfolio_sites` | The sites of a portfolio side by side | `Expand > Expand > Projection` | portfolio | 627 | 2 | 1.4 |
