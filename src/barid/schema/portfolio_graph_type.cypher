// Barid portfolio graph type: aggregates of every site store, nothing below building level.
//
// * A portfolio store is the one graph an owner of several sites can share or push to Neo4j
//   Aura: sites, buildings, their cooling plants and transfer stations, the rules each site
//   runs and what they found per building, measured outcomes, electricity by building and
//   month, and the shared calendar. Floors, zones, rooms, equipment, points, meters, stays,
//   findings and the ledger stay in the site stores (checks/portfolio_aggregates_only).
// * Every node keeps the id it has in its site store, and each Site is DETAILED_IN the
//   SiteStore whose id is the registry id of the store that holds its detail
//   (`stores/<id>.rl`, `barid stores build <id>`).
// * The labels, property names and types it shares with the site stores are declared exactly
//   as graph_type.cypher declares them, so one property name has one type in every store.
// * Each label's `id` is a key and `Addressable` makes an id unique across labels, as in the
//   site stores; `relate push` merges on those keys, so a second push updates, never duplicates.
// * Aggregates sit on relationships between the things they count: a building FLAGGED_BY a
//   rule carries that rule's findings in that building, a building that USED a month carries
//   its electricity in that month.

ALTER CURRENT GRAPH TYPE SET {
  (addressable:Addressable => {id :: STRING IS KEY}),

  // Provenance of the portfolio bundle and of each site store it was built from.
  (bundle:Bundle => {id :: STRING IS KEY, title :: STRING NOT NULL, licence :: STRING NOT NULL,
    sources :: LIST<STRING NOT NULL> NOT NULL, schema_version :: STRING NOT NULL,
    fingerprint :: STRING, relate_version :: STRING, ledger_head :: STRING}),
  // `fingerprint` is the content digest of the site store read (barid.stores.portfolio.fingerprint).
  (store:SiteStore => {id :: STRING IS KEY, title :: STRING NOT NULL, licence :: STRING NOT NULL,
    schema_version :: STRING NOT NULL, fingerprint :: STRING NOT NULL, nodes :: INTEGER NOT NULL,
    relationships :: INTEGER NOT NULL, relate_version :: STRING, ledger_head :: STRING}),

  // Place and plant
  // Cooling electricity at a site is its chilled water at plant_kw_per_tr (barid.mv.impact).
  (site:Site => {id :: STRING IS KEY, name :: STRING, tz :: STRING, simulated :: BOOLEAN NOT NULL,
    plant_kw_per_tr :: FLOAT NOT NULL}),
  (bldg:Building => {id :: STRING IS KEY, name :: STRING, use_type :: STRING, floor_area_m2 :: FLOAT,
    keys :: INTEGER, stars :: INTEGER}),
  (plant:CoolingPlant => {id :: STRING IS KEY, capacity_tr :: FLOAT}),
  (ets:ETS => {id :: STRING IS KEY, contracted_tr :: FLOAT}),

  // Diagnostics: the rule library and the cause each rule's findings are diagnosed as.
  (rule:Rule => {id :: STRING IS KEY, title :: STRING NOT NULL, safety_floor :: BOOLEAN, phrase :: STRING}),
  (cause:Cause => {id :: STRING IS KEY}),

  // Calendar: months (id YYYY-MM) and the events that affect a whole site.
  (month:Month => {id :: STRING IS KEY, first_day :: DATE NOT NULL, days :: INTEGER NOT NULL}),
  (event:Event => {id :: STRING IS KEY, kind :: STRING NOT NULL, name :: STRING, first_day :: DATE NOT NULL,
    last_day :: DATE NOT NULL}),

  // Measured outcomes: the fix at building level and its M&V result, without meters or zones.
  (intervention:Intervention => {id :: STRING IS KEY, kind :: STRING NOT NULL, status :: STRING NOT NULL,
    start :: DATE}),
  (outcome:MeasuredOutcome => {id :: STRING IS KEY, saved_kwh :: FLOAT NOT NULL, verdict :: STRING NOT NULL,
    unit :: STRING NOT NULL, saved_kwh_elec :: FLOAT NOT NULL, simulated :: BOOLEAN NOT NULL,
    reporting_start :: STRING NOT NULL, reporting_end :: STRING NOT NULL,
    ci_low_cal :: FLOAT, ci_high_cal :: FLOAT, ci_low_cal_elec :: FLOAT, ci_high_cal_elec :: FLOAT,
    whole_building_saved_kwh :: FLOAT,
    whole_building_saved_pct :: FLOAT, whole_building_verdict :: STRING}),

  (bldg)-[:LOCATED_AT]->(site),
  (site)-[:DETAILED_IN]->(store),
  (plant)-[:SUPPLIES_ETS]->(ets),
  (ets)-[:SERVES_BUILDING]->(bldg),
  (site)-[:RUNS]->(rule),
  (rule)-[:DIAGNOSES]->(cause),
  // A rule's findings in a building: all of them, the open ones, their first and last day, the
  // cards the open ones are grouped onto (one per cause) and of those the ones that still need a
  // person (not decided, not put aside by a note), and what the open cards price as electricity
  // a year if they continue (null: none priced).
  (bldg)-[:FLAGGED_BY => {findings :: INTEGER NOT NULL, open_findings :: INTEGER NOT NULL,
    first_day :: DATE NOT NULL, last_day :: DATE NOT NULL, open_cards :: INTEGER NOT NULL,
    cards_to_decide :: INTEGER NOT NULL, open_kwh_per_year :: FLOAT}]->(rule),
  // A building's energy in a month: kwh = building_kwh (its electricity meter) + cooling_kwh
  // (the plant electricity for its chilled water, cooling_kwh_th).
  (bldg)-[:USED => {kwh :: FLOAT NOT NULL, building_kwh :: FLOAT NOT NULL, cooling_kwh :: FLOAT NOT NULL,
    cooling_kwh_th :: FLOAT NOT NULL, hours :: INTEGER NOT NULL}]->(month),
  (event)-[:AFFECTS]->(site),
  (event)-[:DURING]->(month),
  (intervention)-[:APPLIED_TO]->(bldg),
  (intervention)-[:ADDRESSES]->(cause),
  (intervention)-[:VERIFIED_BY]->(outcome)
}
